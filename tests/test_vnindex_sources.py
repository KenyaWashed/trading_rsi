"""VN-Index: các nguồn API biểu đồ được thử lần lượt, dữ liệu sai bị loại."""
import httpx
import numpy as np
import pandas as pd
import pytest

from trading_channels.market import macro

N = 800
T = [1_600_000_000 + 86_400 * i for i in range(N)]
C = list(np.linspace(900, 1600, N))
UDF = {"t": T, "o": C, "h": C, "l": C, "c": C, "s": "ok"}


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_udf_frame_parses_and_checks():
    df = macro._check_vnindex(macro._udf_frame(UDF))
    assert len(df) == N and df["close"].iloc[-1] == pytest.approx(1600)


def test_falls_through_to_next_source():
    def handler(req):
        if "vndirect" in req.url.host:
            return httpx.Response(200, json={"s": "no_data"})
        if "entrade" in req.url.host:
            return httpx.Response(200, json=UDF)
        return httpx.Response(404)
    with _client(handler) as cl:
        assert len(macro.fetch_vnindex(cl)) == N


def test_tcbs_format():
    rows = [{"tradingDate": str(pd.Timestamp(t, unit="s").date()) + "T00:00:00.000Z", "open": c, "high": c, "low": c, "close": c} for t, c in zip(T, C)]
    def handler(req):
        if "tcbs" in req.url.host:
            return httpx.Response(200, json={"data": rows})
        return httpx.Response(500)
    with _client(handler) as cl:
        assert len(macro.fetch_vnindex(cl)) == N


def test_wrong_scale_rejected_and_errors_named():
    bad = dict(UDF, c=[x / 1000 for x in C])
    def handler(req):
        if "vndirect" in req.url.host:
            return httpx.Response(200, json=bad)
        return httpx.Response(403)
    with _client(handler) as cl, pytest.raises(RuntimeError) as e:
        macro.fetch_vnindex(cl)
    msg = str(e.value)
    assert "vndirect" in msg and "dnse: HTTP 403" in msg and "tcbs: HTTP 403" in msg
