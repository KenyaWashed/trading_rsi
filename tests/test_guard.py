"""Bộ chấm điểm khoá: đổi guard.py thì phải đổi mã băm ở đây, để mỗi lần sửa thước đo đều lộ ra khi review."""
import hashlib
from pathlib import Path

from trading_channels.market import guard

GUARD_SHA256 = "14dbca04e4a4051bb91fcd608484db23122c6b2cf7339c8e24c9b5e1e36cf302"


def test_guard_file_is_frozen():
    p = Path(guard.__file__)
    assert hashlib.sha256(p.read_bytes()).hexdigest() == GUARD_SHA256


def test_paired_detects_clear_win_and_noise():
    win = guard.paired([(5.0 + i % 3, 3.0 + i % 2) for i in range(40)])
    assert win["gain"] > 0 and win["p"] < 0.01
    noise = guard.paired([(5.0, 5.2), (5.0, 4.8)] * 20)
    assert noise["p"] >= 0.4


def test_clamp_keeps_path_inside_band_and_history():
    band = [[i, 90.0, 95.0, 100.0, 105.0, 110.0] for i in range(3)]
    path, n = guard.clamp([80.0, 100.0, 130.0], band, 100.0, "price", None)
    assert path == [90.0, 100.0, 110.0] and n == 2
    path, n = guard.clamp([100.0, 100.0, 109.0], band, 100.0, "price", 0.03)  # log move
    assert max(path) <= 103.05 and n == 1
