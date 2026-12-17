"""Tải dữ liệu vĩ mô và giá vàng ngày cho web (chạy trong GitHub Actions, không cần khoá API).

Nguồn:
- Yahoo Finance chart API: DXY, lợi suất 10 năm, dầu WTI, vàng tương lai, đồng, USD/VND, EUR/USD, VIX, S&P 500, EEM, Bitcoin, bạc tương lai, quỹ thợ mỏ vàng GDX, biến động kỳ vọng của vàng (GVZ) và trái phiếu (MOVE).
- FRED (Fed St. Louis) file CSV công khai: lợi suất thực 10 năm, lạm phát kỳ vọng 10 năm, lãi suất Fed.
- Hugging Face bunqi/OANDA_XAUUSD_Gold: nến ngày XAUUSD của OANDA.
- CFTC Commitments of Traders: vị thế ròng của quỹ đầu cơ trên vàng COMEX, mỗi tuần.
- VN-Index chính thức (HOSE): thư viện vnstock (nguồn VCI, rồi TCBS), dự phòng Yahoo Finance.
  Không có nguồn nào thì bỏ trống, web ghi rõ là chưa có; không thay bằng chỉ số tự dựng.

Mỗi nguồn lỗi thì bỏ qua và ghi cảnh báo; web vẫn dựng được với phần dữ liệu còn lại.

  python -m trading_channels.market.macro --out data/macro
"""

from __future__ import annotations

import argparse
import io
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pandas as pd

YAHOO = {
    "DXY": "DX-Y.NYB",
    "US10Y": "^TNX",
    "OIL": "CL=F",
    "GOLD_FUT": "GC=F",
    "COPPER": "HG=F",
    "USDVND": "VND=X",
    "EURUSD": "EURUSD=X",
    "VIX": "^VIX",
    "SPX": "^GSPC",
    "EEM": "EEM",
    "BTC": "BTC-USD",
    "SILVER": "SI=F",
    "GDX": "GDX",
    "GVZ": "^GVZ",     # chỉ số biến động kỳ vọng của vàng (CBOE), như VIX cho vàng
    "MOVE": "^MOVE",   # biến động kỳ vọng của trái phiếu Mỹ
}
FRED = {
    "REAL10Y": "DFII10",
    "BREAKEVEN": "T10YIE",
    "FEDFUNDS": "DFF",
}
HF_XAU_DAILY = [
    "https://huggingface.co/datasets/bunqi/OANDA_XAUUSD_Gold/resolve/main/D/OANDA_XAUUSD_Gold_D_2010-01-01_to_2019-12-31.parquet",
    "https://huggingface.co/datasets/bunqi/OANDA_XAUUSD_Gold/resolve/main/D/OANDA_XAUUSD_Gold_D_2020-01-01_to_2029-12-31.parquet",
]
UA = {"User-Agent": "Mozilla/5.0 (trading-web data job)"}


def fetch_yahoo(ticker: str, client: httpx.Client, rng: str = "10y") -> pd.DataFrame:
    r = client.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}", params={"range": rng, "interval": "1d"})
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    df = pd.DataFrame({"open": q["open"], "high": q["high"], "low": q["low"], "close": q["close"]},
                      index=pd.to_datetime(res["timestamp"], unit="s").normalize())
    df.index.name = "date"
    df = df.dropna(subset=["close"])
    if ticker == "^TNX" and df["close"].median() > 20:  # Yahoo từng trả ^TNX nhân 10
        df = df / 10
    return df[~df.index.duplicated(keep="last")]


def fetch_yahoo_h1(ticker: str, client: httpx.Client, rng: str = "730d") -> pd.DataFrame:
    """Nến 60 phút của Yahoo (tối đa ~2 năm), giờ UTC."""
    r = client.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}", params={"range": rng, "interval": "60m"})
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    df = pd.DataFrame({"open": q["open"], "high": q["high"], "low": q["low"], "close": q["close"]},
                      index=pd.to_datetime(res["timestamp"], unit="s", utc=True).floor("h"))
    df.index.name = "date"
    df = df.dropna()
    return df[~df.index.duplicated(keep="last")]


def fetch_fred(series: str, client: httpx.Client) -> pd.DataFrame:
    r = client.get("https://fred.stlouisfed.org/graph/fredgraph.csv", params={"id": series})
    r.raise_for_status()
    df = pd.read_csv(io.StringIO(r.text))
    df.columns = ["date", "close"]
    df["date"] = pd.to_datetime(df["date"])
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    return df.dropna().set_index("date")


COT_URL = "https://publicreporting.cftc.gov/resource/72hh-3qpy.json"
COT_GOLD = "088691"  # mã hợp đồng vàng COMEX trong báo cáo Commitments of Traders


def fetch_cot_gold(client: httpx.Client) -> pd.DataFrame:
    """Vị thế ròng của quỹ đầu cơ (managed money) trên vàng COMEX, % tổng hợp đồng mở.

    Số liệu chốt thứ Ba, CFTC công bố chiều thứ Sáu, nên ngày ghi là thứ Sáu đó (không nhìn trước)."""
    r = client.get(COT_URL, params={
        "$where": f"cftc_contract_market_code='{COT_GOLD}'", "$order": "report_date_as_yyyy_mm_dd",
        "$limit": 5000,
        "$select": "report_date_as_yyyy_mm_dd,open_interest_all,m_money_positions_long_all,m_money_positions_short_all"})
    r.raise_for_status()
    d = pd.DataFrame(r.json())
    if d.empty:
        raise ValueError("CFTC không trả dữ liệu")
    for c in ("open_interest_all", "m_money_positions_long_all", "m_money_positions_short_all"):
        d[c] = pd.to_numeric(d[c], errors="coerce")
    net = (d["m_money_positions_long_all"] - d["m_money_positions_short_all"]) / d["open_interest_all"] * 100
    idx = pd.to_datetime(d["report_date_as_yyyy_mm_dd"]).dt.normalize() + pd.Timedelta(days=3)
    df = pd.DataFrame({"open": net.values, "high": net.values, "low": net.values, "close": net.values},
                      index=pd.DatetimeIndex(idx, name="date")).dropna()
    return df[~df.index.duplicated(keep="last")].sort_index()


def fetch_xau_daily(client: httpx.Client) -> pd.DataFrame:
    parts = []
    for url in HF_XAU_DAILY:
        r = client.get(url, follow_redirects=True)
        r.raise_for_status()
        p = pd.read_parquet(io.BytesIO(r.content))
        t = p["time"]
        unit = "ms" if float(t.iloc[0]) > 1e11 else "s"
        p.index = pd.to_datetime(t, unit=unit).dt.normalize()
        parts.append(p[["open", "high", "low", "close"]])
    df = pd.concat(parts).sort_index()
    df.index.name = "date"
    return df[~df.index.duplicated(keep="last")]


def extend_with_proxy(base: pd.DataFrame, proxy: pd.DataFrame, n: int = 20) -> tuple[pd.DataFrame, int]:
    """Nối các phiên mới của `proxy` (vàng tương lai GC=F, Yahoo) vào sau `base` (nến ngày OANDA)
    khi nguồn Hugging Face chậm cập nhật. Nến OANDA ghi theo ngày MỞ phiên (17:00 New York), còn Yahoo
    ghi theo ngày ĐÓNG, nên phiên OANDA ngày d khớp với phiên Yahoo kế tiếp. Tỉ lệ khử chênh lệch giao
    ngay/tương lai là trung vị của n cặp khớp gần nhất; các phiên nối thêm giữ ngày đóng của Yahoo."""
    if base.empty or proxy.empty:
        return base, 0
    nxt = pd.Series(proxy["close"].to_numpy()[1:], index=proxy.index[:-1])  # phiên Yahoo kế tiếp
    common = base.index.intersection(nxt.index)[-n:]
    newer = proxy[proxy.index > base.index[-1] + pd.Timedelta(days=1)]
    if len(common) < 5 or newer.empty:
        return base, 0
    ratio = float((base.loc[common, "close"] / nxt.loc[common]).median())
    add = newer[["open", "high", "low", "close"]] * ratio
    return pd.concat([base, add]).sort_index(), len(add)


VNINDEX_YAHOO = ("^VNINDEX.VN", "^VNINDEX", "VNINDEX.VN")
# API biểu đồ công khai (định dạng UDF của TradingView: t, o, h, l, c) mà các công ty chứng khoán dùng
# cho trang biểu đồ của họ. Thử lần lượt, nguồn nào trả về dữ liệu hợp lệ thì dùng.
VNINDEX_UDF = (
    ("vndirect", "https://dchart-api.vndirect.com.vn/dchart/history",
     lambda a, b: {"resolution": "D", "symbol": "VNINDEX", "from": a, "to": b}),
    ("dnse", "https://services.entrade.com.vn/chart-api/v2/ohlcs/index",
     lambda a, b: {"resolution": "1D", "symbol": "VNINDEX", "from": a, "to": b}),
)
VNINDEX_TCBS = "https://apipubaws.tcbs.com.vn/stock-insight/v2/stock/bars-long-term"
VN_HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
              "Accept": "application/json"}


def _check_vnindex(df: pd.DataFrame) -> pd.DataFrame:
    """VN-Index nằm trong khoảng vài trăm tới vài nghìn điểm; ngoài khoảng đó là dữ liệu sai."""
    df = df.dropna(subset=["close"]).sort_index()
    df = df[~df.index.duplicated(keep="last")]
    med = float(df["close"].median())
    if len(df) < 500 or not 200 <= med <= 5000:
        raise ValueError(f"không giống VN-Index: {len(df)} phiên, trung vị {med:.1f}")
    return df


def _short(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    return f"{type(exc).__name__}: {exc}"[:80]


def _udf_frame(js: dict) -> pd.DataFrame:
    """Đổi phản hồi UDF {t, o, h, l, c} (t là giây UTC) thành bảng theo ngày giờ Việt Nam."""
    t = js.get("t") or []
    if not t:
        raise ValueError(f"không có dữ liệu ({js.get('s', '?')})")
    idx = pd.to_datetime(pd.Series(t, dtype="int64"), unit="s", utc=True).dt.tz_convert("Asia/Ho_Chi_Minh").dt.tz_localize(None).dt.normalize()
    df = pd.DataFrame({k: pd.to_numeric(pd.Series(js.get(c) or [None] * len(t)), errors="coerce")
                       for k, c in (("open", "o"), ("high", "h"), ("low", "l"), ("close", "c"))})
    df.index = pd.DatetimeIndex(idx, name="date")
    return df


def fetch_vnindex(client: httpx.Client, years: int = 10) -> pd.DataFrame:
    end = datetime.now(timezone.utc).date()
    start = end.replace(year=end.year - years)
    errors = []
    ts0 = int(datetime(start.year, start.month, start.day, tzinfo=timezone.utc).timestamp())
    ts1 = int(datetime.now(timezone.utc).timestamp())
    for name, url, params in VNINDEX_UDF:
        try:
            r = client.get(url, params=params(ts0, ts1), headers=VN_HEADERS)
            r.raise_for_status()
            return _check_vnindex(_udf_frame(r.json()))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{name}: {_short(exc)}")
    try:
        r = client.get(VNINDEX_TCBS, params={"ticker": "VNINDEX", "type": "index", "resolution": "D", "from": ts0, "to": ts1}, headers=VN_HEADERS)
        r.raise_for_status()
        rows = r.json().get("data") or []
        df = pd.DataFrame(rows)
        df["date"] = pd.to_datetime(df["tradingDate"]).dt.tz_localize(None).dt.normalize()
        df = df.set_index("date")[["open", "high", "low", "close"]].apply(pd.to_numeric, errors="coerce")
        return _check_vnindex(df)
    except Exception as exc:  # noqa: BLE001
        errors.append(f"tcbs: {_short(exc)}")
    try:
        from vnstock import Vnstock  # type: ignore[import-not-found]
        for src in ("VCI", "TCBS"):
            try:
                h = Vnstock().stock(symbol="VNINDEX", source=src).quote.history(start=str(start), end=str(end), interval="1D")
                df = h.rename(columns={"time": "date"})
                df["date"] = pd.to_datetime(df["date"]).dt.normalize()
                df = df.set_index("date")[["open", "high", "low", "close"]].apply(pd.to_numeric, errors="coerce")
                return _check_vnindex(df)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"vnstock {src}: {exc}"[:120])
    except ImportError:
        errors.append("vnstock chưa cài")
    for t in VNINDEX_YAHOO:
        try:
            return _check_vnindex(fetch_yahoo(t, client, rng=f"{years}y"))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"yahoo {t}: {exc}"[:120])
    raise RuntimeError("; ".join(errors))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/macro")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    status = {"fetched_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "ok": [], "failed": {}}
    with httpx.Client(headers=UA, timeout=30.0, follow_redirects=True) as client:
        jobs = [(k, lambda t=t: fetch_yahoo(t, client)) for k, t in YAHOO.items()]
        jobs += [(k, lambda s=s: fetch_fred(s, client)) for k, s in FRED.items()]
        jobs += [("XAUUSD_D", lambda: fetch_xau_daily(client))]
        jobs += [("XAUUSD_H1", lambda: fetch_yahoo_h1("GC=F", client))]
        jobs += [("COT_GOLD", lambda: fetch_cot_gold(client))]
        jobs += [("VNINDEX", lambda: fetch_vnindex(client))]
        for key, fn in jobs:
            try:
                df = fn()
                if df.empty:
                    raise ValueError("rỗng")
                df.round(5).to_csv(out / f"{key}.csv")
                status["ok"].append(key)
            except Exception as exc:  # noqa: BLE001 - một nguồn lỗi không được làm hỏng cả job
                status["failed"][key] = f"{type(exc).__name__}: {exc}"[:600]
    # Vàng ngày từ Hugging Face có thể chậm vài ngày: nối thêm phần mới bằng GC=F đã chỉnh chênh lệch.
    try:
        xf, gf = out / "XAUUSD_D.csv", out / "GOLD_FUT.csv"
        if xf.exists() and gf.exists():
            base = pd.read_csv(xf, parse_dates=["date"], index_col="date")
            fut = pd.read_csv(gf, parse_dates=["date"], index_col="date")
            merged, n_add = extend_with_proxy(base, fut)
            if n_add:
                merged.round(5).to_csv(xf)
                status["XAUUSD_D_extended_from_GC=F"] = n_add
    except Exception as exc:  # noqa: BLE001
        status["failed"]["XAUUSD_D_extend"] = f"{type(exc).__name__}: {exc}"[:300]
    (out / "status.json").write_text(json.dumps(status, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(status, ensure_ascii=False))


if __name__ == "__main__":
    main()
