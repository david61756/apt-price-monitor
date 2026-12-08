#!/usr/bin/env python3
"""저점 매수가 워크포워드 검증 — '이 기준가에 실제로 살 수 있었나?'

방법(룩어헤드 차단은 backtest_bands.py와 동일):
  - 매월 말을 as-of 시점 T로 잡고, T에 알 수 있던 실거래(신고지연 임베고 45일)만으로
    analytics의 매수 기준가(3층 이상 시세·저점 매수가·급매선)를 만든다.
  - 그 뒤 91일 안에 같은 단지·평형에서 **3층 이상** 거래가 기준가 이하로 1건이라도
    체결됐으면 '도달'로 센다. (저층은 원래 싸서 기준에서 뺐으므로 평가에서도 뺀다.)

정직성 노트: 결과는 시장 방향에 크게 좌우된다(오르는 장에서는 거의 도달하지 않는다).
그래서 '이후 91일 체결가 중앙 < 기준 시점 시세'인 구간(=내린 3개월)과 나머지로 나눠 보고한다.
방향은 결과 해석용 사후 구분이며, 기준가를 만들 때는 쓰지 않는다.

실행: python3 backtest_buy.py [--embargo 45] [--horizon 91] [--save]
      --save → buy_backtest.json (대시보드 '과거 검증' 문구 근거)
"""
import argparse
import json
from pathlib import Path
from statistics import mean, median

from analytics import (BUY_DISCOUNT_PCT, BUY_MIN_FLOOR, _shift, compute_analytics,
                       is_upper_floor, unit_key)
from backtest_bands import month_ends

BASE = Path(__file__).resolve().parent


def run(deals, embargo, horizon, verbose=True):
    upper = {}
    for d in deals:
        if not d.get("cancelled") and d.get("amount") and is_upper_floor(d.get("floor")):
            upper.setdefault("%s|%s" % unit_key(d), []).append(d)
    dates = sorted(d["date"] for d in deals if d.get("amount"))
    asofs = month_ends(_shift(dates[0], 365), _shift(dates[-1], -horizon))
    rows = []                                    # (저점 도달, 급매선 도달, 내린 3개월?)
    for T in asofs:
        for key, u in compute_analytics(deals, asof=T, embargo_days=embargo)["units"].items():
            b = u.get("buy")
            if not b:
                continue
            fut = [d["amount"] for d in upper.get(key, []) if T < d["date"] <= _shift(T, horizon)]
            if len(fut) < 2:
                continue
            rows.append((min(fut) <= b["target"], min(fut) <= b["urgent"], median(fut) < b["fair"]))
    if not rows:
        return None
    down = [r for r in rows if r[2]]
    up = [r for r in rows if not r[2]]
    pct = lambda xs, i: round(mean(x[i] for x in xs) * 100, 1) if xs else None   # noqa: E731
    res = {
        "discount_pct": BUY_DISCOUNT_PCT, "min_floor": BUY_MIN_FLOOR,
        "embargo": embargo, "horizon": horizon, "asofs": len(asofs), "n": len(rows),
        "fill": pct(rows, 0), "fill_down": pct(down, 0), "fill_up": pct(up, 0),
        "n_down": len(down), "n_up": len(up), "urgent_fill": pct(rows, 1),
    }
    if verbose:
        print(f"── 임베고 {embargo}일 / 지평 {horizon}일 · 평가 {len(rows)}건 · as-of {len(asofs)}개월")
        print(f"  저점 매수가(3층↑ 시세 -{BUY_DISCOUNT_PCT:g}%) 3개월 내 도달률  {res['fill']}%")
        print(f"     내린 3개월 {res['fill_down']}% (n={len(down)}) · 오른 3개월 {res['fill_up']}% (n={len(up)})")
        print(f"  급매선 도달률  {res['urgent_fill']}%")
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--embargo", type=int, default=45)
    ap.add_argument("--horizon", type=int, default=91)
    ap.add_argument("--save", action="store_true", help="결과를 buy_backtest.json에 저장")
    args = ap.parse_args()
    deals = list(json.loads((BASE / "state.json").read_text(encoding="utf-8"))["deals"].values())
    print(f"=== 저점 매수가 워크포워드 검증 (보유 {len(deals)}건) ===")
    res = run(deals, args.embargo, args.horizon)
    if res and args.save:
        res["deals_used"] = len(deals)
        (BASE / "buy_backtest.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        print("저장: buy_backtest.json")


if __name__ == "__main__":
    main()
