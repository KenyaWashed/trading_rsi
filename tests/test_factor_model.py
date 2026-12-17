"""Mô hình yếu tố: không nhìn trước, độ dài đường dự báo, đóng góp theo chủ đề, sổ tin theo ngày."""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from trading_channels.market import factor_model as FM  # noqa: E402
from trading_channels.market import news as N  # noqa: E402


def _walk(n, seed, start="2014-01-01", drift=0.0002, vol=0.01):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(start, periods=n)
    return pd.Series(100 * np.exp(np.cumsum(drift + vol * rng.standard_normal(n))), index=idx)


def _data(n=2200):
    t = _walk(n, 1)
    ex = {"DXY": _walk(n, 2), "US10Y": 3 + _walk(n, 3).pct_change().fillna(0).cumsum(), "OIL": _walk(n, 4)}
    return t, ex


def test_provider_path_length_and_topics():
    t, ex = _data()
    p = FM.Provider(t, ex, "T")
    asof = t.index[-1]
    path = p(asof, float(t.iloc[-1]), 84)
    assert path is not None and len(path) == 84
    assert all(np.isfinite(path))
    e = p.explain(asof)
    keys = {x["key"] for x in e["topics"]}
    assert "ky_thuat" in keys and keys <= set(FM.TOPICS)
    assert abs(sum(x["pct"] for x in e["topics"]) + e["base_pct"] - e["total_pct"]) < 0.5


def test_no_lookahead():
    t, ex = _data()
    asof = t.index[1800]
    a = FM.Provider(t, ex, "T")(asof, float(t.loc[asof]), 84)
    t2 = t.copy()
    t2.iloc[1801:] *= 1.7
    ex2 = {k: v.copy() for k, v in ex.items()}
    for v in ex2.values():
        v.iloc[1801:] += 5
    b = FM.Provider(t2, ex2, "T")(asof, float(t.loc[asof]), 84)
    assert np.allclose(a, b)


def test_topic_daily_log(tmp_path):
    news = {"by_topic": {t: [] for t in N.TOPICS}}
    first = next(iter(N.TOPICS))
    news["by_topic"][first] = [{"published_utc": "2026-12-17T03:00:00+00:00", "tone": 1},
                               {"published_utc": "2026-12-01T03:00:00+00:00", "tone": -1}]
    row = N.topic_daily(news, "2026-12-17")
    assert row[f"{first}|n"] == 1 and row[f"{first}|tone"] == 1
    path = tmp_path / "topic_daily.csv"
    N.append_topic_daily(path, row)
    N.append_topic_daily(path, row)
    assert len(path.read_text().strip().splitlines()) == 2


def test_topic_provider_no_lookahead_and_weights():
    t, ex = _data(1900)
    asof = t.index[1700]
    a = FM.TopicProvider(t, ex, "T")
    pa = a(asof, float(t.loc[asof]), 84)
    t2 = t.copy()
    t2.iloc[1701:] *= 1.5
    b = FM.TopicProvider(t2, ex, "T")
    assert pa is not None and np.allclose(pa, b(asof, float(t.loc[asof]), 84))
    w = a.weights(asof, 84)
    assert all(v >= 0 for v in w["w"].values()) and sum(w["w"].values()) <= FM.BETA_MAX + 1e-9


def test_factor_weights_published():
    t, ex = _data()
    e = FM.Provider(t, ex, "T").explain(t.index[-1])
    assert all({"w", "z", "pct"} <= set(r) for r in e["factors"])
    assert abs(sum(r["pct"] for r in e["factors"]) + e["base_pct"] - e["total_pct"]) < 0.5


def test_ai_and_blend_no_lookahead_and_explain():
    t, ex = _data()
    asof = t.index[1800]
    last = float(t.loc[asof])
    a = FM.BlendProvider(t, ex, "T")
    pa = a(asof, last, 84)
    t2 = t.copy()
    t2.iloc[1801:] *= 1.7
    ex2 = {k: v.copy() for k, v in ex.items()}
    for v in ex2.values():
        v.iloc[1801:] += 5
    pb = FM.BlendProvider(t2, ex2, "T")(asof, last, 84)
    assert pa is not None and np.allclose(pa, pb)
    e = a.explain(asof)
    assert e["method"] == "ket_hop_ai"
    assert abs(e["total_pct"] - 0.5 * (e["lin_total_pct"] + e["ai_total_pct"])) < 0.02
    assert all("imp" in r for r in e["factors"])


def test_vol_event_band_widens_with_volatility():
    from trading_channels.xauusd.daily import vol_event_band

    c = _walk(1500, 3)
    calm = vol_event_band(c)
    c2 = c.copy()
    r = np.log(c2).diff().fillna(0)
    r.iloc[-30:] *= 4  # biến động 30 phiên cuối tăng mạnh
    c2 = float(c.iloc[0]) * np.exp(r.cumsum())
    wild = vol_event_band(c2)
    w = lambda b: (b["band"][0.9] - b["band"][0.1]) / b["band"][0.5]
    assert w(wild) > 1.5 * w(calm)
