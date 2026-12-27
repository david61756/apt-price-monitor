"""네이버 호가(매물) 데이터 — 순수 도메인 로직 (네트워크 의존 없음).

핵심 설계 (설계 워크플로 합의안):
- 식별 2계층: article_no(이력의 원자 키) + unit_key(표시용 동일세대 묶음 키).
  가격 변동 이력(price_history)은 '항상' article_no 단위로만 남긴다 → 잘못 묶여도 이력 오염 없음.
- unit_key는 동·해당층·향이 하나라도 비면 confident=False → 묶지 않고 단독 처리(오합침 방지).
- GONE(매물 내려감)은 '수집 성공 단지' 범위 안에서 '연속 N회 미관측'일 때만(세션만료·결손 방어).
- 가격은 매매와 동일하게 만원(int). apt_nm/area/lawd_cd 필드명을 매매와 일치시켜 match_complex·groupKey 재사용.
"""
import json
import re
from pathlib import Path

GONE_THRESHOLD = 2          # 연속 미관측 N회 이상이면 gone
RELIST_PRICE_TOL = 0.10     # 재등록 추정 시 허용 가격 오차(±10%)
DROP_GUARD = 0.20           # 전체 수집 수가 직전 active의 이 비율 미만이면 '차단 의심'

BASE_DIR = Path(__file__).resolve().parent
QUOTES_PATH = BASE_DIR / "quotes_state.json"


# ----------------------------------------------------------------- 파싱/정규화

def parse_price(s):
    """'13억 2,000' -> 132000, '8억' -> 80000, '5,000' -> 5000 (만원). 실패 시 None."""
    if not s:
        return None
    s = str(s).replace(" ", "")
    eok = 0
    if "억" in s:
        head, _, s = s.partition("억")
        head = head.replace(",", "")
        eok = int(head) if head.isdigit() else 0
    man_str = s.replace(",", "")
    man = int(man_str) if man_str.isdigit() else 0
    total = eok * 10000 + man
    return total if total > 0 else None


def norm_building(s):
    """'제101동' / '101동' / '101' -> '101'. 없으면 '?'."""
    digits = re.sub(r"\D", "", s or "")
    return digits or "?"


def norm_direction(s):
    """'남동향' -> '남동'. 없으면 ''."""
    return (s or "").replace("향", "").strip()


def make_unit_key(rec):
    """(unit_key, confident). 동·해당층·향이 모두 있어야 confident=True."""
    floor = rec.get("floor_self") or ""
    dong = rec.get("building_name") or "?"
    direction = rec.get("direction") or ""
    confident = bool(floor) and dong not in ("", "?") and bool(direction)
    key = "|".join([
        str(rec.get("lawd_cd", "")), rec.get("complex", ""), rec.get("trade_code", ""),
        dong, str(floor), f"{round(float(rec.get('area') or 0), 1)}", direction,
    ])
    return key, confident


def parse_article(raw, complex_name, lawd_cd, naver_id=""):
    """네이버 article(raw dict) -> 내부 호가 레코드. 가격 파싱 실패 시 None."""
    price = parse_price(raw.get("dealOrWarrantPrc"))
    if price is None:
        return None
    floor_info = raw.get("floorInfo") or ""
    floor_self, _, floor_total = floor_info.partition("/")
    rec = {
        "article_no": str(raw.get("articleNo") or "").strip(),
        "complex": complex_name,
        "naver_id": str(naver_id or ""),    # 단지명이 바뀌어도 이력을 잇는 불변 키(retag_quotes)
        "apt_nm": (raw.get("articleName") or "").strip(),
        "lawd_cd": str(lawd_cd),
        "trade_type": raw.get("tradeTypeName") or "",
        "trade_code": raw.get("tradeTypeCode") or "",
        "area_supply": _f(raw.get("area1")),
        "area": _f(raw.get("area2")),       # 전용㎡ (매매 area와 동일 의미)
        "area_name": raw.get("areaName") or "",
        "floor_self": floor_self.strip(),
        "floor_total": floor_total.strip(),
        "direction": norm_direction(raw.get("direction")),
        "building_name": norm_building(raw.get("buildingName")),
        "price": price,
        "price_raw": (raw.get("dealOrWarrantPrc") or "").strip(),
        "rent_man": parse_price(raw.get("rentPrc")) or 0,
        "realtor": raw.get("realtorName") or "",
        "cp_name": raw.get("cpName") or "",
        "feature": (raw.get("articleFeatureDesc") or "").strip(),
        "confirm_ymd": raw.get("articleConfirmYmd") or "",
        "same_addr_cnt": int(raw.get("sameAddrCnt") or 1),
    }
    if not rec["article_no"] or rec["area"] <= 0:    # 식별불가/면적결측 매물 드롭
        return None
    rec["unit_key"], rec["unit_key_confident"] = make_unit_key(rec)
    return rec


def _f(v):
    try:
        return round(float(v), 2)
    except (TypeError, ValueError):
        return 0.0


# ------------------------------------------------------------------- reconcile

def guess_relist(rec, quotes):
    """같은 unit_key로 최근 존재했던 다른 article_no(재등록 추정). 병합은 안 하고 태그만."""
    if not rec.get("unit_key_confident"):
        return None
    for an, q in quotes.items():
        if (q.get("unit_key") == rec["unit_key"]
                and q.get("article_no") != rec["article_no"]
                and q.get("status") == "gone"        # 내려간 매물만 재등록 후보(동시중복 오태깅 방지)
                and abs(q["price"] - rec["price"]) <= q["price"] * RELIST_PRICE_TOL):
            return an
    return None


_META_FIELDS = ("floor_self", "floor_total", "direction", "building_name", "area",
                "area_supply", "area_name", "feature", "confirm_ymd", "same_addr_cnt",
                "realtor", "cp_name", "unit_key", "unit_key_confident", "price_raw")


def merge_meta(prev, rec):
    """가격/이력 외 메타데이터를 최신 관측값으로 갱신."""
    for f in _META_FIELDS:
        if f in rec:
            prev[f] = rec[f]


def reconcile(qstate, fetched_by_complex, scanned_complexes, now):
    """스냅샷을 기존 state에 반영.

    fetched_by_complex: {complex_name: [parsed_rec, ...]}  (이미 파싱·면적필터됨)
    scanned_complexes:  set(이번에 조회 성공한 complex_name)
    반환: (quotes 또는 None, events). None이면 '차단 의심'으로 호출부가 저장을 건너뛴다.
    events: (kind, ...) 리스트. kind ∈ NEW/PRICE_DOWN/PRICE_UP/GONE/RELIST/EMPTY_SUSPECT/BLOCKED_SUSPECT
    """
    quotes = qstate.setdefault("quotes", {})
    iso = now.isoformat(timespec="seconds")
    today = now.strftime("%Y-%m-%d")
    events = []
    seen = set()

    total_fetched = sum(len(v) for v in fetched_by_complex.values())
    prev_active = sum(1 for q in quotes.values() if q.get("status") == "active")

    # (E-3) 전역 차단 가드: 직전 active가 있는데 이번 전체가 0건 → 세션만료 강력의심, 저장 스킵.
    #  (부분 결손/급감은 아래 단지별 가드 + GONE 2일 디바운스가 처리하므로 전역은 '완전 붕괴'만)
    if prev_active and total_fetched == 0:
        return None, [("BLOCKED_SUSPECT", prev_active, total_fetched)]

    scanned = set(scanned_complexes)
    for complex_name, recs in fetched_by_complex.items():
        # (E-2) 직전 active≥1인데 이번 0건 → 그 단지만 GONE 판정 제외(다른 정상 단지는 영향 없음)
        prev_active_c = sum(1 for q in quotes.values()
                            if q.get("complex") == complex_name and q.get("status") == "active")
        if prev_active_c and not recs:
            scanned.discard(complex_name)
            events.append(("EMPTY_SUSPECT", complex_name))
            continue

        for rec in recs:
            an = rec["article_no"]
            seen.add(an)
            prev = quotes.get(an)
            if prev is None:                         # ── 신규 매물
                rec.update(
                    status="active", miss_count=0, last_miss_date=None, relisted_count=0,
                    relist_of=guess_relist(rec, quotes),
                    first_seen=iso, last_seen=iso, gone_date=None,
                    price_history=[{"date": today, "price": rec["price"]}],
                )
                quotes[an] = rec
                events.append(("NEW", rec))
            else:                                    # ── 기존 매물
                prev["complex"] = rec["complex"]     # config 단지명 변경(리네임) 반영
                prev["last_seen"] = iso
                prev["miss_count"] = 0
                prev["last_miss_date"] = None
                if prev.get("status") == "gone":     # 재등장
                    prev["status"] = "active"
                    prev["gone_date"] = None
                    prev["relisted_count"] = prev.get("relisted_count", 0) + 1
                    events.append(("RELIST", prev))
                if rec["price"] != prev["price"]:    # 같은 article의 가격 변동만 이력화
                    old = prev["price"]
                    prev["price_history"].append({"date": today, "price": rec["price"]})
                    prev["price"] = rec["price"]
                    events.append(("PRICE_DOWN" if rec["price"] < old else "PRICE_UP", prev, old))
                merge_meta(prev, rec)

    # ── GONE: 수집 성공 단지 한정, 연속 미관측 N회 이상
    for an, q in quotes.items():
        if q.get("status") != "active":
            continue
        if q.get("complex") not in scanned:
            continue
        if an in seen:
            continue
        if q.get("last_miss_date") == today:     # 같은 날 여러 번 실행돼도 하루 1회만 집계
            continue
        q["miss_count"] = q.get("miss_count", 0) + 1
        q["last_miss_date"] = today
        if q["miss_count"] >= GONE_THRESHOLD:     # 서로 다른 날 GONE_THRESHOLD회 미관측 시
            q["status"] = "gone"
            q["gone_date"] = today
            events.append(("GONE", q))

    # collected 메타 (조회 성공 단지만)
    collected = qstate.setdefault("collected", {})
    for cn in scanned:
        active = sum(1 for q in quotes.values()
                     if q.get("complex") == cn and q.get("status") == "active")
        collected[cn] = {"last_ok": iso, "active_cnt": active}

    qstate.setdefault("tracking_since", today)
    qstate["last_run"] = iso
    return quotes, events


def quote_in_config(q, complexes):
    """호가가 현재 config의 어떤 관심단지에 속하는지(있으면 그 이름).

    호가는 naver_id로 수집 시 단지를 특정해 complex 이름을 박아두므로,
    단지명 텍스트 매칭(매매와 네이버 등록명이 다름)이 아니라
    '그 complex 이름이 아직 config에 있고 + 전용면적이 areas에 맞는가'로 판정한다.
    """
    for c in complexes:
        if q.get("complex") == c["name"]:
            if not c["areas"] or int(float(q.get("area") or 0)) in c["areas"]:
                return c["name"]
    return None


def retag_quotes(quotes, complexes):
    """config 단지명이 바뀌어도 호가 이력이 끊기지 않도록 naver_id로 새 이름에 재연결.

    reconcile은 다시 수집된 매물만 새 이름으로 바꾸므로, 내려간 매물은 옛 이름으로 남아
    prune에서 삭제되고 unit_key도 옛 이름 기준이라 재등록 판정이 어긋난다. 그래서 수집 전에 호출한다.
    - naver_id가 없는 옛 레코드: 이름이 일치하는 단지의 naver_id를 채운다(1회성 이관).
    - 이름이 config에 없지만 naver_id(+면적)가 한 단지와 일치: 그 이름으로 바꾸고 unit_key 재생성.
    반환: 재연결한 매물 수.
    """
    by_name = {c["name"]: c for c in complexes}
    n = 0
    for q in quotes.values():
        c = by_name.get(q.get("complex"))
        if c is not None:
            if not q.get("naver_id") and c.get("naver_id"):
                q["naver_id"] = str(c["naver_id"])
            continue
        nid = str(q.get("naver_id") or "")
        if not nid:
            continue
        area = int(float(q.get("area") or 0))
        cands = [c for c in complexes if str(c.get("naver_id") or "") == nid
                 and (not c["areas"] or area in c["areas"])]
        if len(cands) != 1:                  # 같은 naver_id를 여러 단지가 쓰면 모호 → 건드리지 않음
            continue
        q["complex"] = cands[0]["name"]
        q["unit_key"], q["unit_key_confident"] = make_unit_key(q)
        n += 1
    return n


def prune_quotes(quotes, complexes):
    """관심단지에서 빠졌거나 면적이 안 맞는 매물 제거 — 매매 prune과 동형."""
    return {an: q for an, q in quotes.items()
            if quote_in_config(q, complexes) is not None}


# --------------------------------------------------------------------- state IO

def quotes_enabled(cfg):
    """config.yaml naver.enabled — 명시적으로 false일 때만 호가 수집을 끈다(키가 없으면 켜짐)."""
    return (cfg.get("naver") or {}).get("enabled", True) is not False


def load_quotes_state(path=QUOTES_PATH):
    path = Path(path)
    if not path.exists():
        return {"schema": 1, "quotes": {}, "collected": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def save_quotes_state(qstate, path=QUOTES_PATH):
    Path(path).write_text(
        json.dumps(qstate, ensure_ascii=False, indent=1), encoding="utf-8")
