"""Chỉ báo kỹ thuật nổi bật trên X mỗi ngày (vàng, chứng khoán Việt Nam, chứng khoán Mỹ).

Đọc bài đăng qua X API chính thức (tìm kiếm 7 ngày gần nhất), đếm chỉ báo nào được nhắc nhiều và được
tương tác nhiều nhất, rồi ghi ra web/data/x_indicators.json và lịch sử theo ngày ở data/x/history.json.

X tính phí đọc bài theo từng bài trả về (khoảng 0,005 USD mỗi bài, xem docs.x.com/x-api/getting-started/pricing),
nên job chỉ chạy khi có secret X_BEARER_TOKEN, và giới hạn số bài mỗi ngày bằng X_MAX_POSTS (mặc định 100,
khoảng 0,5 USD mỗi ngày). Không có token thì job ghi trạng thái "chưa bật" và web giải thích cách bật.
Không cào trang X khi không đăng nhập: điều khoản của X không cho phép.

  X_BEARER_TOKEN=... python -m trading_channels.market.xsocial --out web/data/x_indicators.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

SEARCH_URL = "https://api.x.com/2/tweets/search/recent"

# Mỗi thị trường một truy vấn; số bài chia đều trong ngân sách ngày.
MARKETS = {
    "Vàng": '(XAUUSD OR #XAUUSD OR "gold price" OR #gold OR "giá vàng")',
    "Chứng khoán VN": '(VNINDEX OR "VN-Index" OR #VNINDEX OR VN30 OR "chứng khoán")',
    "Chứng khoán Mỹ": '(SPX OR #SPX OR SPY OR QQQ OR "S&P 500")',  # không dùng toán tử $ (một số gói API không có)
}
SIGNAL_WORDS = ("RSI OR MACD OR EMA OR SMA OR Fibonacci OR Fibo OR Ichimoku OR VWAP OR Bollinger OR Stochastic "
                "OR divergence OR support OR resistance OR ADX OR ATR OR supertrend OR \"phân kỳ\" OR \"kháng cự\" OR \"hỗ trợ\"")

# Chỉ báo và các cách viết thường gặp (tiếng Anh và tiếng Việt).
INDICATORS: dict[str, str] = {
    "RSI": r"\bRSI\s?\d*\b",
    "MACD": r"\bMACD\b",
    "EMA/SMA (đường trung bình)": r"\b(?:EMA|SMA|MA)\s?\d{1,3}\b|\bmoving averages?\b|đường trung bình|golden cross|death cross",
    "Fibonacci": r"\bfib(?:o|onacci)?\b",
    "Bollinger Bands": r"\bbollinger\b|\bBB\b",
    "Ichimoku": r"\bichimoku\b|\bkumo\b",
    "VWAP": r"\bA?VWAP\b",
    "Stochastic": r"\bstoch(?:astic)?(?:\s?RSI)?\b",
    "Phân kỳ (divergence)": r"\bdivergence\b|phân kỳ",
    "Hỗ trợ, kháng cự": r"\bsupport\b|\bresistance\b|hỗ trợ|kháng cự",
    "ADX": r"\bADX\b",
    "ATR": r"\bATR\b",
    "Supertrend": r"\bsuper\s?trend\b",
    "Volume, OBV": r"\bOBV\b|\bvolume profile\b|thanh khoản",
    "Elliott Wave": r"\belliott\b",
    "Pivot points": r"\bpivot(?: points?)?\b",
}
_RX = {k: re.compile(v, re.IGNORECASE) for k, v in INDICATORS.items()}
_HANDLE = re.compile(r"^[A-Za-z0-9_]{1,15}$")
_ID = re.compile(r"^\d{5,25}$")


def engagement(m: dict) -> int:
    """Điểm tương tác: thích + 2 x đăng lại + trả lời + trích dẫn."""
    return int(m.get("like_count", 0) + 2 * m.get("retweet_count", 0) + m.get("reply_count", 0) + m.get("quote_count", 0))


def indicators_in(text: str) -> list[str]:
    return [k for k, rx in _RX.items() if rx.search(text or "")]


def build_query(market_terms: str) -> str:
    return f"{market_terms} ({SIGNAL_WORDS}) -is:retweet -is:reply"


def aggregate(posts_by_market: dict[str, dict], top_posts: int = 3) -> dict:
    """posts_by_market: {thị trường: phản hồi JSON của API}. Trả về bảng xếp hạng chỉ báo và bài nổi bật."""
    stats: dict[str, dict] = defaultdict(lambda: {"posts": 0, "engagement": 0, "markets": defaultdict(int), "top": []})
    seen = set()
    total = 0
    for market, payload in posts_by_market.items():
        users = {u["id"]: u for u in (payload.get("includes") or {}).get("users", [])}
        for p in payload.get("data") or []:
            if p.get("id") in seen:
                continue
            seen.add(p.get("id"))
            total += 1
            found = indicators_in(p.get("text", ""))
            if not found:
                continue
            e = engagement(p.get("public_metrics") or {})
            u = users.get(p.get("author_id"), {})
            handle = u.get("username", "")
            pid = str(p.get("id", ""))
            url = f"https://x.com/{handle}/status/{pid}" if _HANDLE.match(handle) and _ID.match(pid) else None
            item = {"handle": handle if _HANDLE.match(handle) else "", "url": url, "created_at": p.get("created_at"),
                    "text": re.sub(r"\s+", " ", p.get("text", ""))[:220], "engagement": e, "market": market}
            for k in found:
                st = stats[k]
                st["posts"] += 1
                st["engagement"] += e
                st["markets"][market] += 1
                st["top"].append(item)
    rows = []
    for k, st in stats.items():
        top = sorted(st["top"], key=lambda x: -x["engagement"])[:top_posts]
        rows.append({"indicator": k, "posts": st["posts"], "engagement": st["engagement"],
                     "markets": dict(sorted(st["markets"].items(), key=lambda kv: -kv[1])), "top_posts": top})
    rows.sort(key=lambda r: (-r["engagement"], -r["posts"]))
    return {"posts_read": total, "ranking": rows}


def fetch(token: str, max_posts: int) -> dict[str, dict]:
    import httpx

    per = max(10, min(100, max_posts // len(MARKETS)))
    out = {}
    headers = {"Authorization": f"Bearer {token}", "User-Agent": "trading-web x-indicators job"}
    with httpx.Client(headers=headers, timeout=30.0) as client:
        for market, terms in MARKETS.items():
            r = client.get(SEARCH_URL, params={
                "query": build_query(terms), "max_results": per, "sort_order": "relevancy",
                "tweet.fields": "public_metrics,created_at,author_id,lang", "expansions": "author_id", "user.fields": "username",
            })
            r.raise_for_status()
            out[market] = r.json()
    return out


def update_history(path: Path, day: str, ranking: list[dict], keep_days: int = 90) -> dict:
    hist = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    hist[day] = {r["indicator"]: {"posts": r["posts"], "engagement": r["engagement"]} for r in ranking}
    hist = dict(sorted(hist.items())[-keep_days:])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(hist, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return hist


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="web/data/x_indicators.json")
    ap.add_argument("--history", default="data/x/history.json")
    args = ap.parse_args()
    now = datetime.now(timezone.utc)
    token = os.environ.get("X_BEARER_TOKEN", "").strip()
    max_posts = int(os.environ.get("X_MAX_POSTS", "100"))
    hist_path = Path(args.history)
    res: dict = {"generated_at_utc": now.isoformat(timespec="seconds"), "markets": list(MARKETS), "max_posts": max_posts,
                 "cost_per_post_usd": 0.005}
    if not token:
        res.update({"available": False, "reason": "Chưa có secret X_BEARER_TOKEN trong GitHub Actions."})
    else:
        try:
            agg = aggregate(fetch(token, max_posts))
            hist = update_history(hist_path, now.strftime("%Y-%m-%d"), agg["ranking"])
            res.update({"available": True, **agg, "history": hist})
        except Exception as exc:  # noqa: BLE001 - lỗi API không được làm hỏng các job khác
            res.update({"available": False, "reason": f"Lỗi khi đọc X API: {type(exc).__name__}"[:200]})
    if not res.get("available") and hist_path.exists():
        res["history"] = json.loads(hist_path.read_text(encoding="utf-8"))
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: res[k] for k in ("available", "posts_read", "reason") if k in res}, ensure_ascii=False))


if __name__ == "__main__":
    main()
