"""Chỉ số giống báo cáo Strategy Tester MT5 để so sánh trực tiếp."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd


def _max_dd(series: pd.Series, peak_series: pd.Series | None = None) -> tuple[float, float]:
    peak = (peak_series if peak_series is not None else series).cummax()
    dd = peak - series
    k = int(np.argmax(dd.to_numpy())) if len(dd) else 0
    if not len(dd) or dd.iloc[k] <= 0:
        return 0.0, 0.0
    return float(dd.iloc[k]), float(dd.iloc[k] / peak.iloc[k] * 100.0)


def _longest_losing_streak(pnl: np.ndarray) -> tuple[int, float]:
    best_n, best_sum, n, s = 0, 0.0, 0, 0.0
    for x in pnl:
        if x < 0:
            n += 1
            s += x
            if n > best_n:
                best_n, best_sum = n, s
        else:
            n, s = 0, 0.0
    return best_n, best_sum


def compute_metrics(equity: pd.DataFrame, trades: pd.DataFrame, clusters: pd.DataFrame, initial: float, m15: pd.DataFrame) -> dict:
    final = float(equity["balance"].iloc[-1]) if len(equity) else initial
    out: dict = {
        "period_start": str(equity.index[0]) if len(equity) else None,
        "period_end": str(equity.index[-1]) if len(equity) else None,
        "initial_balance": initial,
        "final_balance": round(final, 2),
        "net_profit": round(final - initial, 2),
        "net_profit_pct": round((final / initial - 1.0) * 100.0, 2),
    }
    bal_dd, bal_dd_pct = _max_dd(equity["balance"])
    eq_dd, eq_dd_pct = _max_dd(equity["equity_worst"], equity["equity"].combine(equity["balance"], max))
    out.update(
        max_balance_dd=round(bal_dd, 2), max_balance_dd_pct=round(bal_dd_pct, 2),
        max_equity_dd=round(eq_dd, 2), max_equity_dd_pct=round(eq_dd_pct, 2),
        recovery_factor=round((final - initial) / eq_dd, 2) if eq_dd > 0 else None,
    )
    if len(trades):
        pnl = trades["pnl"].to_numpy()
        gp, gl = float(pnl[pnl > 0].sum()), float(pnl[pnl < 0].sum())
        streak_n, streak_sum = _longest_losing_streak(pnl)
        hold = (pd.to_datetime(trades["close_time"]) - pd.to_datetime(trades["open_time"])).mean()
        buys, sells = trades[trades.side == "BUY"], trades[trades.side == "SELL"]
        out.update(
            gross_profit=round(gp, 2), gross_loss=round(gl, 2),
            profit_factor=round(gp / -gl, 2) if gl < 0 else None,
            trades=int(len(trades)), trades_won=int((pnl > 0).sum()),
            trade_win_rate=round(float((pnl > 0).mean() * 100.0), 2),
            buy_trades=int(len(buys)), buy_win_rate=round(float((buys.pnl > 0).mean() * 100.0), 2) if len(buys) else None,
            sell_trades=int(len(sells)), sell_win_rate=round(float((sells.pnl > 0).mean() * 100.0), 2) if len(sells) else None,
            largest_win=round(float(pnl.max()), 2), largest_loss=round(float(pnl.min()), 2),
            longest_losing_streak=streak_n, longest_losing_streak_sum=round(streak_sum, 2),
            avg_hold_hours=round(hold.total_seconds() / 3600.0, 2),
        )
    if len(clusters):
        cp = clusters["pnl"].to_numpy()
        out.update(
            clusters=int(len(clusters)), clusters_won=int((cp > 0).sum()),
            cluster_win_rate=round(float((cp > 0).mean() * 100.0), 2),
            avg_win_cluster=round(float(cp[cp > 0].mean()), 2) if (cp > 0).any() else None,
            avg_loss_cluster=round(float(cp[cp < 0].mean()), 2) if (cp < 0).any() else None,
            clusters_1_order=int((clusters["orders"] == 1).sum()),
            clusters_max_orders=int((clusters["orders"] == clusters["orders"].max()).sum()),
            max_orders_seen=int(clusters["orders"].max()),
        )
    daily = equity["equity"].resample("1D").last().dropna()
    rets = daily.pct_change().dropna()
    rets = rets[rets != 0] if (rets != 0).sum() > 5 else rets
    out["sharpe_daily_annualised"] = round(float(rets.mean() / rets.std() * math.sqrt(252)), 2) if len(rets) > 5 and rets.std() > 0 else None
    monthly = []
    me = equity["balance"].resample("ME").last()
    prev = initial
    for ts, v in me.items():
        monthly.append({"month": ts.strftime("%Y-%m"), "start": round(prev, 2), "pnl": round(v - prev, 2), "pct": round((v / prev - 1) * 100.0, 2), "end": round(float(v), 2)})
        prev = float(v)
    out["monthly"] = monthly
    if len(m15):
        g0, g1 = float(m15["close"].iloc[0]), float(m15["close"].iloc[-1])
        out["gold_buy_hold_pct"] = round((g1 / g0 - 1.0) * 100.0, 2)
    return out
