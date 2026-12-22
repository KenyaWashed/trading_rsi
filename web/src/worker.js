// Worker "trading": serves the static site from ./dist and one small API for the live MT5 view.
//   GET  /api/live/xauusd  -> latest snapshot sent by the KW_LivePublisher EA, plus an equity curve.
//   POST /api/live/xauusd  -> from the EA only, with header X-Live-Token equal to the LIVE_TOKEN secret.
//   GET  /api/quotes       -> live last price and today's candle for the tickers on the site, cached 60 seconds.
//   GET  /api/xau/h1       -> hourly gold bars for the "Vàng theo giờ" page (Yahoo GC=F, else Binance PAXG/USDT), cached 5 minutes.
//   /api/auth/*            -> đăng ký, đăng nhập, đăng xuất, xem mình là ai (Durable Object AuthStore, SQLite).
//   GET/PUT /api/user/follows -> danh sách bot người dùng theo dõi trong Bot Arena.
// Mật khẩu băm PBKDF2-SHA256 100.000 vòng với muối riêng; phiên là cookie HttpOnly, chỉ lưu bản băm SHA-256 của mã phiên.
// Không thu email hay thông tin cá nhân nào khác.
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
  },
};
