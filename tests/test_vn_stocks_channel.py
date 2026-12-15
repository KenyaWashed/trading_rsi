"""Kiểm tra kênh chứng khoán VN: lô lẻ, phí, T+2,5."""

from __future__ import annotations

import numpy as np
import pandas as pd

from trading_channels.vn_stocks.account import SmallAccountConfig
from trading_channels.vn_stocks.strategies import RULES, add_indicators, run_rsi_rule


def test_odd_lot_affordability() -> None:
    acc = SmallAccountConfig()
    n = acc.max_shares(100_000, 24_500)
    assert n == 4
    assert acc.buy_cost(24_500, n) <= 100_000
    assert acc.buy_cost(24_500, n + 1) > 100_000
    # bán chịu phí + thuế 0,1%
    assert acc.sell_proceeds(10_000, 1) < 10_000 * (1 - 0.001)


def _panel(seed: int = 1) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2021-01-01", periods=600)
    out = {}
    for s in ["AAA", "BBB"]:
        close = 20_000 * np.exp(np.cumsum(rng.normal(3e-4, 0.02, len(idx))))
        df = pd.DataFrame({"open": close * (1 + rng.normal(0, 0.003, len(idx))), "high": close * 1.01, "low": close * 0.99,
                           "close": close, "volume": 1e6}, index=idx)
        df["ceiling"], df["floor"] = df["close"].shift(1).fillna(close[0]) * 1.07, df["close"].shift(1).fillna(close[0]) * 0.93
        out[s] = add_indicators(df)
    return out


def test_holding_respects_settlement() -> None:
    res = run_rsi_rule(_panel(), RULES["rsi2_pullback"], SmallAccountConfig())
    for t in res["last_trades"]:
        held = len(pd.bdate_range(t["entry_date"], t["exit_date"])) - 1
        assert held >= 3  # khớp mua T, sớm nhất bán ở giá mở phiên T+3
    assert res["final_vnd"] > 0
