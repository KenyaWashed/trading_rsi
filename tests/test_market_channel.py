"""Kiểm tra phần dữ liệu thị trường, tin tức và phân tích vàng theo ngày (không cần mạng)."""

from datetime import datetime, timezone

import numpy as np
import pandas as pd

from trading_channels.market.export import price_limits
from trading_channels.market.news import build, classify, parse_rss
from trading_channels.xauusd import daily as D


def _gold(n: int = 900, seed: int = 1) -> tuple[pd.Series, pd.Series, pd.Series, pd.Series, dict]:
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2021-01-01", periods=n)
    c = pd.Series(1800 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, n))), index=idx)
    o = c.shift().fillna(c.iloc[0])
    h = np.maximum(o, c) * 1.004
    l = np.minimum(o, c) * 0.996
    f = {"SLV": c * 0.012 * np.exp(rng.normal(0, 0.004, n)), "VIX": pd.Series(20 + rng.normal(0, 2, n), index=idx)}
    return o, h, l, c, f


def test_price_limits_round_to_hose_tick():
    assert price_limits(247_500) == (264_800, 230_200)
    assert price_limits(48_300) == (51_600, 44_950)
    assert price_limits(9_000) == (9_630, 8_370)


def test_rss_parse_and_ranking():
    xml = """<rss><channel>
      <item><title>Fed giữ lãi suất, giá vàng tăng mạnh</title><link>https://example.com/a</link><pubDate>Mon, 14 Dec 2026 08:00:00 GMT</pubDate></item>
      <item><title>Mẹo nấu ăn cuối tuần</title><link>https://example.com/b</link><pubDate>Mon, 14 Dec 2026 09:00:00 GMT</pubDate></item>
      <item><title>Bỏ qua liên kết không an toàn</title><link>javascript:alert(1)</link></item>
    </channel></rss>"""
    items = parse_rss(xml, "test")
    assert all(i["link"].startswith("https://") for i in items)
    assert "Vàng" in classify("Giá vàng hôm nay")
    data = build(items, datetime(2026, 12, 14, 12, tzinfo=timezone.utc))
    assert data["notable"][0]["title"].startswith("Fed giữ lãi suất")


def test_daily_analysis_has_no_lookahead():
    o, h, l, c, f = _gold()
    full = D.daily_backtest(o, h, l, c)["daily"]
    cut = 700
    part = D.daily_backtest(o.iloc[:cut], h.iloc[:cut], l.iloc[:cut], c.iloc[:cut])["daily"]
    pd.testing.assert_series_equal(full["equity"].iloc[: cut - 1], part["equity"].iloc[: cut - 1], check_names=False)
    fc = D.forecast(c, f, horizon=5, min_train=300)
    assert 0 <= fc.prob_up <= 1 and fc.n_eval > 100
    assert fc.range_band["q10"] < fc.range_band["q50"] < fc.range_band["q90"]


def test_reports_and_factors():
    o, h, l, c, f = _gold()
    weeks = D.weekly_report(o, h, l, c, f, "W-FRI", 4)
    assert len(weeks) == 4 and weeks[0]["end"] >= weeks[1]["end"]
    assert all(w["low"] <= w["close"] <= w["high"] for w in weeks)
    table = D.factor_table(c, f)
    assert {t["key"] for t in table} == {"SLV", "VIX"}
    snap = D.snapshot(c, h, l)
    assert snap["trend"] in {"tăng", "giảm", "đi ngang"}
    season = D.seasonality(c)
    assert len(season["by_month"]) == 12
