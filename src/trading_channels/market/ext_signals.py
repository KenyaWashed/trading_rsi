"""Tín hiệu học từ hai dự án mở, viết lại trên dữ liệu của repo này và kiểm chứng ngoài mẫu.

Nguồn ý tưởng (chỉ học cách làm, không chép mã):
- HKUDS/AI-Trader (service/server/market_intel.py): điểm xu hướng của một mã (giá so với MA20,
  MA60, lợi nhuận 5 và 20 phiên, MA5 > MA10 > MA20, gần hỗ trợ hay kháng cự) và phiếu "chế độ vĩ mô"
  (BTC 7 ngày, QQQ 20 phiên, QQQ so với nhóm phòng thủ, sức mạnh tài sản trú ẩn). Repo chưa có
  tệp LICENSE nên ở đây chỉ dùng lại ý tưởng và ngưỡng, có ghi nguồn.
- fasiondog/hikyuu (Apache-2.0): SG_Flex (EMA5 cắt đường EMA10 của chính nó), ST_Saftyloss
  (dừng lỗ "vùng an toàn" của Elder, n1=10, n2=3, p=2) và MF_ICIRWeight (gán trọng số yếu tố theo
  IC trung bình chia độ lệch chuẩn IC, xếp hạng cổ phiếu theo điểm tổng hợp).

Mọi tín hiệu tính ở giá đóng cửa phiên t và chỉ có hiệu lực từ phiên t+1, nên không nhìn trước.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

START = "2021-01-01"


# ---------------- AI-Trader: điểm xu hướng một mã ----------------
def trend_score(close: pd.Series) -> pd.DataFrame:
    c = close.astype(float)
    ma5, ma10, ma20, ma60 = (c.rolling(n).mean() for n in (5, 10, 20, 60))
    r5 = (c / c.shift(5) - 1) * 100
    r20 = (c / c.shift(20) - 1) * 100
    lo20, hi20 = c.rolling(20).min(), c.rolling(20).max()
    s = pd.Series(0.0, index=c.index)
    s += np.where(c > ma20, 1.0, -1.0)
    s += np.where(c > ma60, 1.0, np.where(ma60.notna(), -1.0, 0.0))
    s += np.where(r5 > 2, 1.0, np.where(r5 < -2, -1.0, 0.0))
    s += np.where(r20 > 5, 1.0, np.where(r20 < -5, -1.0, 0.0))
    s += np.where((ma5 > ma10) & (ma10 > ma20), 1.0, np.where((ma5 < ma10) & (ma10 < ma20), -1.0, 0.0))
    s += np.where((hi20 / c - 1) * 100 < 3, -0.5, 0.0)
    s += np.where((c / lo20 - 1) * 100 < 3, 0.5, 0.0)
    s[ma60.isna()] = np.nan
    label = pd.Series(np.select([s >= 3, s >= 1, s <= -3], ["mua", "giu", "ban"], "theo_doi"), index=c.index)
    label[s.isna()] = None
    return pd.DataFrame({"score": s, "label": label, "ma20": ma20, "ma60": ma60, "r5": r5, "r20": r20,
                         "support": lo20, "resistance": hi20})


# ---------------- AI-Trader: phiếu chế độ vĩ mô ----------------
def macro_regime(btc: pd.Series, growth: pd.Series, defensive: pd.Series, gold: pd.Series, dollar: pd.Series) -> pd.DataFrame:
    """BTC đo 7 ngày lịch; các chuỗi còn lại 20 phiên. Thiếu nhóm XLP và UUP nên dùng XLV và DXY."""
    df = pd.concat({"btc": btc, "g": growth, "d": defensive, "au": gold, "usd": dollar}, axis=1).sort_index().ffill()
    df = df[df["g"].notna()]
    btc_d = btc.astype(float).sort_index()
    b7 = (btc_d / btc_d.reindex(btc_d.index - pd.Timedelta(days=7), method="ffill").to_numpy() - 1) * 100
    df["btc7"] = b7.reindex(df.index, method="ffill")
    for k in ("g", "d", "au", "usd"):
        df[k + "20"] = (df[k] / df[k].shift(20) - 1) * 100
    v = pd.DataFrame(index=df.index)
    v["BTC 7 ngày"] = np.select([df["btc7"] >= 4, df["btc7"] <= -4], [1, -1], 0)
    v["QQQ 20 phiên"] = np.select([df["g20"] >= 3, df["g20"] <= -3], [1, -1], 0)
    spread = df["g20"] - df["d20"]
    v["QQQ so với nhóm phòng thủ"] = np.select([spread >= 2, spread <= -2], [1, -1], 0)
    haven = np.maximum(df["au20"], df["usd20"])
    v["Tài sản trú ẩn (vàng, đô la)"] = np.select([haven >= 3, haven <= 0], [-1, 1], 0)
    bull, defn = (v == 1).sum(axis=1), (v == -1).sum(axis=1)
    verdict = pd.Series(np.select([bull >= defn + 2, defn >= bull + 2], ["ua_rui_ro", "phong_thu"], "trung_tinh"), index=v.index)
    v[df[["btc7", "g20", "d20", "au20", "usd20"]].isna().any(axis=1)] = np.nan
    verdict[v.isna().any(axis=1)] = None
    vals = pd.DataFrame({"BTC 7 ngày": df["btc7"], "QQQ 20 phiên": df["g20"], "QQQ so với nhóm phòng thủ": spread,
                         "Tài sản trú ẩn (vàng, đô la)": haven})
    return pd.concat({"vote": v, "value": vals}, axis=1).assign(verdict=verdict)


# ---------------- hikyuu: SG_Flex và ST_Saftyloss ----------------
def flex_signal(close: pd.Series, fast: int = 5, slow: int = 10) -> pd.Series:
    """1 khi EMA5 nằm trên đường EMA10 của chính nó (sau lần cắt lên gần nhất), 0 khi ở dưới."""
    f = close.ewm(span=fast, adjust=False).mean()
    s = f.ewm(span=slow, adjust=False).mean()
    return (f > s).astype(float)


def safety_stop(close: pd.Series, n1: int = 10, n2: int = 3, p: float = 2.0) -> pd.Series:
    """Vùng an toàn của Elder như hikyuu SAFTYLOSS: mỗi phiên j lấy giá đóng cửa trừ p lần mức giảm
    trung bình (chỉ tính các phiên giảm) trong n1-1 phiên, rồi lấy giá trị cao nhất của n2 phiên gần nhất."""
    c = close.astype(float)
    drop = (c.shift(1) - c).clip(lower=0)
    is_drop = (c.shift(1) > c).astype(float)
    s, n = drop.rolling(n1 - 1).sum(), is_drop.rolling(n1 - 1).sum()
    line = c - p * (s / n.replace(0, np.nan))
    line = line.fillna(c)
    return line.rolling(n2).max()


def flex_with_stop(close: pd.Series) -> pd.Series:
    """Vào theo SG_Flex, ra khi tín hiệu tắt hoặc giá đóng cửa thủng mức dừng an toàn; mức dừng chỉ đi lên."""
    sig, stop_line = flex_signal(close), safety_stop(close)
    pos, out, stop = 0.0, [], np.nan
    prev_sig = 0.0
    for c, g, st in zip(close.to_numpy(), sig.to_numpy(), stop_line.to_numpy()):
        if pos == 0 and g == 1 and prev_sig == 0:
            pos, stop = 1.0, st
        elif pos == 1:
            stop = max(stop, st) if np.isfinite(st) else stop
            if g == 0 or (np.isfinite(stop) and c < stop):
                pos = 0.0
        prev_sig = g
        out.append(pos)
    return pd.Series(out, index=close.index)


# ---------------- kiểm chứng một chuỗi ----------------
def run_position(close: pd.Series, pos: pd.Series, buy_cost: float, sell_cost: float, start: str = START) -> dict:
    """pos[t] quyết định ở giá đóng cửa t, nắm giữ từ t tới t+1. Phí tính khi pos đổi."""
    c = close.astype(float)
    p = pos.reindex(c.index).fillna(0.0)
    r = c.pct_change().fillna(0.0)
    held = p.shift(1).fillna(0.0)
    dp = p.diff().fillna(p)
    cost = dp.clip(lower=0) * buy_cost + (-dp).clip(lower=0) * sell_cost
    net = held * r - cost
    net, held, dp = net[net.index >= start], held[held.index >= start], dp[dp.index >= start]
    nav = (1 + net).cumprod()
    years = max((nav.index[-1] - nav.index[0]).days / 365.25, 1e-9)
    dd = float((nav / nav.cummax() - 1).min() * 100)
    return {
        "total_pct": round(float((nav.iloc[-1] - 1) * 100), 1),
        "cagr_pct": round(float((nav.iloc[-1] ** (1 / years) - 1) * 100), 1),
        "max_dd_pct": round(dd, 1),
        "trades": int((dp > 0).sum()),
        "time_in_pct": round(float(held.mean() * 100), 0),
        "nav_monthly": [[d.strftime("%Y-%m"), round(float(v), 4)] for d, v in nav.resample("ME").last().items()],
    }


def forward_by_label(close: pd.Series, label: pd.Series, h: int = 20, start: str = START) -> list[dict]:
    """Lợi nhuận trung bình h phiên sau mỗi nhãn, so với mọi ngày (các cửa sổ chồng nhau)."""
    c = close.astype(float)
    fwd = (c.shift(-h) / c - 1) * 100
    df = pd.DataFrame({"fwd": fwd, "lab": label.reindex(c.index)}).dropna()
    df = df[df.index >= start]
    out = [{"label": "moi_ngay", "n": len(df), "avg": round(float(df["fwd"].mean()), 2), "win": round(float((df["fwd"] > 0).mean() * 100), 1)}]
    for lab, g in df.groupby("lab"):
        out.append({"label": lab, "n": len(g), "avg": round(float(g["fwd"].mean()), 2), "win": round(float((g["fwd"] > 0).mean() * 100), 1)})
    return out


# ---------------- hikyuu: MF_ICIRWeight cho rổ cổ phiếu VN ----------------
def stock_factors(d: pd.DataFrame) -> pd.DataFrame:
    c = d["close"].astype(float)
    ret = c.pct_change()
    value = c * d["volume"].astype(float)
    return pd.DataFrame({
        "Động lượng 20 phiên": c / c.shift(20) - 1,
        "Động lượng 60 phiên": c / c.shift(60) - 1,
        "RSI14": d["rsi14"] if "rsi14" in d else np.nan,
        "Cách SMA200": c / c.rolling(200).mean() - 1,
        "Biến động 20 phiên (ngược)": -ret.rolling(20).std(),
        "Thanh khoản 5 so với 20 phiên": value.rolling(5).mean() / value.rolling(20).mean() - 1,
    })


def icir_rank(data: dict[str, pd.DataFrame], h: int = 20, ir_n: int = 120) -> dict:
    """IC ngày t = tương quan hạng (Spearman) giữa yếu tố ngày t và lợi nhuận t→t+h trên cả rổ.
    IC chỉ biết sau h phiên nên dùng IC trễ h+1 phiên. ICIR = TB(IC, ir_n) / ĐLC(IC, ir_n).
    Điểm mã = Σ z(yếu tố) × ICIR / Σ|ICIR|, z tính chéo trong rổ mỗi ngày."""
    fac = {s: stock_factors(d) for s, d in data.items()}
    names = list(next(iter(fac.values())).columns)
    close = pd.DataFrame({s: d["close"].astype(float) for s, d in data.items()}).sort_index().ffill(limit=3)
    fwd = close.shift(-h) / close - 1
    rank_fwd = fwd.rank(axis=1)
    icir, zs, ics = {}, {}, {}
    for f in names:
        panel = pd.DataFrame({s: fac[s][f] for s in data}).reindex(close.index)
        ic = panel.rank(axis=1).corrwith(rank_fwd, axis=1).where(panel.notna().sum(axis=1) >= 8)
        ics[f] = ic
        known = ic.shift(h + 1)
        icir[f] = known.rolling(ir_n, min_periods=ir_n // 2).mean() / known.rolling(ir_n, min_periods=ir_n // 2).std()
        zs[f] = panel.sub(panel.mean(axis=1), axis=0).div(panel.std(axis=1), axis=0).clip(-3, 3)
    w = pd.DataFrame(icir)
    score = sum(zs[f].mul(w[f], axis=0).fillna(0) for f in names)
    score = score.div(w.abs().sum(axis=1), axis=0)
    score = score.where(pd.DataFrame({s: sum(zs[f][s].notna().astype(int) for f in names) for s in data}) >= 4)
    return {"score": score, "weights": w, "ic": pd.DataFrame(ics), "close": close}


def topn_backtest(close: pd.DataFrame, score: pd.DataFrame, n: int = 3, buy_cost: float = 0.0015,
                  sell_cost: float = 0.0025, start: str = "2021-07-01") -> dict:
    """Mỗi đầu tháng mua đều n mã điểm cao nhất ở giá đóng cửa phiên cuối tháng trước, giữ cả tháng."""
    ret = close.pct_change().fillna(0.0)
    month_end = close.groupby(close.index.to_period("M")).tail(1).index
    w = pd.DataFrame(0.0, index=close.index, columns=close.columns)
    cur = pd.Series(0.0, index=close.columns)
    turnover = pd.Series(0.0, index=close.index)
    for d in close.index:
        if d in month_end and d >= pd.Timestamp(start) - pd.Timedelta(days=31):
            sc = score.loc[d].dropna() if d in score.index else pd.Series(dtype=float)
            new = pd.Series(0.0, index=close.columns)
            if len(sc) >= n:
                new[sc.nlargest(n).index] = 1.0 / n
            diff = new - cur
            turnover[d] = float(diff.clip(lower=0).sum() * buy_cost + (-diff).clip(lower=0).sum() * sell_cost)
            cur = new
        w.loc[d] = cur
    net = (w.shift(1).fillna(0) * ret).sum(axis=1) - turnover
    net = net[net.index >= start]
    nav = (1 + net).cumprod()
    years = max((nav.index[-1] - nav.index[0]).days / 365.25, 1e-9)
    return {
        "total_pct": round(float((nav.iloc[-1] - 1) * 100), 1),
        "cagr_pct": round(float((nav.iloc[-1] ** (1 / years) - 1) * 100), 1),
        "max_dd_pct": round(float((nav / nav.cummax() - 1).min() * 100), 1),
        "nav_monthly": [[d.strftime("%Y-%m"), round(float(v), 4)] for d, v in nav.resample("ME").last().items()],
    }


# ---------------- gom lại cho web ----------------
LABELS = {"mua": "Mua", "giu": "Giữ", "theo_doi": "Theo dõi", "ban": "Bán",
          "ua_rui_ro": "Ưa rủi ro", "trung_tinh": "Trung tính", "phong_thu": "Phòng thủ", "moi_ngay": "Mọi ngày (mốc)"}


def _strip(r: dict) -> dict:
    return {k: v for k, v in r.items() if k != "nav_monthly"}


def _series_block(name: str, close: pd.Series, regime_verdict: pd.Series, buy_cost: float, sell_cost: float, date_note: str) -> dict:
    c = close.astype(float).dropna()
    ts = trend_score(c)
    v = regime_verdict.reindex(c.index, method="ffill")
    flex, fstop = flex_with_stop(c), safety_stop(c)
    tests = {
        "Mua và giữ": run_position(c, pd.Series(1.0, index=c.index), buy_cost, sell_cost),
        "AI-Trader: giữ khi điểm xu hướng ≥ 1": run_position(c, (ts["score"] >= 1).astype(float), buy_cost, sell_cost),
        "AI-Trader: chỉ giữ khi điểm ≥ 3 (Mua)": run_position(c, (ts["score"] >= 3).astype(float), buy_cost, sell_cost),
        "AI-Trader: đứng ngoài khi vĩ mô Phòng thủ": run_position(c, (v != "phong_thu").astype(float), buy_cost, sell_cost),
        "hikyuu: EMA5 cắt EMA10 của nó (SG_Flex)": run_position(c, flex_signal(c), buy_cost, sell_cost),
        "hikyuu: SG_Flex + dừng vùng an toàn": run_position(c, flex, buy_cost, sell_cost),
    }
    last = ts.iloc[-1]
    return {
        "name": name, "date": c.index[-1].strftime("%Y-%m-%d"), "date_note": date_note,
        "close": round(float(c.iloc[-1]), 2),
        "trend": {"score": float(last["score"]), "label": LABELS.get(last["label"], last["label"]),
                  "ma20": round(float(last["ma20"]), 2), "ma60": round(float(last["ma60"]), 2),
                  "r5": round(float(last["r5"]), 2), "r20": round(float(last["r20"]), 2),
                  "support": round(float(last["support"]), 2), "resistance": round(float(last["resistance"]), 2)},
        "flex": {"in_market": bool(flex.iloc[-1] == 1), "ema_up": bool(flex_signal(c).iloc[-1] == 1),
                 "stop": round(float(fstop.iloc[-1]), 2)},
        "tests": [{"name": k, **_strip(r)} for k, r in tests.items()],
        "nav": {k: tests[k]["nav_monthly"] for k in ("Mua và giữ", "AI-Trader: đứng ngoài khi vĩ mô Phòng thủ", "hikyuu: SG_Flex + dừng vùng an toàn")},
        "by_trend_label": [{**x, "label": LABELS.get(x["label"], x["label"])} for x in forward_by_label(c, ts["label"])],
        "by_regime": [{**x, "label": LABELS.get(x["label"], x["label"])} for x in forward_by_label(c, v)],
        "costs": {"buy_pct": buy_cost * 100, "sell_pct": sell_cost * 100},
    }


def build(candles: dict, macro: dict[str, pd.DataFrame], vn_data: dict[str, pd.DataFrame]) -> dict:
    def ser(s: str) -> pd.Series:
        df = pd.DataFrame(candles[s])
        return pd.Series(df["close"].astype(float).to_numpy(), index=pd.to_datetime(df["time"])).sort_index()

    reg = macro_regime(macro["BTC"]["close"], ser("QQQ"), ser("XLV"), ser("GLD"), macro["DXY"]["close"])
    verdict = reg["verdict"].dropna()
    last = reg.loc[verdict.index[-1]]
    votes = [{"name": k, "value": round(float(last[("value", k)]), 2), "vote": int(last[("vote", k)])} for k in reg["vote"].columns]
    out = {
        "regime": {"date": verdict.index[-1].strftime("%Y-%m-%d"), "verdict": LABELS[verdict.iloc[-1]], "votes": votes,
                   "history": [[d.strftime("%Y-%m-%d"), LABELS[x]] for d, x in verdict.iloc[-60:].items()]},
        "series": [],
    }
    # Phiên Mỹ đóng cửa sau phiên VN cùng ngày, nên VN dùng phiếu của ngày Mỹ trước đó.
    if "VNINDEX" in macro:
        out["series"].append(_series_block("VN-Index", macro["VNINDEX"]["close"], verdict.shift(1).dropna(), 0.0015, 0.0025,
                                           "Phiếu vĩ mô lùi 1 ngày vì phiên Mỹ đóng cửa sau phiên Việt Nam."))
    if "XAUUSD_D" in macro:
        out["series"].append(_series_block("Vàng XAUUSD", macro["XAUUSD_D"]["close"], verdict, 0.0003, 0.0003,
                                           "Nến ngày OANDA."))
    if vn_data:
        ic = icir_rank(vn_data)
        sc = ic["score"].iloc[-1].dropna().sort_values(ascending=False)
        mom = pd.DataFrame({s: d["close"] / d["close"].shift(60) - 1 for s, d in vn_data.items()}).reindex(ic["close"].index)
        eq = pd.DataFrame(1.0, index=ic["close"].index, columns=ic["close"].columns).where(ic["close"].notna())
        bt = {
            "ICIR, 3 mã điểm cao nhất": topn_backtest(ic["close"], ic["score"], 3),
            "ICIR, 5 mã điểm cao nhất": topn_backtest(ic["close"], ic["score"], 5),
            "Chỉ động lượng 60 phiên, 3 mã": topn_backtest(ic["close"], mom, 3),
            "Chia đều cả rổ": topn_backtest(ic["close"], eq, len(vn_data)),
        }
        w = ic["weights"].iloc[-1]
        out["icir"] = {
            "date": ic["close"].index[-1].strftime("%Y-%m-%d"), "universe": sorted(vn_data), "horizon": 20, "ir_window": 120,
            "top": [{"symbol": s, "score": round(float(v), 2)} for s, v in sc.head(5).items()],
            "bottom": [{"symbol": s, "score": round(float(v), 2)} for s, v in sc.tail(3).items()],
            "weights": [{"factor": f, "icir": round(float(w[f]), 2) if np.isfinite(w[f]) else None,
                         "mean_ic": round(float(ic["ic"][f].mean()), 3)} for f in w.index],
            "tests": [{"name": k, **_strip(r)} for k, r in bt.items()],
            "nav": {k: r["nav_monthly"] for k, r in bt.items()},
        }
    return out
