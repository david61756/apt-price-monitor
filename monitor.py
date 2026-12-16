#!/usr/bin/env python3
"""아파트 매매 실거래가 자동 모니터링.

국토교통부 '아파트 매매 실거래가 상세 자료' API(RTMSDataSvcAptTradeDev)로
관심 단지의 신규 거래를 감지해 state.json에 누적 기록한다(알림은 update.py가 Discord로 전송).

사용법:
    python monitor.py                # 조회 → 신규 감지 → 알림 → state/대시보드 갱신
    python monitor.py --dry-run      # 알림/저장 없이 감지 결과만 출력
    python monitor.py --no-notify    # 알림 없이 저장만
    python monitor.py --backfill 24  # 과거 24개월치 데이터를 한 번에 수집(알림 없음)
"""
import argparse
import json
import os
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
import yaml

from dashboard import render_dashboard
from lawd import resolve_lawd_cd
from matching import match_complex, matching_complex_name

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.yaml"
STATE_PATH = BASE_DIR / "state.json"
DASHBOARD_PATH = BASE_DIR / "docs" / "index.html"

API_URL = (
    "https://apis.data.go.kr/1613000/RTMSDataSvcAptTradeDev"
    "/getRTMSDataSvcAptTradeDev"
)
# 전월세 실거래 — 별도 활용신청(2026-12-16 승인). 키는 APTRENT_API_KEY, 없으면 MOLIT_API_KEY(현재 같은 키)
RENT_API_URL = (
    "https://apis.data.go.kr/1613000/RTMSDataSvcAptRent"
    "/getRTMSDataSvcAptRent"
)
# data.go.kr 게이트웨이가 기본(curl/requests) User-Agent를 차단하므로 필수
HTTP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"
}
KST = timezone(timedelta(hours=9))
PAGE_SIZE = 1000
# GitHub Actions(해외 러너)→data.go.kr 연결이 간헐적으로 시간초과(2026-10 실측 93회 중 10회).
# 순간 장애를 넘기도록 재시도를 늘리고 대기 간격을 넓힌다: 5·10·20·40초(최대 대기 75초).
MAX_RETRIES = 5
RETRY_BASE_SEC = 5


# ---------------------------------------------------------------- env/config

def load_env():
    """간단한 .env 로더 (기존 환경변수는 덮어쓰지 않음)."""
    env_file = BASE_DIR / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip("'\"")
        os.environ.setdefault(key, value)


def load_config():
    with open(CONFIG_PATH, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    complexes = cfg.get("complexes") or []
    if not complexes:
        sys.exit("config.yaml에 complexes가 비어 있습니다.")
    for c in complexes:
        if not c.get("name"):
            sys.exit("config.yaml: 각 단지에 name이 필요합니다.")
        if c.get("lawd_cd"):
            c["lawd_cd"] = str(c["lawd_cd"]).zfill(5)
        elif c.get("region"):
            c["lawd_cd"] = resolve_lawd_cd(c["region"])
        else:
            sys.exit(f"config.yaml: '{c['name']}'에 region 또는 lawd_cd가 필요합니다.")
        c["match"] = c.get("match") or [c["name"]]
        c["areas"] = [int(a) for a in (c.get("areas") or [])]
        c["naver_id"] = str(c["naver_id"]).strip() if c.get("naver_id") else None
        # 목표가({전용면적:만원})·관심 매물번호 목록 — 없으면 빈 값으로 정규화
        c["targets"] = {int(k): int(v) for k, v in (c.get("targets") or {}).items()}
        c["watch"] = [str(w).strip() for w in (c.get("watch") or [])]
        # 평형 표기({전용면적: 평}) — 알림·대시보드에서 '32평(84㎡)'처럼 보여줄 때 사용
        c["pyeong"] = {int(k): int(v) for k, v in (c.get("pyeong") or {}).items()}
    cfg["options"] = cfg.get("options") or {}
    naver = cfg.get("naver") or {}
    naver.setdefault("trade_types", ["A1"])
    naver.setdefault("notify", True)
    cfg["naver"] = naver
    return cfg


# ----------------------------------------------------------------- API 호출

def fetch_month(service_key, lawd_cd, deal_ymd, url=API_URL, parse=None):
    """한 지역·한 달의 전체 거래를 페이지네이션하며 수집. 전월세는 url=RENT_API_URL, parse=_parse_rent_item."""
    parse = parse or _parse_item
    records, page = [], 1
    while True:
        params = {
            "serviceKey": service_key,
            "LAWD_CD": lawd_cd,
            "DEAL_YMD": deal_ymd,
            "pageNo": page,
            "numOfRows": PAGE_SIZE,
        }
        root = _request_with_retry(params, url)
        body = root.find("body")
        if body is None:
            raise RuntimeError(f"API 응답에 body가 없습니다: {ET.tostring(root, encoding='unicode')[:300]}")
        items = body.find("items")
        if items is not None:
            for item in items.findall("item"):
                rec = parse(item, lawd_cd)
                if rec:
                    records.append(rec)
        total = int(body.findtext("totalCount") or 0)
        if page * PAGE_SIZE >= total:
            break
        page += 1
    return records


def _request_with_retry(params, url=API_URL):
    last_err = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = requests.get(url, params=params, headers=HTTP_HEADERS, timeout=30)
            resp.raise_for_status()
            root = ET.fromstring(resp.content)
            # data.go.kr 게이트웨이 에러 (인증키 오류 등)
            if root.tag == "OpenAPI_ServiceResponse":
                code = root.findtext(".//returnReasonCode") or "?"
                msg = root.findtext(".//returnAuthMsg") or "unknown"
                raise RuntimeError(f"data.go.kr 게이트웨이 에러 [{code}] {msg}")
            result_code = root.findtext(".//resultCode") or ""
            if result_code not in ("000", "00", "03"):  # 03 = No Data
                msg = root.findtext(".//resultMsg") or ""
                raise RuntimeError(f"API 에러 [{result_code}] {msg}")
            return root
        except (requests.RequestException, ET.ParseError, RuntimeError) as e:
            last_err = e
            if attempt < MAX_RETRIES:
                wait = RETRY_BASE_SEC * 2 ** (attempt - 1)
                print(f"  ! 호출 실패({e}), {wait}초 후 재시도 {attempt}/{MAX_RETRIES}")
                time.sleep(wait)
    raise RuntimeError(f"API 호출 {MAX_RETRIES}회 실패: {last_err}")


def _parse_item(item, lawd_cd):
    def g(tag):
        return (item.findtext(tag) or "").strip()

    try:
        amount = int(g("dealAmount").replace(",", "") or 0)
        if amount <= 0:                       # 빈/0원 신고 → 드롭(0 분모 ZeroDivision 방지)
            return None
        # datetime으로 달력상 유효성까지 검증('2025-01-32' 같은 무효 날짜 드롭)
        date = datetime(int(g("dealYear")), int(g("dealMonth")),
                        int(g("dealDay"))).strftime("%Y-%m-%d")
        area = float(g("excluUseAr") or 0)
    except ValueError:
        return None
    return {
        "apt_nm": g("aptNm"),
        "apt_seq": g("aptSeq"),
        "umd_nm": g("umdNm"),
        "area": area,
        "floor": g("floor"),
        "amount": amount,            # 만원
        "date": date,                # 계약일 YYYY-MM-DD
        "build_year": g("buildYear"),
        "dealing_gbn": g("dealingGbn"),
        "cancelled": g("cdealType") == "O",
        "cancel_date": g("cdealDay"),
        "lawd_cd": lawd_cd,
        # 아래 4개는 등기 뒤에야 채워지거나 바뀔 수 있어 merge_reg_fields로 기존 레코드에도 반영한다.
        "apt_dong": g("aptDong"),                 # 동 — 국토부는 등기된 거래만 공개(등기 전엔 빈 값)
        "rgst_date": _yymmdd_iso(g("rgstDate")),  # 등기일 YYYY-MM-DD, 등기 전이면 ""
        "buyer_gbn": g("buyerGbn"),               # 매수자 구분(개인/법인/공공기관/기타)
        "sler_gbn": g("slerGbn"),                 # 매도자 구분
    }


def _parse_rent_item(item, lawd_cd):
    """전월세 1건. 보증금·월세는 만원. 전세 = 월세 0. 동(棟) 정보는 국토부가 주지 않는다."""
    def g(tag):
        return (item.findtext(tag) or "").strip()

    def num(s):
        s = s.replace(",", "")
        return int(s) if s.lstrip("-").isdigit() else None

    try:
        date = datetime(int(g("dealYear")), int(g("dealMonth")),
                        int(g("dealDay"))).strftime("%Y-%m-%d")
        area = float(g("excluUseAr") or 0)
    except ValueError:
        return None
    deposit, monthly = num(g("deposit")), num(g("monthlyRent") or "0")
    # 보증금 0 + 월세(무보증 월세)는 정상 거래라 남기고, 둘 다 0이거나 숫자가 아니면 드롭
    if deposit is None or monthly is None or deposit < 0 or monthly < 0 or deposit + monthly <= 0:
        return None
    return {
        "apt_nm": g("aptNm"), "apt_seq": g("aptSeq"), "umd_nm": g("umdNm"),
        "area": area, "floor": g("floor"), "date": date,
        "deposit": deposit, "monthly": monthly,
        "contract_type": g("contractType"),        # 신규/갱신(빈 값 가능) — 갱신은 5% 상한이 걸려 시세보다 낮다
        "term": g("contractTerm"),                 # 'YY.MM~YY.MM'
        "pre_deposit": num(g("preDeposit")), "pre_monthly": num(g("preMonthlyRent")),
        "rr_right": g("useRRRight"),               # 계약갱신요구권 사용 여부
        "lawd_cd": lawd_cd,
    }


def _rent_cfg_sig(complexes, lawd_cd):
    """그 지역 관심단지 매칭 규칙의 지문 — 바뀌면(단지 추가·match/areas 수정) 보관 기간 전체를 다시 받는다."""
    return json.dumps(sorted([c["name"], c["match"], c["areas"]] for c in complexes
                             if c["lawd_cd"] == lawd_cd), ensure_ascii=False)


def sync_rents(state, complexes, service_key, lawd_cds, now_kst, keep_months, fetch=None):
    """전월세 실거래를 state['rents']['지역|YYYYMM']에 '달 단위 교체'로 저장. (받은 달 수, 실패 목록)

    - 최근 2개월(이번 달·지난달, 신고 기한 30일)은 매번 다시 받고, 그 이전 달은 처음 한 번만 받는다.
    - 전월세에는 동(棟)·해제 정보가 없어 같은 날·층·금액의 다른 집이 있을 수 있다 → ID 중복제거 대신 달 단위로 통째 교체.
    - 한 달 조회가 실패하면 그 달만 기존 값을 유지한다(매매 저장에는 영향 없음).
    """
    fetch = fetch or (lambda lawd, ym: fetch_month(service_key, lawd, ym, url=RENT_API_URL,
                                                   parse=_parse_rent_item))
    keep = target_months(now_kst, keep_months - 1)
    refresh = set(keep[:2])
    store = state.setdefault("rents", {})
    sigs = state.setdefault("rents_sig", {})
    done, failed = 0, []
    for lawd in lawd_cds:
        sig = _rent_cfg_sig(complexes, lawd)
        changed = sigs.get(lawd) != sig
        ok = True
        for ym in keep:
            k = f"{lawd}|{ym}"
            if k in store and ym not in refresh and not changed:
                continue
            try:
                recs = fetch(lawd, ym)
            except RuntimeError as e:
                print(f"  ! 전월세 {k} 조회 실패(기존 값 유지): {e}")
                failed.append(k)
                ok = False
                continue
            store[k] = [{**r, "complex": n} for r in recs
                        if (n := matching_complex_name(r, complexes))]
            done += 1
        if ok:
            sigs[lawd] = sig
    # 보관 기간 밖·config에서 빠진 지역 정리, 남은 건 현재 단지명으로 재태깅
    cfg_lawds = {c["lawd_cd"] for c in complexes}
    for k in list(store):
        lawd, ym = k.split("|")
        if ym not in keep or lawd not in cfg_lawds:
            del store[k]
            continue
        store[k] = [{**r, "complex": n} for r in store[k] if (n := matching_complex_name(r, complexes))]
    for lawd in list(sigs):
        if lawd not in cfg_lawds:
            del sigs[lawd]
    return done, failed


def _yymmdd_iso(s):
    """국토부 'YY.MM.DD'(등기일 등) → 'YYYY-MM-DD'. 빈 값·형식 오류는 ""."""
    try:
        return datetime.strptime(s.strip(), "%y.%m.%d").strftime("%Y-%m-%d")
    except ValueError:
        return ""


REG_FIELDS = ("apt_dong", "rgst_date", "buyer_gbn", "sler_gbn")


def merge_reg_fields(known_rec, fetched_rec):
    """등기일·동·거래주체를 이미 저장된 거래에 반영. 바뀐 필드가 있으면 True.
    호출하는 쪽은 해제 여부가 같은 레코드끼리만 넘긴다.

    등기는 계약 뒤 수개월 후에야 공개되므로 같은 거래를 다시 조회했을 때 채운다.
    한 번도 확인 안 된 필드는 빈 값이라도 키를 만들어 '확인함'을 남기고(대시보드가 미확인과 구분),
    이미 있는 값은 빈 값으로 덮지 않는다.
    """
    changed = False
    for f in REG_FIELDS:
        v = fetched_rec.get(f, "")
        if f not in known_rec or (v and known_rec[f] != v):
            known_rec[f] = v
            changed = True
    return changed


def reg_coverage_since(covered_months, now_kst):
    """이번 조회가 이번 달부터 끊김 없이 덮은 가장 오래된 달의 1일('YYYY-MM-01'). 이번 달이 없으면 None."""
    since = None
    for ym in target_months(now_kst, len(covered_months)):
        if ym not in covered_months:
            break
        since = f"{ym[:4]}-{ym[4:]}-01"
    return since


def deal_id(rec):
    return "|".join([rec["apt_seq"], rec["date"], f"{rec['area']:g}",
                     rec["floor"] or "-", str(rec["amount"])])


# -------------------------------------------------------------- 매칭/diff

def target_months(now_kst, months_back=1):
    """이번 달 + 과거 N개월 (신고 지연 대비)."""
    months, y, m = [], now_kst.year, now_kst.month
    for _ in range(months_back + 1):
        months.append(f"{y:04d}{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return months


def find_prev_deal(all_deals, rec):
    """같은 단지·같은 면적대(정수 ㎡)에서 이 계약일 직전의 유효 거래."""
    band = int(rec["area"])
    candidates = [
        d for d in all_deals
        if d["apt_seq"] == rec["apt_seq"]
        and int(d["area"]) == band
        and not d.get("cancelled")
        and d["date"] < rec["date"]
    ]
    return max(candidates, key=lambda d: (d["date"], d["amount"])) if candidates else None


# -------------------------------------------------------------- 알림 포맷

def fmt_money(man):
    """만원 → '7억 7,000만' 형식."""
    sign = "-" if man < 0 else ""
    man = abs(man)
    eok, rest = divmod(man, 10000)
    if eok and rest:
        return f"{sign}{eok}억 {rest:,}만"
    if eok:
        return f"{sign}{eok}억"
    return f"{sign}{rest:,}만"


def area_label(complex_cfg, area):
    """전용면적 → 표기. config pyeong 매핑이 있으면 '32평(84㎡)', 없으면 '84㎡'."""
    band = int(float(area or 0))
    py = ((complex_cfg or {}).get("pyeong") or {}).get(band)
    return f"{py}평({band}㎡)" if py else f"{band}㎡"


def build_message(complex_name, rec, prev):
    lines = [
        "🏠 <b>신규 실거래</b>",
        f"<b>{rec['apt_nm']}</b> ({rec['umd_nm']})",
        f"전용 {rec['area']:g}㎡ · {rec['floor'] or '?'}층",
        f"💰 <b>{fmt_money(rec['amount'])}원</b>",
        f"계약일 {rec['date']}" + (f" · {rec['dealing_gbn']}" if rec["dealing_gbn"] else ""),
    ]
    if prev:
        diff = rec["amount"] - prev["amount"]
        pct = diff / prev["amount"] * 100
        if diff > 0:
            arrow = f"🔺 +{fmt_money(diff)} (+{pct:.1f}%)"
        elif diff < 0:
            arrow = f"🔻 {fmt_money(diff)} ({pct:.1f}%)"
        else:
            arrow = "⏸ 보합"
        lines.append(
            f"직전 {int(prev['area'])}㎡대 거래 {fmt_money(prev['amount'])}원"
            f" ({prev['date']}) 대비 {arrow}")
    else:
        lines.append("직전 동일 평형 거래 기록 없음 (비교 불가)")
    return "\n".join(lines)


def build_cancel_message(rec):
    return "\n".join([
        "❌ <b>거래 해제</b>",
        f"<b>{rec['apt_nm']}</b> 전용 {rec['area']:g}㎡ · {rec['floor'] or '?'}층",
        f"{fmt_money(rec['amount'])}원 (계약일 {rec['date']})",
        f"해제일 {rec['cancel_date'] or '?'}",
    ])


def print_changes(messages):
    """변동 내역을 콘솔/로그에 출력. 외부 알림은 update.py가 Discord로 전송한다."""
    for m in messages:
        print("-" * 40)
        print(m.replace("<b>", "").replace("</b>", ""))


# --------------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="알림/저장 없이 감지만")
    ap.add_argument("--no-notify", action="store_true", help="알림 없이 저장만")
    ap.add_argument("--backfill", type=int, metavar="N",
                    help="이번 달 포함 과거 N개월치를 한 번에 수집 (알림 없음)")
    ap.add_argument("--lawd", metavar="CODE[,CODE]",
                    help="이 법정동코드(5자리)만 조회 — 새 단지 추가 후 그 지역만 백필할 때 (전체 백필 ~25분 → 수 분)")
    args = ap.parse_args()

    load_env()
    service_key = os.environ.get("MOLIT_API_KEY")
    if not service_key:
        sys.exit("MOLIT_API_KEY가 없습니다. .env 또는 환경변수로 설정하세요.")

    cfg = load_config()
    months_back = args.backfill if args.backfill else int(cfg["options"].get("months_back", 1))
    months = target_months(datetime.now(KST), months_back)
    if args.backfill:
        print(f"백필 모드: {months[-1]} ~ {months[0]} ({len(months)}개월) 수집, 알림 없음")

    first_run = not STATE_PATH.exists()
    state = {"deals": {}}
    if not first_run:
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    known = state.setdefault("deals", {})

    # 지역코드별로 한 번만 조회 (여러 단지가 같은 구에 있어도 중복 호출 없음)
    lawd_cds = sorted({c["lawd_cd"] for c in cfg["complexes"]})
    if args.lawd:
        # 조회 범위만 줄인다. 저장은 기존 state에 '추가'만 하므로 다른 지역 거래는 그대로 남는다.
        want = {x.strip().zfill(5) for x in args.lawd.split(",") if x.strip()}
        unknown = want - set(lawd_cds)
        if unknown:
            sys.exit(f"--lawd {sorted(unknown)}: config 단지의 지역코드가 아닙니다 (가능: {lawd_cds})")
        lawd_cds = sorted(want)
        print(f"지역 한정 조회: {lawd_cds}")
    fetched = {}  # deal_id -> record (해제 레코드가 원거래와 중복되면 해제 우선)
    for lawd_cd in lawd_cds:
        for ymd in months:
            print(f"조회: LAWD_CD={lawd_cd} DEAL_YMD={ymd} ...", end=" ")
            recs = fetch_month(service_key, lawd_cd, ymd)
            print(f"{len(recs)}건")
            for r in recs:
                rid = deal_id(r)
                if rid not in fetched or r["cancelled"]:
                    fetched[rid] = r

    # 관심 단지 매칭 (단지별 매칭 수 진단)
    # 한 거래가 여러 단지에 매칭되면 config에 먼저 나온 단지로 귀속(prune 재태깅과 동일 규칙).
    matched = {}
    per_complex = {c["name"]: 0 for c in cfg["complexes"]}
    for rid, r in fetched.items():
        name = matching_complex_name(r, cfg["complexes"])
        if name is None:
            continue
        matched[rid] = {**r, "complex": name}
        per_complex[name] += 1

    print("\n=== 단지별 조회 기간 내 매칭 ===")
    for c in cfg["complexes"]:
        if c["lawd_cd"] not in lawd_cds:
            continue                      # --lawd로 조회하지 않은 지역은 0건 경고를 띄우지 않는다
        n = per_complex[c["name"]]
        flag = "  ⚠ 0건 — 단지명(match)·면적(areas) 확인 필요" if n == 0 else ""
        print(f"  {n:4d}건  {c['name']}  "
              f"[{c['lawd_cd']} / match={c['match']} / areas={c['areas'] or '전체'}]{flag}")

    # 신규/해제 diff
    new_deals, cancelled_deals = [], []
    reg_updated = 0
    for rid, r in sorted(matched.items(), key=lambda kv: kv[1]["date"]):
        if rid not in known:
            known[rid] = {**r, "first_seen": datetime.now(KST).isoformat(timespec="seconds")}
            if not r["cancelled"]:
                new_deals.append(r)
            continue
        if r["cancelled"] and not known[rid].get("cancelled"):
            known[rid].update(cancelled=True, cancel_date=r["cancel_date"])
            cancelled_deals.append(r)
        if r["cancelled"] == bool(known[rid].get("cancelled")):
            reg_updated += merge_reg_fields(known[rid], r)

    print(f"\n관심단지 거래 {len(matched)}건 중 신규 {len(new_deals)}건, "
          f"해제 {len(cancelled_deals)}건")

    # 등기 재확인: 하루 한 번 최근 N개월 계약분을 다시 받아 이미 저장된 거래의 등기일·동만 채운다.
    # (신규·해제 감지는 위의 짧은 창 그대로 — 여기서는 거래를 추가하지 않는다.)
    # 실패해도 신규 거래 저장은 막지 않는다. 그날은 재확인 범위(reg_checked)를 갱신하지 않을 뿐이다.
    now = datetime.now(KST)
    today = now.strftime("%Y-%m-%d")
    covered = set(months)
    reg_months = int(cfg["options"].get("reg_refresh_months", 9))
    reg_window = target_months(now, reg_months)
    want_since = f"{reg_window[-1][:4]}-{reg_window[-1][4:]}-01"
    prev = state.get("reg_checked") or {}
    done_today = prev.get("on") == today and (prev.get("since") or "9") <= want_since
    if not args.dry_run and not args.lawd and not done_today:
        extra = [m for m in reg_window if m not in covered]
        try:
            for lawd_cd in lawd_cds:
                for ymd in extra:
                    print(f"등기 재확인: LAWD_CD={lawd_cd} DEAL_YMD={ymd} ...", end=" ")
                    recs = fetch_month(service_key, lawd_cd, ymd)
                    print(f"{len(recs)}건")
                    for r in recs:
                        rid = deal_id(r)
                        # 해제 후 같은 조건 재신고분(정상)의 등기일이 해제 레코드에 섞이지 않게 상태가 같을 때만
                        if rid in known and r["cancelled"] == bool(known[rid].get("cancelled")):
                            reg_updated += merge_reg_fields(known[rid], r)
            covered |= set(extra)
        except RuntimeError as e:
            print(f"  ! 등기 재확인 실패(신규 거래 저장은 계속): {e}")
    if not args.lawd:
        since = reg_coverage_since(covered, now)
        # 오늘 더 넓게 확인한 기록이 있으면 좁은 정기 조회로 덮지 않는다.
        if since and not (prev.get("on") == today and (prev.get("since") or "9") <= since):
            state["reg_checked"] = {"on": today, "since": since}
    if reg_updated:
        print(f"등기일·동 갱신: {reg_updated}건")

    # 알림 메시지 생성 (직전 거래 비교는 전체 기록 기준)
    all_known = list(known.values())
    messages = []
    for r in new_deals:
        prev_pool = [d for d in all_known if deal_id(d) != deal_id(r)]
        messages.append(build_message(r["complex"], r, find_prev_deal(prev_pool, r)))
    if cfg["options"].get("notify_cancellations", True):
        messages += [build_cancel_message(r) for r in cancelled_deals]

    if first_run:
        print("ℹ 최초 실행: 기존 거래를 기준선으로 저장만 합니다.")
    elif args.backfill:
        print(f"ℹ 백필: 신규 {len(new_deals)}건을 저장합니다.")
    elif messages:
        print("\n[변동 감지]")
        print_changes(messages)

    if args.dry_run:
        print("\n--dry-run: state.json/대시보드를 갱신하지 않았습니다.")
        return

    # 전월세 실거래(실거래 전세가율용). 실패해도 매매 저장·대시보드는 그대로 진행.
    rent_key = os.environ.get("APTRENT_API_KEY") or service_key
    try:
        n_done, n_fail = sync_rents(state, cfg["complexes"], rent_key, lawd_cds, now,
                                    int(cfg["options"].get("rent_months", 13)))
        n_rent = sum(len(v) for v in state.get("rents", {}).values())
        print(f"전월세: {n_done}개월분 조회{f', 실패 {len(n_fail)}' if n_fail else ''} · 관심단지 보관 {n_rent}건")
    except Exception as e:                       # 예상 못한 오류도 매매 저장을 막지 않는다
        print(f"  ! 전월세 동기화 건너뜀: {e}")

    # 관심단지에서 빠진(현재 config에 매칭 안 되는) 옛 거래는 정리해 state를 동기화.
    # 남는 거래는 complex 이름을 현재 config 기준으로 재태깅(단지명 변경 시 옛 이름으로 쪼개지는 것 방지).
    before, retagged = len(known), 0
    pruned = {}
    for rid, d in known.items():
        name = matching_complex_name(d, cfg["complexes"])
        if name is None:
            continue
        if d.get("complex") != name:
            d = {**d, "complex": name}
            retagged += 1
        pruned[rid] = d
    known = pruned
    state["deals"] = known
    if before - len(known):
        print(f"정리: 현재 관심단지에 없는 거래 {before - len(known)}건 제거")
    if retagged:
        print(f"재태깅: 옛 단지명 거래 {retagged}건을 현재 이름으로 통합")

    state["last_run"] = datetime.now(KST).isoformat(timespec="seconds")
    STATE_PATH.write_text(
        json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    DASHBOARD_PATH.parent.mkdir(exist_ok=True)
    # 호가 데이터가 있으면 함께 렌더(읽기만 — 매매 워크플로에 영향 없음)
    try:
        from quotes import load_quotes_state, QUOTES_PATH
        qstate = load_quotes_state(QUOTES_PATH) if QUOTES_PATH.exists() else None
    except Exception:
        qstate = None
    render_dashboard(state, cfg, DASHBOARD_PATH, quotes_state=qstate)
    print(f"state.json 저장 (관심단지 누적 {len(known)}건), 대시보드 갱신: {DASHBOARD_PATH}")


if __name__ == "__main__":
    main()
