"""Bot Arena cho XAUUSD nến ngày: mọi bot chạy trên cùng dữ liệu, cùng chi phí, cùng giai đoạn, xếp hạng theo tháng.

Cổng viết trước khi chạy (không đổi sau khi thấy kết quả):
- Bốn bot học máy (rsi_loc_ml, mo_hinh_ml, rsi_meta_tb, sharpe_net) chỉ được thay bot RSI của mình nếu lợi nhuận tháng hơn rsi_kw với
  p một phía < 0,05 (kiểm định cặp theo tháng) VÀ Sharpe cao hơn. Không qua cổng thì vẫn hiện trong Arena nhưng
  bot chính giữ nguyên.
- Tham số mọi bot là mặc định công bố (TradingView built-in hoặc bài gốc), không dò. Mô hình học máy dùng một cấu
  hình cố định, huấn luyện lại đầu mỗi năm chỉ bằng dữ liệu trước năm đó (walk-forward), bỏ 10 phiên đệm.

Bản chỉ báo của bot RSI (khai báo 20/12 trước khi chạy, tham số mặc định của tác giả, không dò):
- rsi_adx: chỉ vào khi ADX14 > 20 (Wilder 1978, có xu hướng đủ mạnh).
- rsi_golden: thêm lọc EMA50 trên EMA200 cho lệnh mua, dưới cho lệnh bán.
- rsi_st_exit: thoát khi Supertrend 10/3 đảo chiều thay cho dừng lỗ bám 3 ATR (giữ lệnh thắng lâu hơn).
- rsi_breakout: thêm điểm vào khi giá phá đỉnh/đáy 20 phiên theo chiều EMA200 (Donchian).
- rsi_macd: chỉ vào khi histogram MACD 12/26/9 đang tăng (mua) hoặc giảm (bán).
- rsi_vol: không vào khi ATR% cao hơn phân vị 80% của 252 phiên trước (tránh lúc biến động quá mạnh).
- bo_phieu: bỏ phiếu 4 bot (RSI, MA Cross, Supertrend, Donchian): 2 phiếu mua trở lên thì mua, 2 phiếu bán thì bán.
Cổng cho nhóm này: 7 bản thử cùng lúc nên ngưỡng p chia 7 (Bonferroni): p một phía < 0,05/7 so với rsi_kw và Sharpe cao hơn.

Khớp lệnh: tín hiệu ở giá đóng cửa ngày t, vào giá mở ngày t+1. Phí 0,03% mỗi chiều (gồm spread). Không đòn bẩy.
Giai đoạn xếp hạng: 2019-01 → hết dữ liệu (mô hình học máy cần các năm trước để học).

Phương pháp huấn luyện theo tác vụ trading (tự cài lại, cấu hình cố định):
- rsi_meta_tb: meta-labeling với nhãn ba rào (triple-barrier), M. López de Prado, "Advances in Financial Machine
  Learning" (2018), chương 3. Sự kiện = mọi lần RSI14 cắt 45 lên hoặc 55 xuống (không cần EMA, để có đủ mẫu);
  nhãn = lệnh theo chiều đó có lãi trước khi chạm dừng lỗ 1,5 ATR hay hết 10 phiên. Hồi quy logistic L2 mạnh vì ít mẫu.
  Lệnh RSI thật chỉ vào khi xác suất thắng > 0,5.
- sharpe_net: học thẳng mục tiêu Sharpe sau phí thay vì đoán hướng, theo Lim, Zohren, Roberts, "Enhancing Time Series
  Momentum Strategies Using Deep Neural Networks" (2019) và Zhang, Zohren, Roberts, "Deep Learning for Portfolio
  Optimization" (2020). Ở đây là bản tuyến tính: vị thế = tanh(w·x), cực đại Sharpe trừ phí đổi vị thế, phạt L2.

Nguồn ý tưởng bot (tự viết lại, không chép mã):
- MACD Strategy, Supertrend Strategy, Bollinger Bands Strategy, MA Cross: các chiến lược mẫu có sẵn của TradingView
  (mã Pine công khai trong thư viện built-in), dùng tham số mặc định.
- Donchian 20/10: luật Turtle (Richard Dennis, công bố rộng rãi).
- RSI(2) Connors: Larry Connors, "Short Term Trading Strategies That Work" (2008).
Kết quả: web/data/arena.json
"""

from __future__ import annotations

import json
import math
import sys
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from trading_channels.xauusd import daily as D  # noqa: E402
from trading_channels.xauusd.indicators import ema, rsi  # noqa: E402

OUT = ROOT / "web" / "data" / "arena.json"
COST = 0.03 / 100
START = "2019-01-01"
HORIZON = 10
ALPHA = 0.05


# ---------- dữ liệu ----------
def load():
    g = pd.read_csv(ROOT / "data/macro/XAUUSD_D.csv", parse_dates=["date"]).set_index("date").sort_index()
    g = g[g.index.dayofweek < 5]
    g = g[~g.index.duplicated(keep="last")]
    mac = {}
    for k in ("DXY", "US10Y", "REAL10Y", "BREAKEVEN", "VIX", "GVZ", "SPX", "SILVER", "OIL"):
        f = ROOT / f"data/macro/{k}.csv"
        if f.exists():
            m = pd.read_csv(f, parse_dates=["date"]).set_index("date").sort_index()
            mac[k] = m["close"].astype(float).groupby(level=0).last().reindex(g.index).ffill(limit=5)
    return g.astype(float), mac


# ---------- khớp lệnh chung cho bot theo vị thế ----------
def sim(q: pd.Series, o: pd.Series, c: pd.Series) -> pd.Series:
    """q[t]: vị thế quyết định ở giá đóng t (-1..1), có hiệu lực từ giá mở t+1."""
    q = q.fillna(0.0).clip(-1, 1)
    held_prev = q.shift(2).fillna(0.0)  # vị thế giữ qua đêm vào phiên i
    held_new = q.shift(1).fillna(0.0)   # vị thế sau khi khớp ở giá mở i
    gap = o / c.shift(1) - 1
    intra = c / o - 1
    r = held_prev * gap.fillna(0.0) + held_new * intra.fillna(0.0) - COST * (held_new - held_prev).abs()
    return r


def hold_state(enter_long, exit_long, enter_short=None, exit_short=None) -> pd.Series:
    n = len(enter_long)
    out = np.zeros(n)
    s = 0
    el, xl = enter_long.to_numpy(), exit_long.to_numpy()
    es = enter_short.to_numpy() if enter_short is not None else np.zeros(n, bool)
    xs = exit_short.to_numpy() if exit_short is not None else np.zeros(n, bool)
    for i in range(n):
        if s == 1 and xl[i]:
            s = 0
        elif s == -1 and xs[i]:
            s = 0
        if s == 0:
            if el[i]:
                s = 1
            elif es[i]:
                s = -1
        elif s == 1 and es[i]:
            s = -1
        elif s == -1 and el[i]:
            s = 1
        out[i] = s
    return pd.Series(out, index=enter_long.index)


def sma(x, n):
    return x.rolling(n).mean()


def atr_rma(h, l, c, n):
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def supertrend(h, l, c, n=10, mult=3.0):
    a = atr_rma(h, l, c, n).to_numpy()
    hl2 = ((h + l) / 2).to_numpy()
    cc = c.to_numpy()
    up = hl2 - mult * a
    dn = hl2 + mult * a
    trend = np.ones(len(cc))
    fu, fd = up.copy(), dn.copy()
    for i in range(1, len(cc)):
        if np.isnan(a[i]):
            continue
        fu[i] = max(up[i], fu[i - 1]) if (not np.isnan(fu[i - 1]) and cc[i - 1] > fu[i - 1]) else up[i]
        fd[i] = min(dn[i], fd[i - 1]) if (not np.isnan(fd[i - 1]) and cc[i - 1] < fd[i - 1]) else dn[i]
        if trend[i - 1] == -1 and cc[i] > fd[i - 1]:
            trend[i] = 1
        elif trend[i - 1] == 1 and cc[i] < fu[i - 1]:
            trend[i] = -1
        else:
            trend[i] = trend[i - 1]
    t = pd.Series(trend, index=c.index)
    t[np.isnan(a)] = 0
    return t


def cross_up(a, b):
    return (a > b) & (a.shift() <= b.shift())


def rsi_bot(o, h, l, c, rule=D.DailyRule(), allow_l=None, allow_s=None, extra_l=None, extra_s=None, flip_exit=None):
    """Bản mở rộng của luật RSI ngày: bộ lọc vào lệnh, điểm vào thêm, và kiểu thoát theo chỉ báo đảo chiều.

    Giống daily_backtest: tín hiệu ở giá đóng t, khớp giá mở t+1, dừng lỗ ban đầu sl_atr ATR.
    flip_exit: chuỗi xu hướng (+1/-1); nếu có thì thoát ở giá mở phiên sau khi xu hướng đảo, không dùng dừng lỗ bám.
    """
    r = rsi(c, rule.rsi_period)
    e = ema(c, rule.ema_period)
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    atr = tr.rolling(rule.atr_period).mean().to_numpy()
    ov, hv, lv, cv, rv, ev = o.to_numpy(), h.to_numpy(), l.to_numpy(), c.to_numpy(), r.to_numpy(), e.to_numpy()
    fx = flip_exit.to_numpy() if flip_exit is not None else None
    n = len(c)
    pos, ret = np.zeros(n), np.zeros(n)
    side, stop, best, pending, exit_next = 0, 0.0, 0.0, 0, False
    for i in range(1, n):
        day = 0.0
        ref = cv[i - 1]
        if exit_next and side:
            day += side * (ov[i] / ref - 1) - COST
            side, exit_next = 0, False
            ref = ov[i]
        if pending and side == 0:
            side, best = pending, ov[i]
            stop = ov[i] - side * rule.sl_atr * atr[i - 1]
            day -= COST
            ref = ov[i]
        pending = 0
        if side:
            hit = (side > 0 and lv[i] <= stop) or (side < 0 and hv[i] >= stop)
            if hit:
                px = min(ov[i], stop) if side > 0 else max(ov[i], stop)
                day += side * (px / ref - 1) - COST
                pos[i] = side
                side = 0
            else:
                day += side * (cv[i] / ref - 1)
                pos[i] = side
                if fx is not None:
                    if fx[i] == -side:
                        exit_next = True
                else:
                    best = max(best, hv[i]) if side > 0 else min(best, lv[i])
                    trail = best - side * rule.trail_atr * atr[i]
                    if (side > 0 and trail > stop) or (side < 0 and trail < stop):
                        stop = trail
        ret[i] = day
        if side == 0 and np.isfinite(ev[i]) and np.isfinite(atr[i]):
            okl = allow_l is None or bool(allow_l[i])
            oks = allow_s is None or bool(allow_s[i])
            buy = cv[i] > ev[i] and ((rv[i - 1] < rule.buy_level <= rv[i]) or (extra_l is not None and bool(extra_l[i])))
            sell = cv[i] < ev[i] and ((rv[i - 1] > rule.sell_level >= rv[i]) or (extra_s is not None and bool(extra_s[i])))
            if buy and okl:
                pending = 1
            elif sell and oks:
                pending = -1
    return pd.Series(ret, index=c.index), pd.Series(pos, index=c.index)


def adx(h, l, c, n=14):
    up, dn = h.diff(), -l.diff()
    pdm = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=c.index)
    ndm = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=c.index)
    a = atr_rma(h, l, c, n)
    pdi = 100 * pdm.ewm(alpha=1 / n, adjust=False, min_periods=n).mean() / a
    ndi = 100 * ndm.ewm(alpha=1 / n, adjust=False, min_periods=n).mean() / a
    dx = 100 * (pdi - ndi).abs() / (pdi + ndi).replace(0, np.nan)
    return dx.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def vote_series(g: pd.DataFrame) -> pd.Series:
    """Số phiếu (-4..4) ở giá đóng mỗi ngày của 4 bot: RSI ngày, MA Cross 50/200, Supertrend 10/3, Donchian 20/10.
    Mỗi bot góp vị thế nó quyết định ở giá đóng hôm đó (MA Cross chỉ mua nên 0 hoặc 1)."""
    o, h, l, c = g["open"], g["high"], g["low"], g["close"]
    base = D.daily_backtest(o, h, l, c, D.DailyRule())
    rsi_dec = base["daily"]["pos"].shift(-1).fillna(float(base["open_side"]))
    ma = (ema(c, 50) > ema(c, 200)).astype(float)
    st = supertrend(h, l, c)
    hh, ll = h.rolling(20).max().shift(), l.rolling(20).min().shift()
    hx, lx = h.rolling(10).max().shift(), l.rolling(10).min().shift()
    dc = hold_state(c > hh, c < lx, c < ll, c > hx)
    return rsi_dec + ma + st + dc


# ---------- đặc trưng cho mô hình ----------
def features(g: pd.DataFrame, mac: dict) -> pd.DataFrame:
    o, h, l, c = g["open"], g["high"], g["low"], g["close"]
    X = pd.DataFrame(index=g.index)
    for n in (1, 5, 20, 60):
        X[f"ret{n}"] = c.pct_change(n)
    r14 = rsi(c, 14)
    X["rsi14"] = r14
    X["rsi14_chg5"] = r14.diff(5)
    X["rsi2"] = rsi(c, 2)
    X["rsi_cat_len_45"] = ((r14.shift() < 45) & (r14 >= 45)).astype(float)
    X["rsi_cat_xuong_55"] = ((r14.shift() > 55) & (r14 <= 55)).astype(float)
    X["dist_ema50"] = c / ema(c, 50) - 1
    X["dist_ema200"] = c / ema(c, 200) - 1
    X["vol20"] = c.pct_change().rolling(20).std()
    X["vol_ratio"] = X["vol20"] / c.pct_change().rolling(120).std()
    X["atr_pct"] = atr_rma(h, l, c, 14) / c
    m20, s20 = sma(c, 20), c.rolling(20).std()
    X["bb_pctb"] = (c - (m20 - 2 * s20)) / (4 * s20)
    macd = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    X["macd_hist"] = (macd - macd.ewm(span=9, adjust=False).mean()) / c
    X["dow"] = g.index.dayofweek.astype(float)
    for k, s in mac.items():
        if k in ("US10Y", "REAL10Y", "BREAKEVEN"):
            X[f"{k}_chg20"] = s.diff(20)
        else:
            X[f"{k}_ret20"] = s.pct_change(20)
        if k in ("VIX", "GVZ"):
            X[f"{k}_lvl"] = s
    return X


def walk_forward_prob(X: pd.DataFrame, c: pd.Series) -> tuple[pd.Series, dict]:
    fwd = c.shift(-HORIZON) / c - 1
    y = (fwd > 0).astype(float).where(fwd.notna())
    p = pd.Series(np.nan, index=X.index)
    years = sorted(set(X.index[X.index >= START].year))
    yearly = []
    for yr in years:
        test = (X.index.year == yr)
        first = np.argmax(test)
        tr_end = first - HORIZON  # bỏ 10 phiên đệm để nhãn không chạm năm kiểm tra
        tr = np.zeros(len(X), bool)
        tr[:max(tr_end, 0)] = True
        tr &= y.notna().to_numpy() & (X.index >= "2011-01-01")
        m = HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=200, l2_regularization=1.0,
                                           min_samples_leaf=40, random_state=0)
        m.fit(X[tr], y[tr])
        p[test] = m.predict_proba(X[test])[:, 1]
        ok = test & y.notna().to_numpy()
        if ok.sum() > 30:
            yt, pt = y[ok], p[ok]
            yearly.append({"year": int(yr), "auc": round(float(roc_auc_score(yt, pt)), 3),
                           "hit": round(float(((pt > 0.5) == (yt > 0.5)).mean()) * 100, 1), "base_up": round(float(yt.mean()) * 100, 1)})
    ok = p.notna() & y.notna()
    meta = {"auc": round(float(roc_auc_score(y[ok], p[ok])), 3), "hit_pct": round(float(((p[ok] > 0.5) == (y[ok] > 0.5)).mean()) * 100, 1),
            "base_up_pct": round(float(y[ok].mean()) * 100, 1), "n": int(ok.sum()), "yearly": yearly,
            "n_features": int(X.shape[1]), "features": list(X.columns)}
    return p, meta


def tb_events(g: pd.DataFrame, X: pd.DataFrame) -> pd.DataFrame:
    """Sự kiện RSI và nhãn ba rào cho meta-labeling."""
    o, h, l, c = g["open"], g["high"], g["low"], g["close"]
    r14 = rsi(c, 14)
    a = atr_rma(h, l, c, 14)
    up = (r14.shift() < 45) & (r14 >= 45)
    dn = (r14.shift() > 55) & (r14 <= 55)
    rows = []
    idx = c.index
    hv, lv, cv, ov, av = h.to_numpy(), l.to_numpy(), c.to_numpy(), o.to_numpy(), a.to_numpy()
    for i in np.where((up | dn).to_numpy())[0]:
        if i + 1 >= len(c) or np.isnan(av[i]):
            continue
        side = 1 if up.iloc[i] else -1
        entry = ov[i + 1]
        stop = entry - side * 1.5 * av[i]
        end = min(i + HORIZON, len(c) - 1)
        lab = None
        for j in range(i + 1, end + 1):
            if (side > 0 and lv[j] <= stop) or (side < 0 and hv[j] >= stop):
                lab = 0.0
                break
        if lab is None:
            if i + HORIZON >= len(c):
                lab = np.nan
            else:
                lab = 1.0 if side * (cv[end] / entry - 1) > 2 * COST else 0.0
        rows.append({"date": idx[i], "i": i, "side": side, "y": lab, "t_end": idx[end]})
    ev = pd.DataFrame(rows).set_index("date")
    F = X.loc[ev.index].copy()
    F = F.mul(ev["side"], axis=0)  # đặc trưng có hướng: dương = thuận chiều lệnh
    F["side"] = ev["side"]
    F["dow"] = X.loc[ev.index, "dow"]
    return ev, F


def logit_fit(Xs, y, l2=5.0, iters=200):
    Xb = np.c_[np.ones(len(Xs)), Xs]
    w = np.zeros(Xb.shape[1])
    reg = np.eye(Xb.shape[1]) * l2
    reg[0, 0] = 0.0
    for _ in range(iters):
        pp = 1 / (1 + np.exp(-np.clip(Xb @ w, -30, 30)))
        gr = Xb.T @ (pp - y) + reg @ w
        H = (Xb * (pp * (1 - pp))[:, None]).T @ Xb + reg
        st = np.linalg.solve(H, gr)
        w -= st
        if np.abs(st).max() < 1e-8:
            break
    return w


def meta_prob(g, X):
    ev, F = tb_events(g, X)
    p = pd.Series(np.nan, index=ev.index)
    log = []
    for yr in sorted(set(ev.index[ev.index >= START].year)):
        te = ev.index.year == yr
        cut = pd.Timestamp(f"{yr}-01-01")
        tr = (ev["t_end"] < cut).to_numpy() & ev["y"].notna().to_numpy() & (ev.index >= "2011-01-01")
        Ft = F[tr]
        mu, sd = Ft.mean(), Ft.std().replace(0, 1)
        Z = ((F - mu) / sd).fillna(0.0).to_numpy()
        w = logit_fit(Z[tr], ev["y"].to_numpy()[tr])
        p[te] = 1 / (1 + np.exp(-(np.c_[np.ones(te.sum()), Z[te]] @ w)))
        log.append({"year": int(yr), "n_train": int(tr.sum()), "n_test": int(te.sum())})
    ok = p.notna() & ev["y"].notna()
    y = ev["y"][ok]
    meta = {"n_events": int(len(ev)), "win_base_pct": round(float(y.mean()) * 100, 1),
            "auc": round(float(roc_auc_score(y, p[ok])), 3) if y.nunique() > 1 else None,
            "win_taken_pct": round(float(y[p[ok] > 0.5].mean()) * 100, 1) if (p[ok] > 0.5).any() else None,
            "taken_pct": round(float((p[ok] > 0.5).mean()) * 100, 1), "yearly": log}
    # chuyển về mảng theo ngày cho bộ lọc
    al = np.ones(len(g), bool)
    as_ = np.ones(len(g), bool)
    for d, row in ev.iterrows():
        if np.isnan(p.get(d, np.nan)):
            continue
        if row["side"] > 0:
            al[row["i"]] = p[d] > 0.5
        else:
            as_[row["i"]] = p[d] > 0.5
    return al, as_, meta


def sharpe_net(X: pd.DataFrame, o: pd.Series, c: pd.Series, epochs=400, lr=0.02, l2=1e-3):
    """Vị thế tanh(w·x) học thẳng Sharpe sau phí, huấn luyện lại đầu mỗi năm (walk-forward)."""
    r_next = (c.shift(-2) / c.shift(-1) - 1)  # vị thế quyết định ở t, giữ từ phiên t+1; xấp xỉ bằng giá đóng
    pos = pd.Series(np.nan, index=X.index)
    log = []
    for yr in sorted(set(X.index[X.index >= START].year)):
        te = X.index.year == yr
        first = np.argmax(te)
        tr = np.zeros(len(X), bool)
        tr[:max(first - 2, 0)] = True
        tr &= (X.index >= "2011-01-01") & r_next.notna().to_numpy()
        Xt = X[tr]
        mu, sd = Xt.mean(), Xt.std().replace(0, 1)
        Z = ((X - mu) / sd).clip(-5, 5).fillna(0.0).to_numpy()
        Zt, rt = Z[tr], r_next.to_numpy()[tr]
        n, k = Zt.shape
        w, b = np.zeros(k), 0.0
        mw, vw, mb, vb = np.zeros(k), np.zeros(k), 0.0, 0.0
        rng = np.random.default_rng(0)
        w = rng.normal(0, 0.01, k)
        for ep in range(1, epochs + 1):
            s = Zt @ w + b
            pp = np.tanh(s)
            R = pp * rt
            m, v = R.mean(), R.var() + 1e-12
            dR = (1 / n) / np.sqrt(v) - m * (R - m) / (n * v ** 1.5)
            dp = -dR * rt  # cực tiểu -Sharpe
            dd = np.diff(pp)
            sg = np.sign(dd)
            dturn = np.zeros(n)
            dturn[1:] += sg
            dturn[:-1] -= sg
            dp += COST * 252 ** 0.5 / np.sqrt(v) * dturn / n  # phí đổi vị thế, cùng thang với Sharpe ngày
            ds = dp * (1 - pp ** 2)
            gw = Zt.T @ ds + 2 * l2 * w
            gb = ds.sum()
            mw = 0.9 * mw + 0.1 * gw
            vw = 0.999 * vw + 0.001 * gw ** 2
            mb = 0.9 * mb + 0.1 * gb
            vb = 0.999 * vb + 0.001 * gb ** 2
            w -= lr * (mw / (1 - 0.9 ** ep)) / (np.sqrt(vw / (1 - 0.999 ** ep)) + 1e-8)
            b -= lr * (mb / (1 - 0.9 ** ep)) / (np.sqrt(vb / (1 - 0.999 ** ep)) + 1e-8)
        pt = np.tanh(Zt @ w + b) * rt
        pos[te] = np.tanh(Z[te] @ w + b)
        log.append({"year": int(yr), "train_sharpe": round(float(pt.mean() / pt.std() * 252 ** 0.5), 2),
                    "avg_pos": round(float(pos[te].mean()), 2)})
    return pos.fillna(0.0), {"yearly": log}


# ---------- thống kê ----------
def stats(r: pd.Series) -> dict:
    eq = (1 + r).cumprod()
    yrs = max((r.index[-1] - r.index[0]).days / 365.25, 1e-9)
    sd = r.std()
    m = (1 + r).groupby(r.index.to_period("M")).prod() - 1
    return {"total_pct": round((float(eq.iloc[-1]) - 1) * 100, 1), "cagr_pct": round((float(eq.iloc[-1]) ** (1 / yrs) - 1) * 100, 1),
            "max_dd_pct": round(float((eq / eq.cummax() - 1).min()) * 100, 1),
            "sharpe": round(float(r.mean() / sd * math.sqrt(252)), 2) if sd > 0 else None,
            "month_avg_pct": round(float(m.mean()) * 100, 2), "month_pos_pct": round(float((m > 0).mean()) * 100, 0),
            "month_best_pct": round(float(m.max()) * 100, 1), "month_worst_pct": round(float(m.min()) * 100, 1),
            "in_market_pct": None}


def paired(a: pd.Series, b: pd.Series) -> dict:
    ma = (1 + a).groupby(a.index.to_period("M")).prod() - 1
    mb = (1 + b).groupby(b.index.to_period("M")).prod() - 1
    d = (ma - mb).dropna()
    n = len(d)
    if n < 6 or d.std() == 0:
        return {"n": n, "p": None}
    t = float(d.mean() / (d.std(ddof=1) / math.sqrt(n)))
    return {"n": n, "mean_diff_pct": round(float(d.mean()) * 100, 2), "p": round(0.5 * math.erfc(t / math.sqrt(2)), 4)}


BOTS = {
    "giu_vang": {"name": "Giữ vàng", "group": "mốc", "src": "Mua và giữ, mốc để so"},
    "rsi_kw": {"name": "trading_rsi (RSI theo ngày)", "group": "của mình", "src": "Luật RSI PK bản ngày của repo"},
    "rsi_loc_ml": {"name": "trading_rsi + bộ lọc học máy", "group": "của mình", "src": "Tín hiệu RSI, mô hình học máy quyết định vào hay bỏ"},
    "mo_hinh_ml": {"name": "Mô hình học máy (RSI là đặc trưng)", "group": "của mình", "src": "Gradient boosting, RSI là một nhóm đặc trưng đầu vào"},
    "rsi_meta_tb": {"name": "trading_rsi + meta-label ba rào", "group": "của mình", "src": "López de Prado (2018): nhãn ba rào, mô hình phụ lọc tín hiệu RSI"},
    "sharpe_net": {"name": "Mô hình học thẳng Sharpe", "group": "của mình", "src": "Lim, Zohren, Roberts (2019): vị thế học bằng mục tiêu Sharpe sau phí"},
    "rsi_adx": {"name": "RSI + ADX > 20", "group": "chỉ báo", "src": "Chỉ vào khi ADX14 trên 20 (Wilder 1978)"},
    "rsi_golden": {"name": "RSI + EMA50 trên EMA200", "group": "chỉ báo", "src": "Thêm lọc giao cắt EMA50/EMA200"},
    "rsi_st_exit": {"name": "RSI, thoát theo Supertrend", "group": "chỉ báo", "src": "Thoát khi Supertrend 10/3 đảo chiều, giữ lệnh thắng lâu hơn"},
    "rsi_breakout": {"name": "RSI + phá đỉnh 20 phiên", "group": "chỉ báo", "src": "Thêm điểm vào Donchian 20 theo chiều EMA200"},
    "rsi_macd": {"name": "RSI + MACD xác nhận", "group": "chỉ báo", "src": "Chỉ vào khi histogram MACD 12/26/9 đi cùng chiều"},
    "rsi_vol": {"name": "RSI + lọc biến động", "group": "chỉ báo", "src": "Không vào khi ATR% trên phân vị 80% của 252 phiên"},
    "bo_phieu": {"name": "Bỏ phiếu 4 bot", "group": "chỉ báo", "src": "RSI, MA Cross, Supertrend, Donchian: 2 phiếu cùng chiều thì vào"},
    "ma_cross": {"name": "MA Cross 50/200", "group": "TradingView", "src": "Chiến lược mẫu MA Cross của TradingView, chỉ mua"},
    "macd": {"name": "MACD Strategy 12/26/9", "group": "TradingView", "src": "Chiến lược mẫu MACD Strategy của TradingView"},
    "supertrend": {"name": "Supertrend 10/3", "group": "TradingView", "src": "Chiến lược mẫu Supertrend Strategy của TradingView"},
    "bollinger": {"name": "Bollinger Bands 20/2", "group": "TradingView", "src": "Chiến lược mẫu Bollinger Bands Strategy của TradingView"},
    "donchian": {"name": "Donchian 20/10 (Turtle)", "group": "kinh điển", "src": "Luật Turtle: phá đỉnh 20 phiên, thoát đáy 10 phiên"},
    "rsi2": {"name": "RSI(2) Connors", "group": "kinh điển", "src": "Larry Connors: RSI2 dưới 10 trên SMA200, thoát khi vượt SMA5"},
}


def main():
    g, mac = load()
    o, h, l, c = g["open"], g["high"], g["low"], g["close"]
    R, Q = {}, {}

    R["giu_vang"] = c.pct_change().fillna(0.0)
    base = D.daily_backtest(o, h, l, c, D.DailyRule())
    R["rsi_kw"], Q["rsi_kw"] = base["daily"]["ret"], base["daily"]["pos"]

    X = features(g, mac)
    p, ml_meta = walk_forward_prob(X, c)
    pv = p.to_numpy()
    allow_l = np.where(np.isnan(pv), True, pv > 0.5)
    allow_s = np.where(np.isnan(pv), True, pv < 0.5)
    filt = D.daily_backtest(o, h, l, c, D.DailyRule(), allow_long=allow_l, allow_short=allow_s)
    R["rsi_loc_ml"], Q["rsi_loc_ml"] = filt["daily"]["ret"], filt["daily"]["pos"]
    qm = pd.Series(np.where(p > 0.55, 1.0, np.where(p < 0.45, -1.0, 0.0)), index=c.index).where(p.notna(), 0.0)
    R["mo_hinh_ml"], Q["mo_hinh_ml"] = sim(qm, o, c), qm

    al, as_, meta_tb = meta_prob(g, X)
    mt = D.daily_backtest(o, h, l, c, D.DailyRule(), allow_long=al, allow_short=as_)
    R["rsi_meta_tb"], Q["rsi_meta_tb"] = mt["daily"]["ret"], mt["daily"]["pos"]
    qs, sn_meta = sharpe_net(X, o, c)
    R["sharpe_net"], Q["sharpe_net"] = sim(qs, o, c), qs

    e50, e200 = ema(c, 50), ema(c, 200)
    q = (e50 > e200).astype(float)
    R["ma_cross"], Q["ma_cross"] = sim(q, o, c), q
    macd = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    sig = macd.ewm(span=9, adjust=False).mean()
    q = hold_state(cross_up(macd, sig), pd.Series(False, index=c.index), cross_up(sig, macd), pd.Series(False, index=c.index))
    R["macd"], Q["macd"] = sim(q, o, c), q
    q = supertrend(h, l, c)
    R["supertrend"], Q["supertrend"] = sim(q, o, c), q
    m20, s20 = sma(c, 20), c.rolling(20).std()
    lo, hi = m20 - 2 * s20, m20 + 2 * s20
    q = hold_state(cross_up(c, lo), pd.Series(False, index=c.index), cross_up(hi, c), pd.Series(False, index=c.index))
    R["bollinger"], Q["bollinger"] = sim(q, o, c), q
    hh, ll = h.rolling(20).max().shift(), l.rolling(20).min().shift()
    hx, lx = h.rolling(10).max().shift(), l.rolling(10).min().shift()
    q = hold_state(c > hh, c < lx, c < ll, c > hx)
    R["donchian"], Q["donchian"] = sim(q, o, c), q
    r2 = rsi(c, 2)
    q = hold_state((r2 < 10) & (c > sma(c, 200)), c > sma(c, 5))
    R["rsi2"], Q["rsi2"] = sim(q, o, c), q
    Q["giu_vang"] = pd.Series(1.0, index=c.index)

    # ---- bản chỉ báo của bot RSI ----
    ax = adx(h, l, c).to_numpy()
    R["rsi_adx"], Q["rsi_adx"] = rsi_bot(o, h, l, c, allow_l=ax > 20, allow_s=ax > 20)
    gx = (e50 > e200).to_numpy()
    R["rsi_golden"], Q["rsi_golden"] = rsi_bot(o, h, l, c, allow_l=gx, allow_s=~gx)
    R["rsi_st_exit"], Q["rsi_st_exit"] = rsi_bot(o, h, l, c, flip_exit=supertrend(h, l, c))
    R["rsi_breakout"], Q["rsi_breakout"] = rsi_bot(o, h, l, c, extra_l=(c > hh).to_numpy(), extra_s=(c < ll).to_numpy())
    hist = macd - sig
    R["rsi_macd"], Q["rsi_macd"] = rsi_bot(o, h, l, c, allow_l=(hist > hist.shift()).to_numpy(), allow_s=(hist < hist.shift()).to_numpy())
    atrp = atr_rma(h, l, c, 14) / c
    calm = (atrp <= atrp.shift().rolling(252, min_periods=120).quantile(0.8)).to_numpy()
    R["rsi_vol"], Q["rsi_vol"] = rsi_bot(o, h, l, c, allow_l=calm, allow_s=calm)
    votes = vote_series(g)
    qv = pd.Series(np.where(votes >= 2, 1.0, np.where(votes <= -2, -1.0, 0.0)), index=c.index)
    R["bo_phieu"], Q["bo_phieu"] = sim(qv, o, c), qv

    df = pd.DataFrame(R)
    df = df[df.index >= START]
    keys = list(BOTS)
    S = {}
    for k in keys:
        S[k] = stats(df[k])
        S[k]["in_market_pct"] = round(float((Q[k].reindex(df.index) != 0).mean()) * 100, 0)

    M = (1 + df).groupby(df.index.to_period("M")).prod() - 1
    ranks = M.rank(axis=1, ascending=False, method="min")
    for k in keys:
        S[k]["month_wins"] = int((ranks[k] == 1).sum())
        S[k]["mean_rank"] = round(float(ranks[k].mean()), 2)
        S[k]["beat_hold_months_pct"] = round(float((M[k] > M["giu_vang"]).mean()) * 100, 0) if k != "giu_vang" else None
    Y = (1 + df).groupby(df.index.year).prod() - 1

    gates = {}
    for k in ("rsi_loc_ml", "mo_hinh_ml", "rsi_meta_tb", "sharpe_net"):
        t = paired(df[k], df["rsi_kw"])
        passed = bool(t["p"] is not None and t["p"] < ALPHA and (S[k]["sharpe"] or -9) > (S["rsi_kw"]["sharpe"] or -9))
        gates[k] = {"vs": "rsi_kw", **t, "sharpe": S[k]["sharpe"], "sharpe_base": S["rsi_kw"]["sharpe"], "passed": passed,
                    "vs_hold": paired(df[k], df["giu_vang"])}
    IND = ["rsi_adx", "rsi_golden", "rsi_st_exit", "rsi_breakout", "rsi_macd", "rsi_vol", "bo_phieu"]
    alpha_ind = ALPHA / len(IND)
    for k in IND:
        t = paired(df[k], df["rsi_kw"])
        passed = bool(t["p"] is not None and t["p"] < alpha_ind and (S[k]["sharpe"] or -9) > (S["rsi_kw"]["sharpe"] or -9))
        gates[k] = {"vs": "rsi_kw", **t, "sharpe": S[k]["sharpe"], "sharpe_base": S["rsi_kw"]["sharpe"], "passed": passed,
                    "alpha": round(alpha_ind, 4), "group": "chỉ báo", "vs_hold": paired(df[k], df["giu_vang"])}
    # kiểm tra thêm trên 2011–2018 (giai đoạn trước Arena, vàng đi ngang và giảm), không đổi cổng
    full = pd.DataFrame(R)
    old = full[(full.index >= "2011-01-01") & (full.index < START)]
    ind_old = {k: {**{kk: v for kk, v in stats(old[k]).items() if kk in ("total_pct", "max_dd_pct", "sharpe")},
                   "p_vs_rsi": paired(old[k], old["rsi_kw"]).get("p")} for k in IND + ["rsi_kw", "giu_vang"]}
    best = max(keys, key=lambda k: (S[k]["sharpe"] or -9))
    order = sorted(keys, key=lambda k: S[k]["mean_rank"])
    eq = (1 + df).cumprod()
    wk = eq.resample("W-FRI").last()
    out = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "period": [str(df.index[0].date()), str(df.index[-1].date())], "months": int(len(M)),
        "cost_pct_side": COST * 100, "bots": {k: {**BOTS[k], **S[k]} for k in keys}, "order": order, "best_sharpe": best,
        "gates": gates, "alpha": ALPHA, "ind": IND, "ind_old": ind_old, "ind_old_period": ["2011-01", "2018-12"], "ml": ml_meta, "meta_tb": meta_tb, "sharpe_net": sn_meta, "horizon": HORIZON,
        "yearly": [{"year": int(y), **{k: round(float(Y.loc[y, k]) * 100, 1) for k in keys}} for y in Y.index],
        "monthly": [{"month": str(m), **{k: round(float(M.loc[m, k]) * 100, 2) for k in keys}} for m in M.index],
        "equity": {"dates": [d.strftime("%Y-%m-%d") for d in wk.index], **{k: [round(float(v), 4) for v in wk[k]] for k in keys}},
        "data": "XAUUSD nến ngày OANDA (Hugging Face bunqi/OANDA_XAUUSD_Gold); yếu tố vĩ mô từ data/macro",
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(f"{'bot':<12}{'tong':>8}{'dd':>7}{'shp':>6}{'m_avg':>7}{'m+':>5}{'win':>5}{'rank':>6}{'>hold':>6}")
    for k in order:
        s = S[k]
        print(f"{k:<12}{s['total_pct']:>8}{s['max_dd_pct']:>7}{s['sharpe']:>6}{s['month_avg_pct']:>7}{s['month_pos_pct']:>5}{s['month_wins']:>5}{s['mean_rank']:>6}{str(s['beat_hold_months_pct']):>6}")
    print("ML:", {k: v for k, v in ml_meta.items() if k not in ("features",)})
    print("meta_tb:", meta_tb)
    print("sharpe_net:", sn_meta)
    print("gates:", json.dumps(gates, ensure_ascii=False))


if __name__ == "__main__":
    main()
