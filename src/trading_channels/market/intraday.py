"""Vàng theo giờ: hồ sơ dao động từng giờ trong ngày và dải dự báo 24 giờ.

Dải dự báo không đoán hướng (kiểm chứng walk-forward cho thấy hướng theo giờ gần như tung đồng xu,
xem scripts/research_direction.py). Nó cho biết giá thường đi xa tới đâu trong từng giờ:
- mu[h], sd[h]: trung bình và độ lệch chuẩn của lợi suất log của nến giờ h (giờ UTC), có trọng số
  giảm dần theo thời gian (nửa đời `half_life_days`). mu được co về 0 khi không khác 0 rõ ràng.
- Dải 80% của t giờ tới: giá cuối * exp(Σmu ± 1,2816·k·sqrt(Σsd²)); k là hệ số dao động 10 ngày gần nhất
  so với hồ sơ (vol_scale), nhân thêm hệ số hiệu chỉnh độ rộng
  học từ các ngày trước (để tỉ lệ giá nằm trong dải gần 80%).
Mỗi ngày dải phát hành lúc 0 giờ giờ Việt Nam (17:00 UTC) từ dữ liệu trước thời điểm đó.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

Z80 = 1.2816
ISSUE_HOUR_UTC = 17  # 0 giờ giờ Việt Nam


def read_h1(path: str | Path) -> pd.DataFrame | None:
    p = Path(path)
    if not p.exists():
        return None
    df = pd.read_csv(p, parse_dates=["date"]).set_index("date").sort_index()
    if df.index.tz is None:
        df.index = df.index.tz_localize("UTC")
    df = df[["open", "high", "low", "close"]].astype(float)
    df = df[(df > 0).all(axis=1)]
    return df[~df.index.duplicated(keep="last")]


def hour_profile(h1: pd.DataFrame, until: pd.Timestamp | None = None, half_life_days: float = 120.0) -> dict:
    d = h1 if until is None else h1[h1.index < until]
    r = np.log(d["close"]).diff().dropna()
    r = r[r.abs() < 0.08]  # bỏ lỗi dữ liệu
    now = d.index[-1]
    age = (now - r.index).total_seconds() / 86400.0
    w = pd.Series(0.5 ** (age / half_life_days), index=r.index)
    mu, sd, n = [0.0] * 24, [0.0] * 24, [0] * 24
    for h in range(24):
        m = r.index.hour == h
        if m.sum() < 20:
            continue
        rr, ww = r[m], w[m]
        mean = float((rr * ww).sum() / ww.sum())
        var = float((ww * (rr - mean) ** 2).sum() / ww.sum())
        n_eff = float(ww.sum() ** 2 / (ww ** 2).sum())
        se = math.sqrt(var / max(n_eff, 1.0))
        shrink = max(0.0, 1.0 - (se / abs(mean)) ** 2) if mean else 0.0  # co về 0 khi |mean| không lớn hơn sai số
        mu[h], sd[h], n[h] = mean * shrink, math.sqrt(var), int(m.sum())
    fill = float(np.median([s for s in sd if s > 0])) if any(sd) else 0.002
    sd = [s if s > 0 else fill for s in sd]
    return {"mu": mu, "sd": sd, "n": n}


def vol_scale(h1: pd.DataFrame, prof: dict, until: pd.Timestamp | None = None, hours: int = 240) -> float:
    """Hệ số theo dao động gần đây: căn của (lợi suất bình phương 10 ngày gần nhất) / (mức hồ sơ dự kiến
    cho đúng các giờ đó). Lớn hơn 1 khi thị trường đang dao động mạnh hơn thường lệ."""
    r = np.log(h1["close"]).diff()
    if until is not None:
        r = r[r.index < until]
    r = r.dropna().iloc[-hours:]
    r = r[r.abs() < 0.08]
    if len(r) < 48:
        return 1.0
    exp = float(np.mean([prof["sd"][x] ** 2 for x in r.index.hour]))
    return round(float(min(max(math.sqrt(float(np.mean(r ** 2)) / exp), 0.5), 3.0)), 4) if exp > 0 else 1.0


def scaled(prof: dict, k: float) -> dict:
    return {"mu": prof["mu"], "sd": [x * k for x in prof["sd"]], "n": prof.get("n")}


def band_path(last: float, start: pd.Timestamp, steps: int, prof: dict, widen: float = 1.0) -> list[list]:
    """Dải cho các giờ start+1h ... start+steps h: [unix, q10, q50, q90]."""
    out, cm, cv = [], 0.0, 0.0
    for k in range(1, steps + 1):
        t = start + pd.Timedelta(hours=k)
        h = (t - pd.Timedelta(hours=1)).hour  # lợi suất của nến mở lúc t-1h
        cm += prof["mu"][h]
        cv += prof["sd"][h] ** 2
        s = Z80 * math.sqrt(cv) * widen
        out.append([int(t.timestamp()), round(last * math.exp(cm - s), 3), round(last * math.exp(cm), 3), round(last * math.exp(cm + s), 3)])
    return out


def issue_times(h1: pd.DataFrame, days: int) -> list[pd.Timestamp]:
    end = h1.index[-1]
    first = (end - pd.Timedelta(days=days)).floor("D") + pd.Timedelta(hours=ISSUE_HOUR_UTC)
    return [t for t in pd.date_range(first, end, freq="D")]


def walk_forward(h1: pd.DataFrame, days: int = 90, widen: float = 1.0) -> list[dict]:
    """Mỗi ngày: hồ sơ học từ dữ liệu trước giờ phát hành, rồi so dải 24 giờ với giá thật."""
    out = []
    for t in issue_times(h1, days):
        before = h1[h1.index < t]
        after = h1[(h1.index >= t) & (h1.index < t + pd.Timedelta(hours=24))]
        if len(before) < 24 * 60 or len(after) < 6:
            continue
        prof = hour_profile(h1, until=t)
        k = vol_scale(h1, prof, until=t)
        prof = scaled(prof, k)
        last = float(before["close"].iloc[-1])
        band = {row[0]: row for row in band_path(last, t, 24, prof, widen)}
        inside, cnt = 0, 0
        for ts, c in after["close"].items():
            key = int((ts + pd.Timedelta(hours=1)).timestamp())  # giá đóng của nến mở lúc ts
            b = band.get(key)
            if b is None:
                continue
            cnt += 1
            inside += int(b[1] <= c <= b[3])
        close = float(after["close"].iloc[-1])
        out.append({"issued": int(t.timestamp()), "scale": k, "last": round(last, 3), "close": round(close, 3),
                    "hours": cnt, "inside": inside, "move_pct": round((close / last - 1) * 100, 3)})
    return out


def build(h1: pd.DataFrame | None, research: dict | None = None, bars_days: int = 35, source: str = "") -> dict | None:
    if h1 is None or len(h1) < 24 * 90:
        return None
    # hệ số độ rộng: chọn sao cho 120 ngày TRƯỚC 30 ngày kiểm chứng có ~80% giờ nằm trong dải
    calib = walk_forward(h1.iloc[: -24 * 30] if len(h1) > 24 * 250 else h1, days=120)
    widen = 1.0
    if calib:
        share = sum(x["inside"] for x in calib) / max(1, sum(x["hours"] for x in calib))
        # dải chuẩn: tỉ lệ nằm trong ~ 2Φ(z·k)-1; chỉnh k để về 80%
        from statistics import NormalDist

        nd = NormalDist()
        z_eff = nd.inv_cdf(0.5 + min(max(share, 0.05), 0.99) / 2)
        raw = min(max(Z80 / z_eff, 0.6), 1.8)
        widen = round(1 + 0.5 * (raw - 1), 3)  # 60 ngày còn nhiễu nên chỉ chỉnh một nửa
    test = walk_forward(h1, days=30, widen=widen)
    hrs = sum(x["hours"] for x in test)
    ins = sum(x["inside"] for x in test)
    prof = hour_profile(h1)
    scale_now = vol_scale(h1, prof)
    cut = h1.index[-1] - pd.Timedelta(days=bars_days)
    bars = [[int(ts.timestamp()), round(r.open, 3), round(r.high, 3), round(r.low, 3), round(r.close, 3)]
            for ts, r in h1[h1.index >= cut].iterrows()]
    hourly_research = None
    if research:
        hourly_research = [{"label": t["label"], "up_rate": t["up_rate_test"],
                            "best": max(((m, c) for m, s in t["models"].items() if m != "luon_tang" and "cung_diem" not in m for c in s["by_coverage"] if c["acc"] is not None and c["n_eff"] >= 50),
                                        key=lambda x: x[1]["acc"], default=(None, None))}
                           for t in research.get("tasks", []) if t.get("freq") == "h"]
    return {
        "source": source,
        "updated": int(h1.index[-1].timestamp()),
        "issue_hour_utc": ISSUE_HOUR_UTC,
        "profile": {"mu": [round(x, 7) for x in prof["mu"]], "sd": [round(x, 6) for x in prof["sd"]], "n": prof["n"]},
        "widen": widen,
        "scale": scale_now,
        "day_scales": {str(x["issued"]): x["scale"] for x in test[-10:]},
        "check": {"days": len(test), "hours": hrs, "inside_pct": round(ins / hrs * 100, 1) if hrs else None, "days_list": test},
        "bars": bars,
        "research_hourly": hourly_research,
    }
