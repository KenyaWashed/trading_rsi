"""Dữ liệu chi tiết cho các tab thị trường và tab XAUUSD của web.

Ghi ra web/data/board.json (bảng giá VN, ngành), web/data/global.json (thế giới, hàng hoá, tiền số,
vĩ mô, tương quan) và web/data/xauusd_daily.json (vàng theo ngày). Dùng site/data/market_candles.json
của repo; nếu có data/macro/*.csv (job tải vĩ mô trong GitHub Actions) thì thêm DXY, lợi suất, dầu...
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from ..xauusd import daily as D
from ..xauusd.indicators import rsi

SECTORS: dict[str, list[str]] = {
    "Ngân hàng": ["ACB", "BID", "CTG", "MBB", "STB", "TCB", "VCB", "VIB", "VPB"],
    "Bất động sản": ["KDH", "NLG", "VHM", "VIC", "VRE"],
    "Chứng khoán": ["SSI", "VND"],
    "Tiêu dùng, bán lẻ": ["MSN", "MWG", "PNJ", "SAB", "VNM"],
    "Dầu khí, điện": ["GAS", "PLX", "POW"],
    "Vật liệu, công nghiệp": ["DGC", "GVR", "HPG", "REE"],
    "Công nghệ": ["FPT"],
    "Hàng không": ["VJC"],
}
SECTOR_OF = {s: k for k, v in SECTORS.items() for s in v}
NAMES = {
    "SPY": "S&P 500 (SPY)", "QQQ": "Nasdaq-100 (QQQ)", "URTH": "MSCI World (URTH)", "ACWI": "MSCI ACWI", "EEM": "Thị trường mới nổi (EEM)",
    "VIX": "VIX", "XLV": "Ngành y tế Mỹ (XLV)", "MSCI": "MSCI Inc", "NVDA": "Nvidia", "MSFT": "Microsoft", "AAPL": "Apple", "GOOGL": "Alphabet",
    "GLD": "Vàng (quỹ GLD)", "SLV": "Bạc (quỹ SLV)", "BTC": "Bitcoin", "ETH": "Ethereum", "SOL": "Solana",
    "DXY": "Chỉ số USD", "US10Y": "Lợi suất Mỹ 10 năm", "REAL10Y": "Lợi suất thực 10 năm", "BREAKEVEN": "Lạm phát kỳ vọng 10 năm",
    "FEDFUNDS": "Lãi suất Fed", "OIL": "Dầu WTI", "COPPER": "Đồng", "GOLD_FUT": "Vàng tương lai (GC)", "EURUSD": "EUR/USD", "USDVND": "USD/VND",
}
RATES = {"US10Y", "REAL10Y", "BREAKEVEN", "FEDFUNDS"}


def hose_tick(price: float) -> int:
    """Bước giá HOSE cho cổ phiếu: dưới 10.000 đồng là 10, 10.000–49.950 là 50, từ 50.000 là 100."""
    return 10 if price < 10_000 else 50 if price < 50_000 else 100


def price_limits(ref: float, band: float = 0.07) -> tuple[int, int]:
    """Giá trần làm tròn xuống, giá sàn làm tròn lên theo bước giá, như bảng giá HOSE."""
    hi, lo = ref * (1 + band), ref * (1 - band)
    return int(hi // hose_tick(hi) * hose_tick(hi)), int(-(-lo // hose_tick(lo)) * hose_tick(lo))


def _df(candles: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(candles)
    df.index = pd.to_datetime(df["time"]).dt.normalize()
    df = df[~df.index.duplicated(keep="last")].sort_index()
    return df


def _pct(a: float, b: float) -> float | None:
    return round(float((a / b - 1) * 100), 2) if b and np.isfinite(a) and np.isfinite(b) else None


def _chg(s: pd.Series, days: int, rate: bool = False) -> float | None:
    base = s.asof(s.index[-1] - pd.Timedelta(days=days))
    if not np.isfinite(base):
        return None
    return round(float(s.iloc[-1] - base), 3) if rate else _pct(s.iloc[-1], base)


def perf(key: str, s: pd.Series, n_series: int = 260) -> dict:
    s = s.dropna()
    rate = key in RATES
    prev_year = s[s.index.year < s.index[-1].year]
    return {
        "key": key, "name": NAMES.get(key, key), "last": round(float(s.iloc[-1]), 4), "date": s.index[-1].strftime("%Y-%m-%d"),
        "rate": rate, "d1": (round(float(s.iloc[-1] - s.iloc[-2]), 3) if rate else _pct(s.iloc[-1], s.iloc[-2])),
        "w1": _chg(s, 7, rate), "m1": _chg(s, 30, rate), "m3": _chg(s, 91, rate), "y1": _chg(s, 365, rate),
        "ytd": (round(float(s.iloc[-1] - prev_year.iloc[-1]), 3) if rate else _pct(s.iloc[-1], prev_year.iloc[-1])) if len(prev_year) else None,
        "from_peak": None if rate else _pct(s.iloc[-1], s.max()),
        "series": [[d.strftime("%Y-%m-%d"), round(float(v), 4)] for d, v in s.iloc[-n_series:].items()],
    }


def load_macro(macro_dir: Path) -> dict[str, pd.DataFrame]:
    out = {}
    if macro_dir.exists():
        for f in macro_dir.glob("*.csv"):
            df = pd.read_csv(f, parse_dates=["date"]).set_index("date").sort_index()
            if len(df):
                out[f.stem] = df
    return out


# ---------- bảng giá VN ----------
def vn_board(candles: dict) -> dict:
    syms = [s for s in candles if "ceiling" in candles[s][-1] and s != "VNINDEX"]
    rows = []
    for s in syms:
        d = _df(candles[s])
        c = d["close"].astype(float)
        last, prev = d.iloc[-1], d.iloc[-2]
        ref = float(prev["close"])
        close = float(last["close"])
        ceil_, floor_ = price_limits(ref)
        state = "tran" if close >= ceil_ * 0.999 else "san" if close <= floor_ * 1.001 else "tang" if close > ref else "giam" if close < ref else "tc"
        val = (d["close"] * d["volume"]).astype(float)
        y = c[c.index >= c.index[-1] - pd.Timedelta(days=365)]
        sma50, sma200 = c.rolling(50).mean().iloc[-1], c.rolling(200).mean().iloc[-1]
        rows.append({
            "symbol": s, "sector": SECTOR_OF.get(s, "Khác"), "date": d.index[-1].strftime("%Y-%m-%d"),
            "ref": round(ref), "ceiling": round(ceil_), "floor": round(floor_),
            "open": round(float(last["open"])), "high": round(float(last["high"])), "low": round(float(last["low"])), "close": round(close),
            "chg": round(close - ref), "d1": _pct(close, ref), "w1": _chg(c, 7), "m1": _chg(c, 30), "ytd": _pct(close, c[c.index.year < c.index[-1].year].iloc[-1]) if (c.index.year < c.index[-1].year).any() else None,
            "volume": int(last["volume"]), "value_bn": round(float(val.iloc[-1]) / 1e9, 1), "value20_bn": round(float(val.iloc[-20:].mean()) / 1e9, 1),
            "vol_ratio": round(float(last["volume"] / d["volume"].iloc[-21:-1].mean()), 2) if d["volume"].iloc[-21:-1].mean() > 0 else None,
            "rsi14": round(float(rsi(c, 14).iloc[-1]), 1), "above_sma50": bool(close > sma50), "above_sma200": bool(close > sma200) if np.isfinite(sma200) else None,
            "high_52w": round(float(y.max())), "low_52w": round(float(y.min())), "from_high_pct": _pct(close, y.max()),
            "state": state, "spark": [round(float(x)) for x in c.iloc[-60:]],
        })
    rows.sort(key=lambda r: -r["value20_bn"])
    sectors = []
    for name, members in SECTORS.items():
        m = [r for r in rows if r["symbol"] in members]
        if not m:
            continue
        w = np.array([r["value20_bn"] for r in m]) + 1e-9
        avg = lambda k: round(float(np.average([r[k] or 0 for r in m], weights=w)), 2)  # noqa: E731
        sectors.append({"sector": name, "members": [r["symbol"] for r in m], "d1": avg("d1"), "w1": avg("w1"), "m1": avg("m1"), "ytd": avg("ytd"),
                        "value20_bn": round(float(w.sum()), 1), "up": sum(r["d1"] > 0 for r in m), "down": sum(r["d1"] < 0 for r in m)})
    sectors.sort(key=lambda x: -x["value20_bn"])
    st = {k: sum(r["state"] == k for r in rows) for k in ("tran", "tang", "tc", "giam", "san")}
    rsi_bins = {"<30": sum(r["rsi14"] < 30 for r in rows), "30-50": sum(30 <= r["rsi14"] < 50 for r in rows),
                "50-70": sum(50 <= r["rsi14"] < 70 for r in rows), ">70": sum(r["rsi14"] >= 70 for r in rows)}
    return {
        "date": max(r["date"] for r in rows), "rows": rows, "sectors": sectors, "states": st, "rsi_bins": rsi_bins,
        "above_sma200": sum(bool(r["above_sma200"]) for r in rows), "above_sma50": sum(r["above_sma50"] for r in rows), "count": len(rows),
        "value_today_bn": round(sum(r["value_bn"] for r in rows), 1), "value20_bn": round(sum(r["value20_bn"] for r in rows), 1),
        "volume_spikes": sorted([r for r in rows if (r["vol_ratio"] or 0) >= 1.5], key=lambda r: -(r["vol_ratio"] or 0))[:8],
        "near_high": sorted([r for r in rows if (r["from_high_pct"] or -100) > -5], key=lambda r: -(r["from_high_pct"] or -100))[:8],
        "note": "Rổ 30 mã vốn hoá lớn của repo, không phải toàn bộ sàn. Giá tham chiếu lấy theo giá đóng cửa phiên trước.",
    }


# ---------- thế giới, hàng hoá, tiền số, vĩ mô ----------
def global_data(candles: dict, macro: dict[str, pd.DataFrame]) -> dict:
    close = {s: _df(candles[s])["close"].astype(float) for s in candles if s in NAMES}
    usdvnd = _df(candles["GLD"])["fx"].astype(float) if "fx" in candles["GLD"][-1] else None
    groups = {
        "Chỉ số và ETF": ["SPY", "QQQ", "URTH", "ACWI", "EEM", "XLV"],
        "Cổ phiếu lớn": ["NVDA", "MSFT", "AAPL", "GOOGL", "MSCI"],
        "Biến động": ["VIX"],
    }
    world = {g: [perf(k, close[k]) for k in ks if k in close] for g, ks in groups.items()}
    comm = [perf(k, close[k]) for k in ("GLD", "SLV") if k in close]
    for k in ("GOLD_FUT", "OIL", "COPPER"):
        if k in macro:
            comm.append(perf(k, macro[k]["close"]))
    ratio = None
    if "GLD" in close and "SLV" in close:
        j = pd.concat([close["GLD"], close["SLV"]], axis=1, join="inner").dropna()
        gs = (j.iloc[:, 0] / j.iloc[:, 1])
        ratio = {"last": round(float(gs.iloc[-1]), 3), "avg_3y": round(float(gs.iloc[-756:].mean()), 3),
                 "series": [[d.strftime("%Y-%m-%d"), round(float(v), 4)] for d, v in gs.iloc[-520:].items()],
                 "note": "Tỉ lệ giá quỹ GLD/SLV, đi theo tỉ lệ vàng/bạc. Tỉ lệ tăng khi thị trường phòng thủ, giảm khi kim loại công nghiệp được ưa chuộng."}
    crypto = [perf(k, close[k]) for k in ("BTC", "ETH", "SOL") if k in close]
    macro_rows = []
    for k in ("DXY", "US10Y", "REAL10Y", "BREAKEVEN", "FEDFUNDS", "EURUSD", "USDVND"):
        if k in macro:
            macro_rows.append(perf(k, macro[k]["close"]))
    if "USDVND" not in macro and usdvnd is not None:
        r = perf("USDVND", usdvnd)
        r["name"] = "USD/VND (tỷ giá repo dùng quy đổi)"
        macro_rows.append(r)
    # tương quan lợi nhuận ngày 1 năm
    keys = [k for k in ("SPY", "EEM", "GLD", "SLV", "BTC", "VIX") if k in close]
    rets = {k: close[k].pct_change() for k in keys}
    if "VNINDEX" in macro:  # VN-Index chính thức do job dữ liệu tải; không dùng chỉ số tự dựng
        rets["VNINDEX"] = macro["VNINDEX"]["close"].pct_change()
    for k in ("DXY", "OIL"):
        if k in macro:
            rets[k] = macro[k]["close"].pct_change()
    R = pd.DataFrame(rets).dropna(how="all")
    R = R[R.index >= R.index[-1] - pd.Timedelta(days=365)]
    C = R.corr(min_periods=60).round(2)
    corr = {"keys": list(C.columns), "matrix": [[None if not np.isfinite(v) else float(v) for v in row] for row in C.to_numpy()],
            "note": "Tương quan lợi nhuận ngày trong 1 năm. Giờ giao dịch lệch nhau nên tương quan cùng ngày giữa Việt Nam và Mỹ bị thấp đi."
                    + ("" if "VNINDEX" in macro else " VN-Index sẽ có mặt sau khi job dữ liệu tải được chỉ số chính thức.")}
    return {"world": world, "commodities": comm, "gold_silver": ratio, "crypto": crypto, "macro": macro_rows, "corr": corr,
            "macro_available": sorted(macro.keys())}


# ---------- vàng theo ngày ----------
def xau_daily(candles: dict, macro: dict[str, pd.DataFrame]) -> dict:
    if "XAUUSD_D" in macro and len(macro["XAUUSD_D"]) > 500:
        g = macro["XAUUSD_D"]
        src = "XAUUSD nến ngày OANDA (Hugging Face bunqi/OANDA_XAUUSD_Gold)"
        symbol = "XAUUSD"
    else:
        g = _df(candles["GLD"])
        src = "Quỹ GLD làm đại diện cho giá vàng (dữ liệu XAUUSD ngày sẽ thay vào sau lần chạy job dữ liệu đầu tiên)"
        symbol = "GLD"
    o, h, l, c = (D.to_daily(g[k].astype(float)) for k in ("open", "high", "low", "close"))
    factors: dict[str, pd.Series] = {}
    for k in ("SPY", "VIX", "SLV", "BTC", "EEM"):
        if k in candles:
            factors[k] = _df(candles[k])["close"].astype(float)
    for k in ("DXY", "US10Y", "REAL10Y", "BREAKEVEN", "FEDFUNDS", "OIL", "USDVND"):
        if k in macro:
            factors[k] = macro[k]["close"]
    if "USDVND" not in factors and "fx" in candles["GLD"][-1]:
        factors["USDVND"] = _df(candles["GLD"])["fx"].astype(float)
    fc = D.forecast(c, factors, horizon=5)
    bt = D.daily_backtest(o, h, l, c)
    start = str(max(c.index[0] + pd.Timedelta(days=300), pd.Timestamp("2021-01-01")).date())
    return {
        "source": src, "symbol": symbol,
        "snapshot": D.snapshot(c, h, l),
        "series": [[d.strftime("%Y-%m-%d"), round(float(v), 2)] for d, v in c.iloc[-750:].items()],
        "ema200": [[d.strftime("%Y-%m-%d"), round(float(v), 2)] for d, v in D.ema(c, 200).iloc[-750:].items()],
        "factors": D.factor_table(c, factors),
        "qualitative": D.QUALITATIVE_FACTORS,
        "missing_factors": [k for k in ("DXY", "US10Y", "REAL10Y", "BREAKEVEN", "FEDFUNDS", "OIL") if k not in factors],
        "forecast": fc.__dict__,
        "daily_backtest": {"rule": D.DailyRule().__dict__, **D.summarise_daily(bt, start)},
        "weekly_reports": D.weekly_report(o, h, l, c, factors, "W-FRI", 8),
        "monthly_reports": D.weekly_report(o, h, l, c, factors, "ME", 6),
        "seasonality": D.seasonality(c),
    }


# ---------- dự báo vĩ mô 4 tháng ----------
# "mot_tang": một hồi quy chung cho mọi yếu tố; "hai_tang": mỗi chủ đề một mô hình rồi gán trọng số theo độ đúng
# ngoài mẫu; "ca_hai": dựng cả hai, engine dự báo tự chọn biến thể sai ít hơn trên 24 bản cũ đã xong.
FACTOR_MODE = "ket_hop_ai"  # kiểm chứng 17/12/2026 (68 bản): trộn ridge với gradient boosting sai ít nhất cho cả VN-Index (7,80%) và vàng (8,52%)


def factor_providers(sm: dict[str, pd.Series], candles: dict, macro: dict[str, pd.DataFrame], mode: str = FACTOR_MODE) -> dict:
    """Mô hình yếu tố cho VN-Index và vàng, dùng các chuỗi vĩ mô có sẵn (thiếu chuỗi nào thì bỏ yếu tố đó)."""
    from .factor_model import BlendProvider, GBProvider, Provider, TopicProvider

    def Prov(target, ex, key):
        if mode == "ca_hai":
            return {"mot_tang": Provider(target, ex, key), "hai_tang": TopicProvider(target, ex, key)}
        if mode == "so_sanh":  # chỉ dùng khi kiểm chứng
            lin = Provider(target, ex, key)
            gb = GBProvider(target, ex, key, base=lin)
            return {"mot_tang": lin, "ai": gb, "ket_hop_ai": BlendProvider(target, ex, key, lin=lin, gb=gb)}
        cls = {"hai_tang": TopicProvider, "ai": GBProvider, "ket_hop_ai": BlendProvider}.get(mode, Provider)
        return cls(target, ex, key)

    exog: dict[str, pd.Series] = {}
    for k in ("US10Y", "REAL10Y", "BREAKEVEN", "FEDFUNDS", "DXY", "EURUSD", "USDVND", "OIL", "COPPER"):
        if k in macro:
            exog[k] = macro[k]["close"]
    if "GOLD_FUT" in macro:
        exog["GOLD"] = macro["GOLD_FUT"]["close"]
    for k, alt in (("VIX", "VIX"), ("SPX", "SPY"), ("EEM", "EEM"), ("BTC", "BTC"), ("SILVER", "SLV"), ("GDX", "GDX"),
                   ("GVZ", "GVZ"), ("MOVE", "MOVE"), ("COT_GOLD", "COT_GOLD")):
        if k in macro:
            exog[k] = macro[k]["close"]
        elif alt in candles:
            exog[k] = _df(candles[alt])["close"].astype(float)
    out = {}
    for key, gold in (("VNINDEX", False), ("XAUUSD", True)):
        if key in sm:
            ex = {k: v for k, v in exog.items() if not (gold and k == "GOLD")}
            out[key] = Prov(sm[key], ex, key)
    return out


def macro_forecast(candles: dict, macro: dict[str, pd.DataFrame], ledger: Path, keep_vintages: int = 12) -> dict:
    from .forecast import run

    sm: dict[str, pd.Series] = {}
    if "VNINDEX" in macro:  # chỉ dùng VN-Index chính thức
        sm["VNINDEX"] = macro["VNINDEX"]["close"]
    if "XAUUSD_D" in macro:
        sm["XAUUSD"] = macro["XAUUSD_D"]["close"]
    else:
        sm["GLD"] = _df(candles["GLD"])["close"].astype(float)
    sm["USDVND"] = macro["USDVND"]["close"] if "USDVND" in macro else _df(candles["GLD"])["fx"].astype(float)
    for k in ("DXY", "US10Y", "REAL10Y", "FEDFUNDS", "BREAKEVEN", "OIL"):
        if k in macro:
            sm[k] = macro[k]["close"]
    for k in ("SPY", "EEM", "VIX", "BTC"):
        if k in candles:
            sm[k] = _df(candles[k])["close"].astype(float)
    res = run(sm, ledger, providers=factor_providers(sm, candles, macro))
    for s in res["series"]:
        s["vintages"] = s["vintages"][-keep_vintages:]
    res["vnindex_available"] = "VNINDEX" in macro
    res["note"] = ("Mỗi tháng phát hành một bản dự báo 4 tháng chỉ bằng dữ liệu tới ngày phát hành. Bản phát hành thật được "
                   "đóng băng trong data/forecasts/ledger.json; bản trước đó được dựng lại theo cùng quy tắc.")
    return res
