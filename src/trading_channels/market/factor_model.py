"""Mô hình yếu tố cho đường dự báo 4 tháng: học lại mỗi ngày từ RSI, lãi suất, đô la, hàng hoá, rủi ro.

Ý tưởng: dự báo lợi nhuận log của chuỗi mục tiêu (VN-Index, vàng) sau 5, 10, 21, 42, 63 và 84 phiên
bằng hồi quy ridge trên các yếu tố đã chuẩn hoá. Mỗi yếu tố thuộc một chủ đề (RSI và kỹ thuật, lãi suất
Mỹ, đô la và tỷ giá, hàng hoá, rủi ro thế giới, tiền số). Đường dự báo là trung bình cộng của các dự báo
theo từng kỳ hạn, nối tuyến tính giữa các mốc.

Không nhìn trước:
- mọi yếu tố của chuỗi khác lấy giá trị của ngày hôm trước (dữ liệu Mỹ chốt sau giờ đóng cửa Việt Nam);
- khi học tại ngày `asof`, chỉ dùng các mẫu mà kết quả kỳ hạn h đã biết trước `asof`;
- chuẩn hoá và chọn độ phạt chỉ bằng dữ liệu học.

"Học liên tục": mỗi lần chạy (mỗi ngày giao dịch) mô hình học lại từ đầu với trọng số giảm dần theo tuổi
mẫu (nửa đời 2 năm), nên quan hệ gần đây (ví dụ RSI vàng đang phản ứng thế nào) nặng hơn quá khứ xa.

"Bộ lọc đánh trọng số": đóng góp của từng yếu tố vào dự báo 84 phiên = hệ số × giá trị chuẩn hoá hôm nay;
cộng theo chủ đề rồi xếp theo độ lớn.
"""

from __future__ import annotations

from dataclasses import dataclass

from pathlib import Path

import numpy as np
import pandas as pd

HS = (5, 10, 21, 42, 63, 84)
ALPHAS = (3.0, 30.0, 300.0, 3000.0)
HALF_LIFE_DAYS = 730
MIN_TRAIN = 400
MIN_COL = 1000

TOPICS = {
    "ky_thuat": "RSI và kỹ thuật",
    "lai_suat": "Lãi suất Mỹ và Fed",
    "do_la": "Đô la và tỷ giá",
    "hang_hoa": "Dầu, đồng, vàng",
    "rui_ro": "Rủi ro và chứng khoán thế giới",
    "tien_so": "Tiền số",
    "vang_rieng": "Yếu tố riêng của vàng",
    "tam_ly": "Biến động kỳ vọng và tâm lý",
    "su_kien": "Lịch sự kiện Mỹ",
    "chuyen_gia": "Dự báo của chuyên gia và tổ chức",
}

# Chuỗi ngoài -> (chủ đề, kiểu): "ret" là lợi nhuận log, "diff" là thay đổi điểm %, "lvl" là mức log.
EXOG = {
    "US10Y": ("lai_suat", "diff"), "REAL10Y": ("lai_suat", "diff"), "BREAKEVEN": ("lai_suat", "diff"),
    "FEDFUNDS": ("lai_suat", "diff"),
    "DXY": ("do_la", "ret"), "EURUSD": ("do_la", "ret"), "USDVND": ("do_la", "ret"),
    "OIL": ("hang_hoa", "ret"), "COPPER": ("hang_hoa", "ret"), "GOLD": ("hang_hoa", "ret"),
    "VIX": ("rui_ro", "vix"), "SPX": ("rui_ro", "ret"), "EEM": ("rui_ro", "ret"),
    "BTC": ("tien_so", "ret"),
    "SILVER": ("vang_rieng", "ret"), "GDX": ("vang_rieng", "ret"),
    "GVZ": ("tam_ly", "vix"), "MOVE": ("tam_ly", "vix"), "COT_GOLD": ("tam_ly", "pos"),
}
GOLD_ONLY = ("SILVER", "GDX", "COT_GOLD")
# Kiểm chứng 17/12/2026 (68 bản): thêm biến động kỳ vọng và vị thế quỹ (chủ đề tam_ly) làm sai số tăng ở cả VN-Index
# và vàng, nên tạm để ngoài mô hình; web vẫn hiển thị số liệu. Đổi thành True để thử lại khi có thêm dữ liệu.
USE_SENTIMENT = False
USE_EVENTS = True
# Dự báo công khai của chuyên gia (SPF của Fed Philadelphia, STEO của EIA), xem experts.py. Chỉ bật khi đã qua
# phép thử khoá trong scripts/research_experts.py (thắng bản không có chuyên gia, p dưới ngưỡng Bonferroni).
EXPERT_TARGETS: tuple[str, ...] = ()  # các chuỗi mục tiêu được dùng yếu tố chuyên gia
EVENTS_CSV = Path(__file__).resolve().parents[3] / "data" / "events" / "us_events.csv"


def load_events(path: Path = EVENTS_CSV) -> dict[str, pd.DatetimeIndex]:
    """Ngày công bố CPI, báo cáo việc làm (NFP) và quyết định của Fed (FOMC). Thiếu file thì rỗng."""
    try:
        d = pd.read_csv(path, comment="#", parse_dates=["date"])
    except (OSError, ValueError):
        return {}
    return {e: pd.DatetimeIndex(sorted(g["date"])) for e, g in d.groupby("event")}
GOLD_KEYS = ("XAUUSD", "GLD", "GOLD")


def _rsi(c: pd.Series, n: int = 14) -> pd.Series:
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def _clean(s: pd.Series) -> pd.Series:
    s = s.dropna().astype(float)
    s.index = pd.to_datetime(s.index).tz_localize(None).normalize()
    return s[~s.index.duplicated(keep="last")].sort_index()


def features(target: pd.Series, exog: dict[str, pd.Series], target_key: str = "") -> tuple[pd.DataFrame, dict[str, str]]:
    """Bảng yếu tố trên lịch phiên của chuỗi mục tiêu, và chủ đề của từng cột."""
    c = _clean(target)
    lc = np.log(c)
    X: dict[str, pd.Series] = {}
    topic: dict[str, str] = {}

    def add(name, s, t):
        X[name] = s
        topic[name] = t

    r14 = _rsi(c, 14)
    add("RSI14", r14, "ky_thuat")
    add("RSI14 đổi 5 phiên", r14 - r14.shift(5), "ky_thuat")
    add("RSI2", _rsi(c, 2), "ky_thuat")
    add("RSI 14 tuần", _rsi(c, 70), "ky_thuat")  # 70 phiên xấp xỉ 14 tuần, không cần chờ hết tuần
    for n, lab in ((21, "1 tháng"), (63, "3 tháng"), (126, "6 tháng")):
        add(f"Động lượng {lab}", lc - lc.shift(n), "ky_thuat")
    add("Cách SMA200", lc - np.log(c.rolling(200).mean()), "ky_thuat")
    add("Cách đỉnh 1 năm", lc - np.log(c.rolling(252).max()), "ky_thuat")
    r = lc.diff()
    add("Biến động 1 tháng so với 1 năm", np.log(r.rolling(21).std() / r.rolling(252).std()), "ky_thuat")

    idx = c.index
    is_gold = target_key in GOLD_KEYS
    lagged: dict[str, pd.Series] = {}
    for key, s in exog.items():
        if key not in EXOG or key == target_key or s is None or len(s) < 300:
            continue
        t, kind = EXOG[key]
        if key in GOLD_ONLY and not is_gold:
            continue
        if t == "tam_ly" and not USE_SENTIMENT:
            continue
        s = _clean(s)
        # giá trị đã biết trước ngày mục tiêu: chốt của ngày hôm trước trở về trước
        s = s.reindex(s.index.union(idx)).ffill()
        s = s.shift(1).reindex(idx)
        lagged[key] = s
        if kind == "diff":
            add(f"{key} đổi 1 tháng", s - s.shift(21), t)
            add(f"{key} đổi 3 tháng", s - s.shift(63), t)
        elif kind == "vix":
            ls = np.log(s)
            add(f"{key} mức", ls - ls.rolling(252).mean(), t)
            add(f"{key} đổi 1 tháng", ls - ls.shift(21), t)
        elif kind == "pos":
            add("Quỹ đầu cơ mua ròng vàng so với TB 1 năm", s - s.rolling(252).mean(), t)
            add("Quỹ đầu cơ mua ròng vàng đổi 1 tháng", s - s.shift(21), t)
        else:
            ls = np.log(s)
            add(f"{key} 1 tháng", ls - ls.shift(21), t)
            add(f"{key} 3 tháng", ls - ls.shift(63), t)
    if is_gold:
        # yếu tố riêng của vàng: so với chính giá vàng của phiên trước để cùng mốc thời gian
        g1 = lc.shift(1)
        if "REAL10Y" in lagged:
            ry = lagged["REAL10Y"]
            add("Lãi suất thực so với TB 1 năm", ry - ry.rolling(252).mean(), "lai_suat")
        for key, lab in (("SILVER", "Tỷ lệ vàng/bạc"), ("COPPER", "Tỷ lệ vàng/đồng")):
            if key in lagged:
                rt = g1 - np.log(lagged[key])
                add(f"{lab} so với TB 1 năm", rt - rt.rolling(252).mean(), "vang_rieng")
                add(f"{lab} đổi 3 tháng", rt - rt.shift(63), "vang_rieng")
        if "GDX" in lagged:
            md = np.log(lagged["GDX"]) - g1
            add("Thợ mỏ GDX so với vàng 3 tháng", md - md.shift(63), "vang_rieng")
    ev = load_events() if USE_EVENTS else {}
    if ev:
        # lịch công bố đã biết trước nên dùng được cả ngày tương lai; lợi nhuận chỉ tính tới hôm nay
        nxt = ev.get("fomc")
        if nxt is not None and len(nxt):
            pos = nxt.searchsorted(idx, side="right")
            ok = pos < len(nxt)
            days = np.where(ok, (nxt[np.minimum(pos, len(nxt) - 1)] - idx).days, np.nan)
            add("Số ngày tới cuộc họp Fed kế tiếp", pd.Series(np.minimum(days, 60), index=idx), "su_kien")
        for e, lab in (("fomc", "họp Fed"), ("nfp", "báo cáo việc làm"), ("cpi", "công bố CPI")):
            d = ev.get(e)
            if d is None or not len(d):
                continue
            last = d[np.maximum(d.searchsorted(idx, side="left") - 1, 0)]  # sự kiện gần nhất trước hôm nay
            ref = lc.reindex(lc.index.union(last.unique())).ffill().reindex(last).to_numpy()
            since = pd.Series(lc.to_numpy() - ref, index=idx)
            since[idx <= d[0]] = np.nan
            add(f"Lợi nhuận từ sau {lab} gần nhất", since, "su_kien")
    if target_key in EXPERT_TARGETS:
        from .experts import expert_signals, on_calendar
        for name, sig in expert_signals().items():
            add(name, on_calendar(sig, idx), "chuyen_gia")
    df = pd.DataFrame(X, index=idx)
    return df, topic


def labels(target: pd.Series) -> pd.DataFrame:
    lc = np.log(_clean(target))
    return pd.DataFrame({h: lc.shift(-h) - lc for h in HS}, index=lc.index)


def _wridge(X: np.ndarray, y: np.ndarray, w: np.ndarray, alpha: float) -> tuple[np.ndarray, float]:
    sw = w / w.sum()
    xm = sw @ X
    ym = float(sw @ y)
    Xc, yc = X - xm, y - ym
    A = (Xc * sw[:, None]).T @ Xc * len(y) + alpha * np.eye(X.shape[1])
    b = np.linalg.solve(A, (Xc * sw[:, None]).T @ yc * len(y))
    return b, ym - float(xm @ b)


@dataclass
class Fit:
    cols: list[str]
    mu: np.ndarray
    sd: np.ndarray
    coef: dict[int, np.ndarray]
    icpt: dict[int, float]
    alpha: dict[int, float]
    ystd: dict[int, float]
    n: dict[int, int]


def fit(X: pd.DataFrame, Y: pd.DataFrame, asof: pd.Timestamp) -> Fit | None:
    """Học tại ngày `asof`: chỉ các mẫu mà kết quả h phiên đã biết trước hoặc đúng `asof`."""
    pos = int(X.index.searchsorted(asof, side="right")) - 1
    if pos < 0:
        return None
    # yếu tố cần đủ dài (khoảng 4 năm) và còn được cập nhật gần đây; mẫu thiếu bất kỳ yếu tố nào bị bỏ
    head = X.iloc[: pos + 1]
    cols = [k for k in X.columns if head[k].notna().sum() >= MIN_COL and head[k].iloc[-60:].notna().mean() > 0.9]
    if not cols:
        return None
    Xa = X[cols].iloc[: pos + 1]
    ok_x = Xa.notna().all(axis=1).to_numpy()
    mu = Xa[ok_x].mean().to_numpy()
    sd = Xa[ok_x].std().replace(0, 1).to_numpy()
    Z = np.clip((Xa.to_numpy() - mu) / sd, -4, 4)
    age = (X.index[pos] - Xa.index).days.to_numpy()
    w_all = 0.5 ** (age / HALF_LIFE_DAYS)
    out = Fit(cols, mu, sd, {}, {}, {}, {}, {})
    for h in HS:
        last = pos - h  # mẫu cuối cùng có kết quả đã biết
        if last < MIN_TRAIN:
            return None
        y = Y[h].iloc[: last + 1].to_numpy()
        m = ok_x[: last + 1] & np.isfinite(y)
        if m.sum() < MIN_TRAIN:
            return None
        Zt, yt, wt = Z[: last + 1][m], y[m], w_all[: last + 1][m]
        # chọn độ phạt trên 25% mẫu cuối, bỏ khoảng h giữa phần học và phần kiểm để không rò rỉ
        k = int(len(yt) * 0.75)
        best, ba = np.inf, ALPHAS[-1]
        if k - h > MIN_TRAIN // 2:
            for a in ALPHAS:
                b, c0 = _wridge(Zt[: k - h], yt[: k - h], wt[: k - h], a)
                err = float(np.average((Zt[k:] @ b + c0 - yt[k:]) ** 2, weights=wt[k:]))
                if err < best:
                    best, ba = err, a
        b, c0 = _wridge(Zt, yt, wt, ba)
        out.coef[h], out.icpt[h], out.alpha[h] = b, c0, ba
        out.ystd[h] = float(np.std(yt))
        out.n[h] = int(len(yt))
    return out


def _z(f: Fit, X: pd.DataFrame, asof: pd.Timestamp) -> np.ndarray | None:
    row = X[f.cols][X.index <= asof]
    if row.empty:
        return None
    x = row.iloc[-1].to_numpy(dtype=float)
    x = np.where(np.isfinite(x), x, f.mu)  # thiếu thì coi như mức trung bình (đóng góp 0)
    return np.clip((x - f.mu) / f.sd, -4, 4)


def predict(f: Fit, X: pd.DataFrame, asof: pd.Timestamp, H: int) -> list[float] | None:
    """Lợi nhuận log tích luỹ dự báo cho các bước 1..H."""
    z = _z(f, X, asof)
    if z is None:
        return None
    pts = [(0, 0.0)]
    for h in HS:
        yh = float(z @ f.coef[h] + f.icpt[h])
        lim = 2.0 * f.ystd[h]
        pts.append((h, float(np.clip(yh, -lim, lim))))
    hs, ys = zip(*pts)
    return [float(v) for v in np.interp(np.arange(1, H + 1), hs, ys)]


def contributions(f: Fit, X: pd.DataFrame, asof: pd.Timestamp, topic: dict[str, str], h: int = 84) -> dict:
    """Đóng góp của từng yếu tố và từng chủ đề vào dự báo h phiên (đơn vị: % lợi nhuận)."""
    z = _z(f, X, asof)
    b = f.coef[h]
    rows = [{"name": c, "topic": topic[c], "z": round(float(z[i]), 2), "w": round(float(b[i]) * 100, 3),
             "pct": round(float(b[i] * z[i]) * 100, 2)} for i, c in enumerate(f.cols)]
    by: dict[str, float] = {}
    for r in rows:
        by[r["topic"]] = by.get(r["topic"], 0.0) + r["pct"]
    topics = [{"key": k, "name": TOPICS[k], "pct": round(v, 2),
               "top": [r["name"] for r in sorted((r for r in rows if r["topic"] == k), key=lambda r: -abs(r["pct"]))[:3]]}
              for k, v in by.items()]
    topics.sort(key=lambda t: -abs(t["pct"]))
    return {
        "h": h, "base_pct": round(f.icpt[h] * 100, 2), "total_pct": round(float(z @ b + f.icpt[h]) * 100, 2),
        "topics": topics, "factors": sorted(rows, key=lambda r: -abs(r["pct"])),
        "alpha": f.alpha[h], "n_train": f.n[h], "half_life_days": HALF_LIFE_DAYS, "method": "mot_tang",
    }


class Provider:
    """Cầu nối với engine dự báo: trả đường giá của mô hình yếu tố tại một ngày phát hành."""

    def __init__(self, target: pd.Series, exog: dict[str, pd.Series], target_key: str = ""):
        self.target = _clean(target)
        self.X, self.topic = features(self.target, exog, target_key)
        self.Y = labels(self.target)
        self._cache: dict[str, Fit | None] = {}

    def fit_at(self, asof: pd.Timestamp) -> Fit | None:
        k = pd.Timestamp(asof).strftime("%Y-%m-%d")
        if k not in self._cache:
            self._cache[k] = fit(self.X, self.Y, pd.Timestamp(asof))
        return self._cache[k]

    def __call__(self, asof: pd.Timestamp, last: float, H: int) -> list[float] | None:
        f = self.fit_at(asof)
        if f is None:
            return None
        p = predict(f, self.X, pd.Timestamp(asof), H)
        return None if p is None else [round(last * float(np.exp(v)), 4) for v in p]

    def explain(self, asof: pd.Timestamp) -> dict | None:
        f = self.fit_at(asof)
        return None if f is None else contributions(f, self.X, pd.Timestamp(asof), self.topic)


# ---------- Bộ lọc hai tầng: mỗi chủ đề một mô hình, rồi gán trọng số theo độ đúng ngoài mẫu ----------
REFIT_EVERY = 21   # học lại mô hình từng chủ đề mỗi khoảng 1 tháng khi dựng lịch sử dự báo ngoài mẫu
MIN_OOS = 250      # cần ít nhất chừng này phiên dự báo ngoài mẫu đã biết kết quả mới tính trọng số
BETA_MAX = 1.0     # hệ số co giãn chung, không phóng đại quá mức tín hiệu đã kiểm chứng
RHO_NOISE = 1.0    # bội số của mức nhiễu 1/sqrt(n/h) trừ khỏi tương quan trước khi gán trọng số


def _signal(f: Fit, X: pd.DataFrame, rows) -> dict[int, np.ndarray]:
    x = X[f.cols].iloc[rows].to_numpy(dtype=float)
    x = np.where(np.isfinite(x), x, f.mu)
    z = np.clip((x - f.mu) / f.sd, -4, 4)
    return {h: z @ f.coef[h] for h in HS}


def _wcorr(a: np.ndarray, b: np.ndarray, w: np.ndarray) -> float:
    w = w / w.sum()
    am, bm = w @ a, w @ b
    va, vb = w @ (a - am) ** 2, w @ (b - bm) ** 2
    if va <= 0 or vb <= 0:
        return 0.0
    return float(w @ ((a - am) * (b - bm)) / np.sqrt(va * vb))


class TopicProvider:
    """Đường yếu tố hai tầng.

    Tầng 1: với mỗi chủ đề t và kỳ hạn h, hồi quy ridge trên các yếu tố của riêng chủ đề đó cho tín hiệu
        s_t(h) = sum_i b_i * z_i, với z_i là yếu tố đã chuẩn hoá và mẫu cũ nhẹ dần (nửa đời 2 năm).
    Tầng 2: trọng số chủ đề lấy từ độ đúng ngoài mẫu: rho_t(h) là tương quan (mẫu gần nặng hơn) giữa tín hiệu
        mà chủ đề đưa ra trước đó và lợi nhuận thực tế h phiên sau. Chủ đề đoán ngược bị loại:
        w_t(h) = beta(h) * max(0, rho_t) / sum_k max(0, rho_k),
        với beta(h) là độ dốc hồi quy lợi nhuận thực tế theo tín hiệu gộp, giới hạn trong [0, 2].
    Dự báo: y(h) = nền(h) + sum_t w_t(h) * s_t(h); nền là lợi nhuận bình quân (mẫu gần nặng hơn).
    """

    def __init__(self, target: pd.Series, exog: dict[str, pd.Series], target_key: str = ""):
        self.target = _clean(target)
        self.X, self.topic = features(self.target, exog, target_key)
        self.Y = labels(self.target)
        self.tcols = {t: [c for c in self.X.columns if self.topic[c] == t] for t in TOPICS}
        self.tcols = {t: c for t, c in self.tcols.items() if c}
        self._S: dict[str, np.ndarray] | None = None
        self._fits: dict[str, dict[str, Fit | None]] = {}

    def _oos(self) -> dict[str, np.ndarray]:
        if self._S is None:
            n = len(self.X)
            S = {t: np.full((n, len(HS)), np.nan) for t in self.tcols}
            for p in range(MIN_TRAIN + max(HS), n, REFIT_EVERY):
                d = self.X.index[p]
                rows = np.arange(p, min(p + REFIT_EVERY, n))
                for t, cols in self.tcols.items():
                    f = fit(self.X[cols], self.Y, d)
                    if f is None:
                        continue
                    sg = _signal(f, self.X, rows)
                    for j, h in enumerate(HS):
                        S[t][rows, j] = sg[h]
            self._S = S
        return self._S

    def fits_at(self, asof: pd.Timestamp) -> dict[str, Fit | None]:
        k = pd.Timestamp(asof).strftime("%Y-%m-%d")
        if k not in self._fits:
            self._fits[k] = {t: fit(self.X[c], self.Y, pd.Timestamp(asof)) for t, c in self.tcols.items()}
        return self._fits[k]

    def weights(self, asof: pd.Timestamp, h: int) -> dict:
        S = self._oos()
        j = HS.index(h)
        pos = int(self.X.index.searchsorted(asof, side="right")) - 1
        last = pos - h
        y = self.Y[h].to_numpy()[: last + 1]
        age = (self.X.index[pos] - self.X.index[: last + 1]).days.to_numpy()
        w = 0.5 ** (age / HALF_LIFE_DAYS)
        rho, a, noise = {}, {}, {}
        for t in self.tcols:
            sg = S[t][: last + 1, j]
            m = np.isfinite(sg) & np.isfinite(y)
            if m.sum() < MIN_OOS:
                continue
            rho[t] = _wcorr(sg[m], y[m], w[m])
            # các mẫu chồng lên nhau h phiên nên số lần đoán thật sự độc lập chỉ khoảng n/h;
            # tương quan dưới mức nhiễu 1/sqrt(n/h) coi như may rủi và không được trọng số
            noise[t] = RHO_NOISE / np.sqrt(max(1.0, m.sum() / h))
            a[t] = max(0.0, rho[t] - noise[t])
        tot = sum(a.values())
        beta = 0.0
        if tot > 0:
            comb = sum(np.nan_to_num(S[t][: last + 1, j]) * a[t] for t in a) / tot
            m = np.isfinite(y) & np.any([np.isfinite(S[t][: last + 1, j]) for t in a], axis=0)
            if m.sum() >= MIN_OOS:
                ww = w[m] / w[m].sum()
                cc, yy = comb[m] - ww @ comb[m], y[m] - ww @ y[m]
                den = float(ww @ cc ** 2)
                beta = float(np.clip(ww @ (cc * yy) / den, 0.0, BETA_MAX)) if den > 0 else 0.0
        m = np.isfinite(y)
        base = float(np.average(y[m], weights=w[m])) if m.any() else 0.0
        ystd = float(np.std(y[m])) if m.any() else 0.0
        wt = {t: (beta * a[t] / tot if tot > 0 else 0.0) for t in rho}
        return {"rho": rho, "noise": noise, "w": wt, "beta": beta, "base": base, "ystd": ystd}

    def _path(self, asof: pd.Timestamp) -> tuple[list[float], dict] | None:
        fits = self.fits_at(asof)
        pos = int(self.X.index.searchsorted(asof, side="right")) - 1
        if pos < 0:
            return None
        pts, info = [(0, 0.0)], {}
        for h in HS:
            W = self.weights(asof, h)
            sig = {t: float(_signal(f, self.X, [pos])[h][0]) for t, f in fits.items() if f is not None}
            yh = W["base"] + sum(W["w"].get(t, 0.0) * v for t, v in sig.items())
            lim = 2.0 * W["ystd"] if W["ystd"] > 0 else 1.0
            pts.append((h, float(np.clip(yh, -lim, lim))))
            info[h] = (W, sig)
        hs, ys = zip(*pts)
        return [float(v) for v in np.interp(np.arange(1, max(HS) + 1), hs, ys)], info

    def __call__(self, asof: pd.Timestamp, last: float, H: int) -> list[float] | None:
        r = self._path(pd.Timestamp(asof))
        if r is None:
            return None
        p = list(np.interp(np.arange(1, H + 1), np.arange(1, len(r[0]) + 1), r[0]))
        return [round(last * float(np.exp(v)), 4) for v in p]

    def explain(self, asof: pd.Timestamp, h: int = 84) -> dict | None:
        asof = pd.Timestamp(asof)
        r = self._path(asof)
        if r is None:
            return None
        W, sig = r[1][h]
        fits = self.fits_at(asof)
        pos = int(self.X.index.searchsorted(asof, side="right")) - 1
        topics, factors = [], []
        for t in self.tcols:
            f = fits.get(t)
            if f is None or t not in sig:
                continue
            x = self.X[f.cols].iloc[pos].to_numpy(dtype=float)
            x = np.where(np.isfinite(x), x, f.mu)
            z = np.clip((x - f.mu) / f.sd, -4, 4)
            wt = W["w"].get(t, 0.0)
            rows = [{"name": c, "topic": t, "z": round(float(z[i]), 2), "pct": round(float(wt * f.coef[h][i] * z[i]) * 100, 2),
                     "raw_pct": round(float(f.coef[h][i] * z[i]) * 100, 2)} for i, c in enumerate(f.cols)]
            factors += rows
            topics.append({
                "key": t, "name": TOPICS[t], "pct": round(wt * sig[t] * 100, 2), "signal_pct": round(sig[t] * 100, 2),
                "rho": None if t not in W["rho"] else round(W["rho"][t], 3),
                "noise": None if t not in W["noise"] else round(W["noise"][t], 3), "weight": round(wt, 3),
                "top": [r_["name"] for r_ in sorted(rows, key=lambda r_: -abs(r_["raw_pct"]))[:3]],
            })
        topics.sort(key=lambda t: (-t["weight"], -abs(t["signal_pct"])))
        total = W["base"] + sum(W["w"].get(t, 0.0) * v for t, v in sig.items())
        n = max((f.n[h] for f in fits.values() if f is not None), default=0)
        return {"h": h, "method": "hai_tang", "base_pct": round(W["base"] * 100, 2), "total_pct": round(total * 100, 2),
                "beta": round(W["beta"], 3), "topics": topics,
                "factors": sorted(factors, key=lambda r_: -abs(r_["pct"]))[:12], "n_train": n}


# ---------- Mô hình AI: cây quyết định tăng cường (gradient boosting) tự tìm quan hệ phi tuyến ----------
GB_PARAMS = dict(max_iter=150, learning_rate=0.05, max_depth=3, min_samples_leaf=60, l2_regularization=1.0)


@dataclass
class GBFit:
    cols: list[str]
    mu: np.ndarray
    models: dict
    ystd: dict[int, float]
    n: dict[int, int]


def gb_fit(X: pd.DataFrame, Y: pd.DataFrame, asof: pd.Timestamp) -> GBFit | None:
    """Như `fit` (cùng mẫu, cùng trọng số theo tuổi, không nhìn trước) nhưng mỗi kỳ hạn là một mô hình cây."""
    from sklearn.ensemble import HistGradientBoostingRegressor

    pos = int(X.index.searchsorted(asof, side="right")) - 1
    if pos < 0:
        return None
    head = X.iloc[: pos + 1]
    cols = [k for k in X.columns if head[k].notna().sum() >= MIN_COL and head[k].iloc[-60:].notna().mean() > 0.9]
    if not cols:
        return None
    Xa = head[cols].to_numpy(dtype=float)
    mu = np.nanmean(Xa, axis=0)
    age = (X.index[pos] - head.index).days.to_numpy()
    w_all = 0.5 ** (age / HALF_LIFE_DAYS)
    out = GBFit(cols, mu, {}, {}, {})
    for h in HS:
        last = pos - h
        if last < MIN_TRAIN:
            return None
        y = Y[h].iloc[: last + 1].to_numpy()
        m = np.isfinite(y) & (np.isfinite(Xa[: last + 1]).mean(axis=1) > 0.8)
        if m.sum() < MIN_TRAIN:
            return None
        mdl = HistGradientBoostingRegressor(random_state=0, **GB_PARAMS)
        mdl.fit(Xa[: last + 1][m], y[m], sample_weight=w_all[: last + 1][m])
        out.models[h] = mdl
        out.ystd[h] = float(np.std(y[m]))
        out.n[h] = int(m.sum())
    return out


def _gb_row(f: GBFit, X: pd.DataFrame, asof: pd.Timestamp) -> np.ndarray | None:
    row = X[f.cols][X.index <= asof]
    if row.empty:
        return None
    x = row.iloc[-1].to_numpy(dtype=float)
    return np.where(np.isfinite(x), x, f.mu)


def gb_predict_h(f: GBFit, x: np.ndarray, h: int) -> np.ndarray:
    x = np.atleast_2d(x)
    lim = 2.0 * f.ystd[h]
    return np.clip(f.models[h].predict(x), -lim, lim)


def _interp(pts: list[tuple[int, float]], H: int) -> list[float]:
    hs, ys = zip(*([(0, 0.0)] + pts))
    return [float(v) for v in np.interp(np.arange(1, H + 1), hs, ys)]


class GBProvider:
    """Cùng giao diện với Provider, nhưng dùng gradient boosting thay cho hồi quy tuyến tính."""

    method = "ai"

    def __init__(self, target: pd.Series, exog: dict[str, pd.Series], target_key: str = "", base: Provider | None = None):
        b = base or Provider(target, exog, target_key)
        self.target, self.X, self.topic, self.Y = b.target, b.X, b.topic, b.Y
        self._cache: dict[str, GBFit | None] = {}

    def fit_at(self, asof: pd.Timestamp) -> GBFit | None:
        k = pd.Timestamp(asof).strftime("%Y-%m-%d")
        if k not in self._cache:
            self._cache[k] = gb_fit(self.X, self.Y, pd.Timestamp(asof))
        return self._cache[k]

    def logpath(self, asof: pd.Timestamp, H: int) -> list[float] | None:
        f = self.fit_at(asof)
        x = None if f is None else _gb_row(f, self.X, pd.Timestamp(asof))
        if x is None:
            return None
        return _interp([(h, float(gb_predict_h(f, x, h)[0])) for h in HS], H)

    def __call__(self, asof: pd.Timestamp, last: float, H: int) -> list[float] | None:
        p = self.logpath(asof, H)
        return None if p is None else [round(last * float(np.exp(v)), 4) for v in p]

    def explain(self, asof: pd.Timestamp, h: int = 84) -> dict | None:
        """Đóng góp theo cách "tắt dần": đưa một yếu tố (hoặc cả chủ đề) về mức trung bình rồi xem dự báo đổi bao nhiêu.
        Độ quan trọng = mức đổi bình quân của dự báo trên 250 phiên gần nhất khi tắt yếu tố đó."""
        asof = pd.Timestamp(asof)
        f = self.fit_at(asof)
        x = None if f is None else _gb_row(f, self.X, asof)
        if x is None:
            return None
        total = float(gb_predict_h(f, x, h)[0])
        base = float(gb_predict_h(f, f.mu, h)[0])
        recent = self.X[f.cols][self.X.index <= asof].iloc[-250:].to_numpy(dtype=float)
        recent = np.where(np.isfinite(recent), recent, f.mu)
        p_recent = gb_predict_h(f, recent, h)
        rows = []
        for i, c in enumerate(f.cols):
            xo = x.copy(); xo[i] = f.mu[i]
            ro = recent.copy(); ro[:, i] = f.mu[i]
            rows.append({"name": c, "topic": self.topic[c], "pct": round((total - float(gb_predict_h(f, xo, h)[0])) * 100, 2),
                         "imp": round(float(np.mean(np.abs(p_recent - gb_predict_h(f, ro, h)))) * 100, 3)})
        topics = []
        for k in dict.fromkeys(self.topic[c] for c in f.cols):
            idx = [i for i, c in enumerate(f.cols) if self.topic[c] == k]
            xo = x.copy(); xo[idx] = f.mu[idx]
            topics.append({"key": k, "name": TOPICS[k], "pct": round((total - float(gb_predict_h(f, xo, h)[0])) * 100, 2),
                           "top": [r["name"] for r in sorted((r for r in rows if r["topic"] == k), key=lambda r: -abs(r["pct"]))[:3]]})
        topics.sort(key=lambda t: -abs(t["pct"]))
        return {"h": h, "base_pct": round(base * 100, 2), "total_pct": round(total * 100, 2), "topics": topics,
                "factors": sorted(rows, key=lambda r: -r["imp"]), "n_train": f.n[h],
                "half_life_days": HALF_LIFE_DAYS, "method": "ai", "params": GB_PARAMS}


class BlendProvider:
    """Trung bình đều của hồi quy ridge (công thức tuyến tính) và gradient boosting (AI)."""

    method = "ket_hop_ai"

    def __init__(self, target: pd.Series, exog: dict[str, pd.Series], target_key: str = "",
                 lin: Provider | None = None, gb: GBProvider | None = None):
        self.lin = lin or Provider(target, exog, target_key)
        self.gb = gb or GBProvider(target, exog, target_key, base=self.lin)

    def __call__(self, asof: pd.Timestamp, last: float, H: int) -> list[float] | None:
        f = self.lin.fit_at(asof)
        a = None if f is None else predict(f, self.lin.X, pd.Timestamp(asof), H)
        b = self.gb.logpath(asof, H)
        if a is None or b is None:
            return None
        return [round(last * float(np.exp(0.5 * (u + v))), 4) for u, v in zip(a, b)]

    def explain(self, asof: pd.Timestamp) -> dict | None:
        a, b = self.lin.explain(asof), self.gb.explain(asof)
        if a is None or b is None:
            return None
        tb = {t["key"]: t for t in b["topics"]}
        topics = []
        for t in a["topics"]:
            o = tb.get(t["key"], {"pct": 0.0})
            topics.append({**t, "pct": round(0.5 * (t["pct"] + o["pct"]), 2), "lin_pct": t["pct"], "ai_pct": o["pct"]})
        topics.sort(key=lambda t: -abs(t["pct"]))
        imp = {r["name"]: r["imp"] for r in b["factors"]}
        factors = [{**r, "imp": imp.get(r["name"])} for r in a["factors"]]
        return {**a, "topics": topics, "factors": factors, "method": "ket_hop_ai",
                "base_pct": round(0.5 * (a["base_pct"] + b["base_pct"]), 2),
                "total_pct": round(0.5 * (a["total_pct"] + b["total_pct"]), 2),
                "lin_total_pct": a["total_pct"], "ai_total_pct": b["total_pct"],
                "ai_top": [{"name": r["name"], "imp": r["imp"], "topic": r["topic"]} for r in b["factors"][:12]],
                "params": GB_PARAMS}
