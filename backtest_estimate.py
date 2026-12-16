"""자체 추정시세 시제품 — 국토부 실거래(+네이버 호가)만으로 '그 시점 시세'를 추정하고 그 뒤 실제 거래로 검증.

리치고 등 외부 추정치는 쓰지 않는다. 검증 기준은 '추정 시점 이후 실제로 체결된 거래가'뿐이다.

추정기 (모두 그 시점에 알 수 있던 거래만 사용 — 계약일 ≤ T-임베고, 해제는 그때 알려진 것만 제외)
  dash  : 현재 대시보드 시세 — 3층↑ 최근 90일 중앙값, 2건 미만이면 3층↑ 최근 3건 중앙값
  last  : 3층↑ 직전 1건
  idx   : 지수·층 보정 비교사례 — 같은 단지×전용면적 최근 1년 거래를
          ① 구 단위 반복매매 월지수로 현재 시점 가격으로 환산하고 ② 층 구간 프리미엄을 보정한 뒤
          ③ 최근 거래에 더 큰 가중(반감 30일)을 둔 가중 중앙값
  idx_m : idx + 최근 3개월 지수 추세를 미반영 구간(임베고 등)에 1.5배로 연장
  ask   : (관심단지·호가 수집 이후만) 그날 활성 매매호가 최저가 × 과거 '실거래/최저호가' 비율 중앙값
  blend : idx_m과 ask의 로그 평균

입력: real-estate-planning/research/2026-12-10-{suji,bundang,songpa}-molit-raw-2023-2026.json,
      quotes_state.json, state.json(관심단지 apt_seq 매핑)
실행: python3 backtest_estimate.py [--embargo 45] [--json out.json]
"""
import argparse
import json
import math
from bisect import bisect_right
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from statistics import median

import numpy as np

from analytics import _parse_cancel

BASE = Path(__file__).resolve().parent
RAW = Path("/Users/david/real-estate-planning/research")
DISTRICTS = {"suji": "수지구", "bundang": "분당구", "songpa": "송파구"}
EVAL_FROM, EVAL_TO = "2025-01-01", "2026-11-30"
# 2025 대상 거래로만 고른 값(반감 30/60/90 × 추세 0.5/1/1.5 × 기간 180/365), 2026은 표본외 검증용.
# 2026 표본외(3층↑ 11,057건): 중앙오차 5.29%·편향 +0.65% vs 현 대시보드 6.47%·-5.74%, 직전 1건 5.12%·-3.47%.
HALF_LIFE_DAYS = 30
MOM_K = 1.5
COMP_DAYS = 180          # 비교사례 기간(없으면 2배로 넓힘)


def D(s):
    return date.fromisoformat(s)


def month_idx(s):                       # 2023-01 → 0
    return (int(s[:4]) - 2023) * 12 + int(s[5:7]) - 1


def floor_bucket(f):
    return 0 if f <= 1 else 1 if f == 2 else 2 if f <= 5 else 3 if f <= 10 else 4 if f <= 20 else 5


def load_trades():
    out = []
    for f, name in DISTRICTS.items():
        d = json.loads((RAW / f"2026-12-10-{f}-molit-raw-2023-2026.json").read_text(encoding="utf-8"))
        for recs in d.values():
            for r in recs:
                try:
                    fl = int(str(r["floor"]).strip())
                except ValueError:
                    continue
                if not r.get("amount"):
                    continue
                out.append({
                    "dist": name, "apt_seq": r["apt_seq"], "ak": int(r["area"]), "date": r["date"],
                    "day": D(r["date"]).toordinal(), "m": month_idx(r["date"]), "floor": fl,
                    "fb": floor_bucket(fl), "amt": r["amount"], "lp": math.log(r["amount"]),
                    "cancelled": bool(r["cancelled"]), "cday": _cday(r), "direct": r.get("dealing_gbn") == "직거래",
                })
    out.sort(key=lambda r: r["day"])
    return out


def _cday(r):
    c = _parse_cancel(r.get("cancel_date"))
    return D(c).toordinal() if c else None


def known(r, cut_day):
    """cut_day 시점에 정상 거래로 알려져 있었는가(계약일 ≤ cut, 해제는 cut 이전에 알려진 것만 제외)."""
    if r["day"] > cut_day:
        return False
    return not (r["cancelled"] and r["cday"] is not None and r["cday"] <= cut_day)


class DistrictModel:
    """구 단위 반복매매 월지수 + 층 구간 프리미엄. cut_day까지 알려진 거래로만 추정."""

    def __init__(self, groups, cut_day):
        self.cut_day = cut_day
        self.last_m = None
        n_m = 48
        rows, ys = [], []
        for g in groups.values():
            seq = [r for r in g if known(r, cut_day) and not r["direct"] and r["floor"] >= 3]
            for a, b in zip(seq, seq[1:]):
                if a["m"] != b["m"] and b["m"] - a["m"] <= 24:
                    rows.append((a["m"], b["m"]))
                    ys.append(b["lp"] - a["lp"])
        months_seen = [m for p in rows for m in p]
        if not rows:
            self.idx = np.zeros(n_m)
            self.last_m = 0
            self.fprem = [0.0] * 6
            return
        self.last_m = max(months_seen)
        n = self.last_m + 1
        lam = 3.0                                   # 1차 차분 패널티(표본 적은 달 안정화)
        A = np.zeros((len(rows) + n - 1 + 1, n))
        y = np.zeros(A.shape[0])
        for i, ((ma, mb), v) in enumerate(zip(rows, ys)):
            A[i, ma] -= 1
            A[i, mb] += 1
            y[i] = v
        k = len(rows)
        for m in range(n - 1):
            A[k + m, m], A[k + m, m + 1] = -lam, lam
        A[-1, 0] = 100.0                            # 기준월 고정
        sol, *_ = np.linalg.lstsq(A, y, rcond=None)
        self.idx = np.concatenate([sol, np.full(n_m - n, sol[-1])])
        self.slope = (sol[-1] - sol[max(0, n - 4)]) / max(1, min(3, n - 1))

        # 층 프리미엄: 최근 2년, 지수로 같은 시점 환산한 뒤 단지×면적 중앙값 대비 잔차의 구간별 중앙값
        res = defaultdict(list)
        lo = cut_day - 730
        for g in groups.values():
            seq = [r for r in g if lo <= r["day"] and known(r, cut_day) and not r["direct"]]
            if len(seq) < 4:
                continue
            adj = [r["lp"] - self.idx[r["m"]] for r in seq]
            mid = median(adj)
            for r, v in zip(seq, adj):
                res[r["fb"]].append(v - mid)
        base = median(res[3]) if res[3] else 0.0
        self.fprem = [(median(res[b]) - base) if len(res[b]) >= 30 else 0.0 for b in range(6)]

    def level_at(self, target_m, momentum):
        gap = max(0, target_m - self.last_m)
        return self.idx[min(target_m, self.last_m)] + (MOM_K * self.slope * gap if momentum else 0.0)


def wmedian(vals, ws):
    pairs = sorted(zip(vals, ws))
    tot, acc = sum(ws), 0.0
    for v, w in pairs:
        acc += w
        if acc >= tot / 2:
            return v
    return pairs[-1][0]


def estimate_dash(prior, cut_day):
    g3 = [r for r in prior if r["floor"] >= 3]
    if not g3:
        return None
    recent = [r for r in g3 if r["day"] >= cut_day - 90]
    base = recent if len(recent) >= 2 else g3[-3:]
    return median([r["amt"] for r in base])


def estimate_idx(prior, t, model, momentum):
    cut = model.cut_day_target
    comps = [r for r in prior if r["day"] >= cut - COMP_DAYS and not r["direct"]]
    if not comps:
        comps = [r for r in prior if r["day"] >= cut - 2 * COMP_DAYS and not r["direct"]]
    if not comps:
        return None
    lvl = model.level_at(t["m"], momentum)
    vals = [r["lp"] - model.idx[r["m"]] + lvl + model.fprem[t["fb"]] - model.fprem[r["fb"]] for r in comps]
    ws = [0.5 ** ((cut - r["day"]) / HALF_LIFE_DAYS) for r in comps]
    return math.exp(wmedian(vals, ws))


def load_asks():
    """관심단지 매매호가 스냅샷 → {(apt_seq, ak): [(first_day, gone_day|None, [(day, price)])]}"""
    st = json.loads((BASE / "state.json").read_text(encoding="utf-8"))
    cx_seq = defaultdict(set)
    for d in st["deals"].values():
        cx_seq[d["complex"]].add(d["apt_seq"])
    qs = json.loads((BASE / "quotes_state.json").read_text(encoding="utf-8"))["quotes"]
    out = defaultdict(list)
    for q in qs.values():
        if q.get("trade_code") != "A1" or not q.get("price"):
            continue
        fl = str(q.get("floor_self") or "").strip()
        if fl == "저" or (fl.isdigit() and int(fl) < 3):
            continue
        hist = [(D(h["date"]).toordinal(), h["price"]) for h in (q.get("price_history") or []) if h.get("price")]
        if not hist:
            hist = [(D(q["first_seen"][:10]).toordinal(), q["price"])]
        first = D(q["first_seen"][:10]).toordinal()
        gone = D(q["gone_date"]).toordinal() if q.get("gone_date") else None
        for seq in cx_seq.get(q["complex"], ()):
            out[(seq, int(q["area"]))].append((first, gone, hist))
    return out


def ask_min_at(asks, day):
    best = None
    for first, gone, hist in asks:
        if first > day or (gone is not None and gone <= day):
            continue
        p = None
        for hd, hp in hist:
            if hd <= day:
                p = hp
        p = p or hist[0][1]
        best = p if best is None else min(best, p)
    return best


def summarize(rows, key):
    errs = [r[key] for r in rows if r.get(key) is not None]
    if not errs:
        return None
    a = sorted(abs(e) for e in errs)
    return {"n": len(errs), "cover": len(errs) / len(rows), "mdape": median(a) * 100,
            "w5": sum(1 for e in a if e <= 0.05) / len(a) * 100,
            "w10": sum(1 for e in a if e <= 0.10) / len(a) * 100,
            "bias": median(errs) * 100}


def run(embargo):
    trades = load_trades()
    by_dist = defaultdict(lambda: defaultdict(list))
    for r in trades:
        by_dist[r["dist"]][(r["apt_seq"], r["ak"])].append(r)
    asks = load_asks()
    watched = {k[0] for k in asks}
    ask_from = min((a[0] for v in asks.values() for a in v), default=None)

    models = {}
    rows = []
    for dist, groups in by_dist.items():
        days = {k: [r["day"] for r in g] for k, g in groups.items()}
        for key, g in groups.items():
            for t in g:
                if t["cancelled"] or t["direct"] or not (EVAL_FROM <= t["date"] <= EVAL_TO):
                    continue
                cut = t["day"] - embargo
                mstart = D(t["date"]).replace(day=1).toordinal() - embargo
                mk = (dist, mstart)
                if mk not in models:
                    models[mk] = DistrictModel(groups, mstart)
                model = models[mk]
                model.cut_day_target = cut
                prior = [r for r in g[:bisect_right(days[key], cut)] if known(r, cut)]
                row = {"dist": dist, "key": key, "date": t["date"], "floor": t["floor"], "amt": t["amt"],
                       "watched": key[0] in watched,
                       "liq": sum(1 for r in prior if r["day"] >= cut - 90)}
                for name, est in (("dash", estimate_dash(prior, cut)),
                                  ("last", next((r["amt"] for r in reversed(prior) if r["floor"] >= 3), None)),
                                  ("idx", estimate_idx(prior, t, model, False)),
                                  ("idx_m", estimate_idx(prior, t, model, True))):
                    row[name] = None if est is None else est / t["amt"] - 1
                    row[name + "_v"] = est
                if key in asks and ask_from is not None and t["day"] >= ask_from + 14:
                    am = ask_min_at(asks[key], t["day"])     # 호가는 실시간 관측이라 임베고 없음
                    row["ask_min"] = am
                rows.append(row)
    # 호가 앵커: 실거래/최저호가 비율은 '그 거래 이전'에 관측된 비율의 중앙값만 사용(확장 창)
    ask_rows = sorted([r for r in rows if r.get("ask_min")], key=lambda r: r["date"])
    seen = []
    for r in ask_rows:
        ratio = median(seen) if len(seen) >= 10 else None
        if ratio is not None:
            est = r["ask_min"] * ratio
            r["ask"] = est / r["amt"] - 1
            if r.get("idx_m_v"):
                r["blend"] = math.exp((math.log(est) + math.log(r["idx_m_v"])) / 2) / r["amt"] - 1
        seen.append(r["amt"] / r["ask_min"])
    return rows, ask_rows, models


def report(rows, ask_rows, embargo):
    keys = ("dash", "last", "idx", "idx_m")
    out = {"embargo": embargo}

    def table(title, rs, ks=keys):
        print(f"\n── {title} (대상 {len(rs):,}건)")
        print(f"{'추정기':8s} {'평가':>6s} {'커버':>6s} {'중앙오차':>8s} {'±5%':>6s} {'±10%':>6s} {'편향':>7s}")
        res = {}
        for k in ks:
            s = summarize(rs, k)
            if s:
                res[k] = s
                print(f"{k:8s} {s['n']:6d} {s['cover']*100:5.1f}% {s['mdape']:7.2f}% "
                      f"{s['w5']:5.1f}% {s['w10']:5.1f}% {s['bias']:+6.2f}%")
        return res

    up = [r for r in rows if r["floor"] >= 3]
    out["upper"] = table(f"3층↑ 중개거래, 임베고 {embargo}일", up)
    # 공정 비교: 네 추정기가 모두 값을 낸 거래만
    common = [r for r in up if all(r.get(k) is not None for k in keys)]
    out["upper_common"] = table("같은 거래끼리 비교(모든 추정기 산출 가능)", common)
    out["all_floors"] = table("전 층(1~2층 포함)", rows, ("idx", "idx_m"))
    for lo, hi, lab in ((0, 0, "직전 90일 거래 0건"), (1, 1, "1건"), (2, 4, "2~4건"), (5, 10**9, "5건+")):
        rs = [r for r in common if lo <= r["liq"] <= hi]
        out[f"liq_{lab}"] = table(f"유동성: {lab}", rs)
    for h in ("2025-01", "2025-07", "2026-01", "2026-07"):
        end = {"2025-01": "2025-06-30", "2025-07": "2025-12-31", "2026-01": "2026-06-30", "2026-07": "2026-12-31"}[h]
        rs = [r for r in common if h <= r["date"][:7] and r["date"] <= end]
        out[f"half_{h}"] = table(f"기간 {h}~", rs, ("dash", "idx_m"))
    for dist in DISTRICTS.values():
        out[f"dist_{dist}"] = table(f"지역 {dist}", [r for r in common if r["dist"] == dist], ("dash", "idx_m"))
    out["watched"] = table("관심단지만", [r for r in common if r["watched"]])
    ar = [r for r in ask_rows if r["floor"] >= 3 and r.get("ask") is not None and r.get("idx_m") is not None]
    out["ask"] = table("호가 앵커(관심단지, 호가 수집 이후, 3층↑)", ar, ("dash", "idx_m", "ask", "blend"))
    if ask_rows:
        ratios = sorted(r["amt"] / r["ask_min"] for r in ask_rows)
        print(f"   실거래/당일 최저호가 비율: n={len(ratios)} 중앙 {median(ratios):.3f} "
              f"(p25 {ratios[len(ratios)//4]:.3f}, p75 {ratios[3*len(ratios)//4]:.3f})")
        out["ask_ratio"] = {"n": len(ratios), "median": median(ratios)}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--embargo", type=int, default=45)
    ap.add_argument("--json")
    args = ap.parse_args()
    rows, ask_rows, models = run(args.embargo)
    out = report(rows, ask_rows, args.embargo)
    some = [m for (d, _), m in models.items() if d == "분당구"][-1]
    print("\n분당구 최근 층 프리미엄(6~10층 대비, 로그≈%):",
          ["1층", "2층", "3~5", "6~10", "11~20", "21+"], [f"{p*100:+.1f}" for p in some.fprem])
    if args.json:
        Path(args.json).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
