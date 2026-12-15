"""Đọc báo cáo Strategy Tester MT5 (HTML, thường mã hoá UTF-16) ra dict chỉ số."""

from __future__ import annotations

import html
import re
from pathlib import Path

FIELDS = {
    "net_profit": ["Total Net Profit", "Lợi nhuận ròng"],
    "gross_profit": ["Gross Profit"],
    "gross_loss": ["Gross Loss"],
    "profit_factor": ["Profit Factor"],
    "recovery_factor": ["Recovery Factor"],
    "sharpe_mt5": ["Sharpe Ratio"],
    "max_balance_dd": ["Balance Drawdown Maximal"],
    "max_equity_dd": ["Equity Drawdown Maximal"],
    "trades": ["Total Trades"],
}


def _read(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-16", "utf-8", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def parse_report(path: str | Path) -> dict:
    text = _read(Path(path))
    text = html.unescape(re.sub(r"<[^>]+>", "|", text))
    text = re.sub(r"\|\s*\|+", "|", text)
    out: dict = {}
    for key, labels in FIELDS.items():
        for label in labels:
            m = re.search(re.escape(label) + r"\s*:?\s*\|\s*([-\d\s.,]+)(?:\s*\(([\d.,]+)%\))?", text)
            if m:
                num = m.group(1).replace(" ", "").replace(",", "")
                try:
                    out[key] = float(num)
                except ValueError:
                    continue
                if m.group(2):
                    out[key + "_pct"] = float(m.group(2).replace(",", ""))
                break
    return out
