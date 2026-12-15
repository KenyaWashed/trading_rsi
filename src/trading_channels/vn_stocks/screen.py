"""Bộ lọc theo tiêu chí cho phiên gần nhất. Mục đích: học cách đọc RSI, không phải gợi ý mua."""

from __future__ import annotations

import numpy as np
import pandas as pd

from .account import SmallAccountConfig


def latest_screen(data: dict[str, pd.DataFrame], acc: SmallAccountConfig) -> list[dict]:
    rows = []
    for s, df in sorted(data.items()):
        r = df.iloc[-1]
        prev = df.iloc[-2]
        shares = acc.max_shares(acc.capital_vnd, r["close"])
        trend = bool(np.isfinite(r["sma200"]) and r["close"] > r["sma200"])
        if r["rsi14"] < 30:
            zone = "quá bán (RSI14 < 30)"
        elif r["rsi14"] > 70:
            zone = "quá mua (RSI14 > 70)"
        else:
            zone = "trung tính"
        criteria = {
            "mua_duoc_it_nhat_2_cp": shares >= 2,
            "tren_sma200": trend,
            "rsi2_duoi_10": bool(r["rsi2"] < 10),
            "thanh_khoan_20p_tren_50ty": bool(r["value20"] >= 50e9),
        }
        rows.append({
            "symbol": s,
            "date": df.index[-1].strftime("%Y-%m-%d"),
            "close": round(float(r["close"])),
            "change_pct": round(float((r["close"] / prev["close"] - 1) * 100), 2),
            "shares_with_capital": shares,
            "rsi14": round(float(r["rsi14"]), 1),
            "rsi2": round(float(r["rsi2"]), 1),
            "above_sma200": trend,
            "value20_bn_vnd": round(float(r["value20"]) / 1e9, 1),
            "zone": zone,
            "criteria": criteria,
            "criteria_met": int(sum(criteria.values())),
        })
    rows.sort(key=lambda x: (-x["criteria_met"], x["rsi2"]))
    return rows
