import numpy as np
import pandas as pd

from trading_channels.market import intraday as I
from trading_channels.market.macro import extend_with_proxy


def _h1(n_days=400, seed=0, sd=0.002):
    idx = pd.date_range("2024-01-01", periods=24 * n_days, freq="h", tz="UTC")
    idx = idx[idx.dayofweek < 5]
    c = 3000 * np.exp(np.cumsum(np.random.default_rng(seed).normal(0, sd, len(idx))))
    return pd.DataFrame({"open": c, "high": c, "low": c, "close": c}, index=idx)


def test_profile_ignores_future():
    df = _h1()
    t = df.index[len(df) // 2]
    a = I.hour_profile(df, until=t)
    spoiled = df.copy()
    spoiled.loc[spoiled.index >= t, "close"] *= 1.5  # đổi tương lai không được làm đổi hồ sơ
    b = I.hour_profile(spoiled, until=t)
    assert a == b


def test_band_coverage_near_80():
    df = _h1(n_days=700, seed=3)
    w = I.walk_forward(df, days=200)
    share = sum(x["inside"] for x in w) / sum(x["hours"] for x in w)
    assert 0.72 < share < 0.88


def test_band_first_step_uses_one_hour():
    prof = {"mu": [0.0] * 24, "sd": [0.01] * 24}
    p = I.band_path(100.0, pd.Timestamp("2026-01-05 17:00", tz="UTC"), 4, prof)
    assert p[0][0] == int(pd.Timestamp("2026-01-05 18:00", tz="UTC").timestamp())
    assert abs(np.log(p[0][3] / 100) - I.Z80 * 0.01) < 1e-3
    assert abs(np.log(p[3][3] / 100) - I.Z80 * 0.02) < 1e-3


def test_extend_with_proxy_uses_next_session():
    days = pd.bdate_range("2026-11-02", periods=30)
    fut = pd.DataFrame({"close": np.linspace(100, 130, 30)}, index=days)
    fut[["open", "high", "low"]] = fut[["close"]].to_numpy().repeat(3, axis=1)
    # OANDA: ngày d = phiên Yahoo kế tiếp, rẻ hơn 1%; dừng 5 phiên trước
    base = pd.DataFrame({"close": fut["close"].shift(-1).to_numpy() * 0.99}, index=days).iloc[:24]
    base[["open", "high", "low"]] = base[["close"]].to_numpy().repeat(3, axis=1)
    merged, n = extend_with_proxy(base[["open", "high", "low", "close"]], fut[["open", "high", "low", "close"]])
    assert n == 5
    assert abs(merged["close"].iloc[-1] - 130 * 0.99) < 1e-6
