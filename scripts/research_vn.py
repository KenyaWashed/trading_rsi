"""Luật RSI cho VN-Index: lưới nhỏ khai báo trước, chọn walk-forward theo năm, cổng khoá.

Chỉ mua hoặc đứng ngoài (cổ phiếu VN không bán khống). Phí 0,2% mỗi chiều (môi giới + thuế bán, làm tròn).
Tín hiệu ở giá đóng ngày t, khớp giá mở ngày t+1.

Ba họ luật:
- rsi_pk: luật hiện tại của web (RSI cắt lên mức mua khi giá trên EMA, dừng lỗ và trailing theo ATR).
- xu_huong: giữ khi giá đóng trên EMA N ngày, ra khi đóng dưới.
- rsi2: hồi ngắn trong xu hướng tăng (giá trên EMA200, RSI 2 ngày dưới ngưỡng), ra khi RSI 2 ngày trên 70 hoặc sau 10 phiên.

Walk-forward: đầu mỗi năm Y chọn luật có Sharpe ngày cao nhất trên mọi năm trước Y (ít nhất 8 lệnh), ghi kết quả năm Y.
Cổng (viết trước khi chạy): đổi luật trên web chỉ khi đường walk-forward có lợi nhuận tháng hơn luật hiện tại với p một phía
< 0,05 VÀ Sharpe cao hơn giữ VN-Index. Không qua thì giữ luật hiện tại và ghi rõ.

Kết quả: web/data/vn_rule_research.json
"""

from __future__ import annotations

import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from trading_channels.xauusd import daily as D  # noqa: E402
from trading_channels.xauusd.indicators import ema, rsi  # noqa: E402

COST = 0.2
ALPHA = 0.05
OUT = ROOT / "web" / "data" / "vn_rule_research.json"


def bt_rsi_pk(o, h, l, c, buy, ema_n, sl, tr):
    rule = D.DailyRule(buy_level=buy, ema_period=ema_n, sl_atr=sl, trail_atr=tr, cost_pct=COST, long_only=True)
    res = D.daily_backtest(o, h, l, c, rule)
    return res["daily"]["ret"], len(res["trades"])


def _from_signal(o: pd.Series, c: pd.Series, want: np.ndarray) -> tuple[pd.Series, int]:
    """want[i] = 1 nếu muốn giữ sau phiên i (quyết định lúc đóng cửa i), khớp ở giá mở i+1."""
    n = len(c)
    ret = np.zeros(n)
    held = 0
    trades = 0
    cost = COST / 100
    ov, cv = o.to_numpy(float), c.to_numpy(float)
    for i in range(1, n):
        w = want[i - 1]
        if w and not held:
            ret[i] = cv[i] / ov[i] - 1 - cost
            held = 1
            trades += 1
        elif not w and held:
            ret[i] = ov[i] / cv[i - 1] - 1 - cost
            held = 0
        elif held:
            ret[i] = cv[i] / cv[i - 1] - 1
    return pd.Series(ret, index=c.index), trades


def bt_trend(o, c, n):
    e = ema(c, n)
    return _from_signal(o, c, (c > e).to_numpy())


def bt_rsi2(o, c, entry):
    r2, e200 = rsi(c, 2).to_numpy(), ema(c, 200).to_numpy()
    cv = c.to_numpy()
    want = np.zeros(len(c), dtype=bool)
    held, age = False, 0
    for i in range(len(c)):
        if not held and np.isfinite(e200[i]) and cv[i] > e200[i] and r2[i] < entry:
            held, age = True, 0
        elif held:
            age += 1
            if r2[i] > 70 or age >= 10:
                held = False
        want[i] = held
    return _from_signal(o, c, want)


def sharpe(r):
    r = r.dropna()
    return float(r.mean() / r.std() * math.sqrt(252)) if len(r) > 20 and r.std() > 0 else -9.0


def stats(r):
    eq = (1 + r).cumprod()
    yrs = max(len(r) / 252, 1e-9)
    return {"total_pct": round((float(eq.iloc[-1]) - 1) * 100, 1), "cagr_pct": round((float(eq.iloc[-1]) ** (1 / yrs) - 1) * 100, 1),
            "max_dd_pct": round(float((eq / eq.cummax() - 1).min()) * 100, 1), "sharpe": round(sharpe(r), 2),
            "time_in_market_pct": None}


def monthly(r):
    return (1 + r).groupby(r.index.to_period("M")).prod() - 1


def paired(a, b):
    d = (monthly(a) - monthly(b)).dropna()
    if len(d) < 6 or d.std() == 0:
        return {"n": len(d), "p": None}
    t = float(d.mean() / (d.std(ddof=1) / math.sqrt(len(d))))
    return {"n": len(d), "mean_diff_pct": round(float(d.mean()) * 100, 2), "p": round(0.5 * math.erfc(t / math.sqrt(2)), 4)}


NAMES = {"rsi_pk": "RSI cắt lên (luật hiện tại)", "xu_huong": "Theo xu hướng EMA", "rsi2": "Hồi ngắn RSI 2 ngày"}


def main():
    g = pd.read_csv(ROOT / "data/macro/VNINDEX.csv", parse_dates=["date"]).set_index("date").sort_index()
    o, h, l, c = (D.to_daily(g[k].astype(float)) for k in ("open", "high", "low", "close"))
    R, N, FAM = {}, {}, {}
    for buy in (35.0, 40.0, 45.0, 50.0):
        for ema_n in (100, 200):
            for sl in (1.5, 2.5, 3.5):
                for tr in (3.0, 4.5, 6.0):
                    k = f"rsi_pk_{buy:.0f}_e{ema_n}_sl{sl}_tr{tr}"
                    R[k], N[k] = bt_rsi_pk(o, h, l, c, buy, ema_n, sl, tr)
                    FAM[k] = "rsi_pk"
    for n in (20, 50, 100, 150, 200):
        k = f"xu_huong_e{n}"
        R[k], N[k] = bt_trend(o, c, n)
        FAM[k] = "xu_huong"
    for entry in (5.0, 10.0, 20.0):
        k = f"rsi2_{entry:.0f}"
        R[k], N[k] = bt_rsi2(o, c, entry)
        FAM[k] = "rsi2"
    cur = "rsi_pk_45_e200_sl1.5_tr3.0"
    df = pd.DataFrame(R)
    hold = c.pct_change().fillna(0.0)
    years = sorted(set(df.index.year))
    first = years[0] + 1  # năm đầu dùng để EMA200 ấm
    parts, picks = [], []
    for y in years:
        if y < first + 2:
            continue
        past = df[(df.index.year >= first) & (df.index.year < y)]
        cands = []
        for k in df.columns:
            sub = R[k][(R[k].index.year >= first) & (R[k].index.year < y)]
            ntr = int((sub != 0).sum())  # chỉ để loại luật gần như không giao dịch
            if ntr < 40:
                continue
            cands.append((sharpe(past[k]), k))
        s, k = max(cands)
        cy = df.loc[df.index.year == y, k]
        parts.append(cy)
        picks.append({"year": y, "pick": k, "family": NAMES[FAM[k]], "past_sharpe": round(s, 2), "year_pct": stats(cy)["total_pct"],
                      "current_pct": stats(df.loc[df.index.year == y, cur])["total_pct"], "hold_pct": stats(hold[hold.index.year == y])["total_pct"]})
        print(picks[-1])
    wf = pd.concat(parts)
    span = wf.index
    comp = {"walk_forward": stats(wf), "luat_hien_tai": stats(df.loc[span, cur]), "giu_vnindex": stats(hold.loc[span])}
    for k, v in (("walk_forward", wf), ("luat_hien_tai", df.loc[span, cur])):
        comp[k]["time_in_market_pct"] = round(float((v != 0).mean() * 100), 1)
    comp["giu_vnindex"]["time_in_market_pct"] = 100.0
    test = paired(wf, df.loc[span, cur])
    adopt = bool(test.get("p") is not None and test["p"] < ALPHA and comp["walk_forward"]["sharpe"] > comp["giu_vnindex"]["sharpe"])
    full = sorted(((sharpe(df[k][df.index.year >= first]), k) for k in df.columns), reverse=True)
    top = [{"key": k, "family": NAMES[FAM[k]], **stats(df[k][df.index.year >= first])} for s, k in full[:6]]
    fam_best = {}
    for f in NAMES:
        ks = [k for k in df.columns if FAM[k] == f]
        sb, kb = max((sharpe(df[k][df.index.year >= first]), k) for k in ks)
        fam_best[f] = {"name": NAMES[f], "key": kb, **stats(df[kb][df.index.year >= first]), "n_rules": len(ks)}
    out = {"generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
           "data": f"VN-Index ngày, {c.index[0].date()} → {c.index[-1].date()}", "cost_pct": COST, "n_rules": len(R),
           "current": cur, "compare": comp, "test_vs_current": test, "adopt": adopt, "picks": picks,
           "family_best_full_period_hindsight": fam_best, "top_full_period_hindsight": top,
           "wf_equity": [[d.strftime("%Y-%m-%d"), round(float(v), 4)] for d, v in (1 + wf).cumprod().iloc[::3].items()],
           "hold_equity": [[d.strftime("%Y-%m-%d"), round(float(v), 4)] for d, v in (1 + hold.loc[span]).cumprod().iloc[::3].items()],
           "current_equity": [[d.strftime("%Y-%m-%d"), round(float(v), 4)] for d, v in (1 + df.loc[span, cur]).cumprod().iloc[::3].items()]}
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(comp, ensure_ascii=False), test, "adopt", adopt)
    print(json.dumps(fam_best, ensure_ascii=False))


if __name__ == "__main__":
    main()
