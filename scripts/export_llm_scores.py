"""Chép nhật ký LLM chấm tin từ Worker về repo (data/news/llm_scores.csv), gộp theo mã băm tiêu đề.

Điểm do Workers AI chấm mỗi 3 giờ (xem web/src/worker.js). File này là bản lưu lâu dài để sau khoảng 120 phiên chạy
cổng đã viết trước: điểm vàng trung bình của ngày (trọng số theo mức liên quan) có đoán đúng chiều vàng phiên sau hơn
đoán luôn tăng và hơn điểm từ khoá trong data/news/topic_daily.csv không (p một phía < 0,05). Chưa qua thì không vào lệnh.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "news" / "llm_scores.csv"
URL = "https://trading.dktr.workers.dev/api/llm/news-scores"
COLS = ["h", "scored_at", "day", "published", "title", "source", "topics", "gold", "vn", "rel", "model"]


def main() -> None:
    r = httpx.get(URL, params={"days": 7, "full": 1}, timeout=60, headers={"User-Agent": "Mozilla/5.0 (trading-web data job)"})
    r.raise_for_status()
    d = r.json()
    rows: dict[str, dict] = {}
    if OUT.exists():
        with OUT.open(encoding="utf-8") as f:
            for row in csv.DictReader(f):
                rows[row["h"]] = row
    before = len(rows)
    for it in d.get("items", []):
        rows.setdefault(it["h"], {k: it.get(k, "") for k in COLS})
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        for row in sorted(rows.values(), key=lambda x: (x["scored_at"], x["h"])):
            w.writerow(row)
    u = (d.get("usage") or [{}])[-1]
    print(f"Nhật ký LLM: {len(rows)} tin (+{len(rows) - before}), mô hình {d.get('model')}, neuron hôm nay {u.get('neurons')}, lỗi {u.get('errors')} {u.get('last_error') or ''}")


if __name__ == "__main__":
    sys.exit(main())
