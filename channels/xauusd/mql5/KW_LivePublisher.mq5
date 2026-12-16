//+------------------------------------------------------------------+
//| KW_LivePublisher.mq5                                              |
//| Chi DOC tai khoan MT5 va gui len web trading.dktr.workers.dev     |
//| de xem EA KW_RSI_PK_DCA chay that. EA nay KHONG dat, sua hay huy  |
//| lenh nao: khong co CTrade, khong goi OrderSend.                   |
//|                                                                   |
//| Cai dat:                                                          |
//| 1. Tools > Options > Expert Advisors > tick "Allow WebRequest for |
//|    listed URL", them https://trading.dktr.workers.dev             |
//| 2. Keo EA nay vao mot bieu do bat ky, dan ma bi mat vao InpToken  |
//|    (giong secret LIVE_PUSH_TOKEN tren GitHub).                    |
//| Gui: che do tai khoan (demo/that), % von so voi luc bat dau, lenh |
//| dang mo va lenh da dong cua EA co magic InpMagic. Khong gui so tai|
//| khoan, ten sang hay mat khau. So tien chi gui khi InpShowMoney.   |
//+------------------------------------------------------------------+
#property copyright "KenyaWashed trading_rsi"
#property version   "1.00"

input string InpUrl        = "https://trading.dktr.workers.dev/api/live/xauusd"; // Dia chi nhan so
input string InpToken      = "";        // Ma bi mat (giong LIVE_PUSH_TOKEN), tu 24 ky tu
input long   InpMagic      = 20261215;  // Magic cua EA danh lenh (0 = moi lenh)
input string InpSymbol     = "";        // Chi lay ma nay (trong = moi ma vang co chu XAU)
input int    InpIntervalSec = 60;       // Gui moi bao nhieu giay
input int    InpHistoryDays = 90;       // Lay lenh da dong trong bao nhieu ngay
input bool   InpShowMoney  = false;     // Gui ca so tien (so du, lai lo bang tien)

string   g_startKey;
double   g_startBalance = 0;
datetime g_startTime = 0;
datetime g_lastSend = 0;

//--- JSON helpers
string J(const string s)
  {
   string r = s;
   StringReplace(r, "\\", "\\\\");
   StringReplace(r, "\"", "\\\"");
   return "\"" + r + "\"";
  }
string N(const double v, const int digits)
  {
   if(!MathIsValidNumber(v)) return "null";
   return DoubleToString(v, digits);
  }

bool WantSymbol(const string sym)
  {
   if(InpSymbol != "") return sym == InpSymbol;
   return StringFind(sym, "XAU") >= 0;
  }
bool WantMagic(const long magic)
  {
   return InpMagic == 0 || magic == InpMagic;
  }

string ModeName()
  {
   long m = AccountInfoInteger(ACCOUNT_TRADE_MODE);
   if(m == ACCOUNT_TRADE_MODE_REAL) return "real";
   if(m == ACCOUNT_TRADE_MODE_CONTEST) return "contest";
   return "demo";
  }

//--- von luc bat dau: luu trong Global Variable cua terminal de khong mat khi tat mo lai
void LoadStart()
  {
   g_startKey = "KWLP_" + IntegerToString(InpMagic) + "_" + IntegerToString(AccountInfoInteger(ACCOUNT_LOGIN) % 100000);
   if(GlobalVariableCheck(g_startKey + "_bal") && GlobalVariableGet(g_startKey + "_bal") > 0)
     {
      g_startBalance = GlobalVariableGet(g_startKey + "_bal");
      g_startTime = (datetime)GlobalVariableGet(g_startKey + "_t");
     }
   else
     {
      g_startBalance = AccountInfoDouble(ACCOUNT_BALANCE);
      g_startTime = TimeCurrent();
      GlobalVariableSet(g_startKey + "_bal", g_startBalance);
      GlobalVariableSet(g_startKey + "_t", (double)g_startTime);
     }
  }

double Pct(const double money)
  {
   if(g_startBalance <= 0) return 0;
   return money / g_startBalance * 100.0;
  }

string BuildJson()
  {
   double bal = AccountInfoDouble(ACCOUNT_BALANCE);
   double eq  = AccountInfoDouble(ACCOUNT_EQUITY);
   string acc = "{\"mode\":" + J(ModeName()) +
                ",\"currency\":" + J(AccountInfoString(ACCOUNT_CURRENCY)) +
                ",\"leverage\":" + IntegerToString(AccountInfoInteger(ACCOUNT_LEVERAGE)) +
                ",\"equity_pct\":" + N(Pct(eq - g_startBalance), 3) +
                ",\"balance_pct\":" + N(Pct(bal - g_startBalance), 3) +
                ",\"start_time\":" + IntegerToString((long)g_startTime);
   if(InpShowMoney)
      acc += ",\"balance\":" + N(bal, 2) + ",\"equity\":" + N(eq, 2);
   acc += "}";

   //--- lenh dang mo
   string pos = "";
   int total = PositionsTotal();
   for(int i = 0; i < total; i++)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0) continue;
      string sym = PositionGetString(POSITION_SYMBOL);
      if(!WantSymbol(sym) || !WantMagic(PositionGetInteger(POSITION_MAGIC))) continue;
      int dg = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
      double profit = PositionGetDouble(POSITION_PROFIT) + PositionGetDouble(POSITION_SWAP);
      string side = PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY ? "buy" : "sell";
      string one = "{\"ticket\":" + IntegerToString((long)ticket) +
                   ",\"side\":" + J(side) +
                   ",\"volume\":" + N(PositionGetDouble(POSITION_VOLUME), 2) +
                   ",\"open_time\":" + IntegerToString(PositionGetInteger(POSITION_TIME)) +
                   ",\"open_price\":" + N(PositionGetDouble(POSITION_PRICE_OPEN), dg) +
                   ",\"price\":" + N(PositionGetDouble(POSITION_PRICE_CURRENT), dg) +
                   ",\"sl\":" + N(PositionGetDouble(POSITION_SL), dg) +
                   ",\"tp\":" + N(PositionGetDouble(POSITION_TP), dg) +
                   ",\"profit_pct\":" + N(Pct(profit), 3);
      if(InpShowMoney) one += ",\"profit\":" + N(profit, 2);
      one += "}";
      pos += (pos == "" ? "" : ",") + one;
     }

   //--- lenh da khop trong InpHistoryDays ngay
   string deals = "";
   datetime to = TimeCurrent() + 60;
   long fromA = (long)g_startTime - 86400;
   long fromB = (long)to - (long)InpHistoryDays * 86400;
   datetime from = (datetime)(fromA > fromB ? fromA : fromB);
   if(HistorySelect(from, to))
     {
      int n = HistoryDealsTotal();
      int first = MathMax(0, n - 1000);
      for(int i = first; i < n; i++)
        {
         ulong t = HistoryDealGetTicket(i);
         if(t == 0) continue;
         string sym = HistoryDealGetString(t, DEAL_SYMBOL);
         if(!WantSymbol(sym) || !WantMagic(HistoryDealGetInteger(t, DEAL_MAGIC))) continue;
         long type = HistoryDealGetInteger(t, DEAL_TYPE);
         if(type != DEAL_TYPE_BUY && type != DEAL_TYPE_SELL) continue;
         long en = HistoryDealGetInteger(t, DEAL_ENTRY);
         string entry = en == DEAL_ENTRY_IN ? "in" : en == DEAL_ENTRY_OUT ? "out" : en == DEAL_ENTRY_INOUT ? "inout" : "out_by";
         int dg = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
         double profit = HistoryDealGetDouble(t, DEAL_PROFIT) + HistoryDealGetDouble(t, DEAL_SWAP) + HistoryDealGetDouble(t, DEAL_COMMISSION);
         // lenh dong cua vi the mua la deal ban: ghi chieu cua vi the de web ghep cap
         string side = type == DEAL_TYPE_BUY ? "buy" : "sell";
         if(en != DEAL_ENTRY_IN) side = (side == "buy") ? "sell" : "buy";
         string one = "{\"ticket\":" + IntegerToString((long)t) +
                      ",\"position\":" + IntegerToString(HistoryDealGetInteger(t, DEAL_POSITION_ID)) +
                      ",\"time\":" + IntegerToString(HistoryDealGetInteger(t, DEAL_TIME)) +
                      ",\"side\":" + J(side) +
                      ",\"entry\":" + J(entry) +
                      ",\"volume\":" + N(HistoryDealGetDouble(t, DEAL_VOLUME), 2) +
                      ",\"price\":" + N(HistoryDealGetDouble(t, DEAL_PRICE), dg) +
                      ",\"profit_pct\":" + N(Pct(profit), 3);
         if(InpShowMoney) one += ",\"profit\":" + N(profit, 2);
         one += "}";
         deals += (deals == "" ? "" : ",") + one;
        }
     }

   string sym = InpSymbol != "" ? InpSymbol : _Symbol;
   return "{\"v\":1,\"ea\":\"KW_RSI_PK_DCA\",\"magic\":" + IntegerToString(InpMagic) +
          ",\"symbol\":" + J(sym) +
          ",\"sent_at\":" + IntegerToString((long)TimeGMT()) +
          ",\"account\":" + acc +
          ",\"positions\":[" + pos + "]" +
          ",\"deals\":[" + deals + "]}";
  }

void Send()
  {
   if(StringLen(InpToken) < 24)
     {
      Print("KW_LivePublisher: InpToken phai dai tu 24 ky tu va giong secret LIVE_PUSH_TOKEN tren GitHub");
      return;
     }
   string body = BuildJson();
   char data[];
   int len = StringToCharArray(body, data, 0, WHOLE_ARRAY, CP_UTF8);
   if(len > 0) ArrayResize(data, len - 1); // bo ky tu 0 o cuoi
   char result[];
   string resHeaders;
   string headers = "Content-Type: application/json\r\nX-Live-Token: " + InpToken + "\r\n";
   ResetLastError();
   int code = WebRequest("POST", InpUrl, headers, 10000, data, result, resHeaders);
   if(code == -1)
     {
      int err = GetLastError();
      if(err == 4014)
         Print("KW_LivePublisher: chua cho phep WebRequest. Tools > Options > Expert Advisors, them https://trading.dktr.workers.dev");
      else
         Print("KW_LivePublisher: loi gui ", err);
      return;
     }
   if(code != 200)
      Print("KW_LivePublisher: web tra ma ", code, " ", CharArrayToString(result, 0, WHOLE_ARRAY, CP_UTF8));
   else
      g_lastSend = TimeCurrent();
  }

int OnInit()
  {
   if(MQLInfoInteger(MQL_TESTER))
     {
      Print("KW_LivePublisher chi chay tren tai khoan that hoac demo, khong chay trong Strategy Tester");
      return INIT_SUCCEEDED;
     }
   LoadStart();
   EventSetTimer(MathMax(15, InpIntervalSec));
   Send();
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   EventKillTimer();
  }

void OnTimer()
  {
   Send();
  }

// co lenh moi khop thi gui som, nhung khong qua 1 lan moi 10 giay
void OnTradeTransaction(const MqlTradeTransaction &trans, const MqlTradeRequest &request, const MqlTradeResult &result)
  {
   if(MQLInfoInteger(MQL_TESTER)) return;
   if(trans.type == TRADE_TRANSACTION_DEAL_ADD && TimeCurrent() - g_lastSend >= 10)
      Send();
  }
//+------------------------------------------------------------------+
