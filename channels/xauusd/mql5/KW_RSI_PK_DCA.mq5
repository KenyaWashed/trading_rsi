//+------------------------------------------------------------------+
//| KW_RSI_PK_DCA.mq5                                                |
//| Bản cài đặt MỞ của chiến lược "RSI pullback + DCA dương" cho     |
//| XAUUSD khung M15, viết lại từ mô tả công khai trong hướng dẫn EA |
//| RSI PK · DCA Dương 4.60. Không dùng hay dịch ngược file .ex5.    |
//| Mục đích: chạy Strategy Tester (tick thật) để đối chiếu với      |
//| backtest Python trong src/trading_channels/xauusd.               |
//| Chưa biên dịch thử trong MetaEditor: hãy bấm Compile (F7) và báo |
//| lỗi nếu có.                                                      |
//+------------------------------------------------------------------+
#property copyright "KenyaWashed / trading_rsi"
#property version   "1.20"
#property description "RSI M15 pullback theo EMA200 H4+H1, DCA duong, hoa von, trailing ATR H1, loc chieu bo phieu D1"

#include <Trade/Trade.mqh>

input group "1. Lot va bat/tat"
input bool   InpEnableDCA          = true;   // Bat DCA duong (nhoi thuan chieu)
input int    InpLotMode            = 1;      // Kieu lot: 0 = co dinh, 1 = % rui ro (mac dinh: backtest 2016-2026 cho thay lot co dinh 1 lot/10.000 USD chay tai khoan)
input double InpFixedLot           = 0.02;   // Lot moi lenh (co dinh)
input double InpRiskPct            = 0.25;   // % rui ro moi lenh neu dinh SL (backtest 2016-2026: 0,25% sut sau nhat -53%, 0,5% -76%, 1% chay tai khoan)
input double InpMaxLot             = 1.0;    // Lot toi da moi lenh
input int    InpMaxOrders          = 6;      // So lenh toi da moi cum
input bool   InpAllowBuy           = true;   // Cho phep MUA
input bool   InpAllowSell          = true;   // Cho phep BAN
input long   InpMagic              = 20261215; // Magic

input group "2. DCA duong: cat lo, nhoi, chot"
input double InpSlAtr              = 1.0;    // SL lenh dau (x ATR H1)
input double InpAddStepAtr         = 1.0;    // Nhoi khi nen M15 dong di dung chieu X ATR H1
input int    InpBreakevenAfterAdds = 2;      // Doi SL hoa von sau lan nhoi thu
input double InpTrailAtr           = 3.0;    // Trailing cach gia tot nhat X ATR H1
input bool   InpTrailFromFirst     = false;  // Trailing ngay tu lenh dau

input group "3. Lenh dau va bo loc"
input int    InpRsiPeriod          = 14;
input double InpRsiBuy             = 45;     // MUA: RSI M15 xuong duoi roi cat len muc
input double InpRsiSell            = 55;     // BAN: RSI M15 len tren roi cat xuong muc
input int    InpAtrPeriod          = 14;
input int    InpEmaPeriod          = 200;
input bool   InpUseEmaH4           = true;
input bool   InpUseEmaH1           = true;
input bool   InpDivPause           = true;   // Phan ky nguoc chieu thi tam dung chieu do
input int    InpPauseBars          = 20;
input int    InpPivotSpan          = 3;
input int    InpDivLookback        = 60;
input int    InpSlippagePoints     = 30;

input group "4. An toan"
input int    InpMaxSpreadPoints    = 0;      // Khong mo/nhoi lenh khi spread lon hon (point), 0 = tat (spread tick that 2021-2026: loc 50 hay 80 point deu lam ket qua kem di)
input double InpDailyLossPct       = 0;      // Equity tut X% so voi dau ngay thi dong het va nghi het ngay, 0 = tat
input int    InpNewsBeforeMin      = 30;     // Khong mo lenh moi tu X phut TRUOC tin My quan trong (lich MT5), 0 = tat
input int    InpNewsAfterMin       = 90;     // ... toi X phut SAU tin (backtest 2018-2026: Sharpe 0,59 -> 0,70, sut sau nhat -53% -> -45%)

input group "5. Bo phieu 4 bot khung ngay (ban 1.20)"
input bool   InpVoteFilter         = true;   // Chi vao lenh theo chieu bo phieu D1 (RSI ngay, EMA50/200, Supertrend 10/3, Donchian 20/10)
input int    InpVoteMin            = 2;      // Can it nhat X phieu cung chieu; it hon thi khong mo lenh moi
// Backtest M15 spread that 2021-06..2026-05: Sharpe 0,53 -> 1,35, sut sau nhat -57% -> -22%; 2016-2021: Sharpe -0,05 -> 0,57.
// Phieu lay tu nen D1 da dong cach 1 phien (shift 2), giong backtest, de chac khong nhin truoc.

CTrade trade;
int hRsi = INVALID_HANDLE, hAtr = INVALID_HANDLE, hEma1 = INVALID_HANDLE, hEma4 = INVALID_HANDLE;
datetime lastBarTime = 0;

struct SideState
  {
   double            step;
   double            lastAdd;
   double            best;
   double            sl;
   double            lot;
   bool              be;
   bool              trailing;
   int               pauseUntil;   // so thu tu nen M15 (tuyet doi)
  };
SideState st[2];                    // 0 = MUA, 1 = BAN

int    pivHiBar = -1000000, pivLoBar = -1000000;
datetime dayStart = 0;
double   dayStartEquity = 0;
bool     dayLocked = false;
double pivHiPrice = 0, pivHiRsi = 0, pivLoPrice = 0, pivLoRsi = 0;

datetime voteDay = 0;
int      voteNow = 0;

//+------------------------------------------------------------------+
// Bo phieu 4 bot khung ngay, tinh lai moi khi co nen D1 moi. Ket qua: so phieu -4..4.
#define VN 700
double EmaAt(const double &x[], const int n, const int period, double &out[])
  {
   ArrayResize(out, n);
   double a = 2.0 / (period + 1.0), sum = 0;
   for(int i = 0; i < n; i++)
     {
      if(i < period - 1) { sum += x[i]; out[i] = EMPTY_VALUE; continue; }
      if(i == period - 1) { sum += x[i]; out[i] = sum / period; continue; }
      out[i] = a * x[i] + (1 - a) * out[i - 1];
     }
   return(out[n - 1]);
  }

int ComputeVote()
  {
   MqlRates rt[];
   ArraySetAsSeries(rt, false);
   int n = CopyRates(_Symbol, PERIOD_D1, 2, VN, rt);   // nen da dong, cu nhat truoc; phan tu cuoi la shift 2
   if(n < 260) return(0);
   double o[], h[], l[], c[];
   ArrayResize(o, n); ArrayResize(h, n); ArrayResize(l, n); ArrayResize(c, n);
   for(int i = 0; i < n; i++) { o[i] = rt[i].open; h[i] = rt[i].high; l[i] = rt[i].low; c[i] = rt[i].close; }
   // RSI14 Wilder
   double rs[]; ArrayResize(rs, n); rs[0] = 50;
   double ag = 0, al = 0;
   for(int i = 1; i < n; i++)
     {
      double d = c[i] - c[i - 1], g = d > 0 ? d : 0, lo = d < 0 ? -d : 0;
      if(i == 1) { ag = g; al = lo; } else { ag += (g - ag) / 14.0; al += (lo - al) / 14.0; }
      rs[i] = (al == 0) ? 100 : 100 - 100 / (1 + ag / al);
     }
   double e50[], e200[];
   EmaAt(c, n, 50, e50); EmaAt(c, n, 200, e200);
   // TR, ATR14 (SMA) cho luat RSI ngay; ATR10 (RMA) cho Supertrend
   double tr[], atr14[], atr10[];
   ArrayResize(tr, n); ArrayResize(atr14, n); ArrayResize(atr10, n);
   for(int i = 0; i < n; i++)
     {
      tr[i] = (i == 0) ? h[i] - l[i] : MathMax(h[i] - l[i], MathMax(MathAbs(h[i] - c[i - 1]), MathAbs(l[i] - c[i - 1])));
      if(i >= 13) { double s14 = 0; for(int k = i - 13; k <= i; k++) s14 += tr[k]; atr14[i] = s14 / 14.0; } else atr14[i] = EMPTY_VALUE;
      atr10[i] = (i == 0) ? tr[i] : atr10[i - 1] + (tr[i] - atr10[i - 1]) / 10.0;
     }
   // 1) luat RSI ngay: vi the quyet dinh o gia dong
   int side = 0, pending = 0; double stop = 0, best = 0;
   int rsiDec = 0;
   for(int i = 1; i < n; i++)
     {
      if(pending != 0 && side == 0 && atr14[i - 1] != EMPTY_VALUE)
        { side = pending; best = o[i]; stop = o[i] - side * 1.5 * atr14[i - 1]; }
      pending = 0;
      if(side != 0)
        {
         bool hit = (side > 0 && l[i] <= stop) || (side < 0 && h[i] >= stop);
         if(hit) side = 0;
         else if(atr14[i] != EMPTY_VALUE)
           {
            best = (side > 0) ? MathMax(best, h[i]) : MathMin(best, l[i]);
            double trail = best - side * 3.0 * atr14[i];
            if((side > 0 && trail > stop) || (side < 0 && trail < stop)) stop = trail;
           }
        }
      if(side == 0 && e200[i] != EMPTY_VALUE && atr14[i] != EMPTY_VALUE)
        {
         if(c[i] > e200[i] && rs[i - 1] < 45 && rs[i] >= 45) pending = 1;
         else if(c[i] < e200[i] && rs[i - 1] > 55 && rs[i] <= 55) pending = -1;
        }
      rsiDec = (side != 0) ? side : pending;
     }
   // 2) EMA50 tren EMA200 (chi mua)
   int ma = (e50[n - 1] != EMPTY_VALUE && e200[n - 1] != EMPTY_VALUE && e50[n - 1] > e200[n - 1]) ? 1 : 0;
   // 3) Supertrend 10/3
   double fu = 0, fd = 0; int trend = 1;
   for(int i = 0; i < n; i++)
     {
      double hl2 = (h[i] + l[i]) / 2, up = hl2 - 3.0 * atr10[i], dn = hl2 + 3.0 * atr10[i];
      if(i < 10) { fu = up; fd = dn; continue; }
      double pfu = fu, pfd = fd;
      fu = (c[i - 1] > pfu) ? MathMax(up, pfu) : up;
      fd = (c[i - 1] < pfd) ? MathMin(dn, pfd) : dn;
      if(trend == -1 && c[i] > pfd) trend = 1;
      else if(trend == 1 && c[i] < pfu) trend = -1;
     }
   // 4) Donchian 20/10
   int dc = 0;
   for(int i = 20; i < n; i++)
     {
      double hh = h[i - 20], ll = l[i - 20], hx = h[i - 10], lx = l[i - 10];
      for(int k = i - 20; k < i; k++) { hh = MathMax(hh, h[k]); ll = MathMin(ll, l[k]); }
      for(int k = i - 10; k < i; k++) { hx = MathMax(hx, h[k]); lx = MathMin(lx, l[k]); }
      bool el = c[i] > hh, xl = c[i] < lx, es = c[i] < ll, xs = c[i] > hx;
      if(dc == 1 && xl) dc = 0; else if(dc == -1 && xs) dc = 0;
      if(dc == 0) { if(el) dc = 1; else if(es) dc = -1; }
      else if(dc == 1 && es) dc = -1;
      else if(dc == -1 && el) dc = 1;
     }
   return(rsiDec + ma + trend + dc);
  }

bool VoteAllows(const int dir)
  {
   if(!InpVoteFilter) return(true);
   datetime d0 = iTime(_Symbol, PERIOD_D1, 0);
   if(d0 != voteDay) { voteNow = ComputeVote(); voteDay = d0; Print("KW_RSI_PK_DCA: phieu D1 = ", voteNow); }
   if(voteNow >= InpVoteMin) return(dir == 1);
   if(voteNow <= -InpVoteMin) return(dir == -1);
   return(false);
  }

//+------------------------------------------------------------------+
int OnInit()
  {
   hRsi  = iRSI(_Symbol, PERIOD_M15, InpRsiPeriod, PRICE_CLOSE);
   hAtr  = iATR(_Symbol, PERIOD_H1, InpAtrPeriod);
   hEma1 = iMA(_Symbol, PERIOD_H1, InpEmaPeriod, 0, MODE_EMA, PRICE_CLOSE);
   hEma4 = iMA(_Symbol, PERIOD_H4, InpEmaPeriod, 0, MODE_EMA, PRICE_CLOSE);
   if(hRsi == INVALID_HANDLE || hAtr == INVALID_HANDLE || hEma1 == INVALID_HANDLE || hEma4 == INVALID_HANDLE)
      return(INIT_FAILED);
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetDeviationInPoints(InpSlippagePoints);
   for(int s = 0; s < 2; s++)
     {
      st[s].step = 0; st[s].lastAdd = 0; st[s].best = 0; st[s].sl = 0; st[s].lot = 0;
      st[s].be = false; st[s].trailing = false; st[s].pauseUntil = -1;
     }
   return(INIT_SUCCEEDED);
  }

void OnDeinit(const int reason)
  {
   IndicatorRelease(hRsi); IndicatorRelease(hAtr); IndicatorRelease(hEma1); IndicatorRelease(hEma4);
  }

//+------------------------------------------------------------------+
double Buf(const int handle, const int shift)
  {
   double v[1];
   if(CopyBuffer(handle, 0, shift, 1, v) != 1) return(EMPTY_VALUE);
   return(v[0]);
  }

int AbsBar(const int shift) { return(Bars(_Symbol, PERIOD_M15) - 1 - shift); }

double NormLot(double lot)
  {
   double step = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   double vmin = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   double vmax = MathMin(SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX), InpMaxLot);
   lot = MathFloor(lot / step + 1e-9) * step;
   return(MathMax(vmin, MathMin(vmax, lot)));
  }

// dem lenh cua cum, gia trung binh, gia lenh moi nhat
int ClusterInfo(const int side, double &avg, double &newest)
  {
   double newestLot;
   return(ClusterInfoLot(side, avg, newest, newestLot));
  }

int ClusterInfoLot(const int side, double &avg, double &newest, double &newestLot)
  {
   int n = 0; double sumPx = 0, sumLot = 0; datetime tNew = 0; newest = 0; newestLot = 0;
   ENUM_POSITION_TYPE want = (side == 0) ? POSITION_TYPE_BUY : POSITION_TYPE_SELL;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong tk = PositionGetTicket(i);
      if(tk == 0 || !PositionSelectByTicket(tk)) continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol || PositionGetInteger(POSITION_MAGIC) != InpMagic) continue;
      if((ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE) != want) continue;
      double px = PositionGetDouble(POSITION_PRICE_OPEN), lt = PositionGetDouble(POSITION_VOLUME);
      sumPx += px * lt; sumLot += lt; n++;
      datetime t = (datetime)PositionGetInteger(POSITION_TIME);
      if(t >= tNew) { tNew = t; newest = px; newestLot = lt; }
     }
   avg = (sumLot > 0) ? sumPx / sumLot : 0;
   return(n);
  }

void ApplySL(const int side, const double sl)
  {
   ENUM_POSITION_TYPE want = (side == 0) ? POSITION_TYPE_BUY : POSITION_TYPE_SELL;
   double nsl = NormalizeDouble(sl, _Digits);
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong tk = PositionGetTicket(i);
      if(tk == 0 || !PositionSelectByTicket(tk)) continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol || PositionGetInteger(POSITION_MAGIC) != InpMagic) continue;
      if((ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE) != want) continue;
      double cur = PositionGetDouble(POSITION_SL);
      bool better = (cur == 0) || (side == 0 ? nsl > cur + _Point / 2 : nsl < cur - _Point / 2);
      if(better) trade.PositionModify(tk, nsl, PositionGetDouble(POSITION_TP));
     }
  }

bool OpenOrder(const int side, const double lot, const double sl)
  {
   double nsl = NormalizeDouble(sl, _Digits);
   if(side == 0) return(trade.Buy(lot, _Symbol, 0.0, nsl, 0.0, "KW_RSI_PK_DCA"));
   return(trade.Sell(lot, _Symbol, 0.0, nsl, 0.0, "KW_RSI_PK_DCA"));
  }

//+------------------------------------------------------------------+
void ManageCluster(const int side, const double atr)
  {
   double avg, newest, newestLot;
   int n = ClusterInfoLot(side, avg, newest, newestLot);
   if(n == 0) { st[side].be = false; st[side].trailing = false; st[side].step = 0; return; }
   if(st[side].step <= 0) // EA khoi dong lai giua chung: dung lai trang thai tu lenh dang mo
     {
      st[side].step = InpAddStepAtr * atr; st[side].lastAdd = newest; st[side].best = newest;
      st[side].trailing = InpTrailFromFirst; st[side].lot = NormLot(newestLot > 0 ? newestLot : InpFixedLot);
      st[side].sl = (side == 0) ? newest - InpSlAtr * atr : newest + InpSlAtr * atr;
     }
   double spread = SymbolInfoInteger(_Symbol, SYMBOL_SPREAD) * _Point;
   double hi = iHigh(_Symbol, PERIOD_M15, 1), lo = iLow(_Symbol, PERIOD_M15, 1), cl = iClose(_Symbol, PERIOD_M15, 1);
   if(side == 0) st[side].best = MathMax(st[side].best, hi);
   else          st[side].best = MathMin(st[side].best, lo + spread);
   double pxClose = (side == 0) ? cl : cl + spread;
   int dir = (side == 0) ? 1 : -1;

   if(InpEnableDCA && n < InpMaxOrders && !dayLocked && SpreadOk() && dir * (pxClose - st[side].lastAdd) >= st[side].step)
     {
      if(OpenOrder(side, st[side].lot, st[side].sl))
        {
         st[side].lastAdd = trade.ResultPrice();
         n++;
         avg = 0; ClusterInfo(side, avg, newest);
        }
     }
   if(InpEnableDCA && !st[side].be && n >= InpBreakevenAfterAdds + 1)
     {
      st[side].sl = (side == 0) ? MathMax(st[side].sl, avg) : MathMin(st[side].sl, avg);
      st[side].be = true; st[side].trailing = true;
     }
   if(st[side].trailing)
     {
      double cand = st[side].best - dir * InpTrailAtr * atr;
      st[side].sl = (side == 0) ? MathMax(st[side].sl, cand) : MathMin(st[side].sl, cand);
     }
   ApplySL(side, st[side].sl);
  }

void UpdateDivergence()
  {
   int k = InpPivotSpan, j = 1 + k;
   double rs[]; ArraySetAsSeries(rs, true);
   if(CopyBuffer(hRsi, 0, 0, j + k + 1, rs) < j + k + 1) return;
   double hj = iHigh(_Symbol, PERIOD_M15, j), lj = iLow(_Symbol, PERIOD_M15, j);
   bool isHi = true, isLo = true;
   for(int s = 1; s <= j + k; s++)
     {
      if(s == j) continue;
      if(iHigh(_Symbol, PERIOD_M15, s) >= hj) isHi = false;
      if(iLow(_Symbol, PERIOD_M15, s) <= lj) isLo = false;
     }
   int absJ = AbsBar(j), now = AbsBar(1);
   if(isHi)
     {
      if(absJ - pivHiBar <= InpDivLookback && hj > pivHiPrice && rs[j] < pivHiRsi)
         st[0].pauseUntil = now + InpPauseBars;  // phan ky am: tam dung MUA
      pivHiBar = absJ; pivHiPrice = hj; pivHiRsi = rs[j];
     }
   if(isLo)
     {
      if(absJ - pivLoBar <= InpDivLookback && lj < pivLoPrice && rs[j] > pivLoRsi)
         st[1].pauseUntil = now + InpPauseBars;  // phan ky duong: tam dung BAN
      pivLoBar = absJ; pivLoPrice = lj; pivLoRsi = rs[j];
     }
  }

bool SpreadOk()
  {
   if(InpMaxSpreadPoints <= 0) return(true);
   return(SymbolInfoInteger(_Symbol, SYMBOL_SPREAD) <= InpMaxSpreadPoints);
  }

// tin My quan trong (lich kinh te cua MT5) sap toi hoac vua ra. Trong Strategy Tester lich rong nen khong chan.
bool NewsNear()
  {
   if(InpNewsBeforeMin <= 0 && InpNewsAfterMin <= 0) return(false);
   datetime now = TimeTradeServer();
   MqlCalendarValue vals[];
   // tin luc t chan khi t - truoc <= bay gio <= t + sau, tuc t nam trong [bay gio - sau, bay gio + truoc]
   int n = CalendarValueHistory(vals, now - InpNewsAfterMin * 60, now + InpNewsBeforeMin * 60, "US", NULL);
   for(int i = 0; i < n; i++)
     {
      MqlCalendarEvent ev;
      if(CalendarEventById(vals[i].event_id, ev) && ev.importance == CALENDAR_IMPORTANCE_HIGH)
         return(true);
     }
   return(false);
  }

void CloseAllMine()
  {
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong tk = PositionGetTicket(i);
      if(tk == 0 || !PositionSelectByTicket(tk)) continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol || PositionGetInteger(POSITION_MAGIC) != InpMagic) continue;
      trade.PositionClose(tk);
     }
  }

// chan lo trong ngay (theo gio may chu): kiem tra moi tick
void CheckDailyLoss()
  {
   MqlDateTime d; TimeToStruct(TimeTradeServer(), d);
   d.hour = 0; d.min = 0; d.sec = 0;
   datetime today = StructToTime(d);
   if(today != dayStart)
     {
      dayStart = today; dayStartEquity = AccountInfoDouble(ACCOUNT_EQUITY); dayLocked = false;
     }
   if(InpDailyLossPct <= 0 || dayLocked || dayStartEquity <= 0) return;
   if(AccountInfoDouble(ACCOUNT_EQUITY) <= dayStartEquity * (1.0 - InpDailyLossPct / 100.0))
     {
      CloseAllMine();
      dayLocked = true;
      Print("KW_RSI_PK_DCA: cham chan lo ngay ", DoubleToString(InpDailyLossPct, 1), "%, dong het va nghi toi het ngay");
     }
  }

//+------------------------------------------------------------------+
void OnTick()
  {
   CheckDailyLoss();
   datetime t0 = iTime(_Symbol, PERIOD_M15, 0);
   if(t0 == lastBarTime) return;          // chi xu ly khi nen M15 moi mo (nen 1 vua dong)
   lastBarTime = t0;

   double atr = Buf(hAtr, 1), e1 = Buf(hEma1, 1), e4 = Buf(hEma4, 1);
   double r1 = Buf(hRsi, 1), r2 = Buf(hRsi, 2);
   if(atr == EMPTY_VALUE || r1 == EMPTY_VALUE || r2 == EMPTY_VALUE || atr <= 0) return;

   for(int s = 0; s < 2; s++) ManageCluster(s, atr);
   if(InpDivPause) UpdateDivergence();

   double cl = iClose(_Symbol, PERIOD_M15, 1);
   int now = AbsBar(1);
   if(dayLocked || !SpreadOk() || NewsNear()) return;
   for(int s = 0; s < 2; s++)
     {
      double avg, newest;
      if(ClusterInfo(s, avg, newest) > 0) continue;
      if((s == 0 && !InpAllowBuy) || (s == 1 && !InpAllowSell)) continue;
      if(now <= st[s].pauseUntil) continue;
      int dir = (s == 0) ? 1 : -1;
      if(!VoteAllows(dir)) continue;
      if(InpUseEmaH4 && (e4 == EMPTY_VALUE || dir * (cl - e4) <= 0)) continue;
      if(InpUseEmaH1 && (e1 == EMPTY_VALUE || dir * (cl - e1) <= 0)) continue;
      bool sig = (s == 0) ? (r2 < InpRsiBuy && r1 >= InpRsiBuy) : (r2 > InpRsiSell && r1 <= InpRsiSell);
      if(!sig) continue;

      double lot = NormLot(InpFixedLot);
      if(InpLotMode == 1)
        {
         double tickVal = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_VALUE);
         double tickSize = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
         double lossPerLot = (InpSlAtr * atr / tickSize) * tickVal;
         if(lossPerLot > 0) lot = NormLot(AccountInfoDouble(ACCOUNT_BALANCE) * InpRiskPct / 100.0 / lossPerLot);
        }
      double px = (s == 0) ? SymbolInfoDouble(_Symbol, SYMBOL_ASK) : SymbolInfoDouble(_Symbol, SYMBOL_BID);
      double sl = px - dir * InpSlAtr * atr;
      if(OpenOrder(s, lot, sl))
        {
         st[s].lot = lot; st[s].step = InpAddStepAtr * atr; st[s].lastAdd = trade.ResultPrice();
         st[s].best = trade.ResultPrice(); st[s].sl = trade.ResultPrice() - dir * InpSlAtr * atr;
         st[s].be = false; st[s].trailing = InpTrailFromFirst;
        }
     }
  }
//+------------------------------------------------------------------+
