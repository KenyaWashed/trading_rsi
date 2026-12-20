"""Backtest theo nến M15 cho chiến lược RSI PK DCA dương.

Các điểm làm cho kết quả "đúng" hơn bản cũ:
- Tín hiệu xét khi nến M15 ĐÓNG, khớp lệnh ở giá MỞ nến kế tiếp.
- Giá nến là giá Bid; lệnh MUA khớp ở Ask = Bid + spread, lệnh BÁN đóng ở Ask.
- Cắt lỗ trong nến: nếu giá mở đã vượt SL (gap) thì khớp ở giá mở, không ở SL.
- SL được dời (hoà vốn, trailing) chỉ sau khi nến đóng, có hiệu lực từ nến sau,
  tránh dùng đỉnh của nến để dời SL rồi lại cắt chính nến đó.
- ATR/EMA khung H1/H4 chỉ lấy từ nến đã đóng (xem data.build_frames).
- Sụt giảm equity tính theo giá xấu nhất trong nến (low cho MUA, high cho BÁN).

Vẫn khác Strategy Tester MT5 "tick thật": không mô phỏng giãn spread theo tick, không
tính swap qua đêm, không mô phỏng ký quỹ. Hãy so với báo cáo MT5 bằng
``scripts/xauusd_compare_mt5.py``.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

from .strategy import StrategyParams


@dataclass(frozen=True)
class BacktestConfig:
    initial_balance: float = 10_000.0
    lot_mode: str = "fixed"  # "fixed" | "risk"
    fixed_lot: float = 1.0
    risk_pct: float = 0.5
    max_lot: float = 100.0
    lot_step: float = 0.01
    contract_size: float = 100.0  # 1 lot chuẩn = 100 oz
    spread: float = 0.25  # USD/oz
    commission_per_lot: float = 0.0  # USD mỗi lot mỗi chiều
    slippage: float = 0.0  # USD/oz cộng thêm khi khớp lệnh thị trường và khi cắt lỗ
    stop_out_pct: float = 0.0  # equity xấu nhất <= % vốn đầu thì coi như cháy tài khoản
    # phí qua đêm (swap), % mỗi năm trên giá trị lệnh, tính khi qua ngày giờ máy chủ (UTC+3), thứ Tư tính 3 đêm.
    # Mặc định 0 như tài khoản không swap (Exness có cho vàng); đặt số dương để mô phỏng sàn có thu swap.
    swap_long_pct_yr: float = 0.0
    swap_short_pct_yr: float = 0.0
    # chặn lỗ trong ngày: equity xấu nhất trong ngày (giờ máy chủ) tụt quá X% so với đầu ngày thì đóng hết cụm
    # và không mở lệnh mới tới hết ngày. 0 = tắt.
    daily_loss_cap_pct: float = 0.0
    # khung giờ không mở lệnh mới (tin Mỹ): tuple các cặp (bắt đầu, kết thúc) dạng chuỗi giờ UTC
    news_windows: tuple = ()
    # không mở lệnh mới khi spread của nến lớn hơn mức này (USD/oz), 0 = tắt. Cần cột spread_px theo nến.
    max_entry_spread: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Cluster:
    side: int  # +1 MUA, -1 BÁN
    lot: float
    opened_at: pd.Timestamp
    entries: list[float] = field(default_factory=list)
    entry_times: list[pd.Timestamp] = field(default_factory=list)
    lots: list[float] = field(default_factory=list)
    sl: float = math.nan
    tp: float = math.nan
    best: float = math.nan
    last_add: float = math.nan
    step: float = math.nan  # 1 ATR H1 lúc mở cụm
    atr_open: float = math.nan
    breakeven: bool = False
    trailing: bool = False

    @property
    def n(self) -> int:
        return len(self.entries)

    def avg(self) -> float:
        w = np.asarray(self.lots)
        return float(np.dot(np.asarray(self.entries), w) / w.sum())


@dataclass
class BacktestResult:
    params: StrategyParams
    config: BacktestConfig
    trades: pd.DataFrame
    clusters: pd.DataFrame
    equity: pd.DataFrame  # theo nến: balance, equity (đóng nến), equity_worst
    metrics: dict

    def summary(self) -> dict:
        return {"params": self.params.to_dict(), "config": self.config.to_dict(), "metrics": self.metrics}


def _round_lot(x: float, cfg: BacktestConfig) -> float:
    lot = math.floor(x / cfg.lot_step + 1e-9) * cfg.lot_step
    return float(min(max(lot, cfg.lot_step), cfg.max_lot))


def _pivots(values: np.ndarray, i: int, span: int, highs: bool) -> int | None:
    """Trả về chỉ số pivot vừa được xác nhận tại nến i (pivot ở i-span), hoặc None."""
    j = i - span
    if j - span < 0:
        return None
    window = values[j - span : i + 1]
    if not np.all(np.isfinite(window)):
        return None
    centre = values[j]
    others = np.delete(window, span)
    if highs and centre > others.max():
        return j
    if not highs and centre < others.min():
        return j
    return None


def run_backtest(m15: pd.DataFrame, params: StrategyParams | None = None, config: BacktestConfig | None = None) -> BacktestResult:
    p = params or StrategyParams()
    cfg = config or BacktestConfig()
    need = ["open", "high", "low", "close", "rsi", "atr_h1", "ema_h1", "ema_h4"]
    missing = [c for c in need if c not in m15.columns]
    if missing:
        raise ValueError(f"Thiếu cột {missing}; hãy dùng data.build_frames trước")

    idx = m15.index
    o, h, l, c = (m15[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    r = m15["rsi"].to_numpy(float)
    a = m15["atr_h1"].to_numpy(float)
    e1 = m15["ema_h1"].to_numpy(float)
    e4 = m15["ema_h4"].to_numpy(float)
    # spread theo nến nếu dữ liệu có (xuất từ MT5: cột spread_px = spread điểm × point), không thì cố định
    sp_arr = m15["spread_px"].fillna(cfg.spread).to_numpy(float) if "spread_px" in m15.columns else np.full(len(m15), cfg.spread)
    # bộ lọc chiều từ khung lớn (tuỳ chọn): cột dir_ok theo nến, 2 = cho cả hai chiều, 1 = chỉ mua, -1 = chỉ bán, 0 = không vào
    dir_arr = m15["dir_ok"].fillna(2).to_numpy(int) if "dir_ok" in m15.columns else None
    sp = cfg.spread
    cs = cfg.contract_size
    n = len(m15)

    balance = cfg.initial_balance
    open_cl: dict[int, Cluster | None] = {1: None, -1: None}
    pending_entry: dict[int, float] = {}  # side -> ATR lúc ra tín hiệu
    pending_add: dict[int, bool] = {}
    pause_until = {1: -1, -1: -1}
    piv_hi: list[int] = []
    piv_lo: list[int] = []
    trades: list[dict] = []
    clusters: list[dict] = []
    bal_arr = np.empty(n)
    eq_arr = np.empty(n)
    eqw_arr = np.empty(n)

    def fill_price(side: int, bid: float, opening: bool) -> float:
        # mở MUA / đóng BÁN khớp ở Ask; mở BÁN / đóng MUA khớp ở Bid
        ask_side = (side == 1) == opening
        px = bid + sp if ask_side else bid
        slip = cfg.slippage
        return px + slip if ask_side else px - slip

    def open_order(cl: Cluster, i: int, lot: float) -> None:
        nonlocal balance
        px = fill_price(cl.side, o[i], opening=True)
        cl.entries.append(px)
        cl.entry_times.append(idx[i])
        cl.lots.append(lot)
        cl.last_add = px
        balance -= cfg.commission_per_lot * lot

    def close_cluster(side: int, i: int, bid_exit: float, reason: str) -> None:
        nonlocal balance
        cl = open_cl[side]
        assert cl is not None
        exit_px = fill_price(side, bid_exit, opening=False)
        pnl_total = 0.0
        for ep, et, lt in zip(cl.entries, cl.entry_times, cl.lots, strict=True):
            gross = side * (exit_px - ep) * lt * cs
            pnl = gross - 2.0 * cfg.commission_per_lot * lt  # hoa hồng mở + đóng
            pnl_total += pnl
            trades.append({
                "side": "BUY" if side == 1 else "SELL", "open_time": et, "close_time": idx[i],
                "entry": ep, "exit": exit_px, "lot": lt, "pnl": pnl, "reason": reason,
            })
        balance += pnl_total + cfg.commission_per_lot * sum(cl.lots)  # phần hoa hồng mở đã trừ lúc mở lệnh
        clusters.append({
            "side": "BUY" if side == 1 else "SELL", "open_time": cl.opened_at, "close_time": idx[i],
            "orders": cl.n, "lot": cl.lot, "pnl": pnl_total, "reason": reason, "breakeven": cl.breakeven,
            "entry": cl.entries[0], "avg": cl.avg(), "exit": exit_px,
        })
        open_cl[side] = None

    def floating(i_price_bid: float, side: int) -> float:
        cl = open_cl[side]
        if cl is None:
            return 0.0
        exit_px = i_price_bid if side == 1 else i_price_bid + sp
        return sum(side * (exit_px - ep) * lt * cs for ep, lt in zip(cl.entries, cl.lots, strict=True))

    blown = False
    last_atr = math.nan
    srv_day = (idx + pd.Timedelta(hours=3)).normalize() if n else idx
    swap_on = cfg.swap_long_pct_yr > 0 or cfg.swap_short_pct_yr > 0
    day_start_eq = balance
    day_locked = False
    news_block = np.zeros(n, dtype=bool)
    if cfg.news_windows and n:
        for a_, b_ in cfg.news_windows:
            ta, tb = pd.Timestamp(a_), pd.Timestamp(b_)
            if idx.tz is None:
                ta, tb = ta.tz_localize(None), tb.tz_localize(None)
            lo_, hi_ = idx.searchsorted(ta), idx.searchsorted(tb, side="right")
            news_block[lo_:hi_] = True
    for i in range(n):
        if blown:
            bal_arr[i] = eq_arr[i] = eqw_arr[i] = balance
            continue
        if i > 0 and srv_day[i] != srv_day[i - 1]:
            day_start_eq = eq_arr[i - 1]
            day_locked = False
        if swap_on and i > 0 and srv_day[i] != srv_day[i - 1]:
            nights = 3 if srv_day[i].weekday() == 3 else 1  # qua đêm thứ Tư sang thứ Năm tính 3 đêm
            for side in (1, -1):
                cl = open_cl[side]
                if cl is not None:
                    rate = cfg.swap_long_pct_yr if side == 1 else cfg.swap_short_pct_yr
                    balance -= sum(ep * lt * cs for ep, lt in zip(cl.entries, cl.lots, strict=True)) * rate / 100.0 / 360.0 * nights
        sp = max(float(sp_arr[i]), 0.0)
        # 1) Khớp lệnh chờ ở giá mở nến i
        for side in (1, -1):
            if side in pending_entry and open_cl[side] is None and math.isfinite(o[i]):
                atr_sig = pending_entry.pop(side)
                if cfg.lot_mode == "risk":
                    lot = _round_lot(balance * cfg.risk_pct / 100.0 / (p.sl_atr * atr_sig * cs), cfg)
                else:
                    lot = _round_lot(cfg.fixed_lot, cfg)
                cl = Cluster(side=side, lot=lot, opened_at=idx[i], step=p.add_step_atr * atr_sig, atr_open=atr_sig)
                open_order(cl, i, lot)
                ref = cl.entries[0]
                cl.sl = ref - side * p.sl_atr * atr_sig
                if p.negative_grid:
                    cl.sl = math.nan
                    cl.tp = ref + side * p.grid_take_profit_atr * atr_sig
                cl.best = ref
                cl.trailing = p.trail_from_first
                open_cl[side] = cl
            elif side in pending_entry:
                pending_entry.pop(side)
            if pending_add.pop(side, False) and open_cl[side] is not None:
                cl = open_cl[side]
                lot = cl.lot * (p.grid_lot_multiplier ** cl.n) if p.negative_grid else cl.lot
                open_order(cl, i, _round_lot(lot, cfg))
                if not p.negative_grid and p.enable_dca and not cl.breakeven and cl.n >= p.breakeven_after_adds + 1:
                    # giống EA: dời hoà vốn ngay khi lệnh nhồi khớp, kèm trailing theo giá tốt nhất tới nến trước
                    be = cl.avg()
                    cl.sl = max(cl.sl, be) if side == 1 else min(cl.sl, be)
                    cl.breakeven = True
                    cl.trailing = True
                    if math.isfinite(last_atr):
                        cand = cl.best - side * p.trail_atr * last_atr
                        cl.sl = max(cl.sl, cand) if side == 1 else min(cl.sl, cand)
                if p.negative_grid:
                    avg = cl.avg()
                    cl.tp = avg + side * p.grid_take_profit_atr * cl.atr_open
                    if cl.n >= p.max_orders:
                        cl.sl = cl.entries[-1] - side * p.grid_stop_beyond_last_atr * cl.atr_open

        # 2) Cắt lỗ / chốt lời trong nến i
        for side in (1, -1):
            cl = open_cl[side]
            if cl is None:
                continue
            if side == 1:
                if math.isfinite(cl.sl) and o[i] <= cl.sl:
                    close_cluster(1, i, o[i], "SL_GAP")
                elif math.isfinite(cl.sl) and l[i] <= cl.sl:
                    close_cluster(1, i, cl.sl, "SL")
                elif math.isfinite(cl.tp) and h[i] >= cl.tp:
                    close_cluster(1, i, max(cl.tp, o[i]), "TP")
            else:
                ask_o, ask_h, ask_l = o[i] + sp, h[i] + sp, l[i] + sp
                if math.isfinite(cl.sl) and ask_o >= cl.sl:
                    close_cluster(-1, i, o[i], "SL_GAP")
                elif math.isfinite(cl.sl) and ask_h >= cl.sl:
                    close_cluster(-1, i, cl.sl - sp, "SL")
                elif math.isfinite(cl.tp) and ask_l <= cl.tp:
                    close_cluster(-1, i, min(cl.tp, ask_o) - sp, "TP")

        # equity xấu nhất trong nến (trước khi cập nhật SL)
        worst = balance + floating(l[i], 1) + floating(h[i], -1)
        if worst <= cfg.initial_balance * cfg.stop_out_pct / 100.0 and not blown:
            # cháy tài khoản: đóng mọi cụm ở giá xấu nhất của nến, ngừng giao dịch
            for side in (1, -1):
                if open_cl[side] is not None:
                    close_cluster(side, i, l[i] if side == 1 else h[i], "STOP_OUT")
            blown = True
            worst = balance

        if cfg.daily_loss_cap_pct > 0 and not day_locked and worst <= day_start_eq * (1 - cfg.daily_loss_cap_pct / 100.0):
            # chạm chặn lỗ ngày: đóng hết ở mức chặn (xấp xỉ), khoá lệnh mới tới hết ngày
            for side in (1, -1):
                if open_cl[side] is not None:
                    close_cluster(side, i, c[i], "DAILY_CAP")
            pending_entry.clear()
            pending_add.clear()
            day_locked = True
            worst = min(worst, balance)

        # 3) Khi nến đóng: quản lý cụm đang mở
        atr_i = a[i]
        for side in (1, -1):
            cl = open_cl[side]
            if cl is None or not math.isfinite(atr_i):
                continue
            px_close = c[i] if side == 1 else c[i] + sp
            if p.negative_grid:
                if cl.n < p.max_orders and side * (px_close - cl.last_add) <= -cl.step:
                    pending_add[side] = True
                continue
            cl.best = max(cl.best, h[i]) if side == 1 else min(cl.best, l[i] + sp)
            if p.enable_dca and cl.n < p.max_orders and side * (px_close - cl.last_add) >= cl.step:
                pending_add[side] = True
            if not cl.breakeven and cl.n >= p.breakeven_after_adds + 1 and p.enable_dca:
                be = cl.avg()
                cl.sl = max(cl.sl, be) if side == 1 else min(cl.sl, be)
                cl.breakeven = True
                cl.trailing = True
            if cl.trailing:
                cand = cl.best - side * p.trail_atr * atr_i
                cl.sl = max(cl.sl, cand) if side == 1 else min(cl.sl, cand)

        # 4) Phân kỳ: cập nhật pivot đã xác nhận
        if p.divergence_pause:
            jh = _pivots(h, i, p.pivot_span, highs=True)
            if jh is not None:
                piv_hi.append(jh)
                if len(piv_hi) >= 2 and jh - piv_hi[-2] <= p.divergence_lookback:
                    j0 = piv_hi[-2]
                    if h[jh] > h[j0] and r[jh] < r[j0]:  # phân kỳ âm: chặn MUA
                        pause_until[1] = i + p.pause_bars
            jl = _pivots(l, i, p.pivot_span, highs=False)
            if jl is not None:
                piv_lo.append(jl)
                if len(piv_lo) >= 2 and jl - piv_lo[-2] <= p.divergence_lookback:
                    j0 = piv_lo[-2]
                    if l[jl] < l[j0] and r[jl] > r[j0]:  # phân kỳ dương: chặn BÁN
                        pause_until[-1] = i + p.pause_bars

        # 5) Tín hiệu lệnh đầu (khớp ở nến sau)
        spread_ok = cfg.max_entry_spread <= 0 or float(sp_arr[i]) <= cfg.max_entry_spread
        if spread_ok and not day_locked and not news_block[i] and i >= 1 and math.isfinite(r[i]) and math.isfinite(r[i - 1]) and math.isfinite(atr_i) and atr_i > 0:
            for side in (1, -1):
                if open_cl[side] is not None or side in pending_entry:
                    continue
                if (side == 1 and not p.allow_buy) or (side == -1 and not p.allow_sell):
                    continue
                if dir_arr is not None and dir_arr[i] != 2 and dir_arr[i] != side:
                    continue
                if i <= pause_until[side]:
                    continue
                if p.use_ema_h4 and not (math.isfinite(e4[i]) and side * (c[i] - e4[i]) > 0):
                    continue
                if p.use_ema_h1 and not (math.isfinite(e1[i]) and side * (c[i] - e1[i]) > 0):
                    continue
                if side == 1:
                    sig = r[i - 1] < p.rsi_buy_level <= r[i]
                else:
                    sig = r[i - 1] > p.rsi_sell_level >= r[i]
                if sig and i + 1 < n:
                    pending_entry[side] = float(atr_i)

        if math.isfinite(atr_i):
            last_atr = float(atr_i)
        bal_arr[i] = balance
        eq_arr[i] = balance + floating(c[i], 1) + floating(c[i], -1)
        eqw_arr[i] = min(worst, eq_arr[i])

    # đóng mọi cụm còn mở ở giá đóng nến cuối
    for side in (1, -1):
        if open_cl[side] is not None:
            close_cluster(side, n - 1, c[n - 1], "END")
    if n:
        bal_arr[-1] = balance
        eq_arr[-1] = balance
        eqw_arr[-1] = min(eqw_arr[-1], balance)

    equity = pd.DataFrame({"balance": bal_arr, "equity": eq_arr, "equity_worst": eqw_arr}, index=idx)
    tdf = pd.DataFrame(trades)
    cdf = pd.DataFrame(clusters)
    from .metrics import compute_metrics

    metrics = compute_metrics(equity, tdf, cdf, cfg.initial_balance, m15)
    metrics["stopped_out"] = blown
    return BacktestResult(params=p, config=cfg, trades=tdf, clusters=cdf, equity=equity, metrics=metrics)
