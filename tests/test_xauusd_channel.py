"""Kiểm tra tính đúng của backtest kênh XAUUSD: không nhìn trước, khớp gap, chi phí spread."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from trading_channels.xauusd.backtest import BacktestConfig, run_backtest
from trading_channels.xauusd.data import build_frames, resample
from trading_channels.xauusd.indicators import atr, ema, rsi
from trading_channels.xauusd.mt5_report import parse_report
from trading_channels.xauusd.strategy import PRESETS, StrategyParams


def _synthetic(days: int = 90, seed: int = 3) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2026-01-01", periods=days * 288, freq="5min", tz="UTC")
    idx = idx[idx.dayofweek < 5]
    drift = np.sin(np.arange(len(idx)) / 3000.0) * 4e-5
    close = 3000 * np.exp(np.cumsum(rng.normal(0, 4e-4, len(idx)) + drift))
    open_ = np.r_[close[0], close[:-1]]
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 1.5e-4, len(idx))))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 1.5e-4, len(idx))))
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close}, index=idx)


@pytest.fixture(scope="module")
def m15() -> pd.DataFrame:
    return build_frames(_synthetic()).m15


def test_resample_labels_bar_open() -> None:
    raw = _synthetic(3)
    h1 = resample(raw, "1h")
    first = raw.loc[h1.index[0] : h1.index[0] + pd.Timedelta(minutes=55)]
    assert h1.iloc[0]["open"] == first.iloc[0]["open"]
    assert h1.iloc[0]["close"] == first.iloc[-1]["close"]


def test_higher_timeframe_uses_only_closed_bars() -> None:
    raw = _synthetic(30)
    base = build_frames(raw).m15
    # sửa giá của một giờ H1 trong tương lai: các nến M15 trước khi giờ đó đóng không được đổi
    cut = base.index[1500]
    hour_start = cut.floor("1h")
    mutated = raw.copy()
    mask = (mutated.index >= hour_start) & (mutated.index < hour_start + pd.Timedelta(hours=1))
    mutated.loc[mask, ["open", "high", "low", "close"]] *= 1.05
    after = build_frames(mutated).m15
    before_close = base.index < hour_start + pd.Timedelta(minutes=45)  # quyết định lúc nến M15 đóng
    for col in ["atr_h1", "ema_h1", "ema_h4"]:
        pd.testing.assert_series_equal(base.loc[before_close, col], after.loc[before_close, col])


def test_no_lookahead_trades_identical_on_truncated_history(m15: pd.DataFrame) -> None:
    full = run_backtest(m15, StrategyParams(), BacktestConfig())
    cut = m15.index[len(m15) * 2 // 3]
    part = run_backtest(m15.loc[:cut], StrategyParams(), BacktestConfig())
    done_full = full.trades[pd.to_datetime(full.trades.close_time) < cut - pd.Timedelta(days=1)]
    done_part = part.trades[pd.to_datetime(part.trades.close_time) < cut - pd.Timedelta(days=1)]
    assert len(done_full) > 0
    pd.testing.assert_frame_equal(done_full.reset_index(drop=True), done_part.reset_index(drop=True))


def test_cluster_rules_hold(m15: pd.DataFrame) -> None:
    res = run_backtest(m15, StrategyParams(), BacktestConfig())
    assert res.clusters["orders"].max() <= 6
    # cụm có >= 3 lệnh đã dời hoà vốn
    assert res.clusters.loc[res.clusters.orders >= 3, "breakeven"].all()
    nodca = run_backtest(m15, PRESETS["no_dca"], BacktestConfig())
    assert nodca.clusters["orders"].max() == 1


def test_spread_is_a_cost() -> None:
    idx = pd.date_range("2026-03-02", periods=400, freq="15min", tz="UTC")
    flat = pd.DataFrame({"open": 3000.0, "high": 3000.5, "low": 2999.5, "close": 3000.0}, index=idx)
    flat["rsi"] = 50.0
    flat.iloc[100, flat.columns.get_loc("rsi")] = 40.0  # RSI cắt lên 45 ở nến 101
    flat["atr_h1"], flat["ema_h1"], flat["ema_h4"] = 2.0, 2990.0, 2990.0
    res = run_backtest(flat, StrategyParams(divergence_pause=False, allow_sell=False), BacktestConfig(spread=0.3))
    assert len(res.trades) == 1
    t = res.trades.iloc[0]
    assert t.entry == pytest.approx(3000.3)  # MUA khớp ở Ask
    assert t.pnl < 0


def test_stop_gap_fills_at_open() -> None:
    idx = pd.date_range("2026-03-02", periods=200, freq="15min", tz="UTC")
    df = pd.DataFrame({"open": 3000.0, "high": 3000.2, "low": 2999.8, "close": 3000.0}, index=idx)
    df["rsi"], df["atr_h1"], df["ema_h1"], df["ema_h4"] = 50.0, 2.0, 2990.0, 2990.0
    df.iloc[50, df.columns.get_loc("rsi")] = 40.0
    df.iloc[60:, :4] = [2990.0, 2990.2, 2989.8, 2990.0]  # gap xuống qua SL
    res = run_backtest(df, StrategyParams(divergence_pause=False, allow_sell=False), BacktestConfig(spread=0.0))
    t = res.trades.iloc[0]
    assert t.reason == "SL_GAP" and t.exit == pytest.approx(2990.0)


def test_indicators_reference_values() -> None:
    s = pd.Series(np.arange(1.0, 40.0))
    assert rsi(s, 14).iloc[-1] == pytest.approx(100.0)
    e = ema(s, 5)
    assert e.iloc[4] == pytest.approx(3.0)
    df = pd.DataFrame({"high": s + 1, "low": s - 1, "close": s})
    assert atr(df, 14).iloc[-1] == pytest.approx(2.0)


def test_parse_mt5_report(tmp_path) -> None:
    html = (
        "<table><tr><td>Total Net Profit:</td><td><b>7 107.43</b></td></tr>"
        "<tr><td>Profit Factor:</td><td><b>1.85</b></td></tr>"
        "<tr><td>Equity Drawdown Maximal:</td><td><b>1 402.60 (10.23%)</b></td></tr>"
        "<tr><td>Total Trades:</td><td><b>516</b></td></tr></table>"
    )
    f = tmp_path / "r.htm"
    f.write_bytes(html.encode("utf-16"))
    out = parse_report(f)
    assert out["net_profit"] == pytest.approx(7107.43)
    assert out["profit_factor"] == pytest.approx(1.85)
    assert out["max_equity_dd_pct"] == pytest.approx(10.23)
    assert out["trades"] == 516


def test_dir_ok_filter_limits_entry_side(m15: pd.DataFrame) -> None:
    cfg = BacktestConfig(lot_mode="fixed", fixed_lot=0.1)
    p = PRESETS["rsi_pk_dca"]
    base = run_backtest(m15, p, cfg).clusters
    longs = run_backtest(m15.assign(dir_ok=1), p, cfg).clusters
    none = run_backtest(m15.assign(dir_ok=0), p, cfg).clusters
    both = run_backtest(m15.assign(dir_ok=2), p, cfg).clusters
    assert len(none) == 0
    assert len(both) == len(base)
    assert set(longs["side"]) <= {"BUY"}
    shorts = run_backtest(m15.assign(dir_ok=-1), p, cfg).clusters
    assert set(shorts["side"]) <= {"SELL"}
