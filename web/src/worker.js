// Worker "trading": serves the static site from ./dist and one small API for the live MT5 view.
//   GET  /api/live/xauusd  -> latest snapshot sent by the KW_LivePublisher EA, plus an equity curve.
//   POST /api/live/xauusd  -> from the EA only, with header X-Live-Token equal to the LIVE_TOKEN secret.
//   GET  /api/xau/h1       -> hourly gold bars for the "Vàng theo giờ" page (Yahoo GC=F, else Binance PAXG/USDT), cached 5 minutes.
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

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (url.pathname === "/api/xau/h1" && (request.method === "GET" || request.method === "HEAD")) return xauH1(ctx);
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
};
