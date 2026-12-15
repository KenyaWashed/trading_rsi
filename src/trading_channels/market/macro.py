"""Tải dữ liệu vĩ mô và giá vàng ngày cho web (chạy trong GitHub Actions, không cần khoá API).

Nguồn:
- Yahoo Finance chart API: DXY, lợi suất 10 năm, dầu WTI, vàng tương lai, đồng, USD/VND, EUR/USD.
- FRED (Fed St. Louis) file CSV công khai: lợi suất thực 10 năm, lạm phát kỳ vọng 10 năm, lãi suất Fed.
- Hugging Face bunqi/OANDA_XAUUSD_Gold: nến ngày XAUUSD của OANDA.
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


def fetch_fred(series: str, client: httpx.Client) -> pd.DataFrame:
    r = client.get("https://fred.stlouisfed.org/graph/fredgraph.csv", params={"id": series})
    r.raise_for_status()
    df = pd.read_csv(io.StringIO(r.text))
    df.columns = ["date", "close"]
    df["date"] = pd.to_datetime(df["date"])
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    return df.dropna().set_index("date")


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


VNINDEX_YAHOO = ("^VNINDEX.VN", "^VNINDEX", "VNINDEX.VN")


def _check_vnindex(df: pd.DataFrame) -> pd.DataFrame:
    """VN-Index nằm trong khoảng vài trăm tới vài nghìn điểm; ngoài khoảng đó là dữ liệu sai."""
    df = df.dropna(subset=["close"]).sort_index()
    df = df[~df.index.duplicated(keep="last")]
    med = float(df["close"].median())
    if len(df) < 500 or not 200 <= med <= 5000:
        raise ValueError(f"không giống VN-Index: {len(df)} phiên, trung vị {med:.1f}")
    return df


def fetch_vnindex(client: httpx.Client, years: int = 10) -> pd.DataFrame:
    end = datetime.now(timezone.utc).date()
    start = end.replace(year=end.year - years)
    errors = []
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
        jobs += [("VNINDEX", lambda: fetch_vnindex(client))]
        for key, fn in jobs:
            try:
                df = fn()
                if df.empty:
                    raise ValueError("rỗng")
                df.round(5).to_csv(out / f"{key}.csv")
                status["ok"].append(key)
            except Exception as exc:  # noqa: BLE001 - một nguồn lỗi không được làm hỏng cả job
                status["failed"][key] = f"{type(exc).__name__}: {exc}"[:200]
    (out / "status.json").write_text(json.dumps(status, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(status, ensure_ascii=False))


if __name__ == "__main__":
    main()
