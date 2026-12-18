"""Cổng kiểm định khoá cho vòng tự học của engine dự báo (ý tưởng từ Sage-Evolve của InternLM).

Sage-Evolve cho vòng tự cải tiến chạy nhanh, nhưng bộ chấm điểm, tập "neo" để chấm và các cổng kiểm tra
được khoá từ đầu, vòng tự cải tiến không sửa được, để mô hình không "giỏi lên" bằng cách sửa đề thi.
Ở đây vòng tự học là việc engine tự chọn đường đỏ mỗi tháng và việc mình thêm mô hình mới vào menu.
File này là bộ chấm điểm, tách riêng và không đọc gì từ mô hình ngoài dự báo đã phát hành:

1. Thắng phải đủ chắc. Đường đỏ chỉ khác trung vị của dải khi cách chọn đường đỏ (chỉ dùng quá khứ)
   đã thắng trung vị trong kiểm chứng walk-forward với p < 0,05 chia cho số mô hình trong menu
   (càng thử nhiều mô hình càng dễ có một mô hình thắng do may, nên ngưỡng phải chặt hơn).
   Các bản tháng chồng nhau 4 tháng nên số mẫu hiệu dụng chỉ bằng khoảng một phần tư số bản.
2. Tập neo niêm phong. Bản phát hành thật từ SEAL_FROM trở đi là dữ liệu chưa ai nhìn thấy lúc thiết kế
   mô hình, kể cả mình. Khi đã có từ 6 bản neo xong mà đường đỏ sai nhiều hơn trung vị, đường đỏ tự tắt.
3. Không bịa. Đường đỏ và đường yếu tố bị kẹp vào trong dải 80%, mức đổi 4 tháng không vượt mức lớn nhất
   từng thấy trong lịch sử, dữ liệu quá cũ thì không vẽ đường đỏ. Mọi lần kẹp đều được ghi lại.

Muốn đổi file này phải sửa cả mã băm trong tests/test_guard.py, nên mỗi lần đổi bộ chấm đều lộ ra khi review.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

GUARD_VERSION = "2026-12-18"
SEAL_FROM = "2026-12-18"     # bản phát hành từ ngày này là tập neo niêm phong
BASE = "trung_vi"
ALPHA = 0.05
MIN_ANCHOR = 6
STALE_DAYS = 10
OVERLAP = 4.0                # 84 phiên / khoảng 21 phiên giữa hai bản tháng


def _norm_sf(t: float) -> float:
    return 0.5 * math.erfc(t / math.sqrt(2))


def _err(points: list[float], actual: list[dict], kind: str) -> float:
    out = []
    for j, a in enumerate(actual):
        p = points[j]
        out.append(abs(a["actual"] - p) if kind == "rate" else abs(math.log(a["actual"] / p)) * 100)
    return float(np.mean(out))


def paired(rows: list[tuple[float, float]]) -> dict:
    """rows: (sai số trung vị, sai số đường đỏ). Một phía: đường đỏ sai ít hơn trung vị?"""
    if not rows:
        return {"n": 0}
    d = np.array([b - r for b, r in rows], dtype=float)
    n = len(d)
    n_eff = max(n / OVERLAP, 1.0)
    sd = float(d.std(ddof=1)) if n > 1 else 0.0
    t = float(d.mean() / (sd / math.sqrt(n_eff))) if sd > 0 else (math.inf if d.mean() > 0 else 0.0)
    return {"n": n, "n_eff": round(n_eff, 1), "gain": round(float(d.mean()), 3),
            "err_base": round(float(np.mean([b for b, _ in rows])), 3), "err_red": round(float(np.mean([r for _, r in rows])), 3),
            "p": round(_norm_sf(t), 4) if math.isfinite(t) else 0.0}


def record(vintages: list[dict], series: pd.Series, compare) -> list[tuple[str, float, float]]:
    """(ngày phát hành, sai số trung vị, sai số đường đỏ) của các bản đã đủ 4 tháng."""
    out = []
    for v in vintages:
        pts, best = v.get("points") or {}, (v.get("best") or {}).get("model")
        if BASE not in pts or not best or best not in pts:
            continue
        ck = compare(v, series)
        if not ck.get("done"):
            continue
        out.append((v["issued"], _err(pts[BASE], ck["actual"], v["kind"]), _err(pts[best], ck["actual"], v["kind"])))
    return out


def clamp(path: list[float] | None, band: list[list], last: float, kind: str, max_move: float | None) -> tuple[list[float] | None, int]:
    """Kẹp đường điểm vào dải 10–90% và mức đổi lớn nhất từng thấy. Trả (đường mới, số bước bị kẹp)."""
    if not path:
        return path, 0
    out, n = [], 0
    for j, v in enumerate(path):
        lo, hi = band[j][1], band[j][5]
        w = v
        if v is None or not np.isfinite(v):
            w = band[j][3]
        w = min(max(w, lo), hi)
        if max_move is not None:
            if kind == "rate":
                w = min(max(w, last - max_move), last + max_move)
            else:
                w = min(max(w, last * math.exp(-max_move)), last * math.exp(max_move))
        n += int(abs(w - (v if v is not None else w)) > 1e-9 * max(1.0, abs(w)))
        out.append(round(float(w), 4))
    return out, n


def max_hist_move(series: pd.Series, H: int, kind: str) -> float | None:
    s = series.dropna()
    if len(s) <= H + 50:
        return None
    x = s.to_numpy(dtype=float)
    ch = np.abs(x[H:] - x[:-H]) if kind == "rate" else np.abs(np.log(x[H:] / x[:-H]))
    return float(ch.max())


def gate(latest: dict, points: dict, built: list[dict], frozen: list[dict], series: pd.Series, compare, n_menu: int,
         today: pd.Timestamp | None = None) -> dict:
    """Quyết định có giữ đường đỏ của `latest` hay không, rồi kẹp các đường điểm. Sửa `latest` tại chỗ."""
    kind, H = latest["kind"], latest["horizon"]
    rows = record(built + frozen, series, compare)
    dev = [(b, r) for d, b, r in rows if d < SEAL_FROM]
    anchor = [(b, r) for d, b, r in rows if d >= SEAL_FROM]
    m = max(n_menu - 1, 1)
    wf, an = paired(dev), paired(anchor)
    model = (latest.get("best") or {}).get("model")
    today = today or pd.Timestamp.utcnow().tz_localize(None).normalize()
    age = int((today - pd.Timestamp(latest["issued"])).days)
    reasons = []
    if model and model != BASE:
        if not (wf.get("n", 0) >= 12 and wf.get("gain", 0) > 0 and wf.get("p", 1) < ALPHA / m):
            reasons.append("chưa thắng trung vị đủ chắc trong kiểm chứng")
        if an.get("n", 0) >= MIN_ANCHOR and an.get("gain", 0) < 0:
            reasons.append("thua trung vị trên tập neo niêm phong")
    if age > STALE_DAYS:
        reasons.append(f"dữ liệu cũ {age} ngày")
    out = {"version": GUARD_VERSION, "seal_from": SEAL_FROM, "alpha": round(ALPHA / m, 4), "menu": n_menu,
           "model": model, "walk_forward": wf, "anchor": an, "data_age_days": age}
    if reasons and model and model != BASE:
        out["gated"] = True
        out["reasons"] = reasons
        base_path = (points or {}).get(BASE) or [p[3] for p in latest["path"]]
        latest["best"] = {**latest["best"], "model": BASE, "name": "Trung vị của dải (đường đỏ cũ chưa qua cổng)",
                          "path": base_path, "gated_from": latest["best"].get("name")}
    else:
        out["gated"] = False
        if reasons:
            out["reasons"] = reasons
    mx = max_hist_move(series[series.index <= pd.Timestamp(latest["issued"])], H, kind)
    clipped = {}
    if latest.get("best"):
        latest["best"]["path"], clipped["red"] = clamp(latest["best"]["path"], latest["path"], latest["last"], kind, mx)
    fac = latest.get("factor")
    if isinstance(fac, dict) and fac.get("path"):
        fac["path"], clipped["factor"] = clamp(fac["path"], latest["path"], latest["last"], kind, mx)
    out["clipped_steps"] = clipped
    out["max_move_hist"] = round(mx, 4) if mx is not None else None
    return out
