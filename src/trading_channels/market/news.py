"""Gom tin tức cho tab Tin tức: đọc RSS, phân loại theo chủ đề và chấm điểm mức đáng chú ý.

Chỉ đọc tiêu đề, nguồn, thời gian và đường dẫn công khai trong RSS; không tải nội dung bài.
Điểm "đáng chú ý" dựa trên từ khoá về các sự kiện thường làm giá biến động mạnh (Fed, CPI,
tỷ giá, khối ngoại, chiến tranh, thuế quan...) và độ mới; đây là heuristic, không phải đánh giá biên tập.

  python -m trading_channels.market.news --out web/data/news.json
"""

from __future__ import annotations

import argparse
import json
import math
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from xml.etree import ElementTree as ET


GN = "https://news.google.com/rss/search?q={q}&hl={hl}&gl={gl}&ceid={gl}:{lang}"
FEEDS: list[tuple[str, str]] = [
    ("VnExpress Kinh doanh", "https://vnexpress.net/rss/kinh-doanh.rss"),
    ("CafeF Chứng khoán", "https://cafef.vn/thi-truong-chung-khoan.rss"),
    ("Google News: giá vàng", GN.format(q="gi%C3%A1+v%C3%A0ng", hl="vi", gl="VN", lang="vi")),
    ("Google News: chứng khoán VN", GN.format(q="ch%E1%BB%A9ng+kho%C3%A1n+VN-Index", hl="vi", gl="VN", lang="vi")),
    ("Google News: gold price", GN.format(q="gold+price+Fed", hl="en-US", gl="US", lang="en")),
    ("Google News: Fed", GN.format(q="Federal+Reserve+interest+rates+inflation", hl="en-US", gl="US", lang="en")),
    ("Yahoo Finance: vàng", "https://feeds.finance.yahoo.com/rss/2.0/headline?s=GC=F,GLD&region=US&lang=en-US"),
    ("Google News: bitcoin", GN.format(q="bitcoin+price", hl="en-US", gl="US", lang="en")),
]

TOPICS: dict[str, tuple[str, ...]] = {
    "Vàng": ("vàng", "gold", "bullion", "xau", "sjc", "kim loại quý", "silver", "bạc"),
    "Chứng khoán VN": ("vn-index", "vnindex", "chứng khoán", "cổ phiếu", "hose", "hnx", "upcom", "khối ngoại", "vn30", "nâng hạng"),
    "Fed và vĩ mô": ("fed", "fomc", "powell", "lãi suất", "interest rate", "inflation", "lạm phát", "cpi", "pce", "payroll",
                     "jobs report", "treasury", "yield", "tỷ giá", "nhnn", "ngân hàng nhà nước", "gdp", "recession", "usd", "dollar"),
    "Tiền số": ("bitcoin", "btc", "crypto", "ethereum", "tiền số", "tiền điện tử"),
    "Địa chính trị": ("war", "chiến tranh", "tariff", "thuế quan", "sanction", "trừng phạt", "xung đột", "conflict", "missile", "election", "bầu cử"),
}
WEIGHTS: dict[str, float] = {
    "fomc": 3, "fed": 2, "powell": 2, "lãi suất": 2, "interest rate": 2, "cpi": 2.5, "lạm phát": 2, "inflation": 2,
    "nonfarm": 2.5, "payroll": 2, "jobs report": 2, "nhnn": 2, "tỷ giá": 2, "khối ngoại": 1.5, "nâng hạng": 2.5,
    "kỷ lục": 1.5, "record": 1.5, "all-time high": 2, "đỉnh": 1, "crash": 2, "lao dốc": 1.5, "bán tháo": 1.5,
    "selloff": 1.5, "sell-off": 1.5, "war": 2, "chiến tranh": 2, "tariff": 2, "thuế quan": 2, "sanction": 1.5,
    "central bank": 1.5, "ngân hàng trung ương": 1.5, "recession": 2, "suy thoái": 2, "default": 1.5,
    "sjc": 1, "vn-index": 1, "gold": 1, "vàng": 1,
}
SENT_POS = ("tăng", "rally", "surge", "rebound", "hồi phục", "record high", "kỷ lục", "khởi sắc", "gain", "jump", "climb")
SENT_NEG = ("giảm", "lao dốc", "plunge", "crash", "slump", "fall", "drop", "bán tháo", "tumble", "sell-off", "selloff", "lo ngại")


def _text(el: ET.Element | None) -> str:
    return (el.text or "").strip() if el is not None else ""


def parse_rss(xml: str, source: str) -> list[dict]:
    root = ET.fromstring(xml)
    out = []
    for it in root.iter("item"):
        title = re.sub(r"\s+", " ", _text(it.find("title")))
        link = _text(it.find("link"))
        pub = _text(it.find("pubDate"))
        src = _text(it.find("source")) or source
        try:
            ts = parsedate_to_datetime(pub).astimezone(timezone.utc) if pub else None
        except (TypeError, ValueError):
            ts = None
        if title and link.startswith("https://"):
            out.append({"title": title, "link": link, "source": src, "feed": source,
                        "published_utc": ts.isoformat(timespec="minutes") if ts else None})
    return out


def classify(title: str) -> list[str]:
    low = title.lower()
    return [t for t, kws in TOPICS.items() if any(k in low for k in kws)] or ["Khác"]


def score(item: dict, now: datetime) -> float:
    low = item["title"].lower()
    s = sum(w for k, w in WEIGHTS.items() if k in low)
    if item.get("published_utc"):
        age_h = max((now - datetime.fromisoformat(item["published_utc"])).total_seconds() / 3600, 0)
        s *= math.exp(-age_h / 48)  # nửa đời ~ 33 giờ
    else:
        s *= 0.3
    return round(s, 3)


def tone(title: str) -> int:
    low = title.lower()
    return (1 if any(k in low for k in SENT_POS) else 0) - (1 if any(k in low for k in SENT_NEG) else 0)


def build(items: list[dict], now: datetime, keep: int = 120) -> dict:
    seen, uniq = set(), []
    for it in sorted(items, key=lambda x: x.get("published_utc") or "", reverse=True):
        key = re.sub(r"\W+", "", it["title"].lower())[:80]
        if key in seen:
            continue
        seen.add(key)
        it["topics"] = classify(it["title"])
        it["score"] = score(it, now)
        it["tone"] = tone(it["title"])
        uniq.append(it)
    uniq = uniq[:keep]
    notable = sorted([i for i in uniq if i["score"] > 0], key=lambda x: -x["score"])[:10]
    by_topic = {t: [i for i in uniq if t in i["topics"]][:15] for t in [*TOPICS.keys(), "Khác"]}
    return {"generated_at_utc": now.isoformat(timespec="seconds"), "count": len(uniq), "notable": notable, "by_topic": by_topic}


def topic_daily(news: dict, day: str) -> dict:
    """Điểm tin của một ngày theo chủ đề: số tin trong 24 giờ và giọng tin bình quân (-1 xấu, +1 tốt).

    Chỉ là sổ ghi để sau này đưa tin tức vào mô hình dự báo khi đủ lịch sử; chưa dùng để dự báo.
    """
    end = datetime.fromisoformat(f"{day}T23:59:59+00:00")
    row: dict = {"date": day}
    for t in TOPICS:
        items = [i for i in news.get("by_topic", {}).get(t, [])
                 if i.get("published_utc") and 0 <= (end - datetime.fromisoformat(i["published_utc"])).total_seconds() <= 86400 * 1.5]
        row[f"{t}|n"] = len(items)
        row[f"{t}|tone"] = round(sum(i.get("tone", 0) for i in items) / len(items), 3) if items else 0.0
    return row


def append_topic_daily(path: Path, row: dict) -> None:
    """Ghi (hoặc thay) dòng của ngày `row['date']` vào sổ CSV."""
    import csv

    rows = []
    if path.exists():
        with path.open(encoding="utf-8") as f:
            rows = [r for r in csv.DictReader(f) if r.get("date") != row["date"]]
    rows.append({k: str(v) for k, v in row.items()})
    rows.sort(key=lambda r: r["date"])
    cols = list(row.keys())
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def fetch_all(timeout: float = 15.0) -> tuple[list[dict], dict]:
    items, status = [], {}
    import httpx  # chỉ cần khi tải RSS thật

    with httpx.Client(headers={"User-Agent": "Mozilla/5.0 (trading-web news job)"}, timeout=timeout, follow_redirects=True) as c:
        for name, url in FEEDS:
            try:
                r = c.get(url)
                r.raise_for_status()
                got = parse_rss(r.text, name)[:30]
                items += got
                status[name] = len(got)
            except Exception as exc:  # noqa: BLE001
                status[name] = f"lỗi: {type(exc).__name__}"
    return items, status


def from_repo_headlines(path: Path) -> list[dict]:
    """Tiêu đề mà pipeline v8.2 của repo đã lưu, dùng khi chưa có lần tải RSS riêng."""
    if not path.exists():
        return []
    raw = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for h in raw.get("top_headlines", []):
        try:
            ts = parsedate_to_datetime(h["published"]).astimezone(timezone.utc).isoformat(timespec="minutes")
        except (TypeError, ValueError, KeyError):
            ts = None
        if str(h.get("link", "")).startswith("https://"):
            out.append({"title": h["title"], "link": h["link"], "source": h.get("source", ""), "feed": "pipeline v8.2", "published_utc": ts})
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="web/data/news.json")
    ap.add_argument("--repo-headlines", default="artifacts/v82_state/latest_news.json")
    args = ap.parse_args()
    items, status = fetch_all()
    items += from_repo_headlines(Path(args.repo_headlines))
    data = build(items, datetime.now(timezone.utc))
    data["feeds"] = status
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{data['count']} tin, đáng chú ý {len(data['notable'])}", status)


if __name__ == "__main__":
    main()
