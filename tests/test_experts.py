import io

import numpy as np
import pandas as pd

from trading_channels.market import experts as ex


def test_parse_spf_reads_variable_sheets():
    buf = io.BytesIO()
    rows = [[2020, 1, 1.8, 1.7, 1.9, 2.0, 2.1, 2.2], [2020, 2, 0.7, 0.6, 0.8, 0.9, 1.0, 1.1]]
    with pd.ExcelWriter(buf) as w:
        pd.DataFrame(rows, columns=["YEAR", "QUARTER"] + [f"TBOND{h}" for h in range(1, 7)]).to_excel(w, sheet_name="TBOND", index=False)
        pd.DataFrame({"x": [1]}).to_excel(w, sheet_name="NOTES", index=False)
    buf.seek(0)
    d = ex.parse_spf(buf)
    assert list(d["survey"]) == ["2020Q1", "2020Q2"]
    assert d.loc[0, "avail"] == "2020-03-01" and d.loc[1, "avail"] == "2020-06-01"
    assert d.loc[1, "h6"] == 1.1


def test_parse_steo_finds_wti_row():
    hdr = [["Table 2"] + [""] * 13, ["", ""] + [2024] + [""] * 11,
           ["", ""] + ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
           ["WTIPUUS", "WTI"] + list(range(70, 82))]
    buf = io.BytesIO()
    pd.DataFrame(hdr).to_excel(buf, sheet_name="2tab", header=False, index=False)
    buf.seek(0)
    d = ex.parse_steo(buf, pd.Timestamp("2024-06-01"), "u")
    assert len(d) == 12 and d.loc[5, "target"] == "2024-06" and d.loc[5, "wti"] == 75
    assert d.loc[0, "avail"] == "2024-06-15"


def test_on_calendar_uses_only_known_values():
    sig = pd.Series([1.0, 2.0], index=pd.to_datetime(["2024-03-01", "2024-06-01"]))
    idx = pd.bdate_range("2024-02-26", "2024-06-05")
    s = ex.on_calendar(sig, idx)
    assert np.isnan(s[pd.Timestamp("2024-03-01")])  # chỉ biết từ phiên sau ngày phát hành
    assert s[pd.Timestamp("2024-03-04")] == 1.0
    assert s[pd.Timestamp("2024-06-03")] == 2.0
