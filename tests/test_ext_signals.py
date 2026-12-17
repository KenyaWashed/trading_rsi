"""Kiểm tra tín hiệu học từ hikyuu và AI-Trader: không nhìn trước tương lai."""
import numpy as np
import pandas as pd

from trading_channels.market import ext_signals as ex


def _close(n=400, seed=1):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2021-01-01", periods=n)
    return pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.012, n))), index=idx)


def test_trend_score_no_lookahead():
    c = _close()
    full = ex.trend_score(c)
    cut = ex.trend_score(c.iloc[:300])
    pd.testing.assert_series_equal(full["score"].iloc[:300], cut["score"], check_names=False)
    assert set(full["label"].dropna()) <= {"mua", "giu", "theo_doi", "ban"}


def test_flex_and_stop_no_lookahead():
    c = _close(seed=2)
    a = ex.flex_with_stop(c)
    b = ex.flex_with_stop(c.iloc[:250])
    pd.testing.assert_series_equal(a.iloc[:250], b, check_names=False)
    s = ex.safety_stop(c)
    assert (s.dropna() < c.reindex(s.dropna().index) * 1.5).all()


def test_run_position_costs():
    c = _close(seed=3)
    always = pd.Series(1.0, index=c.index)
    r = ex.run_position(c, always, 0.0, 0.0, start=str(c.index[0].date()))
    assert abs(r["total_pct"] - (c.iloc[-1] / c.iloc[0] - 1) * 100) < 0.5
    r2 = ex.run_position(c, always, 0.01, 0.01, start=str(c.index[0].date()))
    assert r2["total_pct"] < r["total_pct"]
