// Worker "trading": serves the static site from ./dist and one small API for the live MT5 view.
//   GET  /api/live/xauusd  -> latest snapshot sent by the KW_LivePublisher EA, plus an equity curve.
//   POST /api/live/xauusd  -> from the EA only, with header X-Live-Token equal to the LIVE_TOKEN secret.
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

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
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
