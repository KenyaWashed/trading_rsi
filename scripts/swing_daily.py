"""Lướt sóng MT5 theo ngày, vốn 20 USD, đòn bẩy 1:200: quét mã mỗi tối, chỉ báo mã khi đủ chắc, và chạy tài khoản demo mô phỏng.

Đây là mô phỏng trên web, không đặt lệnh thật, không đăng nhập sàn nào. Quy tắc viết trước khi chạy (22/12), không chỉnh theo kết quả:
- Mã (bản 2, cùng ngày, theo yêu cầu mới của Duy: ngưỡng 70%, quét nhiều mã mỗi ngày): 12 cặp ngoại hối, vàng, bạc, dầu WTI và
  Brent, 6 chỉ số (Mỹ, Đức, Anh, Nhật), BTC, ETH, 7 cổ phiếu Mỹ. Nến ngày Yahoo, 10 năm. Chỉ có mã còn giao dịch hôm nay.
- Mô hình: mỗi mã một gradient boosting nhỏ, đặc trưng từ chỉ báo (RSI14, RSI2, lợi nhuận 1/5/20 phiên, khoảng cách EMA20/50/200,
  ATR, vị trí trong kênh Donchian 20, Supertrend 10/3, phiếu xu hướng, thứ trong tuần). Dự đoán phiên sau đóng cửa cao hơn hay thấp hơn.
  Walk-forward: học lại mỗi năm trên dữ liệu trước năm đó, chấm 2019 tới nay. Độ tự tin = max(p, 1 - p).
- "T+?": bot tự chọn ? là số phiên cần nhìn lùi để gom đủ 30 lần tự tin từ 80% trở lên (ngoài mẫu) của mã đó.
  Mỗi tối bot chọn 1 mã tự tin nhất trong các mã mở cửa phiên tới. Vì chọn mã tốt nhất trong nhiều mã dễ trúng do may, cả quy trình
  chọn được walk-forward từ đầu tới cuối và so với hai mốc: đoán luôn tăng trên chính mã được chọn, và chọn ngẫu nhiên một mã.
  Cổng hệ thống: trên các ngày mã được chọn có độ tự tin từ 70%, tỷ lệ đúng từ 70%, cận dưới Wilson 95% từ 65%, và năm nào có từ
  20 lần chọn cũng đúng từ 60%, và lệnh mô phỏng trên những phiên đó phải lãi trung bình (đúng chiều nhiều mà lỗ là dữ liệu lệch). Mã chỉ được báo để vào lệnh khi cổng hệ thống qua, tối nay độ tự tin từ 70%, 30 lần tự tin gần nhất
  của mã đó đúng từ 70%, và phiên tới không có CPI, NFP, FOMC. Không hạ ngưỡng để có tín hiệu.
- Kế hoạch lệnh: vào trong khung 01:00–02:00 UTC (08:00–09:00 giờ Việt Nam), sau giờ nghỉ và giãn spread đầu ngày, xa tin Mỹ; dừng lỗ
  1 ATR14 ngày, chốt lời 1,5 ATR, đóng trước 20:30 UTC nếu chưa chạm. Backtest xấp xỉ bằng giá mở, cao, thấp, đóng của phiên sau;
  ngày chạm cả dừng lỗ lẫn chốt lời tính là lỗ. Phí: spread + trượt giá mỗi chiều (độ trễ 20–200 ms ở khung ngày quy ra trượt giá
  này), dừng lỗ trượt gấp đôi. Ngày có tin lớn: đứng ngoài.
- Vốn 20 USD, 1:200, lot nhỏ nhất 0,01, mức gọi ký quỹ 60%, dừng lỗ tài khoản ở 0% (trang tài khoản Standard của Exness, 12/2026).
Kết quả: web/data/swing_daily.json; nhật ký demo chạy tới: data/swing/paper_log.csv
"""

from __future__ import annotations

import argparse
import json
import math
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web" / "data" / "swing_daily.json"
LOG = ROOT / "data" / "swing" / "paper_log.csv"
EVENTS = ROOT / "data" / "events" / "us_events.csv"
CAPITAL, LEVERAGE, MIN_LOT = 20.0, 200, 0.01
MARGIN_CALL, STOP_OUT = 0.60, 0.0
CONF, NEED, HIT = 0.70, 30, 0.70
GATE_LB, GATE_YEAR, GATE_YEAR_MIN = 0.65, 0.60, 20
SL_ATR, TP_ATR = 1.0, 1.5
START_OOS = 2019

# name: yahoo, nhóm, hợp đồng 1 lot (None = chưa kiểm trên sàn), cách tính giá ("usd" hoặc "base_usd"), chi phí mỗi chiều theo % giá
# (nửa spread + trượt giá), giao dịch cả cuối tuần. Hợp đồng chỉ ghi cho mã đã chắc (ngoại hối 100.000, vàng 100 oz, bạc 5.000 oz).
SYMS = {
    "XAUUSD": ("GC=F", "Kim loại", 100, "usd", 0.008, False),
    "XAGUSD": ("SI=F", "Kim loại", 5000, "usd", 0.04, False),
    "USOIL": ("CL=F", "Năng lượng", None, "usd", 0.03, False),
    "UKOIL": ("BZ=F", "Năng lượng", None, "usd", 0.03, False),
    "EURUSD": ("EURUSD=X", "Ngoại hối", 100000, "usd", 0.007, False),
    "GBPUSD": ("GBPUSD=X", "Ngoại hối", 100000, "usd", 0.008, False),
    "AUDUSD": ("AUDUSD=X", "Ngoại hối", 100000, "usd", 0.01, False),
    "NZDUSD": ("NZDUSD=X", "Ngoại hối", 100000, "usd", 0.012, False),
    "USDJPY": ("JPY=X", "Ngoại hối", 100000, "base_usd", 0.008, False),
    "USDCAD": ("CAD=X", "Ngoại hối", 100000, "base_usd", 0.01, False),
    "USDCHF": ("CHF=X", "Ngoại hối", 100000, "base_usd", 0.01, False),
    "EURJPY": ("EURJPY=X", "Ngoại hối", None, "usd", 0.012, False),
    "GBPJPY": ("GBPJPY=X", "Ngoại hối", None, "usd", 0.015, False),
    "EURGBP": ("EURGBP=X", "Ngoại hối", None, "usd", 0.012, False),
    "AUDJPY": ("AUDJPY=X", "Ngoại hối", None, "usd", 0.015, False),
    "EURCHF": ("EURCHF=X", "Ngoại hối", None, "usd", 0.012, False),
    "US30": ("^DJI", "Chỉ số", None, "usd", 0.01, False),
    "US500": ("^GSPC", "Chỉ số", None, "usd", 0.01, False),
    "USTEC": ("^NDX", "Chỉ số", None, "usd", 0.01, False),
    "DE30": ("^GDAXI", "Chỉ số", None, "usd", 0.015, False),
    "UK100": ("^FTSE", "Chỉ số", None, "usd", 0.015, False),
    "JP225": ("^N225", "Chỉ số", None, "usd", 0.02, False),
    "BTCUSD": ("BTC-USD", "Tiền số", None, "usd", 0.05, True),
    "ETHUSD": ("ETH-USD", "Tiền số", None, "usd", 0.07, True),
    "AAPL": ("AAPL", "Cổ phiếu Mỹ", None, "usd", 0.05, False),
    "MSFT": ("MSFT", "Cổ phiếu Mỹ", None, "usd", 0.05, False),
    "NVDA": ("NVDA", "Cổ phiếu Mỹ", None, "usd", 0.05, False),
    "AMZN": ("AMZN", "Cổ phiếu Mỹ", None, "usd", 0.05, False),
    "META": ("META", "Cổ phiếu Mỹ", None, "usd", 0.05, False),
    "GOOGL": ("GOOGL", "Cổ phiếu Mỹ", None, "usd", 0.05, False),
    "TSLA": ("TSLA", "Cổ phiếu Mỹ", None, "usd", 0.05, False),
}


def usd_per_unit(sym: str, price: float, lot: float = MIN_LOT) -> float:
    """USD lời lỗ khi giá đi 1 đơn vị, với lot cho trước."""
    _, _, contract, q, *_ = SYMS[sym]
    return contract * lot if q == "usd" else contract * lot / price


def margin_usd(sym: str, price: float, lot: float = MIN_LOT) -> float:
    _, _, contract, q, *_ = SYMS[sym]
    notional = contract * lot * price if q == "usd" else contract * lot
    return notional / LEVERAGE


def fetch(ticker: str, client) -> pd.DataFrame:
    r = client.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}", params={"range": "10y", "interval": "1d"})
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    df = pd.DataFrame({k: q[k] for k in ("open", "high", "low", "close")}, index=pd.to_datetime(res["timestamp"], unit="s").normalize())
    df = df.dropna()
    df = df[(df > 0).all(axis=1)]
    return df[~df.index.duplicated(keep="last")]


def synthetic() -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(3)
    out = {}
    for s in SYMS:
        idx = pd.date_range("2016-01-01", "2026-12-21", freq="D" if SYMS[s][5] else "B")
        base = {"XAUUSD": 1200, "XAGUSD": 15, "USDJPY": 110, "BTCUSD": 5000}.get(s, 1.1)
        c = base * np.exp(np.cumsum(rng.normal(0.0002, 0.01, len(idx))))
        o = np.r_[c[0], c[:-1]] * (1 + rng.normal(0, 0.001, len(idx)))
        h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.005, len(idx))))
        lo = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.005, len(idx))))
        out[s] = pd.DataFrame({"open": o, "high": h, "low": lo, "close": c}, index=idx)
    return out


def rsi(c: pd.Series, n: int) -> pd.Series:
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def atr(df: pd.DataFrame, n: int) -> pd.Series:
    pc = df["close"].shift()
    tr = pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def supertrend_dir(df: pd.DataFrame, n: int = 10, m: float = 3.0) -> pd.Series:
    a = atr(df, n).to_numpy()
    hl2 = ((df["high"] + df["low"]) / 2).to_numpy()
    c = df["close"].to_numpy()
    up, dn = hl2 - m * a, hl2 + m * a
    d = np.ones(len(c))
    fu, fd = up.copy(), dn.copy()
    for i in range(1, len(c)):
        fu[i] = max(up[i], fu[i - 1]) if c[i - 1] > fu[i - 1] else up[i]
        fd[i] = min(dn[i], fd[i - 1]) if c[i - 1] < fd[i - 1] else dn[i]
        d[i] = 1 if c[i] > fd[i - 1] else (-1 if c[i] < fu[i - 1] else d[i - 1])
    return pd.Series(d, index=df.index)


def load_events() -> pd.DataFrame:
    ev = pd.read_csv(EVENTS, comment="#", parse_dates=["date"])
    ny = ZoneInfo("America/New_York")
    rows = []
    for _, r in ev.iterrows():
        hh, mm = (14, 0) if r["event"] == "fomc" else (8, 30)
        t = datetime(r["date"].year, r["date"].month, r["date"].day, hh, mm, tzinfo=ny).astimezone(timezone.utc)
        rows.append({"event": r["event"], "date": r["date"].normalize(), "utc": t})
    return pd.DataFrame(rows)


# Chỉ dùng đặc trưng tính từ giá đóng cửa. Lần chạy đầu (22/12) dùng thêm cao, thấp (vị trí trong nến, Donchian, Supertrend) và
# ngoại hối đúng chiều tới 80% nhưng lệnh mô phỏng vẫn lỗ: nến ngày ngoại hối của Yahoo chốt giá đóng và khoảng cao thấp ở hai mốc
# giờ khác nhau, nên cao thấp lộ trước giá phiên sau. Cao thấp giờ chỉ dùng để đặt dừng lỗ theo ATR.
FEATS = ["r1", "r5", "r20", "rsi14", "rsi2", "d20", "d50", "d200", "vol20", "trend", "vote", "dow", "ev_next"]


def features(df: pd.DataFrame, ev_days: set) -> pd.DataFrame:
    c = df["close"]
    f = pd.DataFrame(index=df.index)
    for k in (1, 5, 20):
        f[f"r{k}"] = c.pct_change(k)
    f["rsi14"], f["rsi2"] = rsi(c, 14), rsi(c, 2)
    e20, e50, e200 = (c.ewm(span=k, adjust=False).mean() for k in (20, 50, 200))
    f["d20"], f["d50"], f["d200"] = c / e20 - 1, c / e50 - 1, c / e200 - 1
    a = atr(df, 14)
    f["atr"] = a
    f["atrp"] = a / c
    f["vol20"] = c.pct_change().rolling(20).std()
    f["pos"] = (c - df["low"]) / (df["high"] - df["low"]).replace(0, np.nan)
    hi, lo = df["high"].rolling(20).max(), df["low"].rolling(20).min()
    f["don"] = (c - lo) / (hi - lo).replace(0, np.nan)
    f["st"] = supertrend_dir(df)
    f["trend"] = np.where(e50 > e200, 1.0, -1.0)
    f["vote"] = np.sign(f["rsi14"] - 50).fillna(0) + f["trend"] + np.sign(f["r20"]).fillna(0) + np.sign(f["d20"]).fillna(0)
    f["dow"] = df.index.dayofweek.astype(float)
    nxt = pd.Series(df.index, index=df.index).shift(-1)
    f["next_date"] = nxt
    f["ev_next"] = nxt.isin(ev_days).astype(float)
    f["y"] = (c.shift(-1) > c).astype(float).where(c.shift(-1).notna())
    for k in ("open", "high", "low", "close"):
        f[f"n_{k}"] = df[k].shift(-1)
    f["close"] = c
    return f.dropna(subset=["d200", "rsi14", "atr"])


def gbm() -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=50, l2_regularization=1.0, random_state=0)


def sim_trade(sym: str, side: int, row) -> float:
    """Lợi nhuận % của một phiên, vào giá mở phiên sau, dừng lỗ 1 ATR, chốt lời 1,5 ATR, còn lại đóng cuối phiên."""
    cost = SYMS[sym][4] / 100
    o, h, lo, c, a = row["n_open"], row["n_high"], row["n_low"], row["n_close"], row["atr"]
    entry = o * (1 + side * cost)
    sl, tp = entry - side * SL_ATR * a, entry + side * TP_ATR * a
    hit_sl = lo <= sl if side > 0 else h >= sl
    hit_tp = h >= tp if side > 0 else lo <= tp
    if hit_sl:
        exit_ = sl * (1 - side * 2 * cost)
    elif hit_tp:
        exit_ = tp * (1 - side * cost)
    else:
        exit_ = c * (1 - side * cost)
    return side * (exit_ / entry - 1) * 100


def wilson_lb(k: int, n: int, z: float = 1.96) -> float | None:
    if n == 0:
        return None
    p = k / n
    d = 1 + z * z / n
    return (p + z * z / (2 * n) - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / d


def next_session(last: pd.Timestamp, crypto: bool) -> pd.Timestamp:
    d = last + timedelta(days=1)
    while not crypto and d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def update_log(rows_today: list[dict], data: dict[str, pd.DataFrame]) -> pd.DataFrame:
    cols = ["signal_date", "trade_date", "sym", "dir", "p_up", "conf", "passed", "ref", "atr", "actual_up", "correct", "pnl_usd"]
    log = pd.read_csv(LOG, dtype={"signal_date": str, "trade_date": str}) if LOG.exists() else pd.DataFrame(columns=cols)
    for i, r in log.iterrows():
        if pd.notna(r.get("correct")) and r.get("correct") != "":
            continue
        df = data.get(r["sym"])
        td = pd.Timestamp(r["trade_date"])
        if df is None or td not in df.index:
            continue
        bar = df.loc[td]
        prev = df["close"][df.index < td]
        if prev.empty:
            continue
        up = float(bar["close"] > prev.iloc[-1])
        log.at[i, "actual_up"] = up
        log.at[i, "correct"] = float((up == 1.0) == (r["dir"] == "buy"))
        if str(r["passed"]) in ("True", "1", "1.0"):
            row = {"n_open": bar["open"], "n_high": bar["high"], "n_low": bar["low"], "n_close": bar["close"], "atr": float(r["atr"])}
            pct = sim_trade(r["sym"], 1 if r["dir"] == "buy" else -1, row)
            spec = SYMS[r["sym"]][2]
            log.at[i, "pnl_usd"] = round(pct / 100 * bar["open"] * usd_per_unit(r["sym"], bar["open"]), 2) if spec else ""
    new = pd.DataFrame(rows_today, columns=cols)
    log = pd.concat([log, new], ignore_index=True).drop_duplicates(["signal_date", "sym"], keep="first")
    return log[cols]


def dec(price: float) -> int:
    return 5 if price < 10 else (3 if price < 1000 else 2)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--synthetic", action="store_true")
    a = ap.parse_args()
    if a.synthetic:
        data = synthetic()
    else:
        import httpx
        data = {}
        with httpx.Client(timeout=60, headers={"User-Agent": "Mozilla/5.0 (trading-web data job)"}) as cl:
            for s, spec in SYMS.items():
                try:
                    d = fetch(spec[0], cl)
                    if len(d) > 800:
                        data[s] = d
                except Exception as e:  # noqa: BLE001
                    print("Lỗi tải", s, e)
                time.sleep(0.3)
    print("Mã có dữ liệu:", len(data), "/", len(SYMS))
    evs = load_events()
    ev_days = set(evs["date"])
    now = datetime.now(timezone.utc)

    per, oos, today_rows, sizing, frames = {}, [], [], {}, {}
    for s, df in data.items():
        f = features(df, ev_days)
        frames[s] = f
        lab = f[f["y"].notna()]
        preds = []
        for y in range(START_OOS, f.index[-1].year + 1):
            tr = lab[lab.index < pd.Timestamp(f"{y}-01-01") - pd.Timedelta(days=3)]
            te = lab[(lab.index >= f"{y}-01-01") & (lab.index < f"{y + 1}-01-01")]
            if len(tr) < 500 or te.empty:
                continue
            m = gbm().fit(tr[FEATS], tr["y"].astype(int))
            preds.append(pd.Series(m.predict_proba(te[FEATS])[:, 1], index=te.index))
        if not preds:
            continue
        p = pd.concat(preds)
        o = lab.loc[p.index].copy()
        o["p"] = p
        o["conf"] = np.maximum(p, 1 - p)
        o["side"] = np.where(p >= 0.5, 1, -1)
        o["ok"] = ((o["side"] > 0) == (o["y"] > 0)).astype(int)
        o["ret"] = [sim_trade(s, int(sd), r) for sd, (_, r) in zip(o["side"], o.iterrows())]
        o["sym"] = s
        oos.append(o[["sym", "p", "conf", "side", "ok", "y", "ret", "ev_next"]])
        cf = o[(o["conf"] >= CONF) & (o["ev_next"] == 0)]
        last = cf.tail(NEED)
        q_days = int(len(o.loc[last.index[0]:])) if len(last) == NEED else 0
        last_hit = float(last["ok"].mean()) if len(last) == NEED else None
        full = gbm().fit(lab[FEATS], lab["y"].astype(int))
        row_t = f.iloc[-1]
        p_t = float(full.predict_proba(f[FEATS].iloc[[-1]])[:, 1][0])
        conf_t = max(p_t, 1 - p_t)
        T = f.index[-1]
        nd = next_session(T, SYMS[s][5])
        ev_nd = [e.event for e in evs[evs["date"] == nd].itertuples()]
        price, a_t = float(row_t["close"]), float(row_t["atr"])
        side = "buy" if p_t >= 0.5 else "sell"
        if SYMS[s][2]:
            upu, mg = usd_per_unit(s, price), margin_usd(s, price)
            sizing[s] = {"price": round(price, dec(price)), "atr": round(a_t, dec(price)), "usd_per_atr_001": round(a_t * upu, 2),
                         "risk_pct_sl": round(SL_ATR * a_t * upu / CAPITAL * 100), "margin_001": round(mg, 2), "fits": bool(mg < CAPITAL),
                         "move_to_margin_call": round((CAPITAL - MARGIN_CALL * mg) / upu, dec(price)),
                         "move_to_wipe": round((CAPITAL - STOP_OUT * mg) / upu, dec(price)), "wipe_in_atr": round(CAPITAL / upu / a_t, 2)}
        per[s] = {"group": SYMS[s][1], "oos_days": int(len(o)), "acc_all": round(float(o["ok"].mean()) * 100, 1), "always_up": round(float(o["y"].mean()) * 100, 1),
                  "n_conf": int(len(cf)), "conf_hit": round(float(cf["ok"].mean()) * 100, 1) if len(cf) else None,
                  "q_days": q_days, "last30_hit": round(last_hit * 100, 1) if last_hit is not None else None,
                  "today": {"date": str(T.date()), "next_session": str(nd.date()), "p_up": round(p_t, 3), "conf": round(conf_t, 3), "side": side,
                            "news_next": ev_nd, "price": round(price, dec(price)), "atr": round(a_t, dec(price)),
                            "sym_ok": bool(conf_t >= CONF and last_hit is not None and last_hit >= HIT and not ev_nd)}}
        print("Mã", s, per[s]["acc_all"], per[s]["always_up"], per[s]["n_conf"], per[s]["conf_hit"], "hôm nay", side, round(conf_t, 3), flush=True)

    # Walk-forward cả quy trình chọn mã: mỗi ngày lấy mã tự tin nhất (bỏ mã có tin lớn phiên tới).
    O = pd.concat(oos).reset_index().rename(columns={"index": "date"})
    O.columns = ["date"] + list(O.columns[1:])
    cand = O[O["ev_next"] == 0]
    pick = cand.loc[cand.groupby("date")["conf"].idxmax()].set_index("date").sort_index()
    rnd = cand.groupby("date")["ok"].mean()
    rnd_ret = cand.groupby("date")["ret"].mean()
    qual = pick[pick["conf"] >= CONF]
    up_base = float(((qual["y"] > 0)).mean()) if len(qual) else None
    n_q, k_q = int(len(qual)), int(qual["ok"].sum())
    hit_q = k_q / n_q if n_q else None
    lb_q = wilson_lb(k_q, n_q)
    years = []
    for y, g in pick.groupby(pick.index.year):
        gq = g[g["conf"] >= CONF]
        years.append({"year": int(y), "days": int(len(g)), "picks70": int(len(gq)), "hit70": round(float(gq["ok"].mean()) * 100, 1) if len(gq) else None,
                      "hit_all": round(float(g["ok"].mean()) * 100, 1), "random": round(float(rnd.loc[g.index].mean()) * 100, 1),
                      "ret70": round(float(gq["ret"].sum()), 1) if len(gq) else 0.0})
    year_ok = all(y["hit70"] >= GATE_YEAR * 100 for y in years if y["picks70"] >= GATE_YEAR_MIN and y["hit70"] is not None)
    # Kiểm tra chéo: đoán đúng chiều từ 70% thì lệnh mô phỏng phải lãi; nếu đúng nhiều mà vẫn lỗ là dấu hiệu dữ liệu lệch giờ.
    consistent = bool(n_q == 0 or hit_q < HIT or qual["ret"].mean() > 0)
    system_pass = bool(hit_q is not None and hit_q >= HIT and lb_q is not None and lb_q >= GATE_LB and year_ok and n_q >= 100 and consistent)
    edges = [0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 1.01]
    buckets = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        g = O[(O["conf"] >= lo) & (O["conf"] < hi)]
        buckets.append({"from": lo, "to": min(hi, 1.0), "n": int(len(g)), "hit": round(float(g["ok"].mean()) * 100, 1) if len(g) else None})
    picked_syms = qual["sym"].value_counts().head(8).to_dict() if n_q else {}
    system = {"days": int(len(pick)), "pick_hit_all": round(float(pick["ok"].mean()) * 100, 1), "random_hit": round(float(rnd.mean()) * 100, 1),
              "random_ret_mean": round(float(rnd_ret.mean()), 3), "n70": n_q, "pct_days70": round(n_q / len(pick) * 100, 1) if len(pick) else 0,
              "hit70": round(hit_q * 100, 1) if hit_q is not None else None, "wilson_lb70": round(lb_q * 100, 1) if lb_q is not None else None,
              "always_up70": round(up_base * 100, 1) if up_base is not None else None, "random70": round(float(rnd.loc[qual.index].mean()) * 100, 1) if n_q else None,
              "ret70_mean": round(float(qual["ret"].mean()), 3) if n_q else None, "ret70_sum": round(float(qual["ret"].sum()), 1) if n_q else None,
              "years": years, "year_ok": bool(year_ok), "consistent": consistent, "passed": system_pass, "picked_syms": {k: int(v) for k, v in picked_syms.items()}}
    print("Hệ thống", json.dumps({k: v for k, v in system.items() if k != "years"}, ensure_ascii=False))
    for y in years:
        print("Năm", y)

    # Tối nay: mã tự tin nhất trong các mã mở cửa phiên tới, không có tin lớn.
    latest = max(v["today"]["date"] for v in per.values())
    open_now = {s: v for s, v in per.items() if v["today"]["date"] >= str((pd.Timestamp(latest) - pd.Timedelta(days=3)).date()) and not v["today"]["news_next"]}
    ranked = sorted(open_now.items(), key=lambda kv: -kv[1]["today"]["conf"])
    top = []
    for s, v in ranked[:5]:
        t = v["today"]
        top.append({"sym": s, "group": v["group"], "side": t["side"], "conf": t["conf"], "last30_hit": v["last30_hit"], "next_session": t["next_session"],
                    "sym_ok": t["sym_ok"]})
    plan = None
    if ranked:
        s, v = ranked[0]
        t = v["today"]
        if system_pass and t["sym_ok"]:
            price, a_t = t["price"], t["atr"]
            sg = 1 if t["side"] == "buy" else -1
            plan = {"sym": s, "side": t["side"], "next_session": t["next_session"], "entry_window_utc": "01:00–02:00", "entry_window_vn": "08:00–09:00",
                    "ref": price, "max_entry_gap": round(0.3 * a_t, dec(price)), "sl": round(price - sg * SL_ATR * a_t, dec(price)),
                    "tp": round(price + sg * TP_ATR * a_t, dec(price)), "close_by_utc": "20:30", "close_by_vn": "03:30 sáng hôm sau", "lot": MIN_LOT}
            if s in sizing:
                upu = usd_per_unit(s, price)
                plan.update({"risk_usd": round(SL_ATR * a_t * upu, 2), "wipe_price": round(price - sg * CAPITAL / upu, dec(price)),
                             "margin_usd": sizing[s]["margin_001"]})
    for s, v in per.items():
        t = v["today"]
        today_rows.append({"signal_date": t["date"], "trade_date": t["next_session"], "sym": s, "dir": t["side"], "p_up": t["p_up"], "conf": t["conf"],
                           "passed": bool(plan is not None and plan["sym"] == s), "ref": t["price"], "atr": t["atr"]})

    paper = pd.DataFrame()
    if not a.synthetic:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        paper = update_log(today_rows, data)
        paper.to_csv(LOG, index=False)
    fwd = {"start": None, "calls": 0, "hit": None, "top_calls": 0, "top_hit": None, "passed_trades": 0, "equity_usd": CAPITAL, "recent": []}
    if len(paper):
        pp = paper.copy()
        pp["correct"] = pd.to_numeric(pp["correct"], errors="coerce")
        pp["conf"] = pd.to_numeric(pp["conf"], errors="coerce")
        done = pp[pp["correct"].notna()]
        tops = done.loc[done.groupby("signal_date")["conf"].idxmax()] if len(done) else done
        fwd = {"start": str(pp["signal_date"].min()), "calls": int(len(done)), "hit": round(float(done["correct"].mean()) * 100, 1) if len(done) else None,
               "top_calls": int(len(tops)), "top_hit": round(float(tops["correct"].mean()) * 100, 1) if len(tops) else None,
               "passed_trades": int(pp["passed"].astype(str).isin(["True", "1", "1.0"]).sum()),
               "equity_usd": round(CAPITAL + float(pd.to_numeric(pp["pnl_usd"], errors="coerce").fillna(0).sum()), 2),
               "recent": pp.sort_values(["signal_date", "conf"], ascending=[False, False]).groupby("signal_date").head(3).head(30).fillna("").to_dict("records")}

    up_ev = evs[(evs["utc"] >= now - timedelta(hours=6)) & (evs["utc"] <= now + timedelta(days=21))]
    vn = ZoneInfo("Asia/Ho_Chi_Minh")
    news = [{"event": e.event, "utc": e.utc.strftime("%Y-%m-%d %H:%M"), "vn": e.utc.astimezone(vn).strftime("%d/%m %H:%M"),
             "block_vn": f"{(e.utc - timedelta(minutes=30)).astimezone(vn):%H:%M}–{(e.utc + timedelta(minutes=90)).astimezone(vn):%H:%M}"} for e in up_ev.itertuples()]
    out = {"generated_at": now.strftime("%Y-%m-%d %H:%M UTC"), "synthetic": a.synthetic, "n_symbols": len(per),
           "setup": {"capital": CAPITAL, "leverage": LEVERAGE, "min_lot": MIN_LOT, "margin_call_pct": MARGIN_CALL * 100, "stop_out_pct": STOP_OUT * 100,
                     "conf": CONF, "need": NEED, "hit": HIT, "gate_lb": GATE_LB, "gate_year": GATE_YEAR, "sl_atr": SL_ATR, "tp_atr": TP_ATR, "oos_from": START_OOS},
           "system": system, "per": per, "buckets": buckets, "sizing": sizing, "top": top, "plan": plan, "forward": fwd, "news": news}
    print("Tối nay:", json.dumps(top[:3], ensure_ascii=False), "kế hoạch:", plan)
    for b in buckets:
        print("Nhóm tự tin", b)
    if not a.synthetic:
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
