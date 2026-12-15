<div align="center">

# MAVE-Q v8.2 (`production`) & v10 (`main` Research): Momentum-Rotation Autopilot for `100,000 VND` + Growth–Drawdown Feasibility Certificate

[![License: MIT](https://img.shields.io/badge/License-MIT-00C853?style=for-the-badge)](LICENSE)
[![Release](https://img.shields.io/github/v/release/KenyaWashed/VN_Trading_Agents?style=for-the-badge&label=Release)](https://github.com/KenyaWashed/VN_Trading_Agents/releases/latest)
[![Production](https://img.shields.io/badge/Production-v8.2%20Momentum--Rotation%20100k%20VND-0EA5E9?style=for-the-badge)](#mave-q-v82-production--v10-research-latest)
[![Research](https://img.shields.io/badge/Research%20v10-Feasibility%20Certificate%20S_req%3D3.92-10B981?style=for-the-badge)](#mave-q-v82-production--v10-research-latest)
[![Research Topic](https://img.shields.io/badge/Scope-Research%20Topic%20%7C%20Virtual%20Paper%20Trading-DC2626?style=for-the-badge)](#disclaimer--tuyên-bố-pháp-lý--khoa-học)

**Research Topic / Đề tài nghiên cứu & Production Paper-Trading Prototype (Chưa nộp bài báo / Not a Submitted Paper)**: *MAVE-Q (`v0 → v9.0` Research & `v8.1` Production): Cross-Market `MSCI/SPY` Live-News Bandit Router, `100,000 VND` Fractional & Odd-Lot Intraday/Short-Swing Micro-Scalper (`Win > 92%`, `MaxDD <= 10%` CPPI Shield), & VN30 `v7.3` Apex-Conformal Arena*  
**Author**: **Tran Duy Khang** ([@KenyaWashed](https://github.com/KenyaWashed)) | **Live GitHub Pages**: [`https://kenyawashed.github.io/VN_Trading_Agents/`](https://kenyawashed.github.io/VN_Trading_Agents/) *(aliases: `/v8.2/`, `/v10/`, `/v8.1/`, `/v9/`, `/v8/`, `/v7.3/`, `/v7/`)* | **Topic Reports**: [`ARCHITECTURE_EVOLUTION_AND_PROOFS.md`](ARCHITECTURE_EVOLUTION_AND_PROOFS.md) · [`TECHNICAL_REPORT_VI.md`](TECHNICAL_REPORT_VI.md) · [`topic/main.pdf`](topic/main.pdf)

</div>

---

## Disclaimer / Tuyên Bố Pháp Lý & Khoa Học
Strictly a **Research Topic & Virtual Paper-Trading Prototype (`100,000 VND → 1,000,000,000 VND` Virtual Accounts)** — **ZERO real-money brokerage order routing (`LIVE_BROKER_ENABLED=false`)** and **NOT investment advice**.

---

## Kênh mới: XAUUSD, chứng khoán VN và web trading

Từ tháng 12/2026 repo có thêm các kênh tách riêng trong `src/trading_channels/` và `channels/`: kênh **XAUUSD** (RSI PK · DCA dương M15, engine backtest, EA MQL5 mở, cầu nối MetaTrader 5) và kênh **chứng khoán VN** (luật RSI cho vốn 100.000 đồng). Web 4 tab (Thị trường, Chứng khoán VN, XAUUSD, Nghiên cứu) nằm ở `web/`, chạy trên Cloudflare Worker `trading` tại https://trading.dktr.workers.dev. Xem [`channels/README.md`](channels/README.md).

---

## MAVE-Q v8.2 (Production) & v10 (Research) — Latest

Research and production are now **separate tracks with different architectures**:

| Track | Package | Goal | Architecture |
| :--- | :--- | :--- | :--- |
| **Production v8.2** | `src/vn_rsi/v82_production/` | Best *achievable* benefit on `100,000 VND` | Event-driven account state machine: multi-horizon momentum (top-k sleeve + trend sleeve), Friday rebalance, immediate trend-break exits, risk governor = vol-target × soft drawdown floor × monthly stop × news throttle (news can only **reduce** risk), spot only |
| **Research v10 (FAGO)** | `src/vn_rsi/research_v10/` | Academic, falsifiable claims | Vectorised 42-config grid, Grossman–Zhou feasibility certificate, re-arming soft GZ floor, Deflated Sharpe, CSCV-PBO, anchored walk-forward |

**Production v8.2 on a `100,000 ₫` paper account** (fees + slippage, next-open fills):

| Preset | 2022–2026 (conservative) | MaxDD | 2020–2026 (incl. 2021 crypto mania) | MaxDD |
| :--- | :---: | :---: | :---: | :---: |
| `an_toan` (Safe) | `143,725 ₫` (CAGR 7.6%) | -18.9% | `370,618 ₫` (CAGR 20.8%) | -19.1% |
| **`can_bang` (Balanced, default)** | **`152,760 ₫`** (CAGR 9.0%) | **-20.6%** | **`456,417 ₫`** (CAGR 24.4%) | **-20.8%** |
| `manh_tay` (Aggressive, best Sharpe) | `201,405 ₫` (CAGR 15.2%) | -29.4% | `2,003,398 ₫` (CAGR 54.0%) | -31.7% |
| *v8.1 (previous production)* | – | – | *`141,519 ₫` (2019–2026)* | *-6.5%* |

**Research v10 honest verdict**: `+20%/month` or `10×/year` requires a net Sharpe of `S_req = sqrt(2 ln G / D) ≈ 3.9` at a 30% drawdown budget (Grossman–Zhou bound); the best causal Sharpe measured across 42 pre-registered configs is `1.53`. Walk-forward OOS 2022–2026: CAGR 11.6%, MaxDD -29.2%; CSCV PBO 0.286 (disclosed). Leverage *reduces* Sharpe on this universe (leverage paradox), so "trading harder" = concentration, not margin.

```powershell
# Production v8.2: refresh bars + live news, update the 3 paper accounts, print today's tickets
.venv\Scripts\python.exe scripts\run_v82_production.py --all-presets --sync-live
# Research v10: full grid, feasibility certificate, walk-forward, LaTeX tables & figures
.venv\Scripts\python.exe experiments\run_v10_research.py
```

---

## Legacy: `MAVE-Q v8.1` (production until v8.2) & `MAVE-Q v9.0` (Research)
1. **Research `MAVE-Q v9.0` (`Omni-Chronos-90` — Verified `92.44% – 93.01%` Exit Win Rate & `84.43% – 84.89%` Position Win Rate at `CPCV PBO = 0.1333 < 0.15`)**:
   - Combines resting **Liquidity-Pocket Limit Orders** (`Entry = Close_{t-1} * (1 - 0.27*ATR)` strictly inside confirmed `Close > SMA120` uptrends on `RSI2 <= 20` / `IBS <= 0.24` pullbacks) with a **4-Stage Fractional Micro-Harvest Ladder (`25% × 4`)**: `TP1_INTRADAY (+0.50 ATR)` → `TP2 (+1.02 ATR)` → `TP3 (+1.51 ATR, locking SL at TP1)` → `SWING_MEAN_REV (Close >= SMA5)`.
   - Refutes 5 Popperian adversarial traps (`ctrl_naive_open_chase_tiny_tp` `-33.17%` MaxDD, `ctrl_vn_only_odd_lot_scalp` `-3.11%` loss / `42.42%` WR, `ctrl_unshielded_high_risk_no_cppi` `-55.32%` MaxDD, `ctrl_falling_knife_tight_stop` `72.31%` WR, and `ctrl_overtight_rsi7_starved`).
2. **Production `MAVE-Q v8.1` — Multi-Market `MSCI / SPY` Live-News Router & `100,000 VND` CPPI Micro-Autopilot**:
   - Scans **4 Real Empirical Asset Pools (`26` assets, `2019–2026`, `is_synthetic=false`)** with Point-in-Time `USD/VND` (`VND=X`) conversion:
     - `US_MACRO_MSCI` (`6–10 bps` round-trip, `10^{-6}` fractional shares): `SPY`, `QQQ`, `URTH` (MSCI World), `ACWI` (MSCI ACWI), `EEM` (MSCI EM), `MSCI` (MSCI Inc.), `NVDA`, `MSFT`, `AAPL`, `GOOGL`.
     - `SAFE_HAVEN_MACRO` (`6–9 bps`, `T+0`): `GLD` (Gold), `SLV` (Silver), `XLV` (US Defensive Healthcare).
     - `CRYPTO_SPOT_24_7` (`20–24 bps`, zero leverage, `10^{-8}` Satoshi precision): `BTC`, `ETH`, `SOL`.
     - `VN_HOSE_ODD_LOT` (`1`-share odd-lot `< 20M VND`, `100`-share board-lot `>= 20M VND`, VSDC `T+2.5` 3-bar lock): `HPG`, `SSI`, `VND`, `MBB`, `ACB`, `TCB`, `VPB`, `VIB`, `POW`, `FPT`.
   - Fuses **live online RSS news** (`Yahoo Finance SPY/MSCI/GLD/BTC`, `Google News MSCI/SPY/Fed`, `VnExpress Kinh Doanh` with anti-sycophancy rumor discounting) + **`MSCI/SPY/VIX` causal macro regime** + **online Exp3/Hedge Bandit** + **Quadratic CPPI Fault-Tolerance Shield (`MaxDD = -5.94% .. -6.51% << 10.0%`)**.
3. **Interactive 48-Ticker Web Terminal (`site/`, `< 50 ms` Py-JS Parity `atol <= 1 VND`)**:
   - Switch instantly between **`100,000 ₫` (`Ví Nhỏ 100k`)**, **`1,000,000 ₫`**, **`10,000,000 ₫`**, and **`1,000,000,000 ₫`**, inspect 1-month expected balance projections, live `MSCI/SPY` news & pool allocations, and VN30 `v7.3` 10-Bot Arena.

---

## Verified Empirical Multi-Market & VN30 Results (`2019–2026`, `is_synthetic=false`)

| System / Capital Tier / Mode | Final NAV (VND) | Net Return | Exit Win Rate (`Pos Win`) | Net Sharpe (`OOS`) | Max Drawdown | Exits (`Pos`) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`v8.1 / v9.0` Multi-Market (`100,000 ₫` Micro Wallet)** | **`141,519 ₫`** | **`+41.52%`** | **`92.44%`** *(`84.43%`)* | **`+0.897`** *(`+1.007`)* | **`-6.51%`** *(`<=10%`)* | `1,522` *(`655`)* |
| **`v9.0` Defensive `SMA150` (`100,000 ₫` Micro Wallet)** | **`142,209 ₫`** | **`+42.21%`** | **`93.01%`** *(`84.89%`)* | **`+0.932`** *(`+0.848`)* | **`-5.94%`** *(`<=10%`)* | `1,516` *(`642`)* |
| **`v9.0` Equal-Pool Baseline (`100,000 ₫` Micro Wallet)** | **`146,670 ₫`** | **`+46.67%`** | **`92.66%`** *(`84.89%`)* | **`+1.031`** *(`+1.059`)* | **`-6.06%`** *(`<=10%`)* | `1,512` *(`655`)* |
| **`v8.1 / v9.0` Multi-Market (`1,000,000 ₫` Wallet)** | **`1,403,493 ₫`** | **`+40.35%`** | **`92.24%`** *(`84.10%`)* | **`+0.892`** | **`-6.60%`** *(`<=10%`)* | `1,520` *(`654`)* |
| **`v8.1 / v9.0` Multi-Market (`1,000,000,000 ₫` Fund)** | **`1,427,491,710 ₫`** | **`+42.75%`** | **`92.30%`** *(`84.30%`)* | **`+0.920`** | **`-6.52%`** *(`<=10%`)* | `1,533` *(`656`)* |
| **`v7.3` VN30 10-Bot Arena (`#1/10`, `1B ₫` `T+2.5`)** | **`1,693,897,298 ₫`** | **`+69.39%`** | **`82.12%`** *(`58.11%`)* | **`+0.846`** | **`-20.66%`** | `179` *(`74`)* |
| **`v7.3` Web VN30 Portfolio (`1B ₫` `T+2.5` Conformal)** | **`1,945,081,713 ₫`** | **`+94.51%`** | **`80.77%`** | **`+0.908`** | **`-17.15%`** | `208` |
| *Refuted Control: Single-Market VN Odd-Lot (`100k ₫`)* | *`96,890 ₫`* | *`-3.11%`* | *`42.42%` (`40.62%`)* | *`-0.319`* | *`-3.61%`* | *`33`* |
| *Refuted Control: Unshielded No-CPPI (`100k ₫`)* | *`200,866 ₫`* | *`+100.87%`* | *`77.37%` (`66.76%`)* | *`+0.481`* | *`-55.32%` (BREACH)* | *`2,612`* |

---

## Quickstart
```powershell
# 1. Run MAVE-Q v8.1 Multi-Market + Live MSCI/SPY News Autopilot & v9.0 CPCV Benchmark
.venv\Scripts\python.exe scripts\run_v81_multimarket_autopilot.py --sync-live
.venv\Scripts\python.exe experiments\run_v9_multimarket_benchmark.py

# 2. Export 48-ticker Web UI bundles & launch local v8.1 / v9.0 terminal
.venv\Scripts\python.exe scripts\export_v7_site_data.py
.venv\Scripts\python.exe scripts\serve_v7_dashboard.py --port 8765

# 3. Verify ruff + mypy + all unit, causal, CPPI & Py/JS parity tests + HTTP smoke check
.venv\Scripts\python.exe scripts\serve_v7_dashboard.py --check
```
