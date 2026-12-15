"""Kiểm tra engine dự báo vĩ mô 3 tháng: thứ tự dải, không nhìn trước, hiệu chỉnh chỉ dùng quá khứ, sổ đóng băng."""

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from trading_channels.market import forecast as F  # noqa: E402


def _walk(n=1600, seed=0, start="2020-01-01", drift=0.0003, vol=0.012):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(start, periods=n)
    return pd.Series(100 * np.exp(np.cumsum(drift + vol * rng.standard_normal(n))), index=idx)


def test_issue_bands_ordered_and_horizon():
    s = _walk()
    fc = F.issue(s, F.SPECS["SPY"], asof=s.index[-1])
    assert len(fc["path"]) == F.H_TRADING
    for _, *q in fc["path"]:
        assert q == sorted(q)
    # dải rộng dần theo thời gian
    w = [r[5] - r[1] for r in fc["path"]]
    assert w[-1] > w[0]
    assert 0 <= fc["prob_up"] <= 1


def test_issue_ignores_future_data():
    s = _walk()
    asof = s.index[1200]
    a = F.issue(s, F.SPECS["SPY"], asof=asof)
    s2 = s.copy()
    s2.iloc[1201:] *= 3  # đổi tương lai, bản dự báo không được đổi
    b = F.issue(s2, F.SPECS["SPY"], asof=asof)
    assert a["path"] == b["path"]


def test_compare_counts_steps_after_issue():
    s = _walk()
    asof = s.index[1500]
    fc = F.issue(s, F.SPECS["SPY"], asof=asof)
    ck = F.compare(fc, s)
    assert ck["progress"] == min(F.H_TRADING, len(s) - 1501)
    assert ck["actual"][0]["date"] == s.index[1501].strftime("%Y-%m-%d")
    r = ck["actual"][0]
    q = fc["path"][0]
    assert r["in80"] == (q[1] <= r["actual"] <= q[5])


def test_calibration_uses_only_finished_past():
    s = _walk(n=1700)
    spec = F.SPECS["SPY"]
    past = []
    for d in F.month_starts(s, 40):
        if s.index[0] > d - pd.DateOffset(years=3):
            continue
        past.append(F.calibrated_issue(s, spec, d, past))
    asof = pd.Timestamp(past[-1]["issued"])
    a = F.calibrated_issue(s, spec, asof, past[:-1])
    # bản cũ chưa kết thúc trước asof không được đếm
    finished = [v for v in past[:-1] if F.compare(v["raw"], s[s.index <= asof]).get("done")]
    assert a["calib_n"] == len(finished)
    # thay đổi dữ liệu sau asof không đổi hệ số
    s2 = s.copy()
    s2[s2.index > asof] *= 0.5
    b = F.calibrated_issue(s2, spec, asof, past[:-1])
    assert a["calib"] == b["calib"]


def test_run_freezes_live_vintage(tmp_path):
    s = _walk(n=1700)
    ledger = tmp_path / "ledger.json"
    out1 = F.run({"SPY": s}, ledger, months_back=6, calib_months=24)
    saved = json.loads(ledger.read_text())
    live = saved["vintages"]["SPY"]
    assert len(live) == 1 and live[0]["origin"] == "phát hành thật"
    # chạy lại với dữ liệu thêm vài phiên trong cùng tháng: không phát hành thêm, không tính lại bản cũ
    extra = pd.Series([s.iloc[-1] * 1.01], index=[s.index[-1] + pd.offsets.BDay(1)])
    s2 = pd.concat([s, extra]) if extra.index[0].month == s.index[-1].month else s
    F.run({"SPY": s2}, ledger, months_back=6, calib_months=24)
    again = json.loads(ledger.read_text())["vintages"]["SPY"]
    assert again == live
    ser = out1["series"][0]
    assert ser["vintages"][-1]["origin"] == "phát hành thật"
    assert all("raw" not in v and "raw_path" not in v for v in ser["vintages"])
    assert ser["score"]["n"] >= 1
    best = ser["latest"]["best"]
    assert best["model"] in F.POINT_MODELS and len(best["path"]) == F.H_TRADING
    assert "points" not in ser["latest"]


def test_best_model_uses_only_finished_past():
    s = _walk(n=1700)
    spec = F.SPECS["SPY"]
    past = []
    for d in F.month_starts(s, 40):
        if s.index[0] > d - pd.DateOffset(years=3):
            continue
        past.append(F.calibrated_issue(s, spec, d, past))
    asof = pd.Timestamp(past[-1]["issued"])
    a = F.calibrated_issue(s, spec, asof, past[:-1])
    s2 = s.copy()
    s2[s2.index > asof] *= 0.5
    b = F.calibrated_issue(s2, spec, asof, past[:-1])
    assert a["best"]["model"] == b["best"]["model"] and a["best"]["err"] == b["best"]["err"]
