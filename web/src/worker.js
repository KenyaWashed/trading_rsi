// Worker "trading": serves the static site from ./dist and one small API for the live MT5 view.
//   GET  /api/live/xauusd  -> latest snapshot sent by the KW_LivePublisher EA, plus an equity curve.
//   POST /api/live/xauusd  -> from the EA only, with header X-Live-Token equal to the LIVE_TOKEN secret.
//   GET  /api/quotes       -> live last price and today's candle for the tickers on the site, cached 60 seconds.
//   GET  /api/xau/h1       -> hourly gold bars for the "Vàng theo giờ" page (Yahoo GC=F, else Binance PAXG/USDT), cached 5 minutes.
//   /api/auth/*            -> đăng ký, đăng nhập, đăng xuất, xem mình là ai (Durable Object AuthStore, SQLite).
//   GET/PUT /api/user/follows -> danh sách bot người dùng theo dõi trong Bot Arena.
// Mật khẩu băm PBKDF2-SHA256 100.000 vòng với muối riêng; phiên là cookie HttpOnly, chỉ lưu bản băm SHA-256 của mã phiên.
// Không thu email hay thông tin cá nhân nào khác.
//   GET  /api/harness/state   -> thí nghiệm Behavioral Rubrics trên VN30 (Durable Object HarnessExp, Workers AI miễn phí, tối đa 5.000 neuron/ngày).
//   GET  /api/llm/news-scores -> nhật ký LLM chấm tin (Workers AI, mô hình miễn phí), chỉ để ghi, chưa dùng cho lệnh nào.
//   Cron mỗi 3 giờ: chấm tin mới trong /assets/news.json bằng binding AI, giới hạn cứng 3.000 neuron mỗi ngày UTC
//   (gói miễn phí cho 10.000 neuron mỗi ngày cho cả tài khoản), lưu trong Durable Object NewsScoreStore.
// The EA only reads the MT5 account; nothing here can place or change a trade.
import { DurableObject } from "cloudflare:workers";

const CHANNELS = new Set(["xauusd"]);
const MAX_BODY = 256 * 1024;
const JSON_HEADERS = { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" };

const num = (v, lo = -1e12, hi = 1e12) => (typeof v === "number" && isFinite(v) && v >= lo && v <= hi ? v : null);
const str = (v, re, max = 32) => (typeof v === "string" && v.length <= max && re.test(v) ? v : null);
const pick = (v, allowed) => (allowed.includes(v) ? v : null);
const NOW_MIN = 1577836800; // 2020-01-01

function clean(p) {
  if (!p || typeof p !== "object") return null;
  const a = p.account || {};
  const time = (v) => num(v, NOW_MIN, 4102444800);
  const account = {
    mode: pick(a.mode, ["demo", "contest", "real"]) || "demo",
    currency: str(a.currency, /^[A-Z]{3,4}$/, 4),
    leverage: num(a.leverage, 1, 10000),
    equity_pct: num(a.equity_pct, -100, 100000),
    balance_pct: num(a.balance_pct, -100, 100000),
    start_time: time(a.start_time),
    balance: num(a.balance, 0),
    equity: num(a.equity, -1e9),
  };
  const side = (v) => pick(v, ["buy", "sell"]);
  const positions = (Array.isArray(p.positions) ? p.positions : []).slice(0, 50).map((x) => ({
    ticket: num(x.ticket, 0, 1e15), side: side(x.side), volume: num(x.volume, 0, 1000), open_time: time(x.open_time),
    open_price: num(x.open_price, 0), price: num(x.price, 0), sl: num(x.sl, 0), tp: num(x.tp, 0),
    profit_pct: num(x.profit_pct, -1000, 100000), profit: num(x.profit),
  })).filter((x) => x.side && x.open_time);
  const deals = (Array.isArray(p.deals) ? p.deals : []).slice(-1000).map((x) => ({
    ticket: num(x.ticket, 0, 1e15), position: num(x.position, 0, 1e15), time: time(x.time), side: side(x.side),
    entry: pick(x.entry, ["in", "out", "inout", "out_by"]), volume: num(x.volume, 0, 1000), price: num(x.price, 0),
    profit_pct: num(x.profit_pct, -1000, 100000), profit: num(x.profit),
  })).filter((x) => x.side && x.entry && x.time);
  return {
    v: 1,
    ea: str(p.ea, /^[A-Za-z0-9_.-]+$/, 40) || "EA",
    magic: num(p.magic, 0, 1e15),
    symbol: str(p.symbol, /^[A-Za-z0-9_.#+-]+$/, 20) || "XAUUSD",
    sent_at: time(p.sent_at),
    account, positions, deals,
  };
}

function sameToken(a, b) {
  if (typeof a !== "string" || typeof b !== "string" || a.length !== b.length || a.length < 16) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
}

export class LiveStore extends DurableObject {
  async read() {
    const snap = await this.ctx.storage.get("snap");
    const curve = (await this.ctx.storage.get("curve")) || [];
    return snap ? { status: "ok", ...snap, equity_curve: curve } : { status: "empty" };
  }
  async write(snap) {
    const now = Math.floor(Date.now() / 1000);
    snap.received_at = now;
    const curve = (await this.ctx.storage.get("curve")) || [];
    const eq = snap.account.equity_pct;
    // one point per 15 minutes, last ~90 days
    if (eq != null && (!curve.length || now - curve[curve.length - 1][0] >= 900)) curve.push([now, +eq.toFixed(3)]);
    while (curve.length > 9000) curve.shift();
    await this.ctx.storage.put({ snap, curve });
    return { status: "ok", received_at: now, points: curve.length };
  }
}

// ---- hourly gold bars: read-only market data, no secrets ----
const H1_TTL = 300;
async function yahooH1() {
  const r = await fetch("https://query1.finance.yahoo.com/v8/finance/chart/GC=F?range=1mo&interval=60m", {
    headers: { "user-agent": "Mozilla/5.0 (compatible; trading.dktr.workers.dev)", accept: "application/json" },
    cf: { cacheTtl: 120 },
  });
  if (!r.ok) throw new Error("yahoo " + r.status);
  const res = (await r.json()).chart.result[0], q = res.indicators.quote[0];
  const bars = [];
  res.timestamp.forEach((t, i) => {
    const o = q.open[i], h = q.high[i], l = q.low[i], c = q.close[i];
    if ([o, h, l, c].every((v) => typeof v === "number" && v > 0)) bars.push([Math.floor(t / 3600) * 3600, o, h, l, c]);
  });
  if (bars.length < 48) throw new Error("yahoo ít dữ liệu");
  return { source_key: "yahoo", source: "Yahoo Finance, vàng tương lai GC=F (COMEX), nến 60 phút", bars };
}
async function binanceH1() {
  const r = await fetch("https://data-api.binance.vision/api/v3/klines?symbol=PAXGUSDT&interval=1h&limit=720");
  if (!r.ok) throw new Error("binance " + r.status);
  const rows = await r.json();
  const bars = rows.map((k) => [Math.floor(k[0] / 1000), +k[1], +k[2], +k[3], +k[4]]).filter((b) => b.slice(1).every((v) => v > 0));
  if (bars.length < 48) throw new Error("binance ít dữ liệu");
  return { source_key: "binance", source: "Binance, PAXG/USDT (token vàng bám giá giao ngay), nến 1 giờ", bars };
}
async function xauH1(ctx) {
  const cache = caches.default, key = new Request("https://trading.dktr.workers.dev/__cache/xau-h1-v1");
  const hit = await cache.match(key);
  if (hit) return hit;
  const errors = [];
  let out = null;
  for (const fn of [yahooH1, binanceH1]) {
    try { out = await fn(); break; } catch (e) { errors.push(String(e && e.message || e).slice(0, 80)); }
  }
  const body = out ? { status: "ok", fetched_at: Math.floor(Date.now() / 1000), ...out } : { status: "error", errors };
  const resp = new Response(JSON.stringify(body), { headers: { "content-type": "application/json; charset=utf-8", "cache-control": `public, max-age=${out ? H1_TTL : 30}` } });
  if (out) ctx.waitUntil(cache.put(key, resp.clone()));
  return resp;
}

// ---- live quotes for every page: read-only market data, one shared cache for all visitors ----
// key -> Yahoo symbol. Crypto falls back to Binance, VN-Index comes from VNDirect's public chart API.
const QUOTE_TTL = 60;
const YQ = {
  SPX: "^GSPC", SPY: "SPY", QQQ: "QQQ", URTH: "URTH", ACWI: "ACWI", EEM: "EEM", XLV: "XLV", VIX: "^VIX",
  NVDA: "NVDA", MSFT: "MSFT", AAPL: "AAPL", GOOGL: "GOOGL", MSCI: "MSCI",
  GLD: "GLD", SLV: "SLV", GOLD_FUT: "GC=F", OIL: "CL=F", COPPER: "HG=F",
  BTC: "BTC-USD", ETH: "ETH-USD", SOL: "SOL-USD",
  DXY: "DX-Y.NYB", US10Y: "^TNX", EURUSD: "EURUSD=X", USDVND: "VND=X",
};
const BINANCE = { BTC: "BTCUSDT", ETH: "ETHUSDT", SOL: "SOLUSDT", PAXG: "PAXGUSDT" };
const UA = { "user-agent": "Mozilla/5.0 (compatible; trading.dktr.workers.dev)", accept: "application/json" };
const ymd = (t, off) => new Date((t + (off || 0)) * 1000).toISOString().slice(0, 10);
async function yahooQuote(sym) {
  const r = await fetch(`https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(sym)}?range=5d&interval=1d`, { headers: UA, cf: { cacheTtl: 30 } });
  if (!r.ok) throw new Error("yahoo " + r.status);
  const res = (await r.json()).chart.result[0], m = res.meta, q = res.indicators.quote[0], ts = res.timestamp || [];
  const bars = ts.map((t, i) => [ymd(t, m.gmtoffset), q.open[i], q.high[i], q.low[i], q.close[i]]).filter((b) => b.slice(1).every((v) => typeof v === "number" && v > 0));
  const price = m.regularMarketPrice;
  if (!(price > 0) || !bars.length) throw new Error("yahoo rỗng");
  const day = bars[bars.length - 1];
  day[4] = price; day[2] = Math.max(day[2], price); day[3] = Math.min(day[3], price);
  const prev = bars.length > 1 ? bars[bars.length - 2][4] : m.chartPreviousClose;
  return { price, prev, time: m.regularMarketTime, day, src: "yahoo" };
}
async function binanceQuote(sym) {
  const r = await fetch(`https://data-api.binance.vision/api/v3/klines?symbol=${sym}&interval=1d&limit=2`);
  if (!r.ok) throw new Error("binance " + r.status);
  const k = await r.json(), a = k[k.length - 1], b = k.length > 1 ? k[0] : null;
  return { price: +a[4], prev: b ? +b[4] : +a[1], time: Math.floor(Date.now() / 1000), day: [ymd(a[0] / 1000), +a[1], +a[2], +a[3], +a[4]], src: "binance" };
}
const VN_UA = { "user-agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36", accept: "application/json" };
// Hai API biểu đồ công khai dạng UDF {t,o,h,l,c}; VNDirect hay chặn máy chủ nước ngoài nên có DNSE dự phòng.
const VN_UDF = [
  ["vndirect", (a, b) => `https://dchart-api.vndirect.com.vn/dchart/history?resolution=D&symbol=VNINDEX&from=${a}&to=${b}`],
  ["dnse", (a, b) => `https://services.entrade.com.vn/chart-api/v2/ohlcs/index?resolution=1D&symbol=VNINDEX&from=${a}&to=${b}`],
];
// Trong phiên, nến ngày của DNSE chưa có phiên hôm nay, nên lấy nến 5 phút rồi gộp thành nến ngày.
async function vnIntraday(now) {
  const u = (res, a) => `https://services.entrade.com.vn/chart-api/v2/ohlcs/index?resolution=${res}&symbol=VNINDEX&from=${a}&to=${now}`;
  const r = await fetch(u("5", now - 4 * 86400), { headers: VN_UA });
  if (!r.ok) throw new Error(`dnse5 ${r.status}`);
  const j = await r.json(), n = (j.t || []).length;
  if (!n) throw new Error("dnse5 rỗng");
  const today = ymd(now, 7 * 3600), last = ymd(j.t[n - 1], 7 * 3600);
  if (last !== today) throw new Error("dnse5 chưa có phiên hôm nay");
  let o = null, h = -Infinity, l = Infinity, prev = null;
  for (let i = 0; i < n; i++) {
    const d = ymd(j.t[i], 7 * 3600);
    if (d !== today) { prev = j.c[i]; continue; }
    if (o === null) o = j.o[i];
    h = Math.max(h, j.h[i]); l = Math.min(l, j.l[i]);
  }
  const c = j.c[n - 1];
  if (!(c > 200 && c < 5000) || prev === null) throw new Error("dnse5 số lạ");
  return { price: c, prev, time: j.t[n - 1], day: [today, o, h, l, c], src: "dnse-5m" };
}
async function vnQuote() {
  const now = Math.floor(Date.now() / 1000), errs = [];
  try { return await vnIntraday(now); } catch (e) { errs.push(String(e && e.message || e)); }
  for (const [name, url] of VN_UDF) {
    try {
      const r = await fetch(url(now - 20 * 86400, now), { headers: VN_UA });
      if (!r.ok) throw new Error(`${name} ${r.status}`);
      const j = await r.json(), n = (j.t || []).length;
      if (!n) throw new Error(`${name} rỗng`);
      const i = n - 1;
      if (!(j.c[i] > 200 && j.c[i] < 5000)) throw new Error(`${name} số lạ`);
      return { price: j.c[i], prev: n > 1 ? j.c[i - 1] : j.o[i], time: j.t[i], day: [ymd(j.t[i], 7 * 3600), j.o[i], j.h[i], j.l[i], j.c[i]], src: name };
    } catch (e) { errs.push(String(e && e.message || e)); }
  }
  throw new Error(errs.join("; "));
}
async function quotes(ctx) {
  const cache = caches.default, key = new Request("https://trading.dktr.workers.dev/__cache/quotes-v3");
  const hit = await cache.match(key);
  if (hit) return hit;
  const out = {}, errors = {};
  const job = async (k, fns) => {
    for (const fn of fns) {
      try { out[k] = await fn(); return; } catch (e) { errors[k] = String(e && e.message || e).slice(0, 60); }
    }
  };
  await Promise.all([
    ...Object.entries(YQ).map(([k, s]) => job(k, BINANCE[k] ? [() => yahooQuote(s), () => binanceQuote(BINANCE[k])] : [() => yahooQuote(s)])),
    job("PAXG", [() => binanceQuote(BINANCE.PAXG)]),
    job("VNINDEX", [vnQuote]),
  ]);
  for (const k of Object.keys(out)) delete errors[k];
  const n = Object.keys(out).length;
  const body = { status: n ? "ok" : "error", fetched_at: Math.floor(Date.now() / 1000), ttl: QUOTE_TTL, quotes: out, errors };
  const resp = new Response(JSON.stringify(body), { headers: { "content-type": "application/json; charset=utf-8", "cache-control": `public, max-age=${n ? QUOTE_TTL : 15}` } });
  if (n) ctx.waitUntil(cache.put(key, resp.clone()));
  return resp;
}


// ---------- tài khoản ----------
const enc = new TextEncoder();
const b64u = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const hex = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
const sha256 = async (t) => hex(await crypto.subtle.digest("SHA-256", enc.encode(t)));
const PBKDF2_ITER = 100000;
async function pbkdf2(password, saltHex) {
  const key = await crypto.subtle.importKey("raw", enc.encode(password), "PBKDF2", false, ["deriveBits"]);
  const salt = new Uint8Array(saltHex.match(/../g).map((h) => parseInt(h, 16)));
  return hex(await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt, iterations: PBKDF2_ITER }, key, 256));
}
function eqStr(a, b) {
  if (typeof a !== "string" || typeof b !== "string" || a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
}
const USER_RE = /^[a-z0-9_]{3,24}$/;
const BOT_RE = /^[a-z0-9_]{2,24}$/;
const SESSION_DAYS = 30;
const FAIL_MAX = 8, FAIL_WINDOW = 15 * 60;

export class AuthStore extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.sql = ctx.storage.sql;
    this.sql.exec(`CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL, salt TEXT NOT NULL, hash TEXT NOT NULL, created INTEGER NOT NULL, follows TEXT NOT NULL DEFAULT '[]');
      CREATE TABLE IF NOT EXISTS sessions (token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires INTEGER NOT NULL);
      CREATE TABLE IF NOT EXISTS fails (k TEXT PRIMARY KEY, n INTEGER NOT NULL, since INTEGER NOT NULL);`);
  }
  now() { return Math.floor(Date.now() / 1000); }
  limited(keys) {
    const t = this.now();
    for (const k of keys) {
      const r = this.sql.exec("SELECT n, since FROM fails WHERE k = ?", k).toArray()[0];
      if (r && t - r.since < FAIL_WINDOW && r.n >= FAIL_MAX) return true;
    }
    return false;
  }
  fail(keys) {
    const t = this.now();
    for (const k of keys) {
      const r = this.sql.exec("SELECT n, since FROM fails WHERE k = ?", k).toArray()[0];
      if (!r || t - r.since >= FAIL_WINDOW) this.sql.exec("INSERT OR REPLACE INTO fails (k, n, since) VALUES (?, 1, ?)", k, t);
      else this.sql.exec("UPDATE fails SET n = n + 1 WHERE k = ?", k);
    }
  }
  async newSession(userId) {
    const raw = new Uint8Array(32);
    crypto.getRandomValues(raw);
    const token = b64u(raw);
    this.sql.exec("DELETE FROM sessions WHERE expires < ?", this.now());
    this.sql.exec("INSERT INTO sessions (token_hash, user_id, expires) VALUES (?, ?, ?)", await sha256(token), userId, this.now() + SESSION_DAYS * 86400);
    return token;
  }
  async register(username, password, ip) {
    if (this.limited(["reg:" + ip])) return { status: 429, error: "Thử lại sau ít phút." };
    if (this.sql.exec("SELECT id FROM users WHERE username = ?", username).toArray().length) {
      this.fail(["reg:" + ip]);
      return { status: 409, error: "Tên này đã có người dùng." };
    }
    const salt = new Uint8Array(16);
    crypto.getRandomValues(salt);
    const saltHex = hex(salt);
    const hash = await pbkdf2(password, saltHex);
    this.sql.exec("INSERT INTO users (username, salt, hash, created) VALUES (?, ?, ?, ?)", username, saltHex, hash, this.now());
    const id = this.sql.exec("SELECT id FROM users WHERE username = ?", username).one().id;
    this.fail(["reg:" + ip]); // đếm cả lần đăng ký thành công để chặn tạo hàng loạt
    return { status: 200, token: await this.newSession(id), user: { username, follows: [] } };
  }
  async login(username, password, ip) {
    const keys = ["ip:" + ip, "u:" + username];
    if (this.limited(keys)) return { status: 429, error: "Sai quá nhiều lần, thử lại sau 15 phút." };
    const u = this.sql.exec("SELECT id, salt, hash, follows FROM users WHERE username = ?", username).toArray()[0];
    const hash = await pbkdf2(password, u ? u.salt : "00".repeat(16));
    if (!u || !eqStr(hash, u.hash)) {
      this.fail(keys);
      return { status: 401, error: "Sai tên hoặc mật khẩu." };
    }
    this.sql.exec("DELETE FROM fails WHERE k = ?", "u:" + username);
    return { status: 200, token: await this.newSession(u.id), user: { username, follows: JSON.parse(u.follows) } };
  }
  async who(token) {
    if (!token) return null;
    const r = this.sql.exec("SELECT u.id, u.username, u.follows, s.expires FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?", await sha256(token)).toArray()[0];
    if (!r || r.expires < this.now()) return null;
    return { id: r.id, username: r.username, follows: JSON.parse(r.follows) };
  }
  async logout(token) {
    if (token) this.sql.exec("DELETE FROM sessions WHERE token_hash = ?", await sha256(token));
    return { status: 200 };
  }
  async setFollows(token, follows) {
    const u = await this.who(token);
    if (!u) return { status: 401, error: "Chưa đăng nhập." };
    this.sql.exec("UPDATE users SET follows = ? WHERE id = ?", JSON.stringify(follows), u.id);
    return { status: 200, follows };
  }
}

const cookieOf = (req) => ((req.headers.get("cookie") || "").match(/(?:^|;\s*)sid=([A-Za-z0-9_-]{20,64})/) || [])[1] || null;
const sidCookie = (token, maxAge) => `sid=${token}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=${maxAge}`;
const jres = (obj, status = 200, extra = {}) => new Response(JSON.stringify(obj), { status, headers: { ...JSON_HEADERS, ...extra } });

async function authApi(request, env, url) {
  const stub = env.AUTH.get(env.AUTH.idFromName("global"));
  const method = request.method;
  if (method !== "GET" && method !== "HEAD") {
    // chỉ nhận yêu cầu ghi từ chính trang này
    const origin = request.headers.get("origin");
    if (origin && origin !== url.origin) return jres({ error: "Sai nguồn gửi." }, 403);
  }
  const token = cookieOf(request);
  if (url.pathname === "/api/auth/me") {
    const u = await stub.who(token);
    return jres({ user: u ? { username: u.username, follows: u.follows } : null });
  }
  if (url.pathname === "/api/auth/logout" && method === "POST") {
    await stub.logout(token);
    return jres({ ok: true }, 200, { "set-cookie": sidCookie("x", 0) });
  }
  if (url.pathname === "/api/user/follows") {
    if (method === "GET") {
      const u = await stub.who(token);
      return u ? jres({ follows: u.follows }) : jres({ error: "Chưa đăng nhập." }, 401);
    }
    if (method !== "PUT") return new Response(null, { status: 405 });
    let b;
    try { b = JSON.parse((await request.text()).slice(0, 4096)); } catch { return jres({ error: "JSON hỏng" }, 400); }
    const f = Array.isArray(b && b.follows) ? [...new Set(b.follows.filter((x) => typeof x === "string" && BOT_RE.test(x)))].slice(0, 30) : null;
    if (!f) return jres({ error: "Thiếu danh sách bot." }, 400);
    const r = await stub.setFollows(token, f);
    return jres(r.status === 200 ? { follows: r.follows } : { error: r.error }, r.status);
  }
  if ((url.pathname === "/api/auth/login" || url.pathname === "/api/auth/register") && method === "POST") {
    let b;
    try { b = JSON.parse((await request.text()).slice(0, 2048)); } catch { return jres({ error: "JSON hỏng" }, 400); }
    const username = typeof b.username === "string" ? b.username.trim().toLowerCase() : "";
    const password = typeof b.password === "string" ? b.password : "";
    if (!USER_RE.test(username)) return jres({ error: "Tên gồm 3–24 ký tự: chữ thường không dấu, số hoặc gạch dưới." }, 400);
    if (password.length < 8 || password.length > 128) return jres({ error: "Mật khẩu từ 8 tới 128 ký tự." }, 400);
    const ip = request.headers.get("cf-connecting-ip") || "unknown";
    const r = url.pathname.endsWith("register") ? await stub.register(username, password, ip) : await stub.login(username, password, ip);
    if (r.status !== 200) return jres({ error: r.error }, r.status);
    return jres({ user: r.user }, 200, { "set-cookie": sidCookie(r.token, SESSION_DAYS * 86400) });
  }
  return jres({ error: "không có" }, 404);
}

// ---- LLM chấm tin: Workers AI, chỉ ghi nhật ký ----
const LLM_MODEL = "@cf/openai/gpt-oss-120b"; // mạnh nhất trong các mô hình không cần gói Workers Paid (12/2026)
const NEURON_CAP = 3000; // mỗi ngày UTC, dưới xa mức miễn phí 10.000 của tài khoản
const N_IN = 31818 / 1e6, N_OUT = 68182 / 1e6; // neuron mỗi token, theo bảng giá Workers AI
const BATCH = 25, MAX_NEW = 50;
const iclamp = (v, lo, hi) => (Number.isFinite(+v) ? Math.max(lo, Math.min(hi, Math.round(+v))) : 0);
const utcDay = (d = new Date()) => d.toISOString().slice(0, 10);

export class NewsScoreStore extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.sql = ctx.storage.sql;
    this.sql.exec(`CREATE TABLE IF NOT EXISTS scores (h TEXT PRIMARY KEY, scored_at TEXT, day TEXT, published TEXT, title TEXT, source TEXT, topics TEXT, gold INTEGER, vn INTEGER, rel INTEGER, model TEXT)`);
    this.sql.exec(`CREATE TABLE IF NOT EXISTS usage (day TEXT PRIMARY KEY, neurons REAL, calls INTEGER, errors INTEGER, last_error TEXT)`);
  }
  unseen(hs) {
    const out = [];
    for (const h of hs) if (!this.sql.exec("SELECT 1 FROM scores WHERE h = ?", h).toArray().length) out.push(h);
    return out;
  }
  usage(day) {
    return this.sql.exec("SELECT neurons, calls, errors, last_error FROM usage WHERE day = ?", day).toArray()[0] || { neurons: 0, calls: 0, errors: 0, last_error: null };
  }
  addUsage(day, neurons, err) {
    const u = this.usage(day);
    this.sql.exec("INSERT OR REPLACE INTO usage (day, neurons, calls, errors, last_error) VALUES (?, ?, ?, ?, ?)", day, u.neurons + neurons, u.calls + 1, u.errors + (err ? 1 : 0), err ? String(err).slice(0, 200) : u.last_error);
  }
  insert(rows) {
    for (const r of rows) this.sql.exec("INSERT OR IGNORE INTO scores (h, scored_at, day, published, title, source, topics, gold, vn, rel, model) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
      r.h, r.scored_at, r.day, r.published, r.title, r.source, r.topics, r.gold, r.vn, r.rel, r.model);
    return rows.length;
  }
  read(days, full) {
    const since = utcDay(new Date(Date.now() - days * 86400000));
    const daily = this.sql.exec(`SELECT day, COUNT(*) AS n, SUM(rel) AS w, SUM(gold * rel) AS gw, SUM(vn * rel) AS vw FROM scores WHERE day >= ? GROUP BY day ORDER BY day`, since).toArray()
      .map((d) => ({ day: d.day, n: d.n, gold: d.w ? +(d.gw / d.w).toFixed(3) : 0, vn: d.w ? +(d.vw / d.w).toFixed(3) : 0 }));
    const items = this.sql.exec(`SELECT h, scored_at, day, published, title, source, topics, gold, vn, rel, model FROM scores WHERE day >= ? ORDER BY scored_at DESC, published DESC LIMIT ?`, since, full ? 5000 : 40).toArray();
    const usage = this.sql.exec("SELECT day, neurons, calls, errors, last_error FROM usage WHERE day >= ? ORDER BY day", since).toArray();
    return { daily, items, usage };
  }
}

async function sha16(t) {
  const b = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(t)));
  return [...b.slice(0, 8)].map((x) => x.toString(16).padStart(2, "0")).join("");
}

function llmText(r) {
  if (!r) return "";
  if (typeof r === "string") return r;
  if (typeof r.response === "string") return r.response;
  if (r.response && typeof r.response === "object") return JSON.stringify(r.response);
  const c = r.choices && r.choices[0] && r.choices[0].message && r.choices[0].message.content;
  if (typeof c === "string") return c;
  if (Array.isArray(r.output)) {
    for (const o of r.output) if (o && Array.isArray(o.content)) for (const k of o.content) if (k && typeof k.text === "string" && o.type !== "reasoning") return k.text;
  }
  return "";
}

const LLM_SYSTEM = "You score financial news headlines for a research log. For each numbered headline, estimate the likely effect over the next 24 hours on (a) the gold price XAUUSD and (b) Vietnamese stocks (VN-Index), each as an integer from -2 (clearly down) to 2 (clearly up), and relevance to those markets from 0 (none) to 2 (high). Judge only from the headline text; when unclear use 0. Reply with JSON only, no prose: {\"items\":[{\"i\":0,\"gold\":0,\"vn\":0,\"rel\":0}]}";

async function scoreNews(env) {
  if (!env.AI || !env.NEWSLOG) return { skipped: "no binding" };
  const stub = env.NEWSLOG.get(env.NEWSLOG.idFromName("news"));
  const day = utcDay();
  let u = await stub.usage(day);
  if (u.neurons >= NEURON_CAP) return { skipped: "cap" };
  const res = await env.ASSETS.fetch(new Request("https://assets.local/assets/news.json"));
  if (!res.ok) return { skipped: "no news" };
  const news = await res.json();
  const cutoff = Date.now() - 36 * 3600000;
  const seen = new Set(), cand = [];
  for (const it of [...(news.notable || []), ...Object.values(news.by_topic || {}).flat()]) {
    if (!it || typeof it.title !== "string") continue;
    const title = it.title.replace(/\s+/g, " ").trim().slice(0, 240);
    const key = title.toLowerCase();
    if (!title || seen.has(key)) continue;
    seen.add(key);
    const t = Date.parse(it.published_utc || "");
    if (Number.isFinite(t) && t < cutoff) continue;
    cand.push({ title, source: String(it.source || "").slice(0, 80), published: String(it.published_utc || "").slice(0, 25), topics: (it.topics || []).join("|").slice(0, 120), h: await sha16(key) });
  }
  const fresh = new Set(await stub.unseen(cand.map((c) => c.h)));
  const todo = cand.filter((c) => fresh.has(c.h)).slice(0, MAX_NEW);
  let saved = 0;
  for (let k = 0; k < todo.length; k += BATCH) {
    u = await stub.usage(day);
    if (u.neurons >= NEURON_CAP) break;
    const part = todo.slice(k, k + BATCH);
    const user = part.map((c, i) => `${i}. [${c.source}] ${c.title}`).join("\n");
    let r, err = null;
    try {
      r = await env.AI.run(LLM_MODEL, { messages: [{ role: "system", content: LLM_SYSTEM }, { role: "user", content: user }], max_tokens: 3000 });
    } catch (e) { err = e && e.message ? e.message : String(e); }
    const text = llmText(r);
    const us = (r && r.usage) || {};
    const pin = us.prompt_tokens || us.input_tokens || Math.ceil((LLM_SYSTEM.length + user.length) / 4);
    const pout = us.completion_tokens || us.output_tokens || Math.ceil(text.length / 4) + 1500;
    let parsed = null;
    if (!err) {
      try { const a = text.indexOf("{"), b = text.lastIndexOf("}"); parsed = JSON.parse(text.slice(a, b + 1)); } catch { err = "không đọc được JSON"; }
    }
    await stub.addUsage(day, err && !r ? 0 : pin * N_IN + pout * N_OUT, err);
    if (!parsed || !Array.isArray(parsed.items)) continue;
    const now = new Date().toISOString();
    const rows = [];
    for (const x of parsed.items) {
      const c = part[iclamp(x && x.i, -1, part.length)];
      if (!c) continue;
      rows.push({ ...c, scored_at: now, day, gold: iclamp(x.gold, -2, 2), vn: iclamp(x.vn, -2, 2), rel: iclamp(x.rel, 0, 2), model: LLM_MODEL });
    }
    saved += await stub.insert(rows);
  }
  return { saved, candidates: cand.length, new: todo.length };
}

// ---- Behavioral Rubrics cho agent VN30 (thí nghiệm, chỉ mô phỏng, xem scripts/research_harness.py) ----
const HX_MODELS = ["@cf/google/gemma-4-26b-a4b-it", "@cf/openai/gpt-oss-20b", "@cf/openai/gpt-oss-120b"];
const HX_PRICE = { "@cf/google/gemma-4-26b-a4b-it": [9091, 27273], "@cf/openai/gpt-oss-20b": [18182, 27273], "@cf/openai/gpt-oss-120b": [31818, 68182] };
const HX_CAP = 5000; // neuron mỗi ngày UTC cho thí nghiệm; cộng nhật ký tin 3.000 vẫn dưới mức miễn phí 10.000
const HX_EVERY = 4, HX_GAP_MS = 90000;
const HX_VERSION = "3"; // đổi số này thì thí nghiệm chạy lại từ đầu (để hai nhánh luôn cùng một cấu hình)
const HX_FIELDS = ["r5", "r20", "r60", "rsi14", "rsi2", "d50", "d200", "vol20", "vratio"];
const HX_DEC_SYS = "You are a trading agent for a long-only portfolio of Vietnamese large-cap stocks. Each decision covers the next 5 trading sessions. Choose at most 3 stocks (equal weight) or choose none to stay in cash. Every week holding stocks costs 0.4% in fees. Stocks are anonymized and get new labels each week; you only see indicators at decision time. Fields: r5, r20, r60 = % return over the last 5, 20, 60 sessions; rsi14, rsi2 = RSI; d50, d200 = % distance from the 50 and 200 session average; vol20 = daily volatility in %; vratio = volume divided by its 20 session average. Reply with JSON only: {\"picks\":[\"S1\"],\"reason\":\"under 25 words\"}";
const HX_RUB_SYS = "You improve the decision harness of a weekly stock-picking agent without changing its model. From the evidence of its own past picks, write behavioral rubrics. Each rubric states a desired behavior, the context where it applies, and a boundary where it must not be applied. Keep rubrics the evidence still supports, revise or drop rubrics it contradicts, and add a new rubric only when several trades support it. At most 6 rubrics, each field under 25 words, using only these indicator fields: r5, r20, r60, rsi14, rsi2, d50, d200, vol20, vratio, and the market fields. Reply with JSON only: {\"rubrics\":[{\"behavior\":\"\",\"context\":\"\",\"boundary\":\"\"}]}";

function hxJson(text) {
  const a = text.indexOf("{"), b = text.lastIndexOf("}");
  if (a < 0 || b <= a) throw new Error("không có JSON");
  return JSON.parse(text.slice(a, b + 1));
}
const hxLine = (s) => `${s.id} ` + HX_FIELDS.map((k) => `${k}=${s[k]}`).join(" ");
const hxMkt = (m) => `market r5=${m.r5}% r20=${m.r20}% above_200avg=${m.above_sma200 ? "yes" : "no"}`;
const hxRubText = (rs) => rs.map((r, i) => `${i + 1}. Behavior: ${r.behavior} | Context: ${r.context} | Boundary: ${r.boundary}`).join("\n");

export class HarnessExp extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.sql = ctx.storage.sql;
    this.sql.exec("CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT)");
    this.sql.exec("CREATE TABLE IF NOT EXISTS decisions (arm TEXT, week INTEGER, picks TEXT, reason TEXT, model TEXT, at TEXT, PRIMARY KEY (arm, week))");
    this.sql.exec("CREATE TABLE IF NOT EXISTS rubrics (version INTEGER PRIMARY KEY, week INTEGER, rubrics TEXT, evidence TEXT, at TEXT)");
    this.sql.exec("CREATE TABLE IF NOT EXISTS usage (day TEXT PRIMARY KEY, neurons REAL, calls INTEGER, errors INTEGER, last_error TEXT)");
    if (this.kv("version") !== HX_VERSION) {
      for (const t of ["decisions", "rubrics"]) this.sql.exec(`DELETE FROM ${t}`);
      for (const k of ["model", "done", "reasoning"]) this.sql.exec("DELETE FROM kv WHERE k = ?", k);
      this.sql.exec("DELETE FROM kv WHERE k LIKE 'fail_%'");
      this.kv("version", HX_VERSION);
    }
  }
  kv(k, v) {
    if (v === undefined) { const r = this.sql.exec("SELECT v FROM kv WHERE k = ?", k).toArray()[0]; return r ? r.v : null; }
    this.sql.exec("INSERT OR REPLACE INTO kv (k, v) VALUES (?, ?)", k, String(v));
  }
  usage(day) { return this.sql.exec("SELECT neurons, calls, errors, last_error FROM usage WHERE day = ?", day).toArray()[0] || { neurons: 0, calls: 0, errors: 0, last_error: null }; }
  addUsage(neurons, err) {
    const day = utcDay(), u = this.usage(day);
    this.sql.exec("INSERT OR REPLACE INTO usage (day, neurons, calls, errors, last_error) VALUES (?, ?, ?, ?, ?)", day, u.neurons + neurons, u.calls + 1, u.errors + (err ? 1 : 0), err ? String(err).slice(0, 200) : u.last_error);
  }
  async asset(name) {
    const r = await this.env.ASSETS.fetch(new Request(`https://assets.local/assets/harness/${name}`));
    if (!r.ok) throw new Error(`thiếu ${name}`);
    return r.json();
  }
  async ensure() {
    if (this.kv("done") !== "1" && !(await this.ctx.storage.getAlarm())) await this.ctx.storage.setAlarm(Date.now() + 5000);
  }
  async alarm() {
    let next = HX_GAP_MS;
    try { next = await this.step(); } catch (e) { this.addUsage(0, e && e.message ? e.message : String(e)); next = (this.kv("model") ? 10 : 360) * 60000; }
    if (next != null) await this.ctx.storage.setAlarm(Date.now() + next);
  }
  async llm(messages, maxTokens) {
    let model = this.kv("model");
    const tried = model ? [model] : HX_MODELS;
    let lastErr = null;
    for (const m of tried) {
      // Thử suy luận mức thấp cho cả hai nhánh (rẻ hơn); nếu mô hình không nhận tham số này thì gọi bình thường.
      const variants = this.kv("reasoning") === "0" ? [false] : this.kv("reasoning") === "1" ? [true] : [true, false];
      for (const low of variants) {
        try {
          const r = await this.env.AI.run(m, low ? { messages, max_tokens: maxTokens, reasoning: { effort: "low" } } : { messages, max_tokens: maxTokens });
          const text = llmText(r);
          const us = (r && r.usage) || {};
          const [pi, po] = HX_PRICE[m];
          const nin = us.prompt_tokens || us.input_tokens || Math.ceil(messages.map((x) => x.content).join(" ").length / 4);
          const nout = us.completion_tokens || us.output_tokens || Math.ceil(text.length / 4) + 500;
          this.addUsage((nin * pi + nout * po) / 1e6, null);
          if (!text) throw new Error("trả lời rỗng: " + JSON.stringify(r).slice(0, 300));
          if (!model) { this.kv("model", m); model = m; }
          if (this.kv("reasoning") == null) this.kv("reasoning", low ? "1" : "0");
          return text;
        } catch (e) {
          lastErr = e;
          this.kv(`err_${m}_${low ? "low" : "def"}`, (e && e.message ? e.message : String(e)).slice(0, 200));
        }
      }
      if (model) break;
    }
    throw lastErr || new Error("không gọi được mô hình");
  }
  latestRubrics() {
    const r = this.sql.exec("SELECT version, week, rubrics FROM rubrics ORDER BY version DESC LIMIT 1").toArray()[0];
    return r ? { version: r.version, week: r.week, rubrics: JSON.parse(r.rubrics) } : { version: 0, week: -1, rubrics: [] };
  }
  has(arm, w) { return this.sql.exec("SELECT 1 FROM decisions WHERE arm = ? AND week = ?", arm, w).toArray().length > 0; }
  async step() {
    const meta = await this.asset("meta.json");
    const day = utcDay(), u = this.usage(day);
    if (u.neurons >= HX_CAP || u.errors >= 25) {
      const t = new Date(); t.setUTCHours(24, 5, 0, 0);
      return t.getTime() - Date.now();
    }
    let w = 0;
    while (w < meta.n_weeks && this.has("A", w) && this.has("B", w)) w++;
    if (w >= meta.n_weeks) { this.kv("done", "1"); return null; }
    if (w >= HX_EVERY && w % HX_EVERY === 0 && this.latestRubrics().week < w) { await this.updateRubrics(w); return HX_GAP_MS; }
    await this.decide(this.has("A", w) ? "B" : "A", w);
    return HX_GAP_MS;
  }
  async decide(arm, w) {
    const doc = await this.asset(`w${String(w).padStart(3, "0")}.json`);
    const rub = arm === "B" ? this.latestRubrics().rubrics : [];
    const sys = HX_DEC_SYS + (rub.length ? `\nBehavioral rubrics learned from your own past trades. Follow each rubric when its context applies and respect its boundary:\n${hxRubText(rub)}` : "");
    const user = `${hxMkt(doc.market)}\nStocks:\n${doc.stocks.map(hxLine).join("\n")}`; // không bao giờ đưa doc.fwd vào prompt
    const key = `fail_${arm}_${w}`;
    let picks = [], reason = "";
    try {
      const out = hxJson(await this.llm([{ role: "system", content: sys }, { role: "user", content: user }], 4000));
      const valid = new Set(doc.stocks.map((s) => s.id));
      picks = [...new Set((Array.isArray(out.picks) ? out.picks : []).map(String).filter((p) => valid.has(p)))].slice(0, 3);
      reason = String(out.reason || "").slice(0, 200);
    } catch (e) {
      const n = +(this.kv(key) || 0) + 1;
      this.kv(key, n);
      if (n < 3) throw e;
      reason = "không đọc được trả lời sau 3 lần, để tiền";
    }
    this.sql.exec("INSERT OR REPLACE INTO decisions (arm, week, picks, reason, model, at) VALUES (?, ?, ?, ?, ?, ?)", arm, w, JSON.stringify(picks), reason, this.kv("model") || "", new Date().toISOString());
  }
  async updateRubrics(w) {
    const rows = this.sql.exec("SELECT week, picks FROM decisions WHERE arm = 'B' AND week < ? AND week >= ? ORDER BY week", w, Math.max(0, w - 12)).toArray();
    const ev = [];
    for (const r of rows) {
      const picks = JSON.parse(r.picks);
      if (!picks.length) continue;
      const doc = await this.asset(`w${String(r.week).padStart(3, "0")}.json`);
      for (const p of picks) {
        const s = doc.stocks.find((x) => x.id === p);
        if (s && doc.fwd[p] != null) ev.push({ week: r.week, line: `${hxMkt(doc.market)} | ${hxLine(s).replace(/^S\d+ /, "")}`, ret: +(doc.fwd[p] * 100 - 0.4).toFixed(2) });
      }
    }
    const lose = ev.filter((e) => e.ret < 0).sort((a, b) => a.ret - b.ret).slice(0, 16);
    const win = ev.filter((e) => e.ret >= 0).sort((a, b) => b.ret - a.ret).slice(0, 8);
    const cur = this.latestRubrics();
    let rubrics = cur.rubrics;
    if (lose.length + win.length >= 3) {
      const user = `Current rubrics:\n${cur.rubrics.length ? hxRubText(cur.rubrics) : "(none)"}\n\nLosing picks (5-session return after fees):\n${lose.map((e) => `- ${e.line} -> ${e.ret}%`).join("\n") || "(none)"}\n\nWinning picks:\n${win.map((e) => `- ${e.line} -> +${e.ret}%`).join("\n") || "(none)"}`;
      const out = hxJson(await this.llm([{ role: "system", content: HX_RUB_SYS }, { role: "user", content: user }], 4000));
      rubrics = (Array.isArray(out.rubrics) ? out.rubrics : []).slice(0, 6).map((r) => ({ behavior: String(r.behavior || "").slice(0, 200), context: String(r.context || "").slice(0, 200), boundary: String(r.boundary || "").slice(0, 200) })).filter((r) => r.behavior);
    }
    this.sql.exec("INSERT INTO rubrics (version, week, rubrics, evidence, at) VALUES (?, ?, ?, ?, ?)", cur.version + 1, w, JSON.stringify(rubrics),
      JSON.stringify({ weeks: rows.map((r) => r.week), losing: lose.length, winning: win.length }), new Date().toISOString());
  }
  async state() {
    await this.ensure();
    const decisions = this.sql.exec("SELECT arm, week, picks, reason, model, at FROM decisions ORDER BY week, arm").toArray().map((d) => ({ ...d, picks: JSON.parse(d.picks) }));
    const rubrics = this.sql.exec("SELECT version, week, rubrics, evidence, at FROM rubrics ORDER BY version").toArray().map((r) => ({ ...r, rubrics: JSON.parse(r.rubrics), evidence: JSON.parse(r.evidence) }));
    const usage = this.sql.exec("SELECT day, neurons, calls, errors, last_error FROM usage ORDER BY day").toArray();
    const errs = this.sql.exec("SELECT k, v FROM kv WHERE k LIKE 'err_%'").toArray();
    return { model: this.kv("model"), reasoning_low: this.kv("reasoning") === "1", version: HX_VERSION, model_errors: errs, done: this.kv("done") === "1", neuron_cap_per_day: HX_CAP,
      progress: { a_done: decisions.filter((d) => d.arm === "A").length, b_done: decisions.filter((d) => d.arm === "B").length, rubric_versions: rubrics.length },
      decisions, rubrics, usage, used_in_trading: false };
  }
}

async function llmApi(env, url) {
  if (!env.NEWSLOG) return jres({ error: "chưa bật" }, 503);
  const stub = env.NEWSLOG.get(env.NEWSLOG.idFromName("news"));
  const days = Math.max(1, Math.min(60, +(url.searchParams.get("days") || 7) || 7));
  const data = await stub.read(days, url.searchParams.get("full") === "1");
  return jres({ model: LLM_MODEL, neuron_cap_per_day: NEURON_CAP, used_in_trading: false, ...data });
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const get = request.method === "GET" || request.method === "HEAD";
    if (url.pathname === "/api/xau/h1" && get) return xauH1(ctx);
    if (url.pathname === "/api/quotes" && get) return quotes(ctx);
    if (url.pathname.startsWith("/api/auth/") || url.pathname === "/api/user/follows") return authApi(request, env, url);
    if (url.pathname === "/api/llm/news-scores" && get) return llmApi(env, url);
    if (url.pathname === "/api/harness/state" && get) {
      if (!env.HARNESS) return jres({ error: "chưa bật" }, 503);
      return jres(await env.HARNESS.get(env.HARNESS.idFromName("vn30")).state());
    }
    const m = url.pathname.match(/^\/api\/live\/([a-z0-9]+)\/?$/);
    if (!m) return env.ASSETS.fetch(request);
    if (!CHANNELS.has(m[1])) return new Response(JSON.stringify({ error: "không có kênh này" }), { status: 404, headers: JSON_HEADERS });
    const stub = env.LIVE.get(env.LIVE.idFromName(m[1]));
    if (request.method === "GET" || request.method === "HEAD") {
      return new Response(JSON.stringify(await stub.read()), { headers: JSON_HEADERS });
    }
    if (request.method !== "POST") return new Response(null, { status: 405, headers: { allow: "GET, POST" } });
    if (!env.LIVE_TOKEN) return new Response(JSON.stringify({ error: "web chưa bật nhận số: thiếu secret LIVE_PUSH_TOKEN" }), { status: 503, headers: JSON_HEADERS });
    if (!sameToken(request.headers.get("x-live-token") || "", env.LIVE_TOKEN)) return new Response(JSON.stringify({ error: "sai mã" }), { status: 401, headers: JSON_HEADERS });
    const len = +(request.headers.get("content-length") || 0);
    if (len > MAX_BODY) return new Response(JSON.stringify({ error: "quá lớn" }), { status: 413, headers: JSON_HEADERS });
    const text = await request.text();
    if (text.length > MAX_BODY) return new Response(JSON.stringify({ error: "quá lớn" }), { status: 413, headers: JSON_HEADERS });
    let body;
    try { body = JSON.parse(text); } catch { return new Response(JSON.stringify({ error: "JSON hỏng" }), { status: 400, headers: JSON_HEADERS }); }
    const snap = clean(body);
    if (!snap) return new Response(JSON.stringify({ error: "thiếu dữ liệu" }), { status: 400, headers: JSON_HEADERS });
    return new Response(JSON.stringify(await stub.write(snap)), { headers: JSON_HEADERS });
  },
  async scheduled(event, env, ctx) {
    ctx.waitUntil(scoreNews(env).then((r) => console.log("news-score", JSON.stringify(r))).catch((e) => console.log("news-score error", String(e))));
    if (env.HARNESS) ctx.waitUntil(env.HARNESS.get(env.HARNESS.idFromName("vn30")).ensure().catch((e) => console.log("harness error", String(e))));
  },
};
