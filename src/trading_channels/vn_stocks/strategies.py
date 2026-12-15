"""Chiến lược RSI cho tài khoản 100.000 VND, chạy trên dữ liệu ngày của repo.

Với 100.000 VND chỉ mua được vài cổ phiếu một mã, nên mỗi lúc giữ tối đa 1 mã.
Tín hiệu xét khi phiên đóng cửa, khớp ở giá mở phiên sau; không mua khi giá mở chạm trần.

Chiến lược:
- ``rsi14_oversold``: giá trên SMA200, RSI14 cắt lên 30 thì mua; bán khi RSI14 > 70, lỗ 7% hoặc giữ 30 phiên.
- ``rsi2_pullback``: giá trên SMA200, RSI2 < 10 thì mua mã có RSI2 thấp nhất; bán khi giá đóng cửa > SMA5
  (sau khi qua T+2,5) hoặc lỗ 7% hoặc giữ 10 phiên.
- ``buy_hold_basket``: mua đều các mã một lần (lô lẻ) và giữ, làm mốc so sánh.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..xauusd.indicators import rsi
from .account import SmallAccountConfig


@dataclass(frozen=True)
class RsiRule:
    name: str
    rsi_period: int
    entry_below: float  # RSI hôm qua < mức, hôm nay >= mức (cross) nếu cross=True, ngược lại RSI hôm nay < mức
    cross: bool
    exit_rsi_above: float | None
    exit_close_above_sma: int | None
    stop_loss_pct: float
    max_hold: int
    trend_sma: int = 200


RULES = {
    "rsi14_oversold": RsiRule("rsi14_oversold", 14, 30.0, True, 70.0, None, 0.07, 30),
    "rsi2_pullback": RsiRule("rsi2_pullback", 2, 10.0, False, None, 5, 0.07, 10),
}


def panel(candles: dict[str, list[dict]], symbols: list[str]) -> dict[str, pd.DataFrame]:
    out = {}
    for s in symbols:
        df = pd.DataFrame(candles[s])
        df["time"] = pd.to_datetime(df["time"])
        df = df.set_index("time").sort_index()
        out[s] = df[["open", "high", "low", "close", "volume", "ceiling", "floor"]].astype(float)
    return out


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["rsi14"] = rsi(df["close"], 14)
    df["rsi2"] = rsi(df["close"], 2)
    df["sma5"] = df["close"].rolling(5).mean()
    df["sma200"] = df["close"].rolling(200).mean()
    df["value20"] = (df["close"] * df["volume"]).rolling(20).mean()
    return df


def run_rsi_rule(data: dict[str, pd.DataFrame], rule: RsiRule, acc: SmallAccountConfig, start: str | None = None) -> dict:
    syms = sorted(data)
    dates = sorted(set().union(*[d.index for d in data.values()]))
    dates = [d for d in dates if start is None or d >= pd.Timestamp(start)]
    cash = acc.capital_vnd
    pos: dict | None = None
    pending: tuple[str, float] | None = None
    exit_pending = False
    trades, nav = [], []
    fees_paid = 0.0
    col = f"rsi{rule.rsi_period}"
    for d in dates:
        # khớp lệnh ở giá mở
        if exit_pending and pos is not None:
            row = data[pos["sym"]].loc[d] if d in data[pos["sym"]].index else None
            if row is not None and row["open"] > row["floor"] * (1 + 1e-4):
                proceeds = acc.sell_proceeds(row["open"], pos["shares"])
                fees_paid += row["open"] * pos["shares"] - proceeds
                cash += proceeds
                trades.append({**pos, "exit_date": d.strftime("%Y-%m-%d"), "exit": row["open"], "pnl": proceeds - pos["cost"]})
                pos, exit_pending = None, False
        if pending is not None and pos is None:
            sym, _ = pending
            row = data[sym].loc[d] if d in data[sym].index else None
            if row is not None and row["open"] < row["ceiling"] * (1 - 1e-4):
                n = acc.max_shares(cash, row["open"])
                if n >= 1:
                    cost = acc.buy_cost(row["open"], n)
                    fees_paid += cost - row["open"] * n
                    cash -= cost
                    pos = {"sym": sym, "shares": n, "entry": row["open"], "cost": cost, "entry_date": d.strftime("%Y-%m-%d"), "held": 0}
        pending = None
        # quản lý vị thế khi đóng cửa
        if pos is not None and d in data[pos["sym"]].index:
            r = data[pos["sym"]].loc[d]
            pos["held"] += 1
            if pos["held"] >= acc.settlement_bars:
                hit_stop = r["close"] <= pos["entry"] * (1 - rule.stop_loss_pct)
                hit_rsi = rule.exit_rsi_above is not None and r[col] > rule.exit_rsi_above
                hit_sma = rule.exit_close_above_sma is not None and r["close"] > r[f"sma{rule.exit_close_above_sma}"]
                if hit_stop or hit_rsi or hit_sma or pos["held"] >= rule.max_hold:
                    exit_pending = True
        # tìm tín hiệu mới
        if pos is None and not exit_pending:
            cands = []
            for s in syms:
                df = data[s]
                if d not in df.index:
                    continue
                i = df.index.get_loc(d)
                if i < 1:
                    continue
                r, prev = df.iloc[i], df.iloc[i - 1]
                if not (np.isfinite(r["sma200"]) and r["close"] > r["sma200"]):
                    continue
                if acc.max_shares(cash, r["close"]) < 1:
                    continue
                sig = (prev[col] < rule.entry_below <= r[col]) if rule.cross else (r[col] < rule.entry_below)
                if sig:
                    cands.append((r[col], s))
            if cands:
                pending = (min(cands)[1], 0.0)
        value = cash
        if pos is not None:
            df = data[pos["sym"]]
            px = df["close"].asof(d)
            value += acc.sell_proceeds(px, pos["shares"])
        nav.append((d, value))
    nav_s = pd.Series([v for _, v in nav], index=[d for d, _ in nav])
    return summarise(rule.name, nav_s, trades, acc, fees_paid)


def run_buy_hold_basket(data: dict[str, pd.DataFrame], acc: SmallAccountConfig, start: str | None = None) -> dict:
    """Chia đều 100k cho các mã mua được ít nhất 1 cổ phiếu ở phiên đầu, giữ đến cuối."""
    first = min(d.index[0] for d in data.values())
    t0 = pd.Timestamp(start) if start else first
    prices = {s: d["open"].asof(t0) if t0 >= d.index[0] else np.nan for s, d in data.items()}
    prices = {s: p for s, p in prices.items() if np.isfinite(p)}
    cash = acc.capital_vnd
    holdings: dict[str, int] = {}
    # mua lần lượt mã rẻ nhất trước cho đến hết tiền, mỗi mã 1 cổ phiếu mỗi vòng
    order = sorted(prices, key=prices.get)
    bought = True
    while bought:
        bought = False
        for s in order:
            c = acc.buy_cost(prices[s], 1)
            if c <= cash:
                cash -= c
                holdings[s] = holdings.get(s, 0) + 1
                bought = True
    dates = sorted(set().union(*[d.index for d in data.values()]))
    dates = [d for d in dates if d >= t0]
    nav = []
    for d in dates:
        v = cash + sum(acc.sell_proceeds(data[s]["close"].asof(d), n) for s, n in holdings.items())
        nav.append(v)
    nav_s = pd.Series(nav, index=dates)
    out = summarise("buy_hold_basket", nav_s, [], acc, 0.0)
    out["holdings"] = holdings
    return out


def summarise(name: str, nav: pd.Series, trades: list[dict], acc: SmallAccountConfig, fees: float) -> dict:
    nav = nav.dropna()
    years = max((nav.index[-1] - nav.index[0]).days / 365.25, 1e-9)
    final = float(nav.iloc[-1])
    peak = nav.cummax()
    dd = float(((nav - peak) / peak).min() * 100.0)
    pnl = np.array([t["pnl"] for t in trades]) if trades else np.array([])
    monthly = nav.resample("ME").last()
    return {
        "name": name,
        "start": nav.index[0].strftime("%Y-%m-%d"),
        "end": nav.index[-1].strftime("%Y-%m-%d"),
        "capital_vnd": acc.capital_vnd,
        "final_vnd": round(final),
        "profit_vnd": round(final - acc.capital_vnd),
        "total_return_pct": round((final / acc.capital_vnd - 1) * 100, 2),
        "cagr_pct": round(((final / acc.capital_vnd) ** (1 / years) - 1) * 100, 2),
        "max_drawdown_pct": round(dd, 2),
        "trades": len(trades),
        "win_rate_pct": round(float((pnl > 0).mean() * 100), 2) if len(pnl) else None,
        "fees_and_slippage_vnd": round(fees),
        "nav_monthly": [[d.strftime("%Y-%m"), round(float(v))] for d, v in monthly.items()],
        "last_trades": [
            {k: (round(v) if isinstance(v, float) else v) for k, v in t.items() if k != "cost"} for t in trades[-8:]
        ],
    }
