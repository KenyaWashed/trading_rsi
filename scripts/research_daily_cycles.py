"""Bot vàng đánh theo nến ngày, backtest theo từng chu kỳ 1 năm.

Luật ngày của trading_rsi (bản theo ngày của EA RSI PK): theo EMA200 ngày, vào khi RSI14 hồi rồi cắt lại mức 45/55,
dừng lỗ 1,5 ATR, dừng lỗ bám 3 ATR, khớp giá mở phiên sau, vốn 1 lần (không đòn bẩy).
Tham số giữ nguyên như web, không tối ưu lại, nên không có bước chọn nào để học vẹt.

Chi phí: 0,03% mỗi chiều (gồm spread; spread thật 2021–2026 trung vị 0,38 USD/oz, tức khoảng 0,01–0,02% mỗi chiều,
nên mức này đã thận trọng). Thêm một bản có phí qua đêm: giữ lệnh mua mất 6%/năm, lệnh bán mất 1%/năm trên giá trị lệnh.

Ra: kết quả từng năm dương lịch, và mọi chu kỳ 1 năm lịch (365 ngày) bắt đầu ở mỗi đầu tháng.
Kết quả: web/data/daily_cycles.json
"""

from __future__ import annotations

import json
import math
import sys
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from trading_channels.xauusd import daily as D  # noqa: E402

OUT = ROOT / "web" / "data" / "daily_cycles.json"
SWAP_LONG, SWAP_SHORT = 6.0, 1.0


def run(o, h, l, c, rule, swap: bool) -> pd.Series:
    res = D.daily_backtest(o, h, l, c, rule)
    d = res["daily"]
    r = d["ret"].copy()
    if swap:
        days = pd.Series(d.index, index=d.index).diff().dt.days.fillna(1).clip(lower=1)
        pos = d["pos"]
        r -= np.where(pos > 0, SWAP_LONG, np.where(pos < 0, SWAP_SHORT, 0.0)) / 100 / 365 * days
    return r, d["pos"]


def stats(r: pd.Series) -> dict:
    if len(r) < 5:
        return {}
    eq = (1 + r).cumprod()
    sd = r.std()
    return {"pct": round((float(eq.iloc[-1]) - 1) * 100, 1), "max_dd_pct": round(float((eq / eq.cummax() - 1).min()) * 100, 1),
            "sharpe": round(float(r.mean() / sd * math.sqrt(252)), 2) if sd > 0 else None}


def main():
    g = pd.read_csv(ROOT / "data/macro/XAUUSD_D.csv", parse_dates=["date"]).set_index("date").sort_index()
    o, h, l, c = (D.to_daily(g[k].astype(float)) for k in ("open", "high", "low", "close"))
    # bỏ ngày cuối tuần nếu nguồn có (OANDA đôi khi có nến chủ nhật ngắn)
    keep = c.index.dayofweek < 5
    o, h, l, c = o[keep], h[keep], l[keep], c[keep]
    base = D.DailyRule()
    variants = {
        "hai_chieu": (base, False), "chi_mua": (replace(base, long_only=True), False),
        "hai_chieu_swap": (base, True), "chi_mua_swap": (replace(base, long_only=True), True),
    }
    R, P = {}, {}
    for k, (rule, sw) in variants.items():
        R[k], P[k] = run(o, h, l, c, rule, sw)
    df = pd.DataFrame(R)
    df["giu_vang"] = c.pct_change().fillna(0.0)
    df = df[df.index >= "2011-01-01"]  # năm 2010 để EMA200 ấm
    names = list(df.columns)

    yearly = []
    for y, part in df.groupby(df.index.year):
        row = {"year": int(y)}
        for k in names:
            st = stats(part[k])
            row[k] = st.get("pct")
            row[k + "_dd"] = st.get("max_dd_pct")
        row["days_in_market"] = round(float((P["hai_chieu"].loc[part.index] != 0).mean()) * 100, 0)
        yearly.append(row)

    # chu kỳ 1 năm lịch (365 ngày) bắt đầu từ phiên đầu mỗi tháng
    starts = df.groupby(df.index.to_period("M")).apply(lambda x: x.index[0])
    cycles = {k: [] for k in names}
    for s in starts:
        end = s + pd.Timedelta(days=365)
        if end > df.index[-1]:
            break
        w = df[(df.index >= s) & (df.index < end)]
        for k in names:
            cycles[k].append(float((1 + w[k]).prod() - 1))
    cyc = {}
    hold = np.array(cycles["giu_vang"])
    for k in names:
        a = np.array(cycles[k])
        cyc[k] = {"n": int(len(a)), "median_pct": round(float(np.median(a)) * 100, 1), "positive_pct": round(float((a > 0).mean()) * 100, 0),
                  "worst_pct": round(float(a.min()) * 100, 1), "best_pct": round(float(a.max()) * 100, 1),
                  "beat_hold_pct": round(float((a > hold).mean()) * 100, 0) if k != "giu_vang" else None}
    last = df[df.index > df.index[-1] - pd.Timedelta(days=365)]
    out = {"generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
           "data": f"XAUUSD nến ngày OANDA, {df.index[0].date()} → {df.index[-1].date()}",
           "rule": base.__dict__, "swap": {"long_pct_yr": SWAP_LONG, "short_pct_yr": SWAP_SHORT},
           "full": {k: stats(df[k]) for k in names}, "last_12m": {k: stats(last[k]) for k in names},
           "last_12m_from": str(last.index[0].date()), "yearly": yearly, "cycles": cyc}
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"full": out["full"], "last_12m": out["last_12m"], "cycles": cyc}, ensure_ascii=False, indent=0))
    for r in yearly:
        print(r["year"], r["hai_chieu"], r["chi_mua"], r["giu_vang"])


if __name__ == "__main__":
    main()
