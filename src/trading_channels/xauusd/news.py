"""Khung giờ tin Mỹ để EA không vào lệnh mới (dùng chung cho backtest và nghiên cứu).

Giờ UTC xấp xỉ, bỏ qua chênh giờ mùa hè: CPI và báo cáo việc làm công bố 8:30 sáng New York, chặn 12:00–14:30 UTC;
quyết định của Fed 2 giờ chiều New York, chặn 17:30–20:00 UTC. Tương ứng EA 1.10: 30 phút trước tới 90 phút sau tin.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

EVENTS_CSV = Path(__file__).resolve().parents[3] / "data" / "events" / "us_events.csv"


def us_news_windows(path: Path = EVENTS_CSV) -> tuple:
    try:
        ev = pd.read_csv(path, comment="#", parse_dates=["date"])
    except (OSError, ValueError):
        return ()
    out = []
    for _, r in ev.iterrows():
        d = r["date"].strftime("%Y-%m-%d")
        if r["event"] in ("cpi", "nfp"):
            out.append((f"{d} 12:00+00:00", f"{d} 14:30+00:00"))
        elif r["event"] == "fomc":
            out.append((f"{d} 17:30+00:00", f"{d} 20:00+00:00"))
    return tuple(out)
