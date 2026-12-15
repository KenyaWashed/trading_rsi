"""Kiểm tra phần xếp hạng chỉ báo trên X (không gọi mạng)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from trading_channels.market import xsocial as X  # noqa: E402


def _payload(posts, users):
    return {"data": posts, "includes": {"users": users}}


def test_indicator_detection_en_vi():
    assert "RSI" in X.indicators_in("Gold RSI14 oversold on H4")
    assert "Phân kỳ (divergence)" in X.indicators_in("VNINDEX xuất hiện phân kỳ âm")
    assert "EMA/SMA (đường trung bình)" in X.indicators_in("giá trên EMA200 và đường trung bình 50")
    assert X.indicators_in("nothing technical here") == []


def test_aggregate_ranks_by_engagement_and_dedupes():
    users = [{"id": "1", "username": "alice"}, {"id": "2", "username": "bad handle!"}]
    p1 = {"id": "111111", "author_id": "1", "text": "XAUUSD RSI divergence", "public_metrics": {"like_count": 10, "retweet_count": 5}}
    p2 = {"id": "222222", "author_id": "2", "text": "MACD cross", "public_metrics": {"like_count": 1}}
    res = X.aggregate({"Vàng": _payload([p1, p2], users), "Chứng khoán Mỹ": _payload([p1], users)})
    assert res["posts_read"] == 2  # bài trùng giữa hai truy vấn chỉ tính một lần
    top = res["ranking"][0]
    assert top["indicator"] in ("RSI", "Phân kỳ (divergence)") and top["engagement"] == 20
    macd = next(r for r in res["ranking"] if r["indicator"] == "MACD")
    assert macd["top_posts"][0]["url"] is None  # tên tài khoản không hợp lệ thì không dựng đường dẫn
    assert res["ranking"][0]["top_posts"][0]["url"] == "https://x.com/alice/status/111111"


def test_queries_fit_api_limit():
    for terms in X.MARKETS.values():
        assert len(X.build_query(terms)) <= 512
        assert "$" not in terms
