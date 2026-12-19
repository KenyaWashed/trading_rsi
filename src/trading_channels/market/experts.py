"""Dự báo công khai của chuyên gia và tổ chức lớn, có ngày phát hành để dùng mà không nhìn trước.

Hai nguồn miễn phí, có lịch sử từng bản (vintage) đủ dài để kiểm chứng:

1. Survey of Professional Forecasters (SPF) của Fed Philadelphia: mỗi quý khoảng 30–40 nhà kinh tế
   ở ngân hàng, quỹ, công ty tư vấn dự báo lợi suất trái phiếu Mỹ 10 năm (TBOND), lãi suất tín phiếu
   3 tháng (TBILL), lạm phát CPI, thất nghiệp... từ quý hiện tại tới 4 quý sau. Lấy trung vị.
   Bản quý q công bố khoảng giữa tháng thứ hai của quý; ở đây coi như chỉ biết từ ngày 1 tháng thứ ba.
2. Short-Term Energy Outlook (STEO) của Cơ quan Thông tin Năng lượng Mỹ (EIA): mỗi tháng dự báo giá dầu
   WTI theo từng tháng cho khoảng 2 năm tới. Bản tháng m công bố khoảng ngày 6–12; coi như biết từ ngày 15.

Mỗi dòng dữ liệu giữ nguồn (đường dẫn tệp gốc) và ngày phát hành để ai cũng kiểm lại được.
Không có nguồn miễn phí nào lưu dự báo giá vàng của chuyên gia theo từng bản đủ dày: khảo sát của LBMA
chỉ một lần mỗi năm, còn dự báo của ngân hàng nằm rải rác trong bài báo, không có ngày phát hành chuẩn.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data" / "experts"
SPF_CSV = DATA / "spf_median.csv"
EIA_CSV = DATA / "eia_steo_wti.csv"

SPF_URL = ("https://www.philadelphiafed.org/-/media/FRBP/Assets/Surveys-And-Data/survey-of-professional-forecasters/"
           "historical-data/medianLevel.xlsx")
SPF_VARS = ("TBOND", "TBILL", "CPI", "UNEMP", "CORECPI")
EIA_URL = "https://www.eia.gov/outlooks/steo/archives/{mon}{yy}_base.{ext}"
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
MON_TITLE = tuple(m.title() for m in MONTHS)


def spf_avail(year: int, q: int) -> pd.Timestamp:
    """Ngày coi như đã biết bản SPF quý q: ngày 1 tháng thứ ba của quý (bản thật ra khoảng giữa tháng thứ hai)."""
    return pd.Timestamp(year=int(year), month=3 * int(q), day=1)


def eia_avail(vintage: pd.Timestamp) -> pd.Timestamp:
    return pd.Timestamp(year=vintage.year, month=vintage.month, day=15)


def parse_spf(xls, source: str = SPF_URL) -> pd.DataFrame:
    """Tệp trung vị của SPF: mỗi biến một sheet, cột YEAR, QUARTER, <VAR>1..<VAR>6.
    <VAR>1 là quý trước (ước tính), <VAR>2 quý hiện tại, ... <VAR>6 là 4 quý sau."""
    book = pd.read_excel(xls, sheet_name=None)
    rows = []
    for name, df in book.items():
        var = str(name).strip().upper()
        if var not in SPF_VARS:
            continue
        cols = {str(c).strip().upper(): c for c in df.columns}
        if "YEAR" not in cols or "QUARTER" not in cols:
            continue
        for _, r in df.iterrows():
            try:
                y, q = int(r[cols["YEAR"]]), int(r[cols["QUARTER"]])
            except (TypeError, ValueError):
                continue
            vals = {}
            for h in range(1, 7):
                c = cols.get(f"{var}{h}")
                v = pd.to_numeric(r[c], errors="coerce") if c is not None else np.nan
                vals[f"h{h}"] = float(v) if pd.notna(v) else np.nan
            if all(np.isnan(v) for v in vals.values()):
                continue
            rows.append({"survey": f"{y}Q{q}", "year": y, "quarter": q, "avail": spf_avail(y, q).strftime("%Y-%m-%d"),
                         "var": var, **vals, "source": source})
    return pd.DataFrame(rows)


def parse_steo(xls, vintage: pd.Timestamp, source: str) -> pd.DataFrame:
    """Tìm dòng mã WTIPUUS (giá dầu WTI, USD/thùng) trong tệp STEO, đọc tiêu đề năm và tháng ở các dòng trên."""
    book = pd.read_excel(xls, sheet_name=None, header=None)
    for _, df in book.items():
        a = df.astype(str)
        hit = np.argwhere(a.apply(lambda col: col.str.strip().eq("WTIPUUS")).to_numpy())
        if not len(hit):
            continue
        ri = int(hit[0][0])
        mrow = None
        for j in range(ri - 1, -1, -1):
            if sum(str(v).strip()[:3] in MON_TITLE for v in df.iloc[j]) >= 12:
                mrow = j
                break
        if mrow is None:
            continue
        yrow = None
        for j in range(mrow - 1, -1, -1):
            if any(re.fullmatch(r"(19|20)\d\d(\.0)?", str(v).strip()) for v in df.iloc[j]):
                yrow = j
                break
        if yrow is None:
            continue
        years = pd.to_numeric(df.iloc[yrow], errors="coerce").ffill()
        out = []
        for c in range(df.shape[1]):
            m = str(df.iat[mrow, c]).strip()[:3]
            if m not in MON_TITLE or pd.isna(years.iloc[c]):
                continue
            v = pd.to_numeric(df.iat[ri, c], errors="coerce")
            if pd.isna(v):
                continue
            t = pd.Timestamp(year=int(years.iloc[c]), month=MON_TITLE.index(m) + 1, day=1)
            out.append({"vintage": vintage.strftime("%Y-%m"), "avail": eia_avail(vintage).strftime("%Y-%m-%d"),
                        "target": t.strftime("%Y-%m"), "wti": float(v), "source": source})
        if out:
            return pd.DataFrame(out)
    return pd.DataFrame()


def load_spf(path: Path = SPF_CSV) -> pd.DataFrame:
    try:
        d = pd.read_csv(path, parse_dates=["avail"])
    except (OSError, ValueError):
        return pd.DataFrame()
    return d


def load_eia(path: Path = EIA_CSV) -> pd.DataFrame:
    try:
        d = pd.read_csv(path, parse_dates=["avail"])
    except (OSError, ValueError):
        return pd.DataFrame()
    return d


def eia_expected(d: pd.DataFrame, ahead: int = 4) -> pd.Series:
    """Theo từng bản STEO: log(giá WTI dự báo cho tháng m+ahead / giá tháng m-1 trong cùng bản), tức mức tăng EIA kỳ vọng."""
    out = {}
    for vin, g in d.groupby("vintage"):
        v = pd.Timestamp(vin + "-01")
        s = g.set_index("target")["wti"]
        a = (v - pd.DateOffset(months=1)).strftime("%Y-%m")
        b = (v + pd.DateOffset(months=ahead)).strftime("%Y-%m")
        if a in s and b in s and s[a] > 0 and s[b] > 0:
            out[eia_avail(v)] = float(np.log(s[b] / s[a]))
    return pd.Series(out).sort_index()


def spf_series(d: pd.DataFrame, var: str, fn) -> pd.Series:
    g = d[d["var"] == var].sort_values("avail")
    if g.empty:
        return pd.Series(dtype=float)
    return pd.Series([fn(r) for _, r in g.iterrows()], index=pd.DatetimeIndex(g["avail"])).dropna()


def expert_signals(spf: pd.DataFrame | None = None, eia: pd.DataFrame | None = None) -> dict[str, pd.Series]:
    """Các tín hiệu từ chuyên gia, đánh chỉ số theo ngày đã biết. Tên là tên yếu tố hiện trên web."""
    spf = load_spf() if spf is None else spf
    eia = load_eia() if eia is None else eia
    out: dict[str, pd.Series] = {}
    if not spf.empty:
        out["SPF: lợi suất 10 năm kỳ vọng đổi trong 1 năm"] = spf_series(spf, "TBOND", lambda r: r["h6"] - r["h2"])
        out["SPF: lãi suất 3 tháng kỳ vọng đổi trong 1 năm"] = spf_series(spf, "TBILL", lambda r: r["h6"] - r["h2"])
        out["SPF: lạm phát CPI kỳ vọng 1 năm tới"] = spf_series(spf, "CPI", lambda r: np.nanmean([r["h3"], r["h4"], r["h5"], r["h6"]]))
        out["SPF: thất nghiệp kỳ vọng đổi trong 1 năm"] = spf_series(spf, "UNEMP", lambda r: r["h6"] - r["h2"])
    if not eia.empty:
        out["EIA: giá dầu kỳ vọng sau 4 tháng"] = eia_expected(eia)
    return {k: v for k, v in out.items() if len(v) >= 8}


def on_calendar(sig: pd.Series, idx: pd.DatetimeIndex) -> pd.Series:
    """Giá trị đã biết trước mỗi phiên: bản gần nhất có ngày biết <= hôm trước."""
    s = sig[~sig.index.duplicated(keep="last")].sort_index()
    s = s.reindex(s.index.union(idx)).ffill().shift(1).reindex(idx)
    # bản quá cũ (hơn 8 tháng, tức đã lỡ ít nhất hai kỳ khảo sát) thì coi như không có
    last = pd.Series(sig.index, index=sig.index).reindex(sig.index.union(idx)).ffill().shift(1).reindex(idx)
    stale = (idx - pd.DatetimeIndex(last)).days > 240
    s[np.asarray(stale)] = np.nan
    return s
