"""Phân tích vàng theo ngày cho tab XAUUSD: yếu tố ảnh hưởng, dự báo, backtest ngày, báo cáo tuần/tháng.

Đầu vào là chuỗi giá đóng cửa ngày của vàng (XAUUSD OANDA nếu có, nếu không thì quỹ GLD làm đại diện)
và một bảng các yếu tố (USD, lợi suất, VIX, cổ phiếu, bạc, bitcoin...). Mọi phép tính chỉ dùng dữ liệu
tới ngày t để nói về ngày t+1 trở đi; dự báo được kiểm tra walk-forward, không nhìn trước tương lai.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .indicators import ema, rsi

# Giải thích ngắn cho từng yếu tố: cơ chế và chiều tác động thường gặp lên giá vàng.
FACTOR_NOTES: dict[str, dict] = {
    "DXY": {"name": "Chỉ số USD (DXY)", "expect": "ngược chiều",
            "why": "Vàng định giá bằng USD; USD mạnh làm vàng đắt hơn với người mua dùng tiền khác."},
    "US10Y": {"name": "Lợi suất trái phiếu Mỹ 10 năm", "expect": "ngược chiều",
              "why": "Vàng không trả lãi; lợi suất cao làm chi phí cơ hội giữ vàng tăng."},
    "REAL10Y": {"name": "Lợi suất thực 10 năm (TIPS)", "expect": "ngược chiều mạnh",
                "why": "Yếu tố tương quan mạnh nhất trong lịch sử: lãi suất thực âm thường đi cùng vàng tăng."},
    "BREAKEVEN": {"name": "Lạm phát kỳ vọng 10 năm", "expect": "cùng chiều",
                  "why": "Kỳ vọng lạm phát cao thì nhu cầu giữ tài sản thực như vàng tăng."},
    "FEDFUNDS": {"name": "Lãi suất Fed", "expect": "ngược chiều",
                 "why": "Fed hạ lãi suất thường làm USD và lợi suất giảm, có lợi cho vàng."},
    "VIX": {"name": "VIX (sợ hãi thị trường Mỹ)", "expect": "cùng chiều khi hoảng loạn",
            "why": "Lúc thị trường hoảng loạn, tiền tìm nơi trú ẩn; nhưng khi bán tháo mạnh vàng cũng có thể bị bán để lấy tiền mặt."},
    "SPY": {"name": "Cổ phiếu Mỹ (SPY)", "expect": "thay đổi theo giai đoạn",
            "why": "Khi rủi ro tăng tiền chuyển từ cổ phiếu sang vàng; khi thanh khoản dồi dào cả hai cùng tăng."},
    "SLV": {"name": "Bạc (SLV)", "expect": "cùng chiều mạnh",
            "why": "Bạc là kim loại quý đi cùng vàng nhưng biến động mạnh hơn; tỉ lệ vàng/bạc cho biết tâm lý."},
    "BTC": {"name": "Bitcoin", "expect": "yếu, thay đổi",
            "why": "Hay được gọi là 'vàng số' nhưng thực tế đi gần với cổ phiếu công nghệ hơn vàng."},
    "OIL": {"name": "Dầu WTI", "expect": "cùng chiều nhẹ",
            "why": "Dầu tăng đẩy lạm phát kỳ vọng và hay đi cùng căng thẳng địa chính trị."},
    "USDVND": {"name": "Tỷ giá USD/VND", "expect": "cùng chiều với giá vàng trong nước",
               "why": "Giá vàng quy đổi ra đồng tăng khi USD/VND tăng, kể cả khi vàng thế giới đứng yên."},
    "EEM": {"name": "Cổ phiếu mới nổi (EEM)", "expect": "thay đổi",
            "why": "Nhu cầu vàng vật chất lớn ở Trung Quốc, Ấn Độ đi cùng sức khoẻ các nền kinh tế mới nổi."},
}

QUALITATIVE_FACTORS = [
    {"name": "Ngân hàng trung ương mua vàng", "why": "Từ 2022 các ngân hàng trung ương mua ròng hơn 1.000 tấn mỗi năm, tạo lực đỡ dài hạn. Số liệu theo quý của Hội đồng Vàng Thế giới."},
    {"name": "Địa chính trị và chiến tranh", "why": "Xung đột, trừng phạt, thuế quan làm tăng nhu cầu trú ẩn; tác động thường mạnh lúc đầu rồi phai dần."},
    {"name": "Dòng tiền quỹ ETF vàng", "why": "Quỹ như GLD mua thêm vàng khi nhà đầu tư rót tiền; dòng ra kéo dài thường đi cùng giai đoạn giá đi ngang hoặc giảm."},
    {"name": "Lịch tin kinh tế Mỹ", "why": "CPI, việc làm phi nông nghiệp (NFP), họp FOMC làm giá vàng giật mạnh trong vài phút; spread giãn rộng, nên EA nên tránh vào lệnh sát giờ tin."},
    {"name": "Mùa vụ nhu cầu vật chất", "why": "Mua vàng trang sức tăng trước Tết Âm lịch, mùa cưới và lễ hội ở Ấn Độ (quý 3, quý 4)."},
]


def to_daily(s: pd.Series) -> pd.Series:
    s = s.dropna().astype(float)
    s.index = pd.to_datetime(s.index).tz_localize(None).normalize()
    return s[~s.index.duplicated(keep="last")].sort_index()


def _chg(s: pd.Series, days: int) -> float | None:
    if len(s) < 2:
        return None
    base = s.asof(s.index[-1] - pd.Timedelta(days=days))
    return round(float((s.iloc[-1] / base - 1) * 100), 2) if np.isfinite(base) and base else None


def snapshot(close: pd.Series, high: pd.Series | None = None, low: pd.Series | None = None) -> dict:
    high = close if high is None else high
    low = close if low is None else low
    tr = pd.concat([high - low, (high - close.shift()).abs(), (low - close.shift()).abs()], axis=1).max(axis=1)
    atr14 = tr.rolling(14).mean()
    e50, e200 = ema(close, 50), ema(close, 200)
    r = rsi(close, 14)
    last = float(close.iloc[-1])
    y = close[close.index >= close.index[-1] - pd.Timedelta(days=365)]
    trend = "tăng" if last > e200.iloc[-1] and e50.iloc[-1] > e200.iloc[-1] else "giảm" if last < e200.iloc[-1] and e50.iloc[-1] < e200.iloc[-1] else "đi ngang"
    return {
        "date": close.index[-1].strftime("%Y-%m-%d"), "last": round(last, 2),
        "d1": round(float((close.iloc[-1] / close.iloc[-2] - 1) * 100), 2),
        "w1": _chg(close, 7), "m1": _chg(close, 30), "m3": _chg(close, 91), "y1": _chg(close, 365),
        "ytd": round(float((last / close[close.index.year < close.index[-1].year].iloc[-1] - 1) * 100), 2) if (close.index.year < close.index[-1].year).any() else None,
        "atr14": round(float(atr14.iloc[-1]), 2), "atr14_pct": round(float(atr14.iloc[-1] / last * 100), 2),
        "rsi14": round(float(r.iloc[-1]), 1), "ema50": round(float(e50.iloc[-1]), 2), "ema200": round(float(e200.iloc[-1]), 2),
        "dist_ema200_pct": round(float((last / e200.iloc[-1] - 1) * 100), 2),
        "high_52w": round(float(y.max()), 2), "low_52w": round(float(y.min()), 2),
        "from_high_pct": round(float((last / y.max() - 1) * 100), 2), "trend": trend,
    }


def factor_table(gold: pd.Series, factors: dict[str, pd.Series]) -> list[dict]:
    """Tương quan lợi nhuận ngày của vàng với từng yếu tố (60 phiên, 1 năm, 3 năm) và thay đổi gần đây."""
    g = gold.pct_change()
    out = []
    for key, s in factors.items():
        s = to_daily(s)
        if len(s) < 80:
            continue
        # lợi suất, lãi suất: dùng chênh lệch điểm, còn lại dùng % thay đổi
        is_rate = key in ("US10Y", "REAL10Y", "BREAKEVEN", "FEDFUNDS")
        f = s.diff() if is_rate else s.pct_change()
        j = pd.concat([g, f], axis=1, join="inner").dropna()
        j = j[np.isfinite(j).all(axis=1)]
        if len(j) < 60:
            continue

        def corr(days: int) -> float | None:
            t = j[j.index >= j.index[-1] - pd.Timedelta(days=days)]
            return round(float(t.iloc[:, 0].corr(t.iloc[:, 1])), 2) if len(t) > 20 else None

        roll = j.iloc[:, 0].rolling(60).corr(j.iloc[:, 1]).dropna()
        note = FACTOR_NOTES.get(key, {"name": key, "expect": "", "why": ""})
        out.append({
            "key": key, "name": note["name"], "expect": note["expect"], "why": note["why"],
            "last": round(float(s.iloc[-1]), 3), "date": s.index[-1].strftime("%Y-%m-%d"),
            "w1": (round(float(s.iloc[-1] - s.asof(s.index[-1] - pd.Timedelta(days=7))), 3) if is_rate else _chg(s, 7)),
            "m1": (round(float(s.iloc[-1] - s.asof(s.index[-1] - pd.Timedelta(days=30))), 3) if is_rate else _chg(s, 30)),
            "unit": "điểm %" if is_rate else "%",
            "corr_60d": corr(90), "corr_1y": corr(365), "corr_3y": corr(1095),
            "corr_roll": [[d.strftime("%Y-%m-%d"), round(float(v), 3)] for d, v in roll.iloc[-500:].iloc[::5].items()],
        })
    out.sort(key=lambda r: -abs(r["corr_1y"] or 0))
    return out


# ---------- dự báo ----------
def _features(close: pd.Series, factors: dict[str, pd.Series]) -> pd.DataFrame:
    X = pd.DataFrame(index=close.index)
    X["ret5"] = close.pct_change(5)
    X["ret20"] = close.pct_change(20)
    X["rsi14"] = (rsi(close, 14) - 50) / 50
    X["dist_ema50"] = close / ema(close, 50) - 1
    X["dist_ema200"] = close / ema(close, 200) - 1
    X["vol20"] = close.pct_change().rolling(20).std()
    for k in ("VIX", "SPY", "DXY", "US10Y", "REAL10Y", "SLV", "BTC"):
        if k in factors:
            s = to_daily(factors[k]).reindex(close.index).ffill()
            X[f"{k}_chg5"] = s.diff(5) if k in ("US10Y", "REAL10Y") else s.pct_change(5)
    return X


def _logit_fit(X: np.ndarray, y: np.ndarray, l2: float = 1.0, iters: int = 300) -> np.ndarray:
    """Hồi quy logistic có chuẩn hoá L2, giải bằng Newton (IRLS). Không cần scikit-learn."""
    Xb = np.c_[np.ones(len(X)), X]
    w = np.zeros(Xb.shape[1])
    reg = np.eye(Xb.shape[1]) * l2
    reg[0, 0] = 0.0
    for _ in range(iters):
        p = 1.0 / (1.0 + np.exp(-np.clip(Xb @ w, -30, 30)))
        g = Xb.T @ (p - y) + reg @ w
        H = (Xb * (p * (1 - p))[:, None]).T @ Xb + reg
        step = np.linalg.solve(H, g)
        w -= step
        if np.abs(step).max() < 1e-7:
            break
    return w


@dataclass
class ForecastResult:
    horizon: int
    prob_up: float
    hit_rate: float | None
    hit_rate_1y: float | None
    base_rate: float | None
    n_eval: int
    history: list
    range_band: dict
    features: list


EVENT_NAMES = {"fomc": "Fed họp và ra quyết định lãi suất", "nfp": "Báo cáo việc làm Mỹ (thứ Sáu)", "cpi": "Lạm phát CPI Mỹ"}


def _next_nfp(after: pd.Timestamp, n: int = 3) -> list[pd.Timestamp]:
    """Ngày báo cáo việc làm dự kiến theo quy tắc của BLS: thứ Sáu thứ ba sau tuần chứa ngày 12 của tháng trước.
    Chỉ dùng cho ngày tương lai chưa có trong lịch; lịch thật có thể lệch khi có ngày lễ."""
    out, m = [], pd.Timestamp(after.year, after.month, 1) - pd.DateOffset(months=1)
    while len(out) < n:
        d12 = m + pd.Timedelta(days=11)
        sat = d12 + pd.Timedelta(days=(5 - d12.dayofweek) % 7)
        rel = sat + pd.Timedelta(days=20)
        if (rel.month, rel.day) == (1, 1):  # năm mới nghỉ: BLS dời sang thứ Sáu tuần sau
            rel += pd.Timedelta(days=7)
        elif (rel.month, rel.day) in ((7, 3), (7, 4)):  # lễ Độc lập: BLS công bố sớm một ngày
            rel -= pd.Timedelta(days=1)
        if rel > after:
            out.append(rel)
        m = m + pd.DateOffset(months=1)
    return out


def event_days(close: pd.Series) -> dict[str, pd.DatetimeIndex]:
    """Ngày công bố đã biết, cộng ngày báo cáo việc làm dự kiến cho 3 tháng tới."""
    from ..market.factor_model import load_events

    ev = load_events()
    if ev:
        nfp = ev.get("nfp", pd.DatetimeIndex([]))
        last = max(nfp[-1] if len(nfp) else close.index[-1], close.index[-1])
        ev["nfp"] = nfp.union(pd.DatetimeIndex(_next_nfp(last)))
    return ev


def _bar_of(idx: pd.DatetimeIndex, d) -> np.ndarray:
    """Nến chứa giờ công bố: nến ngày XAUUSD (OANDA) mở lúc 17:00 New York hôm trước, nên công bố 8:30 hay 14:00
    ngày d nằm trong nến mang nhãn ngày giao dịch liền trước d."""
    pos = idx.searchsorted(d) - 1
    return pos[(pos >= 0)]


def vol_event_band(close: pd.Series, horizon: int = 5, years: int = 3, lam: float = 0.94) -> dict:
    """Dải giá `horizon` phiên co giãn theo biến động gần đây và số ngày công bố lớn của Mỹ sắp tới.

    Phân vị lấy từ lợi nhuận `horizon` phiên của 3 năm gần nhất sau khi chia cho biến động EWMA lúc đó (và hệ số sự kiện
    của khung đó), rồi nhân lại với biến động hôm nay và hệ số sự kiện của 5 phiên tới. Kiểm chứng 2020–2026: dải 80% cũ
    chỉ chứa 71% số lần, dải co giãn chứa 77%."""
    lc = np.log(close)
    r = lc.diff()
    sig = np.sqrt((r ** 2).ewm(alpha=1 - lam).mean())
    idx = close.index
    ev = event_days(close)
    flag = np.zeros(len(idx), bool)
    for d in ev.values():
        flag[_bar_of(idx, d)] = True
    z = (r / sig.shift(1)).to_numpy()
    lo = max(0, len(idx) - 252 * years)
    zz, ff = z[lo:], flag[lo:]
    ok = np.isfinite(zz)
    ratio = float(np.mean(zz[ok & ff] ** 2) / np.mean(zz[ok & ~ff] ** 2)) if (ok & ff).sum() > 20 else 1.0
    ratio = float(np.clip(ratio, 0.5, 3.0))
    # số ngày công bố trong `horizon` nến tới của mỗi ngày quá khứ, và của hôm nay (theo lịch, ước 7 ngày lịch cho 5 nến)
    cnt = pd.Series(flag.astype(float), index=idx).rolling(horizon).sum().shift(-horizon).to_numpy()
    fwd = (lc.shift(-horizon) - lc).to_numpy()
    mult = np.sqrt((horizon - cnt + cnt * ratio) / horizon)
    zf = fwd / (sig.to_numpy() * np.sqrt(horizon) * mult)
    zf = zf[lo:][np.isfinite(zf[lo:])]
    t = idx[-1]
    window = t + pd.Timedelta(days=round(horizon * 7 / 5))
    k_now = sum(1 for ds in ev.values() for d in ds if t < d <= window)
    # danh sách "sắp tới" tính từ hôm nay (dữ liệu giá có thể trễ vài ngày)
    ref = max(t, pd.Timestamp.now().normalize())
    upcoming = sorted((d, k) for k, ds in ev.items() for d in ds if ref <= d <= ref + pd.Timedelta(days=35))
    m_now = float(np.sqrt((horizon - k_now + k_now * ratio) / horizon))
    s_now = float(sig.iloc[-1]) * np.sqrt(horizon) * m_now
    last = float(close.iloc[-1])
    band = {q: round(last * float(np.exp(np.quantile(zf, q) * s_now)), 2) for q in (0.1, 0.25, 0.5, 0.75, 0.9)}
    # độ mạnh dao động trong ngày công bố so với ngày thường, theo từng loại (toàn bộ lịch sử có lịch)
    rr = r.abs().to_numpy()
    study = {}
    for k, ds in ev.items():
        f = np.zeros(len(idx), bool)
        f[_bar_of(idx, ds[(ds >= idx[0]) & (ds <= t)])] = True
        base = rr[~f & np.isfinite(rr) & (idx >= pd.Timestamp("2016-01-01"))]
        on = rr[f & np.isfinite(rr)]
        if len(on) > 20:
            study[k] = {"name": EVENT_NAMES.get(k, k), "n": int(len(on)), "avg_move_pct": round(float(on.mean()) * 100, 2),
                        "normal_move_pct": round(float(base.mean()) * 100, 2), "ratio": round(float(on.mean() / base.mean()), 2)}
    return {"band": band, "vol_now_pct": round(float(sig.iloc[-1]) * 100, 2),
            "vol_3y_pct": round(float(np.nanstd(r.to_numpy()[lo:])) * 100, 2), "event_var_ratio": round(ratio, 2),
            "event_mult": round(m_now, 3), "events_in_window": k_now,
            "upcoming": [{"date": d.strftime("%Y-%m-%d"), "event": k, "name": EVENT_NAMES.get(k, k),
                          "estimated": bool(k == "nfp" and d not in set(load_events_raw_nfp()))} for d, k in upcoming],
            "event_study": study}


def load_events_raw_nfp() -> pd.DatetimeIndex:
    from ..market.factor_model import load_events

    return load_events().get("nfp", pd.DatetimeIndex([]))


def forecast(close: pd.Series, factors: dict[str, pd.Series], horizon: int = 5, min_train: int = 500, refit_every: int = 21) -> ForecastResult:
    """Xác suất vàng tăng sau `horizon` phiên. Walk-forward: chỉ học từ nhãn đã biết trước ngày dự báo."""
    X = _features(close, factors).replace([np.inf, -np.inf], np.nan)
    fwd = close.shift(-horizon) / close - 1
    y = (fwd > 0).astype(float)
    ok = X.notna().all(axis=1)
    X, y, fwd = X[ok], y[ok], fwd[ok]
    idx = X.index
    preds = pd.Series(np.nan, index=idx)
    w = mu = sd = None
    for i in range(min_train, len(idx)):
        if w is None or (i - min_train) % refit_every == 0:
            tr = slice(0, i - horizon)  # nhãn của ngày i-horizon đã biết tại ngày i
            Xt = X.iloc[tr].to_numpy()
            mu, sd = Xt.mean(axis=0), Xt.std(axis=0) + 1e-12
            w = _logit_fit((Xt - mu) / sd, y.iloc[tr].to_numpy(), l2=5.0)
        xi = (X.iloc[i].to_numpy() - mu) / sd
        preds.iloc[i] = 1.0 / (1.0 + np.exp(-(w[0] + xi @ w[1:])))
    known = preds.notna() & fwd.notna()
    ev = pd.DataFrame({"p": preds[known], "up": y[known]})
    hit = float(((ev["p"] > 0.5) == (ev["up"] > 0.5)).mean()) if len(ev) else None
    ev1 = ev[ev.index >= ev.index[-1] - pd.Timedelta(days=365)] if len(ev) else ev
    hit1 = float(((ev1["p"] > 0.5) == (ev1["up"] > 0.5)).mean()) if len(ev1) else None
    base = float(max(ev1["up"].mean(), 1 - ev1["up"].mean())) if len(ev1) else None
    last = float(close.iloc[-1])
    vb = vol_event_band(close, horizon)
    band = vb["band"]
    hist = [[d.strftime("%Y-%m-%d"), round(float(p), 3)] for d, p in preds.dropna().iloc[-260:].items()]
    return ForecastResult(horizon, round(float(preds.iloc[-1]), 3) if np.isfinite(preds.iloc[-1]) else None,
                          round(hit, 3) if hit is not None else None, round(hit1, 3) if hit1 is not None else None,
                          round(base, 3) if base is not None else None, int(len(ev)), hist,
                          {"last": round(last, 2), "q10": band[0.1], "q25": band[0.25], "q50": band[0.5], "q75": band[0.75], "q90": band[0.9],
                           **{k: v for k, v in vb.items() if k != "band"}},
                          list(X.columns))


# ---------- backtest ngày ----------
@dataclass(frozen=True)
class DailyRule:
    rsi_period: int = 14
    buy_level: float = 45.0
    sell_level: float = 55.0
    ema_period: int = 200
    atr_period: int = 14
    sl_atr: float = 1.5
    trail_atr: float = 3.0
    cost_pct: float = 0.03  # mỗi chiều, gồm spread
    long_only: bool = False  # chứng khoán VN không bán khống được: chỉ lấy tín hiệu mua


def daily_backtest(o: pd.Series, h: pd.Series, l: pd.Series, c: pd.Series, rule: DailyRule = DailyRule(),
                   allow_long: np.ndarray | None = None, allow_short: np.ndarray | None = None) -> dict:
    """Bản khung ngày của RSI PK: theo EMA200 D, vào khi RSI hồi rồi cắt lại, dừng lỗ ATR, trailing ATR.

    Tín hiệu ở giá đóng cửa ngày t, khớp giá mở ngày t+1. Vị thế 1 lần vốn (không đòn bẩy), lãi lỗ tính theo %.
    allow_long/allow_short (tuỳ chọn): mảng bool theo ngày, bộ lọc đầu vào (ví dụ từ mô hình học máy); None = cho phép.
    """
    r = rsi(c, rule.rsi_period)
    e = ema(c, rule.ema_period)
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    atr = tr.rolling(rule.atr_period).mean()
    n = len(c)
    pos = np.zeros(n)  # vị thế giữ trong ngày i (sau khi khớp ở giá mở)
    ret = np.zeros(n)
    trades = []
    side, entry, stop, best, entry_date = 0, 0.0, 0.0, 0.0, None
    pending = 0
    cost = rule.cost_pct / 100
    for i in range(1, n):
        oi, hi, li, ci, prev_c = o.iloc[i], h.iloc[i], l.iloc[i], c.iloc[i], c.iloc[i - 1]
        day_ret = 0.0
        if pending and side == 0:
            side, entry, best, entry_date = pending, oi, oi, c.index[i]
            stop = entry - side * rule.sl_atr * atr.iloc[i - 1]
            day_ret -= cost
            ref = oi
        else:
            ref = prev_c
        pending = 0
        if side:
            hit = (side > 0 and li <= stop) or (side < 0 and hi >= stop)
            if hit:
                px = min(oi, stop) if side > 0 else max(oi, stop)
                day_ret += side * (px / ref - 1) - cost
                trades.append({"side": "mua" if side > 0 else "bán", "entry_date": entry_date.strftime("%Y-%m-%d"), "entry": round(entry, 2),
                               "exit_date": c.index[i].strftime("%Y-%m-%d"), "exit": round(px, 2), "pnl_pct": round(side * (px / entry - 1) * 100 - 2 * rule.cost_pct, 2)})
                pos[i] = side
                side = 0
            else:
                day_ret += side * (ci / ref - 1)
                pos[i] = side
                best = max(best, hi) if side > 0 else min(best, li)
                trail = best - side * rule.trail_atr * atr.iloc[i]
                if (side > 0 and trail > stop) or (side < 0 and trail < stop):
                    stop = trail
        ret[i] = day_ret
        if side == 0 and np.isfinite(e.iloc[i]) and np.isfinite(atr.iloc[i]):
            ok_l = allow_long is None or bool(allow_long[i])
            ok_s = allow_short is None or bool(allow_short[i])
            if ci > e.iloc[i] and r.iloc[i - 1] < rule.buy_level <= r.iloc[i] and ok_l:
                pending = 1
            elif not rule.long_only and ci < e.iloc[i] and r.iloc[i - 1] > rule.sell_level >= r.iloc[i] and ok_s:
                pending = -1
    daily = pd.DataFrame({"close": c, "gold_ret": c.pct_change().fillna(0.0), "pos": pos, "ret": ret}, index=c.index)
    daily["equity"] = (1 + daily["ret"]).cumprod()
    daily["gold_equity"] = (1 + daily["gold_ret"]).cumprod()
    return {"daily": daily, "trades": trades, "open_side": side}


def period_table(daily: pd.DataFrame, rule: str) -> list[dict]:
    g = daily.resample(rule)
    out = []
    for ts, d in g:
        if d.empty:
            continue
        out.append({
            "period": ts.strftime("%Y-%m-%d") if rule.startswith("W") else ts.strftime("%Y-%m"),
            "start": d.index[0].strftime("%Y-%m-%d"), "end": d.index[-1].strftime("%Y-%m-%d"),
            "open": round(float(d["close"].iloc[0] / (1 + d["gold_ret"].iloc[0])), 2), "close": round(float(d["close"].iloc[-1]), 2),
            "gold_pct": round(float(((1 + d["gold_ret"]).prod() - 1) * 100), 2),
            "strategy_pct": round(float(((1 + d["ret"]).prod() - 1) * 100), 2),
            "days_in_market": int((d["pos"] != 0).sum()), "days": int(len(d)),
        })
    return out


def summarise_daily(res: dict, start: str) -> dict:
    d = res["daily"][res["daily"].index >= start].copy()
    d["equity"] = (1 + d["ret"]).cumprod()
    d["gold_equity"] = (1 + d["gold_ret"]).cumprod()
    dd = d["equity"] / d["equity"].cummax() - 1
    gdd = d["gold_equity"] / d["gold_equity"].cummax() - 1
    years = max((d.index[-1] - d.index[0]).days / 365.25, 1e-9)
    tr = [t for t in res["trades"] if t["entry_date"] >= start]
    wins = [t for t in tr if t["pnl_pct"] > 0]
    sd = d["ret"].std()
    return {
        "start": d.index[0].strftime("%Y-%m-%d"), "end": d.index[-1].strftime("%Y-%m-%d"),
        "total_pct": round(float((d["equity"].iloc[-1] - 1) * 100), 2),
        "cagr_pct": round(float((d["equity"].iloc[-1] ** (1 / years) - 1) * 100), 2),
        "max_dd_pct": round(float(dd.min() * 100), 2),
        "gold_total_pct": round(float((d["gold_equity"].iloc[-1] - 1) * 100), 2),
        "gold_max_dd_pct": round(float(gdd.min() * 100), 2),
        "sharpe": round(float(d["ret"].mean() / sd * np.sqrt(252)), 2) if sd > 0 else None,
        "trades": len(tr), "win_rate_pct": round(len(wins) / len(tr) * 100, 1) if tr else None,
        "time_in_market_pct": round(float((d["pos"] != 0).mean() * 100), 1),
        "open_position": {1: "đang mua", -1: "đang bán", 0: "đứng ngoài"}[int(res["open_side"])],
        "equity": [[i.strftime("%Y-%m-%d"), round(float(a), 4), round(float(b), 4)] for i, a, b in zip(d.index, d["equity"], d["gold_equity"])][::2],
        "last_days": [{"date": i.strftime("%Y-%m-%d"), "close": round(float(r.close), 2), "gold_pct": round(float(r.gold_ret * 100), 2),
                       "pos": {1: "mua", -1: "bán", 0: "–"}[int(r.pos)], "strategy_pct": round(float(r.ret * 100), 2)}
                      for i, r in d.iloc[-30:][::-1].iterrows()],
        "weekly": period_table(d, "W-FRI")[-26:][::-1],
        "monthly": period_table(d, "ME")[::-1],
        "last_trades": tr[-12:][::-1],
        "trades_all": tr,
    }


def weekly_report(o: pd.Series, h: pd.Series, l: pd.Series, c: pd.Series, factors: dict[str, pd.Series], rule: str = "W-FRI", n: int = 8) -> list[dict]:
    """Báo cáo từng tuần (hoặc tháng): biên độ, ngày tốt/xấu nhất, RSI cuối kỳ, các yếu tố thay đổi ra sao."""
    r = rsi(c, 14)
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    atr = tr.rolling(14).mean()
    ret = c.pct_change()
    out = []
    groups = [(k, g) for k, g in c.groupby(pd.Grouper(freq=rule)) if len(g)]
    for k, g in groups[-n:][::-1]:
        idx = g.index
        prev = c[c.index < idx[0]]
        p0 = float(prev.iloc[-1]) if len(prev) else float(o.loc[idx[0]])
        dr = ret.loc[idx]
        fx = []
        for key, s in factors.items():
            s = to_daily(s)
            a, b = s.asof(idx[0] - pd.Timedelta(days=1)), s.asof(idx[-1])
            if np.isfinite(a) and np.isfinite(b) and a:
                is_rate = key in ("US10Y", "REAL10Y", "BREAKEVEN", "FEDFUNDS")
                fx.append({"key": key, "name": FACTOR_NOTES.get(key, {}).get("name", key),
                           "chg": round(float(b - a), 3) if is_rate else round(float((b / a - 1) * 100), 2), "unit": "điểm %" if is_rate else "%"})
        rng = float(h.loc[idx].max() - l.loc[idx].min())
        out.append({
            "period": k.strftime("%Y-%m-%d") if rule.startswith("W") else k.strftime("%Y-%m"),
            "start": idx[0].strftime("%Y-%m-%d"), "end": idx[-1].strftime("%Y-%m-%d"),
            "prev_close": round(p0, 2), "high": round(float(h.loc[idx].max()), 2), "low": round(float(l.loc[idx].min()), 2), "close": round(float(g.iloc[-1]), 2),
            "chg_pct": round((float(g.iloc[-1]) / p0 - 1) * 100, 2), "range": round(rng, 2),
            "range_vs_atr": round(rng / float(atr.loc[idx[-1]]), 2) if np.isfinite(atr.loc[idx[-1]]) else None,
            "best_day": {"date": dr.idxmax().strftime("%Y-%m-%d"), "pct": round(float(dr.max() * 100), 2)} if dr.notna().any() else None,
            "worst_day": {"date": dr.idxmin().strftime("%Y-%m-%d"), "pct": round(float(dr.min() * 100), 2)} if dr.notna().any() else None,
            "rsi_end": round(float(r.loc[idx[-1]]), 1), "factors": fx,
        })
    return out


def seasonality(c: pd.Series) -> dict:
    """Lợi nhuận theo tháng trong năm và theo thứ trong tuần."""
    m = c.resample("ME").last().pct_change().dropna()
    by_month = [{"month": i, "avg_pct": round(float(m[m.index.month == i].mean() * 100), 2),
                 "up_pct": round(float((m[m.index.month == i] > 0).mean() * 100), 1), "n": int((m.index.month == i).sum())} for i in range(1, 13)]
    d = c.pct_change().dropna()
    names = ["Thứ 2", "Thứ 3", "Thứ 4", "Thứ 5", "Thứ 6"]
    by_dow = [{"dow": names[i], "avg_pct": round(float(d[d.index.dayofweek == i].mean() * 100), 3),
               "up_pct": round(float((d[d.index.dayofweek == i] > 0).mean() * 100), 1)} for i in range(5)]
    grid = {}
    for ts, v in m.items():
        grid.setdefault(str(ts.year), {})[str(ts.month)] = round(float(v * 100), 2)
    return {"by_month": by_month, "by_dow": by_dow, "calendar": grid}
