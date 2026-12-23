// build.js · builds the static site for the Cloudflare Worker "trading" (trading.dktr.workers.dev).
// No dependencies: reads JSON written by the Python channels and writes plain HTML to ./dist.
//   node build.js            -> dist/
// Data inputs (all optional, a page says so when one is missing):
//   web/data/market.json, board.json, global.json, xauusd_daily.json, news.json   scripts/export_web_data.py
//   web/data/macro_forecast.json   scripts/export_web_data.py (bản phát hành thật ở data/forecasts/ledger.json)
//   web/data/x_indicators.json     python -m trading_channels.market.xsocial (cần secret X_BEARER_TOKEN)
//   web/data/vn_stocks.json         scripts/export_web_data.py
//   web/data/xauusd_backtest.json   scripts/xauusd_backtest.py (GitHub Actions, weekly)
//   channels/xauusd/reference/*.json
"use strict";
const fs = require("fs");
const path = require("path");

const ROOT = __dirname;
const REPO = path.resolve(ROOT, "..");
const DIST = path.join(ROOT, "dist");
const SITE = "trading.dktr.workers.dev";
// RELATIVE_LINKS=1 node build.js -> links like "xauusd.html", for previewing dist/ without a server.
const REL = process.env.RELATIVE_LINKS === "1";
const link = (h) => (!REL ? h : h === "/" ? "index.html" : h.replace(/^\//, "") + ".html");
const asset = (f) => (REL ? "assets/" : "/assets/") + f;

// ---------- helpers ----------
function readJson(p) {
  try { return JSON.parse(fs.readFileSync(p, "utf8")); } catch (e) { return null; }
}
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const nf = (x, d = 0) => (x == null || !isFinite(x) ? "–" : Number(x).toLocaleString("vi-VN", { minimumFractionDigits: d, maximumFractionDigits: d }));
const vnd = (x) => nf(x, 0) + " đ";
const pct = (x, d = 2, sign = true) => (x == null || !isFinite(x) ? "–" : (sign && x > 0 ? "+" : "") + nf(x, d) + "%");
const dir = (x) => (x == null || !isFinite(x) || Math.abs(x) < 1e-9 ? "flat" : x > 0 ? "up" : "down");
const cpct = (x, d = 2) => `<span class="${dir(x)}">${pct(x, d)}</span>`;
const safeUrl = (u) => (typeof u === "string" && /^https:\/\/[^\s"'<>]+$/.test(u) ? u : null);

// Line chart in inline SVG. series: [{name, points:[[label, y], ...], cls}]
function lineChart(series, opt = {}) {
  const W = opt.width || 760, H = opt.height || 240, P = { l: 58, r: 14, t: 12, b: 26 };
  const all = series.flatMap((s) => s.points.map((p) => p[1])).filter((v) => isFinite(v));
  if (!all.length) return '<p class="dim">Chưa có dữ liệu.</p>';
  let lo = Math.min(...all), hi = Math.max(...all);
  if (opt.zero) { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
  if (hi === lo) { hi += 1; lo -= 1; }
  const pad = (hi - lo) * 0.06; lo -= pad; hi += pad;
  const n = Math.max(...series.map((s) => s.points.length));
  const x = (i) => P.l + (i / Math.max(n - 1, 1)) * (W - P.l - P.r);
  const y = (v) => P.t + (1 - (v - lo) / (hi - lo)) * (H - P.t - P.b);
  const fmt = opt.fmt || ((v) => nf(v, Math.abs(hi - lo) < 10 ? 2 : 0));
  let g = '<g class="grid">';
  for (let k = 0; k <= 4; k++) {
    const v = lo + ((hi - lo) * k) / 4, yy = y(v).toFixed(1);
    g += `<line x1="${P.l}" x2="${W - P.r}" y1="${yy}" y2="${yy}"/><text x="${P.l - 8}" y="${yy}" text-anchor="end" dominant-baseline="middle">${esc(fmt(v))}</text>`;
  }
  g += "</g>";
  const first = series[0].points;
  const ticks = [0, Math.floor((first.length - 1) / 2), first.length - 1].filter((v, i, a) => a.indexOf(v) === i);
  let xl = "";
  for (const i of ticks) {
    const anchor = i === 0 ? "start" : i === first.length - 1 ? "end" : "middle";
    xl += `<text x="${x(i).toFixed(1)}" y="${H - 6}" text-anchor="${anchor}">${esc(first[i][0])}</text>`;
  }
  let body = "";
  series.forEach((s, si) => {
    const pts = s.points.map((p, i) => (isFinite(p[1]) ? `${x(i).toFixed(1)},${y(p[1]).toFixed(1)}` : null)).filter(Boolean);
    if (si === 0 && opt.area) body += `<polygon class="area" points="${x(0).toFixed(1)},${(H - P.b).toFixed(1)} ${pts.join(" ")} ${x(s.points.length - 1).toFixed(1)},${(H - P.b).toFixed(1)}"/>`;
    body += `<polyline class="${s.cls || (si === 0 ? "line" : "line2")}" points="${pts.join(" ")}"/>`;
  });
  if (opt.zero && lo < 0 && hi > 0) body += `<line x1="${P.l}" x2="${W - P.r}" y1="${y(0).toFixed(1)}" y2="${y(0).toFixed(1)}" stroke="var(--line2)"/>`;
  const legend = series.length > 1 ? `<div class="legend">${series.map((s, i) => `<span><i class="${s.cls || (i ? "d" : "")}"></i>${esc(s.name)}</span>`).join("")}</div>` : "";
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(opt.label || series[0].name)}">${g}${body}${xl}</svg>${legend}`;
}

function spark(values, w = 96, h = 26) {
  const v = (values || []).filter((t) => isFinite(t));
  if (v.length < 2) return "";
  const lo = Math.min(...v), hi = Math.max(...v) || 1;
  const pts = v.map((t, i) => `${((i / (v.length - 1)) * w).toFixed(1)},${(h - 2 - ((t - lo) / (hi - lo || 1)) * (h - 4)).toFixed(1)}`).join(" ");
  const c = v[v.length - 1] >= v[0] ? "var(--up)" : "var(--down)";
  return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" aria-hidden="true"><polyline fill="none" stroke="${c}" stroke-width="1.3" points="${pts}"/></svg>`;
}

function barRow(label, value, max, cls) {
  const w = Math.max(2, Math.min(100, (Math.abs(value) / (max || 1)) * 100));
  return `<tr><td>${esc(label)}</td><td style="width:55%"><div class="bar"><i style="width:${w.toFixed(1)}%;background:var(--${cls})"></i></div></td><td class="n">${cpct(value)}</td></tr>`;
}

// ---------- layout ----------
// Top tabs; Thị trường and XAUUSD each have their own row of sub-tabs.
const NAV = [
  ["/", "Thị trường", "market"],
  ["/tin-tuc", "Tin tức", "news"],
  ["/chung-khoan-vn", "Chứng khoán VN", "vn"],
  ["/xauusd", "XAUUSD", "xau"],
  ["/bot-arena", "Bot Arena", "arena"],
  ["/nghien-cuu", "Nghiên cứu", "research"],
];
const SUB = {
  news: [["/tin-tuc", "Tin tức"], ["/chi-bao-x", "Chỉ báo nổi trên X"]],
  market: [["/", "Tổng quan"], ["/co-phieu-vn", "Cổ phiếu VN"], ["/the-gioi", "Thế giới"], ["/hang-hoa", "Hàng hoá và tiền số"], ["/vi-mo", "Vĩ mô và tỷ giá"], ["/du-bao-vi-mo", "Dự báo vĩ mô 4 tháng"]],
  research: [["/kien-truc", "Kiến trúc trading_rsi"], ["/nghien-cuu", "Ý tưởng kỹ thuật"], ["/tin-hieu-mo-hinh", "Tín hiệu hikyuu, AI-Trader"]],
  xau: [["/xauusd", "Tổng quan"], ["/xauusd-yeu-to", "Yếu tố ảnh hưởng"], ["/xauusd-du-bao", "Dự báo"], ["/xauusd-theo-gio", "Theo giờ"], ["/xauusd-luot-song", "Lướt sóng ngày"], ["/xauusd-backtest", "Backtest"], ["/xauusd-bao-cao", "Báo cáo tuần, tháng"], ["/xauusd-bot", "So sánh bot"], ["/xauusd-mt5", "MT5 chạy thật"]],
};

function layout({ href, section, title, desc, body, before = "" }) {
  const nav = NAV.map(([h, t, s]) => `<a href="${link(h)}"${s === section ? ' class="active" aria-current="page"' : ""}>${esc(t)}</a>`).join("");
  const secName = (NAV.find((n) => n[2] === section) || [])[1] || "";
  if (secName && !body.includes('class="eyebrow"')) body = body.replace("<h1>", `<div class="eyebrow">${esc(secName)}</div><h1>`);
  const sub = SUB[section] ? `<nav class="subnav" aria-label="Mục con"><div class="inner">${SUB[section].map(([h, t]) => `<a href="${link(h)}"${h === href ? ' class="active" aria-current="page"' : ""}>${esc(t)}</a>`).join("")}</div></nav>` : "";
  return `<!doctype html>
<html lang="vi" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" type="image/svg+xml" href="${asset("favicon.svg")}">
<link rel="icon" type="image/png" sizes="32x32" href="${asset("favicon-32.png")}">
<link rel="apple-touch-icon" href="${asset("apple-touch-icon.png")}">
<title>${esc(title)} · trading</title>
<meta name="description" content="${esc(desc)}">${REL ? `\n<meta name="claude:search" content="Bản xem trước web trading: theo dõi thị trường Việt Nam (bảng giá màu trần, tăng, tham chiếu, giảm, sàn), thế giới, hàng hoá, tiền số, vĩ mô; tin tức đáng chú ý; chứng khoán Việt Nam với vốn 100.000 đồng; XAUUSD với yếu tố ảnh hưởng, dự báo, backtest ngày và M15, báo cáo tuần tháng, so sánh bot; nghiên cứu kỹ thuật.">` : ""}
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=JetBrains+Mono:wght@400;500&family=Source+Serif+4:wght@400;700&family=Space+Grotesk:wght@400;500;600&display=swap">
<link rel="stylesheet" href="${asset("style.css")}">
<script>try{var t=localStorage.getItem("tr-theme");if(t)document.documentElement.setAttribute("data-theme",t);else if(matchMedia("(prefers-color-scheme: light)").matches)document.documentElement.setAttribute("data-theme","light")}catch(e){}</script>
</head>
<body>
<header class="topbar">
  <a class="brand" href="${link("/")}" aria-label="KenyaWashed trading, trang chủ"><svg class="mark" viewBox="88 144 336 224" fill="currentColor" aria-hidden="true"><path d="M93 148H385L377 172H101Z M363 198L419 210L409 272L313 310L323 290L391 260L397 228L357 220Z M179 348H299L313 364H165Z M107 180H371L273 340H205Z"/><path class="mark-candles" d="M205 250H209V318H205Z M198 262H216V306H198Z M237 214H241V300H237Z M230 228H248V284H230Z M269 192H273V262H269Z M262 200H280V248H262Z"/></svg><span class="bname"><b>Kenya</b><i>Washed</i></span><span class="bsub">trading</span></a>
  <nav class="topnav" aria-label="Điều hướng chính">${nav}</nav>
  <div class="top-right">
    <span class="livestamp" hidden></span>
    <a class="ico acct" href="${link("/tai-khoan")}" aria-label="Tài khoản" title="Đăng nhập"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="8.5" r="3.8" fill="none" stroke="currentColor" stroke-width="1.7"/><path d="M4.5 20c1.2-3.6 4-5.4 7.5-5.4s6.3 1.8 7.5 5.4" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg><span class="acct-name"></span></a>
    <a class="ico" href="https://kenyawashed.dktr.workers.dev/" rel="noopener" aria-label="Trang kenyawashed" title="kenyawashed"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 10.5 12 4l8 6.5V20h-5.5v-5.5h-5V20H4z" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/></svg></a>
    <a class="ico" href="https://github.com/KenyaWashed/trading_rsi" rel="noopener" aria-label="GitHub" title="GitHub"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M12 2a10 10 0 0 0-3.16 19.49c.5.09.68-.22.68-.48v-1.7c-2.78.6-3.37-1.34-3.37-1.34-.45-1.16-1.11-1.47-1.11-1.47-.91-.62.07-.61.07-.61 1 .07 1.53 1.03 1.53 1.03.9 1.52 2.34 1.08 2.91.83.09-.65.35-1.09.63-1.34-2.22-.25-4.56-1.11-4.56-4.94 0-1.09.39-1.98 1.03-2.68-.1-.25-.45-1.27.1-2.65 0 0 .84-.27 2.75 1.02a9.6 9.6 0 0 1 5 0c1.91-1.29 2.75-1.02 2.75-1.02.55 1.38.2 2.4.1 2.65.64.7 1.03 1.59 1.03 2.68 0 3.84-2.34 4.69-4.57 4.93.36.31.68.92.68 1.85v2.75c0 .27.18.58.69.48A10 10 0 0 0 12 2z"/></svg></a>
    <button class="theme-btn" type="button" aria-label="Đổi chế độ sáng tối" title="Đổi chế độ sáng tối"><svg class="i-sun" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4.2" fill="none" stroke="currentColor" stroke-width="1.7"/><path d="M12 2.5v2.2M12 19.3v2.2M2.5 12h2.2M19.3 12h2.2M5.3 5.3l1.6 1.6M17.1 17.1l1.6 1.6M5.3 18.7l1.6-1.6M17.1 6.9l1.6-1.6" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg><svg class="i-moon" viewBox="0 0 24 24" aria-hidden="true"><path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/></svg></button>
    <button class="menu-btn" type="button" aria-label="Mở menu" aria-expanded="false"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h16" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg></button>
  </div>
</header>
${sub}
${before}
<main class="wrap">
${body}
</main>
<footer class="footer"><div class="wrap">
<div><div class="big">kenyawashed · trading</div><div>Mã nguồn: <a href="https://github.com/KenyaWashed/trading_rsi" rel="noopener">github.com/KenyaWashed/trading_rsi</a></div><p class="legend-vn"><span class="tran">Trần</span><span class="tang">Tăng</span><span class="tc">Tham chiếu</span><span class="giam">Giảm</span><span class="san">Sàn</span></p></div>
<div style="max-width:640px"><p>Trang này để học và nghiên cứu, không phải lời khuyên đầu tư hay lời mời mua bán. Kết quả backtest và dự báo dựa trên dữ liệu quá khứ, có chi phí giả định và không đảm bảo lợi nhuận tương lai. Biểu đồ chỉ số lấy từ TradingView.</p><p class="meta">${SITE} · dựng lúc ${esc(new Date().toISOString().slice(0, 16).replace("T", " "))} UTC</p></div>
</div></footer>
<script src="${asset("app.js")}" defer></script>\n<script src="${asset("auth.js")}" defer></script>${body.includes('id="arena"') ? `\n<script src="${asset("arena.js")}" defer></script>` : ""}${body.includes('id="arch"') ? `\n<script src="${asset("arch.js")}" defer></script>` : ""}${body.includes('id="llmnews"') ? `\n<script src="${asset("llm-news.js")}" defer></script>` : ""}\n<script src="${asset("live.js")}" defer></script>${body.includes('class="card tvbox"') ? `\n<script src="${asset("tv.js")}" defer></script>` : ""}${/class="card (lwbox|livebox|lwtabs|xauh1)/.test(body) ? `\n<script src="${asset("lightweight-charts.js")}" defer></script>\n<script src="${asset(body.includes('class="card xauh1') ? "xauh1.js" : "lwchart.js")}" defer></script>` : ""}
</body>
</html>`;
}

const missing = (file, how) => `<div class="note warn">Chưa có <code>${esc(file)}</code>. ${how}</div>`;
// Biểu đồ TradingView cho chỉ số và giá thật (không dùng cho biểu đồ web tự tính).
// tabs: [[nhãn, mã TradingView, studies?]]. fallback: biểu đồ của web, hiện khi TradingView không tải được.
const tvUrl = (sym) => "https://www.tradingview.com/symbols/" + sym.replace(":", "-").replace(/!$/, "") + "/";
function tvCard(title, tabs, fallback = "", note = "") {
  const data = tabs.map(([label, symbol, studies]) => ({ label, symbol, url: tvUrl(symbol), ...(studies ? { studies } : {}) }));
  const btns = tabs.length > 1 ? `<div class="tvtabs" role="group" aria-label="Chọn mã">${tabs.map(([l], i) => `<button type="button" class="tvtab${i ? "" : " active"}" aria-pressed="${i ? "false" : "true"}">${esc(l)}</button>`).join("")}</div>` : "";
  return `<div class="card tvbox" data-tabs="${esc(JSON.stringify(data))}"><h3>${esc(title)}</h3>${btns}<div class="tvchart"></div><div class="tvfallback" hidden><p class="note">Biểu đồ TradingView không tải được ở đây.${fallback ? " Dưới đây là dữ liệu của web." : ""}</p>${fallback}</div><p class="meta">Biểu đồ của TradingView · <a class="tvopen" href="${esc(data[0].url)}" rel="noopener" target="_blank">Mở ${esc(data[0].label)} trên TradingView</a>${note ? " · " + note : ""}</p></div>`;
}
const VNINDEX_TV = `<p class="meta">TradingView không cho nhúng dữ liệu sàn HOSE (VN-Index, VN30) vào trang khác, nên biểu đồ này dùng dữ liệu chính thức web tự tải. <a href="https://www.tradingview.com/symbols/HOSE-VNINDEX/" rel="noopener" target="_blank">Xem VN-Index trên TradingView</a></p>`;
// VN-Index vẽ bằng TradingView Lightweight Charts (thư viện mã nguồn mở) từ số liệu web tự tải,
// vì widget nhúng của TradingView không hiện được mã sàn HOSE. SVG bên trong là bản dự phòng khi thư viện không chạy.
function readOhlc(file, since = "") {
  if (!fs.existsSync(file)) return null;
  const lines = fs.readFileSync(file, "utf8").trim().split(/\r?\n/);
  const head = lines.shift().split(","), ix = (k) => head.indexOf(k);
  if (["date", "open", "high", "low", "close"].some((k) => ix(k) < 0)) return null;
  const rows = lines.map((l) => l.split(",")).map((c) => [c[ix("date")].slice(0, 10), ...["open", "high", "low", "close"].map((k) => +(+c[ix(k)]).toFixed(2))])
    .filter((r) => /^\d{4}-\d{2}-\d{2}$/.test(r[0]) && r[0] >= since && r.slice(1).every((v) => isFinite(v) && v > 0));
  return rows.length >= 30 ? rows : null;
}
// Khoá giá trực tiếp cho nến cuối của biểu đồ. Vàng OANDA không có trên Yahoo nên dùng vàng tương lai GC=F
// nhân hệ số = giá OANDA / GC=F trên các ngày trùng nhau gần nhất (cũng là hệ số job dữ liệu dùng để nối dữ liệu).
const QUOTE_OF = { XAUUSD_D: "GOLD_FUT", SPX: "SPX", DXY: "DXY", USDVND: "USDVND", OIL: "OIL", BTC: "BTC", VNINDEX: "VNINDEX" };
function liveQuote(csv, ohlc) {
  const key = QUOTE_OF[csv];
  if (!key || !ohlc) return null;
  if (csv !== "XAUUSD_D") return { key, scale: 1 };
  const gf = readOhlc(path.join(REPO, "data/macro/GOLD_FUT.csv"), "2019-01-01");
  if (!gf) return null;
  const g = new Map(gf.map((r) => [r[0], r[4]]));
  const rs = ohlc.slice(-15).filter((r) => g.has(r[0])).map((r) => r[4] / g.get(r[0])).sort((a, b) => a - b);
  if (rs.length < 3) return null;
  return { key, scale: +rs[Math.floor(rs.length / 2)].toFixed(5) };
}
const VNI_OHLC = readOhlc(path.join(REPO, "data/macro/VNINDEX.csv"));
const XAU_OHLC = readOhlc(path.join(REPO, "data/macro/XAUUSD_D.csv"), "2016-01-01");
const LW_RANGES = [["3T", 3], ["6T", 6], ["1N", 12], ["2N", 24], ["5N", 60], ["Tất cả", 0]];
// Một biểu đồ nến Lightweight Charts. layers: [key, nhãn, bật sẵn].
function lwCard({ title, src, ok, fallback, note, layers = [], live = "", range = 24 }) {
  if (!ok) return `<div class="card"><h3>${esc(title)}</h3>${fallback}<p class="meta">${note}</p></div>`;
  const btns = `<div class="lwrange tvtabs" role="group" aria-label="Khoảng thời gian">${LW_RANGES.map(([l, m]) => `<button type="button" class="tvtab" data-m="${m}" aria-pressed="false">${l}</button>`).join("")}</div>`;
  const lay = layers.length ? `<div class="lwlayers" role="group" aria-label="Lớp trên biểu đồ">${layers.map(([k, l, on]) => `<label class="chip"><input type="checkbox" data-layer="${k}"${on ? " checked" : ""}> ${l}</label>`).join("")}</div>` : "";
  return `<div class="card lwbox" data-src="${asset(src)}" data-range="${range}"${live ? ` data-live="${live}"` : ""}><h3>${esc(title)}</h3>${btns}${lay}<div class="lwlegend meta"></div><div class="lwchart">${fallback}</div><p class="meta">${note}</p></div>`;
}
// Ô "Chỉ số và hàng hoá": nến của web + dải dự báo 4 tháng và đường đỏ cho từng mã, chuyển bằng tab.
// [nhãn, khoá dự báo, file nến, mã TradingView, số lẻ]. S&P 500 dự báo theo quỹ SPY nên đổi sang điểm chỉ số.
const FC_TABS = [
  ["Vàng XAUUSD", "XAUUSD", "XAUUSD_D", "OANDA:XAUUSD", 2],
  ["S&P 500", "SPY", "SPX", "FOREXCOM:SPXUSD", 2],
  ["Chỉ số USD", "DXY", "DXY", "TVC:DXY", 2],
  ["USD/VND", "USDVND", "USDVND", "FX_IDC:USDVND", 0],
  ["Dầu WTI", "OIL", "OIL", "TVC:USOIL", 2],
  ["Bitcoin", "BTC", "BTC", "BITSTAMP:BTCUSD", 0],
];
function fcTabData() {
  const out = [];
  for (const [label, key, csv, tv, digits] of FC_TABS) {
    const ohlc = readOhlc(path.join(REPO, "data/macro", csv + ".csv"), "2019-01-01");
    let fc = chartForecast(key);
    if (!ohlc) continue;
    if (fc) {
      const s = mf.series.find((x) => x.key === key), l = s.latest;
      const at = ohlc.filter((r) => r[0] <= l.issued).pop();
      const k = at && l.last ? at[4] / l.last : 1; // SPY -> điểm S&P 500; các mã khác k ≈ 1
      const sc = (v) => (v == null ? v : +(v * k).toFixed(digits + 2));
      fc = { ...fc, path: fc.path.map((p) => [p[0], ...p.slice(1).map(sc)]), best: fc.best ? { ...fc.best, path: fc.best.path.map(sc) } : null, factor: fc.factor ? fc.factor.map(sc) : null, scaled: Math.abs(k - 1) > 0.01 };
    }
    out.push({ label, key, tv, digits, file: "fc_" + key + ".json", data: { symbol: key, source: "data/macro/" + csv + ".csv", digits, ohlc, forecast: fc, sets: [], quote: liveQuote(csv, ohlc) } });
  }
  return out;
}
let FC_TABS_CACHE = null;
const fcTabsAll = () => (FC_TABS_CACHE = FC_TABS_CACHE || fcTabData());
function fcTabsCard(title) {
  const FC_TAB_DATA = fcTabsAll();
  if (!FC_TAB_DATA.length) return tvCard(title, FC_TABS.map((t) => [t[0], t[3]]));
  const tabs = FC_TAB_DATA.map((t) => ({ label: t.label, src: asset(t.file), tv: tvUrl(t.tv) }));
  const btns = `<div class="tvtabs fctabs" role="group" aria-label="Chọn mã">${tabs.map((t, i) => `<button type="button" class="tvtab${i ? "" : " active"}" aria-pressed="${i ? "false" : "true"}">${esc(t.label)}</button>`).join("")}</div>`;
  const rng = `<div class="lwrange tvtabs" role="group" aria-label="Khoảng thời gian">${LW_RANGES.map(([l, m]) => `<button type="button" class="tvtab" data-m="${m}" aria-pressed="false">${l}</button>`).join("")}</div>`;
  const lay = `<div class="lwlayers" role="group" aria-label="Lớp trên biểu đồ"><label class="chip"><input type="checkbox" data-layer="forecast" checked> Dự báo 4 tháng</label><label class="chip"><input type="checkbox" data-layer="factor" checked> Đường yếu tố (vàng)</label></div>`;
  const first = FC_TAB_DATA[0];
  const fb = lineChart([{ name: first.label, points: first.data.ohlc.slice(-500).map((r) => [r[0], r[4]]) }], { area: true, height: 430 });
  return `<div class="card lwtabs" data-tabs="${esc(JSON.stringify(tabs))}"><h3>${esc(title)}</h3>${btns}<div class="lwbox" data-src="${tabs[0].src}" data-range="12">${rng}${lay}<div class="lwlegend meta"></div><div class="lwchart">${fb}</div></div>
<p class="meta">Nến từ số liệu web tự tải. Đường đỏ là mô hình sai ít nhất của từng mã trong kiểm chứng ở trang <a href="${link("/du-bao-vi-mo")}">Dự báo vĩ mô</a>, dải chấm là khoảng 80%, nét đứt xanh là trung vị. S&amp;P 500 được dự báo theo quỹ SPY rồi đổi sang điểm chỉ số. HNX-Index chưa có dự báo. · <a class="tvopen" href="${esc(tabs[0].tv)}" rel="noopener" target="_blank">Mở ${esc(tabs[0].label)} trên TradingView</a></p></div>`;
}
// Dự báo 4 tháng của trang Dự báo vĩ mô: dải phân vị và đường đỏ của mô hình sai ít nhất.
function chartForecast(key) {
  const s = mf && (mf.series || []).find((x) => x.key === key);
  const l = s && s.latest;
  if (!l || !Array.isArray(l.path) || !l.path.length) return null;
  const fac = l.factor && Array.isArray(l.factor.path) && l.factor.path.length === l.path.length ? l.factor.path.map(sig) : null;
  return { issued: l.issued, path: l.path, best: l.best && Array.isArray(l.best.path) ? { name: l.best.name, path: l.best.path } : null, factor: fac };
}
// Lịch công bố của Mỹ: vàng dao động mạnh thế nào trong các ngày đó, và các ngày sắp tới.
function eventCard(rb) {
  const st = rb && rb.event_study;
  if (!st || !Object.keys(st).length) return "";
  const rows = Object.values(st).sort((a, b) => b.ratio - a.ratio).map((e) => `<tr><td>${esc(e.name)}</td><td class="n">${nf(e.n)}</td><td class="n">${nf(e.avg_move_pct, 2)}%</td><td class="n">${nf(e.normal_move_pct, 2)}%</td><td class="n"><b>×${nf(e.ratio, 2)}</b></td></tr>`).join("");
  const up = (rb.upcoming || []).map((u) => `<li><b>${esc(u.date)}</b>: ${esc(u.name)}${u.estimated ? " (ngày dự kiến theo quy tắc của BLS)" : ""}</li>`).join("");
  return `<h2>Ngày công bố lớn của Mỹ</h2>
<div class="grid g2"><div class="card"><h3>Vàng dao động thế nào trong ngày công bố (từ 2016)</h3><div class="scroll"><table class="tbl"><thead><tr><th>Sự kiện</th><th class="n">Số lần</th><th class="n">Dao động ngày đó</th><th class="n">Ngày thường</th><th class="n">Gấp</th></tr></thead><tbody>${rows}</tbody></table></div>
<p class="meta">Dao động là độ lớn thay đổi giá trong nến ngày chứa giờ công bố, không kể tăng hay giảm. Ngày công bố làm giá dao động mạnh hơn nhưng không cho biết hướng, nên web dùng nó để nới dải giá chứ không để dự đoán lên xuống.</p></div>
<div class="card"><h3>Sắp tới (5 tuần)</h3>${up ? `<ul class="tight">${up}</ul>` : `<p class="meta">Không có ngày công bố lớn trong 5 tuần tới theo lịch đã biết.</p>`}<p class="meta">Lịch: ngày quyết định của Fed từ federalreserve.gov, ngày công bố CPI và việc làm từ ALFRED của Fed St. Louis. Ngày CPI của năm sau chưa có trong lịch nên chưa hiện.</p></div></div>`;
}
// Mô hình yếu tố: chủ đề nào đang kéo đường dự báo, và kết quả kiểm chứng walk-forward so với đường đỏ cũ và giữ nguyên.
const FC_MODEL_NAME = { yeu_to: "Đường yếu tố", ket_hop: "Kết hợp 5 mô hình", duong_do_moi: "Đường đỏ mới (chọn trong 6 mô hình)", duong_do_cu: "Đường đỏ cũ (chọn trong 4 mô hình)", giu_nguyen: "Giữ nguyên giá" };
function factorCard(key, { evalTable = true } = {}) {
  const s = mf && (mf.series || []).find((x) => x.key === key);
  const f = s && s.latest && s.latest.factor;
  if (!f || !Array.isArray(f.topics)) return "";
  const signedPct = (v, d = 1) => `<span class="${v > 0 ? "tang" : v < 0 ? "giam" : "tc"}">${v > 0 ? "+" : ""}${nf(v, d)}%</span>`;
  const maxAbs = Math.max(1, ...f.topics.map((t) => Math.abs(t.pct)));
  const topics = f.topics.map((t) => `<tr><td><b>${esc(t.name)}</b><div class="meta">${(t.top || []).map(esc).join(" · ")}</div></td><td class="n">${signedPct(t.pct)}</td><td style="width:38%"><div class="bar"><i class="bg-${t.pct >= 0 ? "tang" : "giam"}" style="width:${Math.round((Math.abs(t.pct) / maxAbs) * 100)}%"></i></div></td></tr>`).join("");
  const ev = s.model_eval;
  let evHtml = "";
  if (evalTable && ev && ev.models) {
    const mrow = Object.entries(FC_MODEL_NAME).filter(([k]) => ev.models[k]).map(([k, n]) => {
      const m = ev.models[k];
      return `<tr><td>${esc(n)}</td><td class="n">${nf(m.mae_end, 2)}%</td><td class="n">${m.dir_hit == null ? "–" : nf(m.dir_hit * 100, 0) + "%"}</td></tr>`;
    }).join("");
    const tr = [["trade_factor", "Theo đường yếu tố"], ["trade_comb", "Theo kết hợp 5 mô hình"], ["trade_new_red", "Theo đường đỏ mới"], ["trade_old_red", "Theo đường đỏ cũ"]].filter(([k]) => ev[k]);
    const h = tr.length ? ev[tr[0][0]] : null;
    const trow = tr.map(([k, n]) => `<tr><td>${n}</td><td class="n">${signedPct(ev[k].total_pct)}</td><td class="n">${nf(ev[k].cagr_pct, 1)}%</td><td class="n giam">${nf(ev[k].max_dd_pct, 1)}%</td></tr>`).join("") +
      (h ? `<tr><td>Mua và giữ</td><td class="n">${signedPct(h.hold_total_pct)}</td><td class="n">${nf(h.hold_cagr_pct, 1)}%</td><td class="n giam">${nf(h.hold_max_dd_pct, 1)}%</td></tr>` : "");
    evHtml = `<h3 style="margin-top:16px">Kiểm chứng trên ${ev.n} bản phát hành hằng tháng, ${esc(ev.from)} đến ${esc(ev.to)}</h3>
<div class="grid g2"><div class="scroll"><table class="tbl"><thead><tr><th>Mô hình</th><th class="n">Sai số giá sau 4 tháng</th><th class="n">Đúng chiều</th></tr></thead><tbody>${mrow}</tbody></table></div>
<div class="scroll"><table class="tbl"><thead><tr><th>Thử giao dịch hằng tháng</th><th class="n">Tổng</th><th class="n">Mỗi năm</th><th class="n">Sụt sâu nhất</th></tr></thead><tbody>${trow}</tbody></table></div></div>
<p class="meta">Mỗi bản chỉ dùng dữ liệu tới ngày phát hành. Sai số thấp hơn là tốt hơn. Thử giao dịch: đầu mỗi tháng, nếu mô hình dự báo giá sau 1 tháng cao hơn hôm nay thì giữ, ngược lại đứng ngoài, chưa trừ phí. Đây là kiểm chứng mô hình, không phải tín hiệu mua bán.</p>`;
  }
  return `<div class="card"><h3>Yếu tố đang kéo đường dự báo 4 tháng: ${esc(s.name)}</h3>
<p>Đường yếu tố (nét đứt cam trên biểu đồ) báo ${signedPct(f.total_pct)} sau ${f.h} phiên. Phần nền do xu hướng chung là ${signedPct(f.base_pct)}, phần còn lại do các chủ đề dưới đây, xếp theo độ mạnh. Mô hình học lại mỗi ngày giao dịch từ ${nf(f.n_train)} phiên, phiên gần đây nặng hơn phiên cũ.</p>
<div class="scroll"><table class="tbl"><thead><tr><th>Chủ đề và yếu tố nặng nhất</th><th class="n">Đóng góp</th><th></th></tr></thead><tbody>${topics}</tbody></table></div>
${formulaHtml(f, { open: evalTable })}
${evHtml || `<p class="meta"><a href="${link("/du-bao-vi-mo")}">Kiểm chứng đường yếu tố so với đường đỏ và mua giữ</a></p>`}</div>`;
}
// Công thức gán trọng số và bảng trọng số đầy đủ của mọi yếu tố hôm nay.
// Kiểm chứng ngày 17/12/2026 trên 67 bản (VN-Index) và 68 bản (vàng): sai số giá sau 4 tháng, % (đúng chiều).
const FORMULA_TEST = [
  ["Công thức tuyến tính (ridge), bản trước", "7,92 (64%)", "8,76 (65%)"],
  ["AI gradient boosting một mình", "8,81 (66%)", "8,79 (62%)"],
  ["Trộn 50/50, không có lịch sự kiện", "7,75 (66%)", "8,63 (62%)"],
  ["Trộn 50/50 có lịch sự kiện (đang dùng)", "7,80 (71%)", "8,52 (63%)"],
  ["Trộn 50/50 có lịch sự kiện, GVZ, MOVE, vị thế quỹ", "7,86 (69%)", "8,59 (62%)"],
  ["Đường động lượng 6 tháng", "–", "8,43 (57%)"],
  ["Giữ nguyên giá", "8,69", "9,19"],
];
function formulaHtml(f, { open = false } = {}) {
  if (!Array.isArray(f.factors) || !f.factors.length) return "";
  const tname = Object.fromEntries((f.topics || []).map((t) => [t.key, t.name]));
  const sp = (v, d = 2) => v == null ? "–" : `<span class="${v > 0 ? "tang" : v < 0 ? "giam" : "tc"}">${v > 0 ? "+" : ""}${nf(v, d)}</span>`;
  const blend = f.method === "ket_hop_ai";
  const rows = [...f.factors].sort((a, b) => Math.abs(b.pct) + (b.imp || 0) - Math.abs(a.pct) - (a.imp || 0)).map((r) => `<tr><td>${esc(r.name)}</td><td class="meta">${esc(tname[r.topic] || r.topic)}</td><td class="n">${sp(r.w)}</td><td class="n">${r.z == null ? "–" : nf(r.z, 2)}</td><td class="n">${sp(r.pct)}%</td>${blend ? `<td class="n">${r.imp == null ? "–" : nf(r.imp, 2) + "%"}</td>` : ""}</tr>`).join("");
  const hl = f.half_life_days || 730;
  const test = FORMULA_TEST.map((r) => `<tr><td>${esc(r[0])}</td><td class="n">${r[1]}</td><td class="n">${r[2]}</td></tr>`).join("");
  return `<details class="formula"${open ? " open" : ""}><summary>Công thức gán trọng số và bảng trọng số của ${f.factors.length} yếu tố</summary>
<div class="fbox"><p><b>${blend ? "Dự báo lợi nhuận sau h phiên = ½ × (Nền + Σ b × z) + ½ × AI(các yếu tố)" : "Dự báo lợi nhuận sau h phiên = Nền + Σ (trọng số b × độ lệch z)"}</b></p>
${blend ? `<p>Hôm nay phần công thức tuyến tính báo ${sp(f.lin_total_pct, 1)}%, phần AI báo ${sp(f.ai_total_pct, 1)}%, trung bình ${sp(f.total_pct, 1)}% sau ${f.h} phiên.</p>` : ""}
<ul class="tight">
<li><b>Độ lệch z</b> của một yếu tố = (giá trị hôm nay − trung bình) ÷ độ lệch chuẩn, tính trên dữ liệu học, chặn trong khoảng −4 đến +4. z = +2 nghĩa là yếu tố đang cao bất thường so với lịch sử.</li>
<li><b>Trọng số b</b> do máy tự học bằng hồi quy ridge: chọn các b sao cho tổng bình phương sai số trên ${nf(f.n_train)} phiên quá khứ nhỏ nhất, cộng thêm một khoản phạt λ × Σ b² để trọng số không phình to vì nhiễu. λ = ${nf(f.alpha, 0)} được chọn bằng cách thử trên 25% dữ liệu gần nhất mà mô hình chưa thấy.</li>
${blend ? `<li><b>Phần AI</b> là gradient boosting: ${f.params ? f.params.max_iter : 150} cây quyết định nhỏ (mỗi cây hỏi tối đa ${f.params ? f.params.max_depth : 3} câu kiểu "RSI dưới 35 không?", "Fed họp trong 10 ngày tới không?"), cây sau sửa phần sai của các cây trước. Nó bắt được quan hệ cong và quan hệ kết hợp mà công thức tuyến tính bỏ sót, ví dụ "đô la mạnh chỉ kéo vàng xuống khi lãi suất thực cũng tăng". Không có một trọng số cố định cho từng yếu tố, nên cột "AI dựa vào" đo độ quan trọng: dự báo của AI đổi bình quân bao nhiêu trên 250 phiên gần nhất nếu xoá yếu tố đó về mức trung bình.</li>` : ""}
<li><b>Phiên mới nặng hơn phiên cũ</b>: mỗi phiên quá khứ được nhân hệ số 0,5^(tuổi ÷ ${hl} ngày), tức phiên cách đây ${nf(hl / 365, 0)} năm chỉ nặng bằng một nửa phiên hôm nay. Cả hai phần dùng cùng trọng số này.</li>
<li><b>Học lại mỗi ngày</b> cho 6 tầm 5, 10, 21, 42, 63, 84 phiên rồi nối thành đường 4 tháng. Yếu tố của thị trường khác lấy số phiên trước; kết quả chỉ dùng khi đã biết trước ngày dự báo, nên không nhìn trước tương lai.</li>
<li><b>Lịch sự kiện Mỹ</b> (chủ đề riêng): số ngày tới cuộc họp Fed kế tiếp, và giá đã đi bao nhiêu từ sau lần họp Fed, báo cáo việc làm, công bố CPI gần nhất. Ngày công bố làm giá dao động mạnh hơn nhưng không cho biết hướng, nên tác dụng chính của lịch là nới dải giá ngắn hạn.</li>
<li><b>Đóng góp</b> của một yếu tố trong công thức tuyến tính = b × z hôm nay; của một chủ đề = ${blend ? "trung bình của phần tuyến tính (tổng b × z) và phần AI (dự báo đổi bao nhiêu khi đưa cả chủ đề về mức trung bình)" : "tổng b × z của các yếu tố trong chủ đề"}.</li>
</ul>
<p class="meta">Đọc bảng: trọng số b là phần trăm giá thay đổi sau ${f.h} phiên khi yếu tố lệch 1 độ lệch chuẩn, dấu cộng là yếu tố càng cao thì công thức càng nghiêng tăng. Đóng góp tuyến tính hôm nay = b × z.</p>
<div class="scroll"><table class="tbl"><thead><tr><th>Yếu tố</th><th>Chủ đề</th><th class="n">Trọng số b (%/1 độ lệch)</th><th class="n">z hôm nay</th><th class="n">Đóng góp tuyến tính</th>${blend ? `<th class="n">AI dựa vào</th>` : ""}</tr></thead><tbody>${rows}</tbody></table></div>
<h3 style="margin-top:14px">Đã thử những công thức nào</h3>
<div class="scroll"><table class="tbl"><thead><tr><th>Cách tính (kiểm chứng 17/12/2026)</th><th class="n">VN-Index</th><th class="n">Vàng</th></tr></thead><tbody>${test}</tbody></table></div>
<p class="meta">Số là sai số giá bình quân sau 4 tháng, trong ngoặc là tỉ lệ đúng chiều, trên các bản phát hành hằng tháng từ 2021, mỗi bản chỉ dùng dữ liệu tới ngày phát hành. Chênh lệch giữa các cách chỉ khoảng 0,1 đến 0,3 điểm, gần mức may rủi, nên web học lại và so lại mỗi ngày. Biến động kỳ vọng (GVZ, MOVE) và vị thế quỹ đầu cơ (CFTC) làm sai số tăng nên chưa đưa vào công thức; khi có thêm dữ liệu sẽ thử lại. Bộ lọc hai tầng (mỗi chủ đề một mô hình) cũng đã thử và kém hơn.</p></div></details>`;
}
const dailyTrades = (list) => (list || []).map((t) => ({ s: t.side === "mua" ? 1 : -1, ti: t.entry_date, pi: t.entry, to: t.exit_date || null, po: t.exit == null ? null : t.exit, pnl: t.pnl_pct }));
const LEGEND_NOTE = "Mũi tên lên là mua, xuống là bán, chấm tròn là chỗ đóng lệnh kèm lãi lỗ. Nét chấm là dải 80% của dự báo 4 tháng, nét đứt là trung vị, đường đỏ là mô hình sai ít nhất trên các bản trước, nét đứt cam là đường yếu tố học lại mỗi ngày. Kéo để xem lại, cuộn để phóng to.";
const vnRsi = readJson(path.join(ROOT, "data/vnindex_rsi.json"));
function vnIndexCard(fallback) {
  const vr = vnRsi;
  return lwCard({
    title: "VN-Index", src: "vnindex.json", ok: !!VNI_OHLC, fallback,
    layers: [...(chartForecast("VNINDEX") ? [["forecast", "Dự báo 4 tháng", true]] : []), ...(chartForecast("VNINDEX") && chartForecast("VNINDEX").factor ? [["factor", "Đường yếu tố", true]] : []), ...(vr ? [["bt", "Lệnh luật RSI (chỉ mua)", true]] : [])],
    note: VNI_OHLC
      ? `Nến ngày và MA20, MA50, MA200, vẽ bằng TradingView Lightweight Charts từ số liệu VN-Index web tự tải, vì TradingView không cho nhúng biểu đồ sàn HOSE. ${LEGEND_NOTE}${vr ? ` Luật RSI ngày của trading_rsi chạy thử trên chỉ số, chỉ mua vì cổ phiếu VN không bán khống được, phí và thuế tính 0,2% mỗi chiều: từ ${esc(vr.start)} được ${pct(vr.total_pct, 1)} với ${nf(vr.trades)} lệnh, thắng ${nf(vr.win_rate_pct, 0)}%, so với giữ chỉ số ${pct(vr.hold_total_pct, 1)}. Chỉ số không mua trực tiếp được, đây là bài học chứ không phải tín hiệu.` : ""} <a href="https://www.tradingview.com/symbols/HOSE-VNINDEX/" rel="noopener" target="_blank">Xem VN-Index trên TradingView</a>`
      : `TradingView không cho nhúng dữ liệu sàn HOSE vào trang khác, nên biểu đồ này dùng dữ liệu chính thức web tự tải. <a href="https://www.tradingview.com/symbols/HOSE-VNINDEX/" rel="noopener" target="_blank">Xem VN-Index trên TradingView</a>`,
  });
}
const LIVE_API = "/api/live/xauusd";
function xauChartCard(fallback) {
  const hasM15 = !!(xau && xau.results && Object.values(xau.results).some((r) => (r.clusters || []).length));
  return lwCard({
    title: "XAUUSD theo ngày: dự báo và lệnh", src: "xauusd.json", ok: !!XAU_OHLC, fallback, live: LIVE_API,
    layers: [
      ...(chartForecast("XAUUSD") ? [["forecast", "Dự báo 4 tháng", true]] : []),
      ...(chartForecast("XAUUSD") && chartForecast("XAUUSD").factor ? [["factor", "Đường yếu tố", true]] : []),
      ...(xd ? [["bt", "Lệnh RSI ngày", true]] : []),
      ...(hasM15 ? [["m15", "Cụm lệnh EA M15 (backtest)", false]] : []),
      ["live", "MT5 chạy thật", true],
    ],
    note: `Nến ngày OANDA và MA20, MA50, MA200, vẽ bằng TradingView Lightweight Charts. ${LEGEND_NOTE} Nhãn EA là cụm lệnh của EA M15 trong backtest, nhãn MT5 là lệnh EA đánh thật trên MT5 (xem <a href="${link("/xauusd-mt5")}">MT5 chạy thật</a>). <a href="https://www.tradingview.com/symbols/OANDA-XAUUSD/" rel="noopener" target="_blank">Xem XAUUSD trên TradingView</a>`,
  });
}
const when = (d) => esc((d || "").slice(0, 16).replace("T", " "));
const kpi = (label, value, sub = "") => `<div class="card kpi"><div class="label">${esc(label)}</div><div class="value">${value}</div>${sub ? `<div class="sub">${sub}</div>` : ""}</div>`;
// VN board colour for a price against reference, ceiling and floor.
const vnCls = (p, ref, ceil, floor) => (p >= ceil ? "tran" : p <= floor ? "san" : p > ref ? "tang" : p < ref ? "giam" : "tc");
const STATE_NAME = { tran: "Trần", tang: "Tăng", tc: "Tham chiếu", giam: "Giảm", san: "Sàn" };
function stateBar(st) {
  const tot = Object.values(st).reduce((a, b) => a + b, 0) || 1;
  return `<div class="bar big">${["tran", "tang", "tc", "giam", "san"].map((k) => (st[k] ? `<i class="bg-${k}" style="width:${((st[k] / tot) * 100).toFixed(1)}%" title="${STATE_NAME[k]} ${st[k]}"></i>` : "")).join("")}</div>
<div class="states">${["tran", "tang", "tc", "giam", "san"].map((k) => `<span class="${k}"><b>${st[k] || 0}</b> ${STATE_NAME[k]}</span>`).join("")}</div>`;
}
// Rebase several series to 100 at the first common date so they share one chart.
function rebased(list, n = 260) {
  return list.map(([name, series, cls]) => {
    const s = (series || []).slice(-n);
    const b = s.length ? s[0][1] : 1;
    return { name, cls, points: s.map((p) => [p[0], (p[1] / b) * 100]) };
  });
}
// Ô số được live.js cập nhật từ /api/quotes (giá gần thời gian thực). f: p giá, d1 % phiên, dr thay đổi điểm, date ngày.
const LIVE_KEYS = new Set(["SPX", "SPY", "QQQ", "URTH", "ACWI", "EEM", "XLV", "VIX", "NVDA", "MSFT", "AAPL", "GOOGL", "MSCI", "GLD", "SLV", "GOLD_FUT", "OIL", "COPPER", "BTC", "ETH", "SOL", "DXY", "US10Y", "EURUSD", "USDVND", "VNINDEX"]);
const qa = (key, f, digits) => (LIVE_KEYS.has(key) ? ` data-q="${key}" data-f="${f}"${digits != null ? ` data-d="${digits}"` : ""}` : "");
function perfTable(rows, opt = {}) {
  const u = (r, v) => (r.rate ? `<span class="${dir(v)}">${v == null ? "–" : (v > 0 ? "+" : "") + nf(v, 2)}</span>` : cpct(v));
  return `<div class="scroll"><table class="tbl"><thead><tr><th>Tên</th><th class="n">Giá</th><th class="n">Phiên</th><th class="n">1 tuần</th><th class="n">1 tháng</th><th class="n">3 tháng</th><th class="n">Từ đầu năm</th><th class="n">1 năm</th>${opt.peak === false ? "" : '<th class="n">Từ đỉnh</th>'}<th>1 năm qua</th><th class="n">Ngày</th></tr></thead><tbody>${rows.map((r) => `<tr><td><b>${esc(r.name)}</b></td><td class="n"${qa(r.key, "p", r.last > 1000 ? 0 : 2)}>${nf(r.last, r.last > 1000 ? 0 : 2)}</td><td class="n"${qa(r.key, r.rate ? "dr" : "d1")}>${u(r, r.d1)}</td><td class="n">${u(r, r.w1)}</td><td class="n">${u(r, r.m1)}</td><td class="n">${u(r, r.m3)}</td><td class="n">${u(r, r.ytd)}</td><td class="n">${u(r, r.y1)}</td>${opt.peak === false ? "" : `<td class="n">${r.rate ? "–" : cpct(r.from_peak)}</td>`}<td>${spark((r.series || []).map((p) => p[1]))}</td><td class="n dim"${qa(r.key, "date")}>${esc(r.date)}</td></tr>`).join("")}</tbody></table></div>${opt.rateNote === false ? "" : rows.some((r) => r.rate) ? '<p class="meta">Lãi suất và lợi suất ghi thay đổi theo điểm phần trăm, không phải %.</p>' : ""}`;
}

// ---------- data ----------
const market = readJson(path.join(ROOT, "data/market.json"));
const vn = readJson(path.join(ROOT, "data/vn_stocks.json"));
const board = readJson(path.join(ROOT, "data/board.json"));
const glob = readJson(path.join(ROOT, "data/global.json"));
const xd = readJson(path.join(ROOT, "data/xauusd_daily.json"));
const mf = readJson(path.join(ROOT, "data/macro_forecast.json"));
const xi = readJson(path.join(ROOT, "data/x_indicators.json"));
const news = readJson(path.join(ROOT, "data/news.json"));
const ext = readJson(path.join(ROOT, "data/ext_signals.json"));
const xh1 = readJson(path.join(ROOT, "data/xau_h1.json"));
const dres = readJson(path.join(ROOT, "data/direction_research.json"));
const scal = readJson(path.join(ROOT, "data/scaling_research.json"));
const xres = readJson(path.join(ROOT, "data/experts_research.json"));
const bres = readJson(path.join(ROOT, "data/bot_research.json"));
const dcy = readJson(path.join(ROOT, "data/daily_cycles.json"));
const arena = readJson(path.join(ROOT, "data/arena.json"));
const vres = readJson(path.join(ROOT, "data/vn_rule_research.json"));
const tev = readJson(path.join(ROOT, "data/task_evolution.json"));
const swd = readJson(path.join(ROOT, "data/swing_daily.json"));
const hxr = readJson(path.join(ROOT, "data/harness_rubrics.json"));
const hxm = readJson(path.join(ROOT, "data/harness/meta.json"));
const xau = readJson(path.join(ROOT, "data/xauusd_backtest.json"));
const bots = readJson(path.join(REPO, "channels/xauusd/reference/bots.json"));
const seller = (xau && xau.seller_reference) || readJson(path.join(REPO, "channels/xauusd/reference/seller_backtest_2026.json"));
const EXPORT = "Chạy <code>python scripts/export_web_data.py</code> rồi dựng lại web.";

function newsItem(n, opt = {}) {
  const u = safeUrl(n.link);
  const t = u ? `<a href="${esc(u)}" rel="noopener nofollow" target="_blank">${esc(n.title)}</a>` : esc(n.title);
  const tone = n.tone > 0 ? '<span class="pill tang">tích cực</span>' : n.tone < 0 ? '<span class="pill giam">tiêu cực</span>' : "";
  const topics = opt.topics === false ? "" : (n.topics || []).map((x) => `<span class="pill">${esc(x)}</span>`).join(" ");
  return `<li>${t}<div class="meta">${esc(n.source || "")} · ${esc((n.published_utc || "").replace("T", " ").slice(0, 16))} UTC ${topics} ${tone}</div></li>`;
}

// ---------- Thị trường: tổng quan ----------
function pageMarket() {
  if (!market || !board) return layout({ href: "/", section: "market", title: "Thị trường", desc: "", body: `<h1>Thị trường</h1>${missing("web/data/market.json, board.json", EXPORT)}` });
  const wl = glob ? [...Object.values(glob.world).flat(), ...glob.commodities, ...glob.crypto, ...glob.macro] : [];
  const tick = wl.map((r) => `<span class="ti"><b>${esc(r.key)}</b><span${qa(r.key, "p", r.last > 1000 ? 0 : 2)}>${nf(r.last, r.last > 1000 ? 0 : 2)}</span> <span${qa(r.key, r.rate ? "dr" : "d1")}>${r.rate ? `<span class="${dir(r.d1)}">${nf(r.d1, 2)}</span>` : cpct(r.d1)}</span></span>`).join("");
  const before = `<div class="ticker" aria-label="Giá thế giới"><div class="ticker-track"><span class="tset">${tick}</span><span class="tset" aria-hidden="true">${tick}</span></div></div>`;
  const vi = market.vn_index, s = vi ? vi.series : [];
  const pick = (k) => wl.find((r) => r.key === k);
  const mini = (k, label) => {
    const r = pick(k);
    if (!r) return "";
    return `<div class="card kpi"><div class="label">${esc(label)}</div><div class="value"${qa(k, "p", r.last > 1000 ? 0 : 2)}>${nf(r.last, r.last > 1000 ? 0 : 2)}</div><div class="sub"><span${qa(k, "d1")}>${cpct(r.d1)}</span> phiên · ${cpct(r.m1, 1)} 1 tháng</div>${spark(r.series.slice(-90).map((p) => p[1]), 220, 34)}</div>`;
  };
  const sec = board.sectors.map((x) => barRow(`${x.sector} (${x.members.length})`, x.d1, Math.max(...board.sectors.map((y) => Math.abs(y.d1))), x.d1 >= 0 ? "up" : "down")).join("");
  const mv = (rows) => `<table class="tbl"><thead><tr><th>Mã</th><th class="n">Giá</th><th class="n">Phiên</th><th class="n">GT (tỷ)</th><th>3 tháng</th></tr></thead><tbody>${rows.map((r) => `<tr><td><b class="${r.state}">${esc(r.symbol)}</b></td><td class="n ${r.state}">${nf(r.close)}</td><td class="n ${r.state}">${pct(r.d1)}</td><td class="n">${nf(r.value_bn, 0)}</td><td>${spark(r.spark)}</td></tr>`).join("")}</tbody></table>`;
  const rows = board.rows;
  const gainers = rows.slice().sort((a, b) => b.d1 - a.d1).slice(0, 5), losers = rows.slice().sort((a, b) => a.d1 - b.d1).slice(0, 5);
  const top = news ? (news.notable || []).slice(0, 5).map((n) => newsItem(n)).join("") : "";
  const body = `
<div class="phead"><div class="eyebrow">thị trường · phiên ${esc(board.date)}</div>
<h1>Thị trường hôm nay</h1>
<p class="lede">VN-Index, độ rộng rổ cổ phiếu theo màu bảng giá, thế giới, vàng, tiền số và tin đáng chú ý trong một trang. Biểu đồ chỉ số lấy từ TradingView; bảng số là của repo.</p>
<p class="meta">Phiên Việt Nam ${esc(board.date)} · xuất lúc ${when(market.generated_at_utc)} UTC</p></div>

<div class="grid g4">
  ${vi ? kpi("VN-Index", `<span${qa("VNINDEX", "p", 2)}>${nf(vi.last, 2)}</span>`, `<span${qa("VNINDEX", "d1")}>${cpct(vi.d1)}</span> phiên · <span${qa("VNINDEX", "date")}>${esc(vi.date)}</span>`) : kpi("VN-Index", "–", "job dữ liệu đang cập nhật")}
  <div class="card kpi"><div class="label">Độ rộng ${board.count} mã</div>${stateBar(board.states)}</div>
  ${kpi("Giá trị giao dịch", nf(board.value_today_bn, 0) + " tỷ", `TB 20 phiên ${nf(board.value20_bn, 0)} tỷ (${pct((board.value_today_bn / board.value20_bn - 1) * 100, 0)})`)}
  ${kpi("Trên SMA200", `${board.above_sma200}/${board.count}`, `trên SMA50: ${board.above_sma50}/${board.count} mã`)}
</div>
<div class="grid g2" style="margin-top:16px">
  ${vnIndexCard(s.length ? lineChart([{ name: "VN-Index", points: s }], { area: true, height: 430 }) : `<p class="note">Biểu đồ VN-Index hiện sau lần chạy kế tiếp của job dữ liệu.</p>`)}
  ${fcTabsCard("Chỉ số và hàng hoá")}
</div>
<div style="margin-top:16px">${factorCard("VNINDEX", { evalTable: false })}</div>
<div class="grid g2" style="margin-top:16px">
  <div class="card"><h3>Ngành trong phiên</h3><table class="tbl"><tbody>${sec}</tbody></table><p class="meta">Bình quân theo giá trị giao dịch 20 phiên. Chi tiết ở mục <a href="${link("/co-phieu-vn")}">Cổ phiếu VN</a>.</p></div>
  <div class="card"><h3>Tin đáng chú ý</h3>${top ? `<ul class="news">${top}</ul><p class="meta"><a href="${link("/tin-tuc")}">Xem tất cả tin</a></p>` : missing("web/data/news.json", "Chạy job tin tức.")}</div>
</div>
<div class="grid g2" style="margin-top:16px"><div class="card"><h3>Tăng mạnh</h3>${mv(gainers)}</div><div class="card"><h3>Giảm mạnh</h3>${mv(losers)}</div></div>

<h2>Thế giới, vàng, tiền số</h2>
<div class="grid g4">${mini("SPY", "S&P 500 (SPY)")}${mini("VIX", "VIX")}${mini("GLD", "Vàng (GLD)")}${mini("BTC", "Bitcoin")}</div>
<div class="grid g4" style="margin-top:16px">${mini("QQQ", "Nasdaq-100 (QQQ)")}${mini("EEM", "Mới nổi (EEM)")}${mini("SLV", "Bạc (SLV)")}${mini("USDVND", "USD/VND")}</div>
`;
  return layout({ href: "/", section: "market", title: "Thị trường", desc: "Tổng quan thị trường Việt Nam, thế giới, vàng và tiền số", body, before });
}

// ---------- Thị trường: cổ phiếu VN ----------
function pageVNBoard() {
  if (!board) return layout({ href: "/co-phieu-vn", section: "market", title: "Cổ phiếu VN", desc: "", body: `<h1>Cổ phiếu Việt Nam</h1>${missing("web/data/board.json", EXPORT)}` });
  const r52 = (r) => {
    const w = ((r.close - r.low_52w) / ((r.high_52w - r.low_52w) || 1)) * 100;
    return `<div class="range52" title="Thấp ${nf(r.low_52w)} · cao ${nf(r.high_52w)}"><i style="left:${Math.max(0, Math.min(100, w)).toFixed(0)}%"></i></div>`;
  };
  const p = (v, r) => `<td class="n ${vnCls(v, r.ref, r.ceiling, r.floor)}">${nf(v)}</td>`;
  const rows = board.rows.map((r) => `<tr data-sector="${esc(r.sector)}"><td><b class="${r.state}">${esc(r.symbol)}</b><div class="meta">${esc(r.sector)}</div></td><td class="n tran">${nf(r.ceiling)}</td><td class="n san">${nf(r.floor)}</td><td class="n tc">${nf(r.ref)}</td>${p(r.open, r)}${p(r.high, r)}${p(r.low, r)}<td class="n hl ${r.state}">${nf(r.close)}</td><td class="n ${r.state}">${r.chg > 0 ? "+" : ""}${nf(r.chg)}</td><td class="n ${r.state}">${pct(r.d1)}</td><td class="n">${nf(r.volume)}</td><td class="n">${nf(r.value_bn, 1)}</td><td class="n${(r.vol_ratio || 0) >= 1.5 ? " tang" : ""}">${nf(r.vol_ratio, 2)}</td><td class="n${r.rsi14 < 30 ? " san" : r.rsi14 > 70 ? " tran" : ""}">${nf(r.rsi14, 0)}</td><td class="n">${cpct(r.w1, 1)}</td><td class="n">${cpct(r.m1, 1)}</td><td class="n">${cpct(r.ytd, 1)}</td><td>${r52(r)}</td><td class="n">${r.above_sma200 ? '<span class="tang">trên</span>' : '<span class="giam">dưới</span>'}</td></tr>`).join("");
  const sectorOpts = board.sectors.map((x) => `<button type="button" class="chip" data-filter="${esc(x.sector)}">${esc(x.sector)}</button>`).join("");
  const maxS = Math.max(...board.sectors.map((x) => Math.abs(x.m1)));
  const secTbl = `<table class="tbl"><thead><tr><th>Ngành</th><th class="n">Phiên</th><th class="n">1 tuần</th><th class="n">1 tháng</th><th class="n">Từ đầu năm</th><th class="n">Tăng/giảm</th><th class="n">GT20 (tỷ)</th><th>1 tháng</th></tr></thead><tbody>${board.sectors.map((x) => `<tr><td><b>${esc(x.sector)}</b><div class="meta">${esc(x.members.join(" "))}</div></td><td class="n">${cpct(x.d1)}</td><td class="n">${cpct(x.w1)}</td><td class="n">${cpct(x.m1)}</td><td class="n">${cpct(x.ytd, 1)}</td><td class="n"><span class="tang">${x.up}</span>/<span class="giam">${x.down}</span></td><td class="n">${nf(x.value20_bn, 0)}</td><td style="width:18%"><div class="bar"><i style="width:${((Math.abs(x.m1) / (maxS || 1)) * 100).toFixed(0)}%;background:var(--${x.m1 >= 0 ? "up" : "down"})"></i></div></td></tr>`).join("")}</tbody></table>`;
  const heat = board.sectors.map((x) => `<div class="hgroup"><div class="hname">${esc(x.sector)}</div><div class="heat">${board.rows.filter((r) => r.sector === x.sector).map((r) => `<div class="tile bg-${r.state}" style="--a:${(Math.min(Math.abs(r.d1) / 7, 1) * 0.6 + 0.18).toFixed(2)}"><b>${esc(r.symbol)}</b>${nf(r.close)}<br>${pct(r.d1)}</div>`).join("")}</div></div>`).join("");
  const rb = board.rsi_bins, rbt = Object.values(rb).reduce((a, b) => a + b, 0) || 1;
  const small = (list, f) => (list.length ? `<table class="tbl"><tbody>${list.map((r) => `<tr><td><b class="${r.state}">${esc(r.symbol)}</b></td><td class="n ${r.state}">${nf(r.close)}</td><td class="n">${f(r)}</td></tr>`).join("")}</tbody></table>` : '<p class="dim">Không có mã nào.</p>');
  const es = (vn && vn.event_study) || [];
  const esTbl = es.length ? `<div class="scroll"><table class="tbl"><thead><tr><th>Điều kiện cuối phiên</th><th class="n">Số lần</th><th class="n">TB 5 phiên</th><th class="n">Tỉ lệ tăng 5p</th><th class="n">TB 20 phiên</th><th class="n">Tỉ lệ tăng 20p</th></tr></thead><tbody>${es.map((r) => `<tr><td>${esc(r.condition)}</td><td class="n">${nf(r.events)}</td><td class="n">${cpct(r.avg_5d_pct)}</td><td class="n">${nf(r.win_5d_pct, 1)}%</td><td class="n">${cpct(r.avg_20d_pct)}</td><td class="n">${nf(r.win_20d_pct, 1)}%</td></tr>`).join("")}</tbody></table></div>` : "";
  const body = `
<div class="dash">
<aside class="side">
  <a href="#bang-gia">Bảng giá</a><a href="#nganh">Ngành</a><a href="#ban-do">Bản đồ nhiệt</a><a href="#tin-hieu">Tín hiệu kỹ thuật</a><a href="#luat-san">Luật sàn</a><a href="#luat-du-lieu">Luật rút ra từ dữ liệu</a>
</aside>
<div>
<h1>Cổ phiếu Việt Nam</h1>
<p class="lede">Bảng giá ${board.count} mã vốn hoá lớn trong rổ của repo, tô màu như bảng điện: tím là trần, xanh là tăng, vàng là tham chiếu, đỏ là giảm, xanh lơ là sàn.</p>
<p class="meta">Phiên ${esc(board.date)} · ${esc(board.note)}</p>
<div class="grid g3" style="margin-top:12px">
  <div class="card kpi"><div class="label">Độ rộng</div>${stateBar(board.states)}</div>
  ${kpi("Giá trị giao dịch", nf(board.value_today_bn, 0) + " tỷ", `TB 20 phiên ${nf(board.value20_bn, 0)} tỷ`)}
  <div class="card kpi"><div class="label">Phân bố RSI14</div><div class="bar big"><i class="bg-san" style="width:${(rb["<30"] / rbt) * 100}%"></i><i class="bg-giam" style="width:${(rb["30-50"] / rbt) * 100}%"></i><i class="bg-tang" style="width:${(rb["50-70"] / rbt) * 100}%"></i><i class="bg-tran" style="width:${(rb[">70"] / rbt) * 100}%"></i></div><div class="states"><span class="san"><b>${rb["<30"]}</b> &lt;30</span><span class="giam"><b>${rb["30-50"]}</b> 30–50</span><span class="tang"><b>${rb["50-70"]}</b> 50–70</span><span class="tran"><b>${rb[">70"]}</b> &gt;70</span></div></div>
</div>

<h2 id="bang-gia">Bảng giá</h2>
<div class="chips"><button type="button" class="chip active" data-filter="">Tất cả</button>${sectorOpts}</div>
<div class="card scroll board"><table class="tbl" id="board"><thead><tr><th>Mã</th><th class="n">Trần</th><th class="n">Sàn</th><th class="n">TC</th><th class="n">Mở</th><th class="n">Cao</th><th class="n">Thấp</th><th class="n">Khớp</th><th class="n">+/−</th><th class="n">%</th><th class="n">KL</th><th class="n">GT (tỷ)</th><th class="n">KL/TB20</th><th class="n">RSI14</th><th class="n">1 tuần</th><th class="n">1 tháng</th><th class="n">Từ đầu năm</th><th>Vị trí 52 tuần</th><th class="n">SMA200</th></tr></thead><tbody>${rows}</tbody></table></div>
<p class="meta">Giá đồng/cổ phiếu, dữ liệu cuối phiên (không phải giá chạy trong phiên). Trần, sàn tính theo biên độ HOSE ±7% từ giá tham chiếu và làm tròn theo bước giá. KL/TB20 là khối lượng phiên so với trung bình 20 phiên trước.</p>

<h2 id="nganh">Ngành</h2>
<div class="card scroll">${secTbl}</div>

<h2 id="ban-do">Bản đồ nhiệt theo ngành</h2>
<div class="card">${heat}</div>

<h2 id="tin-hieu">Tín hiệu kỹ thuật</h2>
<div class="grid g3">
  <div class="card"><h3>Khối lượng đột biến</h3>${small(board.volume_spikes, (r) => `${nf(r.vol_ratio, 1)} lần TB20`)}</div>
  <div class="card"><h3>Gần đỉnh 52 tuần</h3>${small(board.near_high, (r) => cpct(r.from_high_pct, 1) + " từ đỉnh")}</div>
  <div class="card"><h3>RSI14 dưới 35</h3>${small(board.rows.filter((r) => r.rsi14 < 35).sort((a, b) => a.rsi14 - b.rsi14), (r) => "RSI " + nf(r.rsi14, 0))}</div>
</div>

<h2 id="luat-san">Luật sàn Việt Nam cần nhớ</h2>
<div class="grid g3">
  <div class="card"><h3>Biên độ và bước giá</h3><p>HOSE ±7%, HNX ±10%, UPCoM ±15% mỗi phiên. Bước giá HOSE: 10 đồng dưới 10.000, 50 đồng từ 10.000 tới dưới 50.000, 100 đồng từ 50.000.</p></div>
  <div class="card"><h3>Lô và lô lẻ</h3><p>Lô chẵn 100 cổ phiếu. Lô lẻ 1–99 cổ phiếu, khớp ở bảng riêng, thanh khoản mỏng và giá thường kém hơn vài bước giá.</p></div>
  <div class="card"><h3>Thanh toán và chi phí</h3><p>T+2,5: mua hôm nay thì sớm nhất chiều T+2 mới bán được. Không bán khống. Thuế bán 0,1%, phí môi giới thường 0–0,15% mỗi chiều.</p></div>
</div>

<h2 id="luat-du-lieu">Luật rút ra từ dữ liệu</h2>
<p class="dim">Lợi nhuận từ giá mở cửa phiên kế tiếp sau mỗi điều kiện, trên rổ từ 2021, chưa trừ phí. So với dòng “Mọi phiên” để biết điều kiện có hơn ngẫu nhiên không.</p>
<div class="card">${esTbl}</div>
<ul class="tight">
  <li>RSI2 dưới 10 chỉ có lợi thế khi giá còn trên SMA200: +0,63% sau 5 phiên so với −0,11% khi dưới SMA200. Lọc xu hướng quan trọng hơn bản thân RSI.</li>
  <li>RSI14 dưới 30 tăng tỉ lệ thắng 20 phiên lên 59%, nhưng sau 5 phiên gần như không hơn ngẫu nhiên. Đây là tín hiệu cho kỳ nắm giữ vài tuần.</li>
  <li>Phiên đóng cửa giảm sàn thường hồi trong 20 phiên tiếp theo (trung bình +6%), nhưng mẫu nhỏ và có thiên lệch sống sót vì rổ là các mã lớn còn tồn tại.</li>
  <li>Một vòng mua bán lô lẻ tốn khoảng 1%, lớn hơn lợi thế 5 phiên của mọi điều kiện ở trên, nên với vốn nhỏ ít lệnh mà giữ lâu tốt hơn lướt nhiều.</li>
</ul>
</div></div>`;
  return layout({ href: "/co-phieu-vn", section: "market", title: "Cổ phiếu VN", desc: "Bảng giá màu trần tăng giảm sàn, ngành, bản đồ nhiệt và tín hiệu RSI", body });
}

// ---------- Thị trường: thế giới ----------
function pageWorld() {
  if (!glob) return layout({ href: "/the-gioi", section: "market", title: "Thế giới", desc: "", body: `<h1>Thế giới</h1>${missing("web/data/global.json", EXPORT)}` });
  const W = glob.world, all = Object.values(W).flat(), f = (k) => (all.find((r) => r.key === k) || {}).series;
  const groups = Object.entries(W).map(([g, rows]) => `<h2>${esc(g)}</h2><div class="card">${perfTable(rows)}</div>`).join("");
  const body = `
<h1>Thế giới</h1>
<p class="lede">Biểu đồ chỉ số thật lấy từ TradingView. Các bảng bên dưới dùng quỹ ETF thay cho chỉ số (SPY ~ S&amp;P 500, QQQ ~ Nasdaq-100, URTH ~ MSCI World, EEM ~ thị trường mới nổi) vì web tự tính các con số đó.</p>
${tvCard("Chỉ số thế giới", [["S&P 500", "FOREXCOM:SPXUSD"], ["Nasdaq 100", "FOREXCOM:NSXUSD"], ["Dow Jones", "FOREXCOM:DJI"], ["VIX", "TVC:VIX"], ["Nikkei 225", "INDEX:NKY"], ["DAX", "INDEX:DEU40"]],
  `<div class="grid g2"><div>${lineChart(rebased([["SPY", f("SPY"), "c1"], ["QQQ", f("QQQ"), "c2"], ["EEM", f("EEM"), "c3"], ["URTH", f("URTH"), "c4"]]), { fmt: (v) => nf(v, 0) })}</div><div>${lineChart([{ name: "VIX", points: f("VIX") || [], cls: "c5" }], { fmt: (v) => nf(v, 0) })}</div></div>`,
  "VIX trên 30 thường là giai đoạn hoảng loạn; dưới 15 là thị trường yên.")}
${groups}`;
  return layout({ href: "/the-gioi", section: "market", title: "Thế giới", desc: "Chỉ số, cổ phiếu lớn và VIX", body });
}

// ---------- Thị trường: hàng hoá và tiền số ----------
function pageCommod() {
  if (!glob) return layout({ href: "/hang-hoa", section: "market", title: "Hàng hoá và tiền số", desc: "", body: `<h1>Hàng hoá và tiền số</h1>${missing("web/data/global.json", EXPORT)}` });
  const gs = glob.gold_silver, c = glob.commodities, k = glob.crypto, g = (list, key) => (list.find((r) => r.key === key) || {}).series;
  const want = ["GOLD_FUT", "OIL", "COPPER"].filter((x) => !c.some((r) => r.key === x));
  const body = `
<h1>Hàng hoá và tiền số</h1>
<p class="lede">Vàng, bạc, các hàng hoá khác khi có dữ liệu, tỉ lệ vàng/bạc và tiền số lớn.</p>
<h2>Kim loại và hàng hoá</h2>
<div class="card">${perfTable(c)}</div>
${want.length ? `<p class="note">Dầu WTI, đồng và vàng tương lai sẽ có sau lần chạy đầu của job dữ liệu vĩ mô trong GitHub Actions (máy dựng web không tải được các nguồn này).</p>` : ""}
<div style="margin-top:16px">${tvCard("Hàng hoá", [["Vàng XAUUSD", "OANDA:XAUUSD"], ["Bạc XAGUSD", "OANDA:XAGUSD"], ["Dầu WTI", "TVC:USOIL"], ["Dầu Brent", "TVC:UKOIL"]], lineChart(rebased([["Vàng (GLD)", g(c, "GLD"), "c3"], ["Bạc (SLV)", g(c, "SLV"), "c4"]]), { fmt: (v) => nf(v, 0) }))}</div>
<div style="margin-top:16px">
  <div class="card"><h3>Tỉ lệ vàng/bạc (web tự tính)</h3>${gs ? `${lineChart([{ name: "GLD/SLV", points: gs.series, cls: "c1" }], { fmt: (v) => nf(v, 1) })}<p class="meta">Hiện ${nf(gs.last, 2)}, trung bình 3 năm ${nf(gs.avg_3y, 2)}. ${esc(gs.note)}</p>` : '<p class="dim">Chưa có.</p>'}</div>
</div>
<h2>Tiền số</h2>
<div class="card">${perfTable(k)}</div>
<div style="margin-top:16px">${tvCard("Tiền số", [["Bitcoin", "BITSTAMP:BTCUSD"], ["Ethereum", "BITSTAMP:ETHUSD"], ["Solana", "COINBASE:SOLUSD"]], lineChart(rebased([["BTC", g(k, "BTC"), "c1"], ["ETH", g(k, "ETH"), "c2"], ["SOL", g(k, "SOL"), "c5"]], 365), { fmt: (v) => nf(v, 0) }))}</div>`;
  return layout({ href: "/hang-hoa", section: "market", title: "Hàng hoá và tiền số", desc: "Vàng, bạc, hàng hoá, tỉ lệ vàng bạc, tiền số", body });
}

// ---------- Thị trường: vĩ mô ----------
function pageMacro() {
  if (!glob) return layout({ href: "/vi-mo", section: "market", title: "Vĩ mô và tỷ giá", desc: "", body: `<h1>Vĩ mô và tỷ giá</h1>${missing("web/data/global.json", EXPORT)}` });
  const C = glob.corr;
  const cell = (v) => (v == null ? '<td class="n dim">–</td>' : `<td class="n" style="background:${v >= 0 ? `rgba(34,197,94,${(Math.abs(v) * 0.55).toFixed(2)})` : `rgba(239,68,68,${(Math.abs(v) * 0.55).toFixed(2)})`}">${nf(v, 2)}</td>`);
  const mat = `<table class="tbl corr"><thead><tr><th></th>${C.keys.map((x) => `<th class="n">${esc(x)}</th>`).join("")}</tr></thead><tbody>${C.matrix.map((row, i) => `<tr><th>${esc(C.keys[i])}</th>${row.map(cell).join("")}</tr>`).join("")}</tbody></table>`;
  const usd = glob.macro.find((r) => r.key === "USDVND");
  const have = new Set(glob.macro_available || []);
  const planned = [["DXY", "Chỉ số USD"], ["US10Y", "Lợi suất Mỹ 10 năm"], ["REAL10Y", "Lợi suất thực 10 năm"], ["BREAKEVEN", "Lạm phát kỳ vọng 10 năm"], ["FEDFUNDS", "Lãi suất Fed"], ["EURUSD", "EUR/USD"]].filter(([k]) => !have.has(k));
  const body = `
<h1>Vĩ mô và tỷ giá</h1>
<p class="lede">Những biến số vĩ mô ảnh hưởng tới cả chứng khoán và vàng: USD, lãi suất, lạm phát kỳ vọng, tỷ giá USD/VND, và tương quan giữa các tài sản.</p>
<h2>Bảng vĩ mô</h2>
<div class="card">${perfTable(glob.macro, { peak: false })}</div>
${planned.length ? `<p class="note">Chưa có: ${planned.map(([k, n]) => `${esc(n)} (${k})`).join(", ")}. Job <code>python -m trading_channels.market.macro</code> trong GitHub Actions tải các chuỗi này từ Yahoo Finance và FRED rồi trang tự hiện.</p>` : ""}
<div style="margin-top:16px">${tvCard("Tỷ giá và lãi suất", [["USD/VND", "FX_IDC:USDVND"], ["Chỉ số USD", "TVC:DXY"], ["Lợi suất Mỹ 10 năm", "TVC:US10Y"], ["EUR/USD", "FX_IDC:EURUSD"]], usd ? lineChart([{ name: "USD/VND", points: usd.series, cls: "c3" }], { area: true, fmt: (v) => nf(v, 0) }) : "", "USD/VND tăng làm giá vàng và hàng nhập khẩu quy ra đồng tăng theo, và thường đi cùng áp lực rút vốn ngoại khỏi chứng khoán Việt Nam.")}</div>
<p class="note">Dự báo 4 tháng cho VN-Index, vàng, USD/VND, S&amp;P 500, VIX và Bitcoin, kèm kiểm chứng với thực tế: <a href="${link("/du-bao-vi-mo")}">Dự báo vĩ mô 4 tháng</a>.</p>
<h2>Tương quan giữa các tài sản</h2>
<div class="card scroll">${mat}<p class="meta">${esc(C.note)}</p></div>`;
  return layout({ href: "/vi-mo", section: "market", title: "Vĩ mô và tỷ giá", desc: "USD, lãi suất, lạm phát kỳ vọng, USD/VND, tương quan", body });
}

// ---------- Dự báo vĩ mô 4 tháng ----------
// Gọn dữ liệu để nhúng vào trang. Dải dự báo lưu dạng số nguyên so với giá lúc phát hành:
// phần vạn (giá, VIX) hoặc phần trăm điểm (lãi suất); trang tự giải mã và tự tính lệch, trong vùng hay không.
const sig = (v) => (v == null || !isFinite(v) ? null : Number(Number(v).toPrecision(5)));
function slimForecast(m) {
  const enc = (kind, last) => (q) => Math.round(kind === "rate" ? (q - last) * 100 : (q / last - 1) * 10000);
  const pack = (kind, fc) => {
    const e = enc(kind, fc.last), b = fc.best;
    return {
      issued: fc.issued, last: fc.last, end: fc.path[fc.path.length - 1][0], path: fc.path.map((r) => r.slice(1).map(e)),
      best: b ? { name: b.name, n: b.n, err: b.err[b.model], path: b.path.map(e) } : null,
    };
  };
  return {
    h: m.horizon_trading_days,
    series: m.series.map((s) => ({
      key: s.key, name: s.name, kind: s.kind, unit: s.unit,
      hist: s.history.map((p) => [p[0], sig(p[1])]),
      latest: Object.assign(pack(s.kind, s.latest), { prob_up: s.latest.prob_up, note: s.latest.note, factor: s.latest.factor && Array.isArray(s.latest.factor.path) ? s.latest.factor.path.map(enc(s.kind, s.latest.last)) : null }),
      vint: s.vintages.map((v) => Object.assign(pack(s.kind, v), { origin: v.origin, done: !!v.check.done, act: (v.check.actual || []).map((a) => [a.date, sig(a.actual)]) })),
    })),
  };
}

function pageForecast() {
  const T = "Dự báo vĩ mô 4 tháng";
  if (!mf) return layout({ href: "/du-bao-vi-mo", section: "market", title: T, desc: "", body: `<h1>${T}</h1>${missing("web/data/macro_forecast.json", EXPORT)}` });
  const S = mf.series;
  const dg = (s) => (Math.abs(s.latest.last) >= 1000 ? 0 : Math.abs(s.latest.last) >= 100 ? 1 : 2);
  const endChg = (s, v) => (s.kind === "rate" ? `${nf(v - s.latest.last, 2)} điểm %` : cpct((v / s.latest.last - 1) * 100, 1));
  const sum = S.map((s) => {
    const e = s.latest.path[s.latest.path.length - 1], d = dg(s);
    const red = s.latest.best ? s.latest.best.path[s.latest.best.path.length - 1] : e[3];
    return `<tr><td>${esc(s.name)}</td><td class="n">${nf(s.latest.last, d)}</td><td class="n giam">${nf(red, d)}</td><td class="n">${nf(e[3], d)}</td><td class="n">${endChg(s, red)}</td><td class="n">${nf(e[1], d)} – ${nf(e[5], d)}</td><td class="n">${s.latest.prob_up == null ? "–" : nf(s.latest.prob_up * 100, 0) + "%"}</td></tr>`;
  }).join("");
  const p0 = (x) => (x == null ? "–" : nf(x * 100, 0) + "%");
  const score = S.map((s) => {
    const c = s.score || {};
    if (!c.n) return `<tr><td>${esc(s.name)}</td><td class="n" colspan="6">chưa có bản nào đủ 4 tháng</td></tr>`;
    const unit = s.kind === "rate" ? " điểm" : "%";
    const v = (x) => (x == null ? "–" : `<span class="${x < c.mae_naive ? "up" : "down"}">${nf(x, 1)}${unit}</span>`);
    return `<tr><td>${esc(s.name)}</td><td class="n">${c.n}</td><td class="n">${p0(c.cover80_end)}</td><td class="n">${p0(c.cover50_end)}</td><td class="n">${v(c.mae_best)} / ${v(c.mae)} / ${nf(c.mae_naive, 1)}${unit}</td><td class="n">${p0(c.dir_hit)}</td><td class="n">${nf(s.latest.calib, 2)}</td></tr>`;
  }).join("");
  const data = JSON.stringify(slimForecast(mf)).replace(/</g, "\\u003c");
  const body = `
<h1>${T}</h1>
<p class="lede">Mỗi tháng engine phát hành một bản dự báo cho 84 phiên tới (khoảng 4 tháng), chỉ dùng dữ liệu có tới ngày phát hành. Đường đỏ là dự báo điểm của mô hình có sai số thấp nhất ở các bản trước. Sau đó đường giá thực tế chạy dần trên dải dự báo để thấy bản đó đúng hay lệch bao nhiêu.</p>
${mf.vnindex_available ? "" : `<p class="note warn">VN-Index chưa có trong dữ liệu nên trang tạm chưa dự báo VN-Index. Job dữ liệu trong GitHub Actions tải VN-Index chính thức của HOSE; sau lần chạy đầu, VN-Index sẽ là chuỗi đầu tiên ở đây.</p>`}
<p class="meta">Cập nhật ${when(mf.generated_at_utc)} UTC · ${S.length} chuỗi</p>
<div class="chips" id="fc-chips" role="group" aria-label="Chọn chuỗi">${S.map((s, i) => `<button type="button" class="chip${i ? "" : " active"}" data-key="${esc(s.key)}">${esc(s.name)}</button>`).join("")}</div>

<h2>Dự báo 4 tháng tới</h2>
<div class="card"><svg class="chart fc" id="fc-now" viewBox="0 0 760 300" role="img" aria-label="Dải dự báo 4 tháng tới"></svg>
<div class="legend"><span><i></i>Giá đã qua</span><span><i class="c5"></i>Đường đỏ: dự báo tốt nhất</span><span><i class="fac"></i>Đường yếu tố</span><span><i class="d"></i>Trung vị dự báo</span><span><i class="fan50"></i>Vùng 50%</span><span><i class="fan80"></i>Vùng 80%</span></div>
<p id="fc-now-info" class="fcinfo"></p></div>

<h2>Thực tế chạy dần trên bản dự báo cũ</h2>
<div class="card">
<div class="fcctl"><select id="fc-vintage" aria-label="Chọn bản dự báo"></select><button type="button" class="iconbtn" id="fc-play">Chạy</button><input type="range" id="fc-step" min="0" max="84" value="0" aria-label="Phiên"><select id="fc-speed" aria-label="Tốc độ"><option value="160">Chậm</option><option value="70" selected>Vừa</option><option value="25">Nhanh</option></select></div>
<svg class="chart fc" id="fc-run" viewBox="0 0 760 300" role="img" aria-label="Thực tế so với dự báo"></svg>
<div class="legend"><span><i></i>Giá trước ngày phát hành</span><span><i class="c4"></i>Thực tế sau phát hành</span><span><i class="c5"></i>Đường đỏ</span><span><i class="d"></i>Trung vị dự báo</span><span><i class="fan80"></i>Vùng 80%</span></div>
<p id="fc-readout" class="fcinfo" aria-live="polite"></p>
<p class="meta">Chấm ở đầu đường thực tế: <span class="tang">xanh</span> là trong vùng 50%, <span class="tc">vàng</span> là trong vùng 80%, <span class="giam">đỏ</span> là ngoài vùng 80%.</p>
</div>

<h2>Yếu tố đang kéo đường dự báo</h2>
${["VNINDEX", "XAUUSD"].map((k) => factorCard(k)).join("")}

${guardCard()}
${expertsCard()}

<h2>Tóm tắt bản dự báo mới nhất</h2>
<div class="card scroll"><table class="tbl"><thead><tr><th>Chuỗi</th><th class="n">Hiện tại</th><th class="n">Đường đỏ sau 4 tháng</th><th class="n">Trung vị</th><th class="n">Thay đổi theo đường đỏ</th><th class="n">Vùng 80%</th><th class="n">Xác suất tăng</th></tr></thead><tbody>${sum}</tbody></table></div>

<h2>Chấm điểm các bản đã đủ 4 tháng</h2>
<div class="card scroll"><table class="tbl"><thead><tr><th>Chuỗi</th><th class="n">Số bản</th><th class="n">Cuối kỳ trong vùng 80%</th><th class="n">Trong vùng 50%</th><th class="n">Sai số cuối kỳ: đường đỏ / trung vị / giữ nguyên giá</th><th class="n">Đúng hướng</th><th class="n">Hệ số nới dải</th></tr></thead><tbody>${score}</tbody></table>
<p class="meta">Vùng 80% đúng chuẩn thì khoảng 80% số bản có giá cuối kỳ nằm trong. Sai số cuối kỳ là độ lệch bình quân giữa dự báo và giá thực tế sau 4 tháng; số màu xanh là thấp hơn cách “giữ nguyên giá hôm phát hành”. Hệ số nới dải là mức engine tự nới rộng dải sau khi so với các bản trước đó.</p></div>

<h2>Cách engine dự báo</h2>
<div class="card"><ul>
<li>Giá (chỉ số, vàng, tỷ giá, cổ phiếu, Bitcoin): đi ngẫu nhiên theo log với xu hướng bằng một nửa mức tăng bình quân 5 năm. Độ rộng dải lấy từ phân phối thay đổi 1 đến 84 phiên trong 5 năm, co giãn theo biến động gần đây.</li>
<li>Lãi suất: cộng dồn thay đổi, không giả định xu hướng. VIX: quay dần về mức trung bình 5 năm. Bitcoin giao dịch cả cuối tuần nên tính 122 ngày lịch thay cho 84 phiên.</li>
<li>Đường đỏ: mỗi lần phát hành, engine so 6 mô hình (giữ nguyên giá, trung vị của dải, động lượng 6 tháng, quay về SMA200, mô hình yếu tố, và trung bình đều của 5 mô hình đó) trên tối đa 24 bản gần nhất đã đủ 4 tháng, rồi lấy mô hình có sai số bình quân thấp nhất. Mô hình được chọn có thể đổi theo thời gian và không phải lúc nào cũng thắng.</li>
<li>Từ 18/12/2026, mô hình được chọn phải qua thêm cổng kiểm định khoá ở trên; chưa qua thì đường đỏ là trung vị của dải.</li>
<li>Mô hình yếu tố (VN-Index và vàng): trung bình đều của một công thức tuyến tính và một mô hình AI gradient boosting, cả hai dự báo lợi nhuận sau 5 đến 84 phiên từ RSI và kỹ thuật, lãi suất Mỹ, đô la và tỷ giá, dầu đồng vàng, rủi ro thế giới (VIX, S&amp;P 500, cổ phiếu mới nổi) và Bitcoin. Riêng vàng có thêm chủ đề yếu tố riêng: bạc, quỹ thợ mỏ GDX, tỷ lệ vàng/bạc và vàng/đồng so với trung bình 1 năm, lãi suất thực so với trung bình 1 năm, và RSI 14 tuần. Yếu tố của thị trường khác lấy số của phiên trước để không nhìn trước. Mô hình học lại mỗi ngày giao dịch trong job dữ liệu, phiên càng mới trọng số càng cao (nửa đời 2 năm). Đóng góp của từng chủ đề là hệ số nhân giá trị chuẩn hoá hôm nay.</li>
<li>Tin tức chưa có lịch sử miễn phí đủ dài để học, nên từ 17/12/2026 web ghi điểm tin theo từng chủ đề mỗi ngày. Khi đủ khoảng một năm, tin tức sẽ được thử như một chủ đề nữa và chỉ giữ lại nếu kiểm chứng tốt hơn.</li>
<li>Hiệu chỉnh: nếu các bản trước có quá ít lần giá cuối kỳ nằm trong vùng 80%, engine nới dải cho bản sau, chỉ dùng các bản đã xong trước ngày phát hành.</li>
<li>Bản “phát hành thật” được đóng băng trong <code>data/forecasts/ledger.json</code> và không tính lại. Các bản trước tháng 12/2026 là “dựng lại” theo đúng quy tắc trên bằng dữ liệu tới từng ngày phát hành.</li>
</ul></div>
<p class="note">Dự báo điểm sau 4 tháng chỉ nhỉnh hơn cách giữ nguyên giá một chút ở phần lớn chuỗi, kể cả đường đỏ; phần đáng tin nhất của engine là dải rủi ro đã kiểm chứng. Vàng dùng quỹ GLD cho tới khi job GitHub Actions tải được XAUUSD ngày.</p>
<script type="application/json" id="fc-data">${data}</script>
<script src="${asset("forecast.js")}" defer></script>`;
  return layout({ href: "/du-bao-vi-mo", section: "market", title: T, desc: "Dự báo 4 tháng cho VN-Index, vàng, tỷ giá, S&P 500, VIX, Bitcoin và kiểm chứng với thực tế", body });
}

// ---------- Tin tức ----------
function pageNews() {
  if (!news) return layout({ href: "/tin-tuc", section: "news", title: "Tin tức", desc: "", body: `<h1>Tin tức</h1>${missing("web/data/news.json", "Chạy <code>python -m trading_channels.market.news</code>.")}` });
  const topics = Object.entries(news.by_topic || {}).filter(([, v]) => v.length);
  const body = `
<h1>Tin tức đáng chú ý</h1>
<p class="lede">Tin từ các nguồn RSS (VnExpress, CafeF, Google News, Yahoo Finance), xếp theo mức quan trọng: chủ đề ảnh hưởng tới giá (Fed, lạm phát, vàng, VN-Index, địa chính trị) và độ mới.</p>
<p class="meta">${nf(news.count)} tin · cập nhật ${when(news.generated_at_utc)} UTC${news.fallback ? " · đang dùng tiêu đề pipeline v8.2 của repo, job tin tức sẽ thay bằng tin mới mỗi ngày" : ""}</p>
<h2>Nổi bật</h2>
<div class="card"><ol class="news big">${(news.notable || []).map((n) => newsItem(n)).join("")}</ol></div>
<h2>Theo chủ đề</h2>
<div class="grid g2">${topics.map(([t, v]) => `<div class="card"><h3>${esc(t)} <span class="dim">(${v.length})</span></h3><ul class="news">${v.slice(0, 8).map((n) => newsItem(n, { topics: false })).join("")}</ul></div>`).join("")}</div>
<h2>LLM chấm tin (nhật ký, chưa dùng cho lệnh)</h2>
<div class="card" id="llmnews"><p>Mỗi 3 giờ, mô hình gpt-oss-120b trên Cloudflare Workers AI đọc các tiêu đề mới và chấm ảnh hưởng 24 giờ tới vàng và chứng khoán VN từ -2 (giảm rõ) tới 2 (tăng rõ), kèm mức liên quan 0..2. Chỉ dùng phần miễn phí: tự dừng khi chạm 3.000 neuron mỗi ngày.</p>
<div class="llm-sum meta">Đang tải nhật ký...</div>
<div class="scroll"><table class="tbl llm-tbl"><thead><tr><th>Tin</th><th class="n">Vàng</th><th class="n">CK VN</th><th class="n">Liên quan</th></tr></thead><tbody></tbody></table></div>
<p class="meta">Điểm này không vào quyết định mua bán nào. Cổng viết trước (22/12): sau khoảng 120 phiên, điểm vàng trung bình của ngày (trọng số theo mức liên quan) phải đoán đúng chiều vàng phiên sau nhiều hơn đoán luôn tăng và hơn điểm từ khoá, p một phía dưới 0,05, thì mới được thử làm bộ lọc. Mô hình đã đọc dữ liệu tới ngày cắt của nó nên không backtest ngược được.</p></div>
<p class="note">Tiêu đề và đường dẫn là của nguồn gốc; điểm quan trọng và nhãn tích cực, tiêu cực là ước lượng tự động theo từ khoá, chỉ để sắp xếp.</p>`;
  return layout({ href: "/tin-tuc", section: "news", title: "Tin tức", desc: "Tin đáng chú ý về vàng, chứng khoán Việt Nam, Fed và vĩ mô", body });
}

// ---------- Tin tức: chỉ báo nổi trên X ----------
const INDICATORS_TRACKED = ["RSI", "MACD", "EMA/SMA", "Fibonacci", "Bollinger Bands", "Ichimoku", "VWAP", "Stochastic", "Phân kỳ", "Hỗ trợ, kháng cự", "ADX", "ATR", "Supertrend", "Volume, OBV", "Elliott Wave", "Pivot points"];
function pageXIndicators() {
  const T = "Chỉ báo nổi trên X";
  const head = `<h1>Chỉ báo kỹ thuật nổi bật trên X</h1>
<p class="lede">Mỗi ngày đọc bài đăng trên X về vàng, chứng khoán Việt Nam và chứng khoán Mỹ, đếm chỉ báo nào được nhắc tới và được tương tác (thích, đăng lại, trả lời, trích dẫn) nhiều nhất.</p>`;
  if (!xi || !xi.available) {
    const days = xi && xi.history ? Object.keys(xi.history).length : 0;
    const body = `${head}
<div class="note warn">Chưa bật. ${esc(xi ? xi.reason : "Chưa có web/data/x_indicators.json.")}${days ? ` Đang hiện lịch sử ${days} ngày đã lưu.` : ""}</div>
<h2>Cách bật</h2>
<div class="card"><ol class="steps">
<li>Tạo app trên developer.x.com, lấy Bearer Token và nạp tiền dùng API (X tính theo từng bài đọc, khoảng 0,005 USD mỗi bài).</li>
<li>Trong repo trên GitHub: Settings, Secrets and variables, Actions, thêm secret <code>X_BEARER_TOKEN</code>.</li>
<li>Tuỳ chọn: thêm biến <code>X_MAX_POSTS</code> để giới hạn số bài mỗi ngày. Mặc định 100 bài, khoảng 0,5 USD mỗi ngày, chừng 15 USD mỗi tháng.</li>
<li>Workflow “Chỉ báo nổi bật trên X” chạy 8:30 sáng mỗi ngày và cập nhật trang này.</li>
</ol></div>
<h2>Đang theo dõi</h2>
<div class="card"><p>${INDICATORS_TRACKED.map((x) => `<span class="pill">${esc(x)}</span>`).join(" ")}</p><p class="meta">Thị trường: ${esc((xi ? xi.markets : ["Vàng", "Chứng khoán VN", "Chứng khoán Mỹ"]).join(", "))}. Chỉ đọc qua X API chính thức; điều khoản của X không cho cào trang khi không đăng nhập.</p></div>`;
    return layout({ href: "/chi-bao-x", section: "news", title: T, desc: "Chỉ báo kỹ thuật được nhắc và tương tác nhiều nhất trên X mỗi ngày", body });
  }
  const R = xi.ranking || [];
  const maxE = Math.max(1, ...R.map((r) => r.engagement));
  const hist = xi.history || {};
  const dates = Object.keys(hist).sort().slice(-30);
  const trend = (k) => spark(dates.map((d) => (hist[d][k] ? hist[d][k].engagement : 0)));
  const rows = R.map((r, i) => `<tr><td class="n">${i + 1}</td><td><b>${esc(r.indicator)}</b></td><td class="n">${nf(r.posts)}</td><td style="width:30%"><div class="bar"><i style="width:${Math.max(2, (r.engagement / maxE) * 100).toFixed(1)}%;background:var(--tang)"></i></div></td><td class="n">${nf(r.engagement)}</td><td>${esc(Object.keys(r.markets).join(", "))}</td><td>${dates.length > 1 ? trend(r.indicator) : ""}</td></tr>`).join("");
  const post = (p) => `<li><span class="meta">${p.handle ? "@" + esc(p.handle) : "ẩn danh"} · ${esc(p.market)} · ${nf(p.engagement)} tương tác</span><br>${esc(p.text)}${safeUrl(p.url) ? ` <a href="${esc(p.url)}" rel="noopener nofollow" target="_blank">Xem trên X</a>` : ""}</li>`;
  const tops = R.slice(0, 5).map((r) => `<div class="card"><h3>${esc(r.indicator)}</h3><ul class="news">${r.top_posts.map(post).join("")}</ul></div>`).join("");
  const body = `${head}
<p class="meta">Cập nhật ${when(xi.generated_at_utc)} UTC · đọc ${nf(xi.posts_read)} bài · ${dates.length} ngày lịch sử</p>
<h2>Xếp hạng hôm nay</h2>
<div class="card scroll"><table class="tbl"><thead><tr><th class="n">#</th><th>Chỉ báo</th><th class="n">Số bài</th><th>Tương tác</th><th class="n"></th><th>Thị trường</th><th>30 ngày</th></tr></thead><tbody>${rows}</tbody></table>
<p class="meta">Tương tác = thích + 2 × đăng lại + trả lời + trích dẫn. Một bài nhắc nhiều chỉ báo thì được tính cho mỗi chỉ báo.</p></div>
<h2>Bài được tương tác nhiều nhất</h2>
<div class="grid g2">${tops}</div>
<p class="note">Bài đăng là ý kiến của người viết trên X, không phải tín hiệu đã kiểm chứng. Trang chỉ đo mức độ được bàn tới; muốn biết chỉ báo nào có lợi thế thật, xem các trang backtest.</p>`;
  return layout({ href: "/chi-bao-x", section: "news", title: T, desc: "Chỉ báo kỹ thuật được nhắc và tương tác nhiều nhất trên X mỗi ngày", body });
}

// ---------- XAUUSD ----------
const xauMissing = () => missing("web/data/xauusd_daily.json", EXPORT);
const srcNote = () => (xd ? `<p class="meta">Nguồn giá: ${esc(xd.source)} · tới ${esc(xd.snapshot.date)}</p>` : "");

function pageXau() {
  if (!xd) return layout({ href: "/xauusd", section: "xau", title: "XAUUSD", desc: "", body: `<h1>XAUUSD</h1>${xauMissing()}` });
  const s = xd.snapshot, f = xd.forecast, rb = f.range_band;
  const top = xd.factors.slice(0, 4).map((x) => `<tr><td>${esc(x.name)}</td><td class="n">${cpct(x.m1, 1)}</td><td class="n">${nf(x.corr_1y, 2)}</td></tr>`).join("");
  const body = `
<h1>XAUUSD</h1>
<p class="lede">Vàng theo ngày: giá và xu hướng, các yếu tố đang kéo giá, dự báo 5 phiên có kiểm chứng, backtest ngày và EA M15, báo cáo tuần tháng, và so sánh với bot vàng nổi tiếng.</p>
${srcNote()}
${xd.symbol !== "XAUUSD" ? `<p class="note warn">Đang dùng quỹ GLD thay cho XAUUSD. Giá GLD bằng khoảng 1/10 giá vàng một ounce trừ phí quỹ, nên % thay đổi gần như trùng XAUUSD nhưng mức giá thì khác.</p>` : ""}
<div class="grid g4">
  ${kpi(xd.symbol, nf(s.last, 2), `${cpct(s.d1)} phiên · ${cpct(s.w1)} 1 tuần`)}
  ${kpi("1 tháng / từ đầu năm", `${cpct(s.m1, 1)}`, `từ đầu năm ${cpct(s.ytd, 1)} · 1 năm ${cpct(s.y1, 1)}`)}
  ${kpi("Xu hướng", esc(s.trend), `RSI14 ${nf(s.rsi14, 1)} · cách EMA200 ${pct(s.dist_ema200_pct, 1)}`)}
  ${kpi("Biến động ATR14", nf(s.atr14, 2), `${nf(s.atr14_pct, 2)}% mỗi ngày · cách đỉnh 52 tuần ${pct(s.from_high_pct, 1)}`)}
</div>
<div style="margin-top:16px">${tvCard("XAUUSD kèm RSI 14", [["XAUUSD", "OANDA:XAUUSD", ["STD;RSI"]]], "", "RSI 14 trên 70 thường là mua quá mức, dưới 30 là bán quá mức.")}</div>
<div style="margin-top:16px">${xauChartCard(lineChart([{ name: xd.symbol, points: xd.series, cls: "c3" }, { name: "EMA200", points: xd.ema200 }], { fmt: (v) => nf(v, 0), height: 430 }))}</div>
<div style="margin-top:16px">${factorCard("XAUUSD", { evalTable: false })}</div>
<div class="grid g3" style="margin-top:16px">
  <div class="card"><h3>Yếu tố đi cùng nhiều nhất</h3><table class="tbl"><thead><tr><th>Yếu tố</th><th class="n">1 tháng</th><th class="n">Tương quan 1 năm</th></tr></thead><tbody>${top}</tbody></table><p class="meta"><a href="${link("/xauusd-yeu-to")}">Tất cả yếu tố</a></p></div>
  <div class="card"><h3>Dự báo 5 phiên</h3><p>Khả năng tăng ước tính <b>${nf(f.prob_up * 100, 0)}%</b>, nhưng mô hình đúng ${nf(f.hit_rate * 100, 0)}% so với ${nf(f.base_rate * 100, 0)}% nếu luôn đoán tăng, tức chưa có lợi thế.</p><p>Vùng giá 5 phiên tới (80% số lần trong 3 năm): <b>${nf(rb.q10, 2)} – ${nf(rb.q90, 2)}</b>.</p><p class="meta"><a href="${link("/xauusd-du-bao")}">Chi tiết dự báo</a></p></div>
  <div class="card"><h3>Backtest RSI theo ngày</h3><p>Từ ${esc(xd.daily_backtest.start)}: ${cpct(xd.daily_backtest.total_pct, 1)} so với giữ vàng ${cpct(xd.daily_backtest.gold_total_pct, 1)}. Hiện ${esc(xd.daily_backtest.open_position)}.</p><p class="meta"><a href="${link("/xauusd-backtest")}">Backtest ngày và M15</a> · <a href="${link("/xauusd-bao-cao")}">Báo cáo tuần, tháng</a></p></div>
</div>

<h2>Chiến lược EA đang đánh (M15)</h2>
<div class="grid g2">
  <div class="card"><h3>Vào lệnh</h3><ol class="steps">
    <li>Chỉ đánh cùng chiều EMA200 khung H4 và H1 (giá trên cả hai thì chỉ mua).</li>
    <li>Mua khi RSI M15 xuống dưới 45 rồi cắt lên lại; bán khi RSI lên trên 55 rồi cắt xuống.</li>
    <li>Gặp phân kỳ RSI ngược chiều thì tạm dừng chiều đó 20 nến M15.</li>
    <li>Lệnh đầu đặt dừng lỗ 1 ATR H1.</li>
  </ol></div>
  <div class="card"><h3>Nhồi lệnh và thoát</h3><ol class="steps">
    <li>Mỗi khi giá đóng cửa M15 đi thuận thêm 1 ATR H1, mở thêm 1 lệnh cùng khối lượng, tối đa 6 lệnh.</li>
    <li>Sau lần nhồi thứ 2, dời dừng lỗ cả cụm về hoà vốn.</li>
    <li>Sau đó dừng lỗ bám theo giá tốt nhất, cách 3 ATR H1.</li>
    <li>Cả cụm đóng cùng lúc. Grid DCA âm có trong EA gốc nhưng mặc định tắt.</li>
  </ol></div>
</div>
<p class="note">Kiểu đánh này thua nhiều cụm nhỏ (khoảng 1/4 cụm thắng) và ăn vài cụm lớn khi vàng chạy xu hướng. Chuỗi thua 14 cụm liên tiếp là bình thường với nó.</p>`;
  return layout({ href: "/xauusd", section: "xau", title: "XAUUSD", desc: "Vàng theo ngày: xu hướng, yếu tố, dự báo, backtest", body });
}

function pageXauFactors() {
  if (!xd) return layout({ href: "/xauusd-yeu-to", section: "xau", title: "Yếu tố ảnh hưởng", desc: "", body: `<h1>Yếu tố ảnh hưởng giá vàng</h1>${xauMissing()}` });
  const rows = xd.factors.map((x) => `<tr><td><b>${esc(x.name)}</b><div class="meta">${esc(x.why)}</div></td><td>${esc(x.expect)}</td><td class="n">${x.unit === "%" ? cpct(x.w1) : nf(x.w1, 2)}</td><td class="n">${x.unit === "%" ? cpct(x.m1) : nf(x.m1, 2)}</td><td class="n">${nf(x.corr_60d, 2)}</td><td class="n"><b>${nf(x.corr_1y, 2)}</b></td><td class="n">${nf(x.corr_3y, 2)}</td><td>${spark((x.corr_roll || []).map((p) => p[1]))}</td></tr>`).join("");
  const q = xd.qualitative.map((x) => `<div class="card"><h3>${esc(x.name)}</h3><p>${esc(x.why)}</p></div>`).join("");
  const body = `
<h1>Yếu tố ảnh hưởng giá vàng</h1>
<p class="lede">Mỗi yếu tố có cơ chế tác động riêng. Bảng đo tương quan lợi nhuận ngày của vàng với từng yếu tố qua 60 ngày, 1 năm và 3 năm, và đường tương quan trượt 60 ngày trong 2 năm để thấy mối quan hệ thay đổi ra sao.</p>
${srcNote()}
<div class="card scroll"><table class="tbl"><thead><tr><th style="width:38%">Yếu tố</th><th>Chiều thường gặp</th><th class="n">1 tuần</th><th class="n">1 tháng</th><th class="n">TQ 60 ngày</th><th class="n">TQ 1 năm</th><th class="n">TQ 3 năm</th><th>TQ trượt 2 năm</th></tr></thead><tbody>${rows}</tbody></table></div>
<p class="meta">TQ là hệ số tương quan từ −1 tới 1. Lãi suất đo bằng thay đổi theo điểm %. Tương quan cho biết đi cùng nhau, không chứng minh cái này gây ra cái kia.</p>
${xd.missing_factors.length ? `<p class="note">Chưa có dữ liệu cho ${xd.missing_factors.map(esc).join(", ")}: đây là nhóm quan trọng nhất (USD và lãi suất thực). Job dữ liệu vĩ mô trong GitHub Actions sẽ tải về và bảng tự thêm các dòng này.</p>` : ""}
<h2>Yếu tố khó đo bằng giá ngày</h2>
<div class="grid g3">${q}</div>
<h2>Đọc bảng thế nào</h2>
<ul class="tight">
  <li>Tương quan 60 ngày khác xa 1 năm nghĩa là quan hệ đang đổi; đừng dựa vào một con số cố định.</li>
  <li>USD và lợi suất thực thường là lực kéo ngược chiều mạnh nhất; từ 2022, việc ngân hàng trung ương mua vàng làm quan hệ này yếu đi.</li>
  <li>Bạc đi cùng vàng gần như luôn luôn, nên bạc không cho thêm thông tin dự báo, chỉ cho biết tâm lý chung của kim loại quý.</li>
</ul>`;
  return layout({ href: "/xauusd-yeu-to", section: "xau", title: "Yếu tố ảnh hưởng", desc: "USD, lợi suất, VIX, cổ phiếu, bạc và các yếu tố tác động giá vàng", body });
}

function pageXauForecast() {
  if (!xd) return layout({ href: "/xauusd-du-bao", section: "xau", title: "Dự báo", desc: "", body: `<h1>Dự báo vàng</h1>${xauMissing()}` });
  const f = xd.forecast, rb = f.range_band;
  const span = rb.q90 - rb.q10 || 1, at = (v) => (((v - rb.q10) / span) * 100).toFixed(1);
  const body = `
<h1>Dự báo vàng ${f.horizon} phiên tới</h1>
<p class="lede">Hai cách nhìn: xác suất tăng từ một mô hình đơn giản được kiểm tra walk-forward, và vùng giá dựa trên biến động thực tế. Trang ghi rõ mô hình có hơn đoán ngẫu nhiên hay không.</p>
<p class="note">Dự báo xa hơn, 4 tháng, có đường thực tế chạy dần để kiểm chứng: <a href="${link("/du-bao-vi-mo")}">Dự báo vĩ mô 4 tháng</a>.</p>
${srcNote()}
<div class="grid g4">
  ${kpi("Khả năng tăng ước tính", nf(f.prob_up * 100, 0) + "%", `trong ${f.horizon} phiên tới`)}
  ${kpi("Tỉ lệ đúng toàn kỳ", nf(f.hit_rate * 100, 1) + "%", `${nf(f.n_eval)} lần kiểm tra`)}
  ${kpi("Tỉ lệ đúng 1 năm qua", nf(f.hit_rate_1y * 100, 1) + "%", "")}
  ${kpi("Nếu luôn đoán tăng", nf(f.base_rate * 100, 1) + "%", "mốc so sánh")}
</div>
<p class="note warn">${f.hit_rate - f.base_rate < 0.02 ? "Mô hình chưa hơn cách luôn đoán tăng một cách đáng kể, và năm qua còn kém hơn. Con số xác suất ở trên chỉ để tham khảo, không nên dùng làm tín hiệu vào lệnh." : "Mô hình hơn mốc so sánh một chút, nhưng chênh lệch nhỏ; dùng như bộ lọc phụ, không dùng một mình."}</p>

<h2>Vùng giá ${f.horizon} phiên tới</h2>
<div class="card">
  <div class="band"><i class="q" style="left:0;width:100%"></i><i class="q2" style="left:${at(rb.q25)}%;width:${(at(rb.q75) - at(rb.q25)).toFixed(1)}%"></i><b style="left:${at(rb.last)}%"></b></div>
  <div class="bandlbl"><span>${nf(rb.q10, 2)}<br><i>10%</i></span><span>${nf(rb.q25, 2)}<br><i>25%</i></span><span>${nf(rb.q50, 2)}<br><i>giữa</i></span><span>${nf(rb.q75, 2)}<br><i>75%</i></span><span>${nf(rb.q90, 2)}<br><i>90%</i></span></div>
  <p class="meta">Giá hiện tại ${nf(rb.last, 2)} (vạch trắng). Vùng đậm chứa 50% số lần, cả thanh chứa 80% số lần. Dùng để đặt dừng lỗ, chốt lời hợp lý hơn là để đoán hướng.</p>
  ${rb.vol_now_pct != null ? `<p class="meta">Dải co giãn theo biến động: biến động mỗi phiên hiện là ${nf(rb.vol_now_pct, 2)}% so với ${nf(rb.vol_3y_pct, 2)}% bình quân 3 năm${rb.events_in_window ? `, và có ${rb.events_in_window} ngày công bố lớn của Mỹ trong ${f.horizon} phiên tới nên dải rộng thêm ${nf((rb.event_mult - 1) * 100, 1)}%` : ""}. Kiểm chứng 2020–2026: dải 80% kiểu cũ (phân bố 3 năm cố định) chỉ chứa 71% số lần, dải co giãn chứa 77%.</p>` : ""}
</div>
${eventCard(rb)}
${extSummary("xau")}

<h2>Xác suất tăng theo thời gian</h2>
<div class="card">${lineChart([{ name: "Khả năng tăng", points: f.history.map((p) => [p[0], p[1] * 100]), cls: "c2" }], { fmt: (v) => nf(v, 0) + "%" })}</div>

<h2>Cách mô hình làm việc</h2>
<ul class="tight">
  <li>Hồi quy logistic có phạt L2, đầu vào: ${esc(f.features.join(", "))}.</li>
  <li>Huấn luyện lại mỗi 21 phiên chỉ trên dữ liệu đã có tại thời điểm đó (walk-forward), nên tỉ lệ đúng ở trên là tỉ lệ ngoài mẫu.</li>
  <li>Muốn mô hình mạnh hơn cần thêm USD, lợi suất thực và dòng tiền ETF; xem trang Nghiên cứu về việc thử Kronos và Chronos.</li>
</ul>`;
  return layout({ href: "/xauusd-du-bao", section: "xau", title: "Dự báo", desc: "Xác suất tăng 5 phiên có kiểm chứng và vùng giá", body });
}

function pageXauBacktest() {
  const presetName = { rsi_pk_dca: "RSI PK + DCA dương (như EA)", no_dca: "Một lệnh, không nhồi", no_filters: "Bỏ lọc EMA và phân kỳ", negative_grid: "Grid DCA âm (rủi ro cao)", ea_110: "EA 1.10: rủi ro 0,25%, tránh giờ tin" };
  let daily = xauMissing();
  if (xd) {
    const b = xd.daily_backtest, r = b.rule;
    const mrow = b.monthly.slice(0, 12).map((m) => `<tr><td>${esc(m.period)}</td><td class="n">${cpct(m.gold_pct, 1)}</td><td class="n">${cpct(m.strategy_pct, 1)}</td><td class="n">${nf(m.days_in_market)}/${nf(m.days)}</td></tr>`).join("");
    const wrow = b.weekly.slice(0, 8).map((m) => `<tr><td>${esc(m.start)} → ${esc(m.end)}</td><td class="n">${cpct(m.gold_pct, 1)}</td><td class="n">${cpct(m.strategy_pct, 1)}</td><td class="n">${nf(m.days_in_market)}/${nf(m.days)}</td></tr>`).join("");
    const days = b.last_days.slice(0, 10).map((d) => `<tr><td>${esc(d.date)}</td><td class="n">${nf(d.close, 2)}</td><td class="n">${cpct(d.gold_pct)}</td><td>${esc(d.pos)}</td><td class="n">${cpct(d.strategy_pct)}</td></tr>`).join("");
    const tr = b.last_trades.slice(0, 10).map((t) => `<tr><td>${esc(t.side)}</td><td>${esc(t.entry_date)}</td><td class="n">${nf(t.entry, 2)}</td><td>${esc(t.exit_date || "đang giữ")}</td><td class="n">${nf(t.exit, 2)}</td><td class="n">${cpct(t.pnl_pct)}</td></tr>`).join("");
    daily = `${srcNote()}
<div class="grid g4">
  ${kpi("Chiến lược", cpct(b.total_pct, 1), `CAGR ${pct(b.cagr_pct, 1)} · sụt tối đa ${pct(b.max_dd_pct, 1, false)}`)}
  ${kpi("Giữ vàng", cpct(b.gold_total_pct, 1), `sụt tối đa ${pct(b.gold_max_dd_pct, 1, false)}`)}
  ${kpi("Lệnh", nf(b.trades), `thắng ${nf(b.win_rate_pct, 1)}% · Sharpe ${nf(b.sharpe, 2)}`)}
  ${kpi("Thời gian có lệnh", nf(b.time_in_market_pct, 0) + "%", `hiện ${esc(b.open_position)}`)}
</div>
<div class="card" style="margin-top:16px"><h3>Tài sản từ ${esc(b.start)} (bắt đầu = 1)</h3>${lineChart([{ name: "Chiến lược RSI ngày", points: b.equity.map((p) => [p[0], p[1]]), cls: "c2" }, { name: "Giữ vàng", points: b.equity.map((p) => [p[0], p[2]]), cls: "c3" }], { fmt: (v) => nf(v, 2) })}</div>
<p class="note warn">Luật RSI theo ngày chưa thắng được việc giữ vàng trong giai đoạn vàng tăng mạnh: đứng ngoài phần lớn thời gian nên bỏ lỡ các nhịp tăng, và dừng lỗ ${nf(r.sl_atr, 1)} ATR bị quét nhiều. Lợi ích duy nhất là sụt giảm nhỏ hơn. Đây là kết quả thật, giữ nguyên để so.</p>
<div class="grid g2" style="margin-top:16px">
  <div class="card"><h3>Theo tuần</h3><table class="tbl"><thead><tr><th>Tuần</th><th class="n">Vàng</th><th class="n">Chiến lược</th><th class="n">Ngày có lệnh</th></tr></thead><tbody>${wrow}</tbody></table></div>
  <div class="card"><h3>Theo tháng</h3><table class="tbl"><thead><tr><th>Tháng</th><th class="n">Vàng</th><th class="n">Chiến lược</th><th class="n">Ngày có lệnh</th></tr></thead><tbody>${mrow}</tbody></table></div>
</div>
<div class="grid g2" style="margin-top:16px">
  <div class="card"><h3>10 phiên gần nhất</h3><table class="tbl"><thead><tr><th>Ngày</th><th class="n">Giá</th><th class="n">Vàng</th><th>Vị thế</th><th class="n">Chiến lược</th></tr></thead><tbody>${days}</tbody></table></div>
  <div class="card"><h3>Lệnh gần nhất</h3><div class="scroll"><table class="tbl"><thead><tr><th>Chiều</th><th>Vào</th><th class="n">Giá</th><th>Ra</th><th class="n">Giá</th><th class="n">Lãi/lỗ</th></tr></thead><tbody>${tr}</tbody></table></div></div>
</div>
<div class="card" style="margin-top:16px"><h3>Luật theo ngày</h3><p>Mua khi giá trên EMA${r.ema_period} và RSI${r.rsi_period} cắt lên lại ${nf(r.buy_level, 0)}; bán khi giá dưới EMA${r.ema_period} và RSI cắt xuống lại ${nf(r.sell_level, 0)}. Khớp giá mở phiên sau, dừng lỗ ${nf(r.sl_atr, 1)} ATR${r.atr_period}, dừng lỗ bám ${nf(r.trail_atr, 1)} ATR, chi phí ${nf(r.cost_pct, 2)}% mỗi chiều. Đây là bản theo ngày của ý tưởng EA, dùng để xem nhanh hành vi theo tuần, tháng.</p></div>`;
  }
  const sm = (seller && seller.metrics) || {};
  const months = seller ? Object.entries(seller.monthly_pct || {}) : [];
  const maxM = Math.max(1, ...months.map((m) => Math.abs(m[1])));
  const monthRows = months.map(([m, v]) => barRow(m, v, maxM, v >= 0 ? "up" : "down")).join("");
  let ours = `<div class="card"><h3>Kết quả chạy lại của mình</h3><p>Chưa có số. Backtest M15 chạy trong GitHub Actions (workflow <code>xauusd_backtest.yml</code>, dữ liệu OANDA 5 phút trên Hugging Face) và trang này tự cập nhật sau lần chạy đầu. Hoặc chạy bằng MT5 trên máy Windows theo hướng dẫn ở dưới.</p></div>`;
  if (xau && xau.results) {
    const rows = Object.entries(xau.results).map(([k, r]) => {
      const m = r.metrics || {};
      return `<tr><td><b>${esc(presetName[k] || k)}</b></td><td class="n">${cpct(m.net_profit_pct, 1)}</td><td class="n">${nf(m.profit_factor, 2)}</td><td class="n">${pct(m.max_equity_dd_pct, 2, false)}</td><td class="n">${nf(m.trades)}</td><td class="n">${m.cluster_win_rate == null ? "–" : nf(m.cluster_win_rate, 1) + "%"}</td></tr>`;
    }).join("");
    const main = xau.results.rsi_pk_dca || Object.values(xau.results)[0];
    ours = `<div class="card"><h3>Kết quả chạy lại của mình</h3><p class="meta">${esc(xau.data_source)} · ${esc((xau.period || []).join(" → "))}</p><div class="scroll"><table class="tbl"><thead><tr><th>Cấu hình</th><th class="n">Lãi ròng</th><th class="n">PF</th><th class="n">Sụt equity</th><th class="n">Lệnh</th><th class="n">Cụm thắng</th></tr></thead><tbody>${rows}</tbody></table></div>${lineChart([{ name: "RSI PK + DCA dương", points: (main.equity_daily || []).map((p) => [p[0], p[1]]), cls: "c2" }], { fmt: (v) => nf(v, 0) })}<ul class="tight">${(xau.caveats || []).map((c) => `<li>${esc(c)}</li>`).join("")}</ul></div>`;
  }
  const body = `
<h1>Backtest XAUUSD</h1>
<p class="lede">Hai tầng: backtest theo ngày để nhìn hành vi theo tuần, tháng; và backtest M15 đúng như EA, so với báo cáo MT5 của người bán.</p>
<h2>Theo ngày</h2>
${daily}
<h2>EA M15: số người bán công bố và số mình chạy lại</h2>
<div class="grid g2">
  <div class="card"><h3>Báo cáo MT5 của người bán</h3><p class="meta">${esc(seller ? seller.tester : "")} · ${esc(seller ? seller.period : "")} · vốn ${nf(seller ? seller.deposit : null)} · ${esc(seller ? seller.lot : "")}</p>
  <div class="grid g2" style="gap:10px">
    <div class="kpi"><div class="label">Lãi ròng</div><div class="value">${cpct(sm.net_profit_pct, 1)}</div></div>
    <div class="kpi"><div class="label">Sụt equity</div><div class="value">${pct(sm.max_equity_dd_pct, 2, false)}</div></div>
    <div class="kpi"><div class="label">Profit factor</div><div class="value">${nf(sm.profit_factor, 2)}</div></div>
    <div class="kpi"><div class="label">Cụm thắng</div><div class="value">${nf(sm.cluster_win_rate, 1)}%</div><div class="sub">${nf(sm.clusters)} cụm, ${nf(sm.trades)} lệnh</div></div>
  </div>
  <table class="tbl" style="margin-top:12px"><tbody>${monthRows}</tbody></table>
  <p class="note warn">${esc(seller ? seller.note : "")} Lãi tập trung vào tháng 1, 3 và 11; 5 tháng âm nhẹ.</p></div>
  ${ours}
</div>
${dailyCyclesCard()}
${botCard()}
<h2>Backtest thế nào cho đúng</h2>
<div class="grid g2">
  <div class="card"><h3>Engine Python trong repo</h3><ul class="tight">
    <li>Tín hiệu tính ở giá đóng cửa, khớp ở giá mở nến sau.</li>
    <li>EMA H1/H4 và ATR H1 chỉ lấy từ nến đã đóng, có test chống nhìn trước tương lai.</li>
    <li>Ask = Bid + spread; lệnh bán chạm dừng lỗ theo Ask.</li>
    <li>Giá mở nhảy qua dừng lỗ thì khớp ở giá mở.</li>
    <li>Sụt equity tính theo điểm xấu nhất trong nến, có mức cháy tài khoản.</li>
  </ul></div>
  <div class="card"><h3>Gắn MetaTrader 5</h3><ol class="steps">
    <li>Mở <code>channels/xauusd/mql5/KW_RSI_PK_DCA.mq5</code> trong MetaEditor, bấm Compile (F7).</li>
    <li>Strategy Tester: XAUUSD, M15, “Every tick based on real ticks”, cùng kỳ và vốn như người bán.</li>
    <li>Lưu báo cáo HTML, chạy <code>python scripts/xauusd_compare_mt5.py</code> để so với engine Python.</li>
    <li>Xuất nến và spread thật của sàn: <code>python scripts/xauusd_mt5_export.py</code> (Windows, gói MetaTrader5).</li>
  </ol></div>
</div>`;
  return layout({ href: "/xauusd-backtest", section: "xau", title: "Backtest XAUUSD", desc: "Backtest theo ngày và EA M15, so với báo cáo MT5", body });
}

function dailyCyclesCard() {
  if (!dcy || !dcy.cycles) return "";
  const C = dcy.cycles, F = dcy.full, L = dcy.last_12m, ru = dcy.rule;
  const keys = ["hai_chieu", "chi_mua", "hai_chieu_swap", "chi_mua_swap", "giu_vang"];
  const nm = { hai_chieu: "Bot ngày, mua và bán", chi_mua: "Bot ngày, chỉ mua", hai_chieu_swap: "Mua và bán, có phí qua đêm", chi_mua_swap: "Chỉ mua, có phí qua đêm", giu_vang: "Giữ vàng" };
  const yr = dcy.yearly.map((r) => `<tr><td>${r.year}</td><td class="n">${cpct(r.hai_chieu, 1)}</td><td class="n">${cpct(r.chi_mua, 1)}</td><td class="n">${cpct(r.hai_chieu_swap, 1)}</td><td class="n">${cpct(r.giu_vang, 1)}</td><td class="n">${pct(r.hai_chieu_dd, 0, false)}</td><td class="n">${nf(r.days_in_market, 0)}%</td></tr>`).join("");
  const pos = dcy.yearly.filter((r) => r.hai_chieu > 0).length, beat = dcy.yearly.filter((r) => r.hai_chieu > r.giu_vang).length, n = dcy.yearly.length;
  const cyc = keys.map((k) => `<tr><td>${esc(nm[k])}</td><td class="n">${nf(C[k].positive_pct, 0)}%</td><td class="n">${cpct(C[k].median_pct, 1)}</td><td class="n">${cpct(C[k].worst_pct, 1)}</td><td class="n">${cpct(C[k].best_pct, 1)}</td><td class="n">${C[k].beat_hold_pct == null ? "–" : nf(C[k].beat_hold_pct, 0) + "%"}</td></tr>`).join("");
  const full = keys.map((k) => `<tr><td>${esc(nm[k])}</td><td class="n">${cpct(F[k].pct, 0)}</td><td class="n">${pct(F[k].max_dd_pct, 0, false)}</td><td class="n">${nf(F[k].sharpe, 2)}</td><td class="n">${cpct(L[k].pct, 1)}</td><td class="n">${pct(L[k].max_dd_pct, 0, false)}</td></tr>`).join("");
  return `<h2>Bot đánh theo ngày, xem theo từng chu kỳ 1 năm</h2>
<div class="card"><p><b>Bot ngày lãi ${nf(pos)}/${nf(n)} năm nhưng chỉ hơn giữ vàng ${nf(beat)}/${nf(n)} năm.</b> Trong ${nf(C.hai_chieu.n)} chu kỳ 1 năm (bắt đầu ở mỗi đầu tháng từ 2011), bot mua và bán có lãi ${nf(C.hai_chieu.positive_pct, 0)}% số lần, trung vị ${pct(C.hai_chieu.median_pct, 1)}, và hơn giữ vàng ${nf(C.hai_chieu.beat_hold_pct, 0)}% số lần. Điểm mạnh là lỗ ít hơn khi vàng giảm: chu kỳ tệ nhất ${pct(C.hai_chieu.worst_pct, 1)} so với giữ vàng ${pct(C.giu_vang.worst_pct, 1)}. Phí qua đêm của sàn ăn gần hết phần lãi.</p>
<div class="scroll"><table class="tbl"><thead><tr><th>Chu kỳ 1 năm</th><th class="n">Có lãi</th><th class="n">Trung vị</th><th class="n">Tệ nhất</th><th class="n">Tốt nhất</th><th class="n">Hơn giữ vàng</th></tr></thead><tbody>${cyc}</tbody></table></div>
<h3>Từng năm</h3><div class="scroll"><table class="tbl"><thead><tr><th>Năm</th><th class="n">Mua và bán</th><th class="n">Chỉ mua</th><th class="n">Có phí qua đêm</th><th class="n">Giữ vàng</th><th class="n">Sụt sâu nhất</th><th class="n">Ngày có lệnh</th></tr></thead><tbody>${yr}</tbody></table></div>
<h3>Cả giai đoạn và 12 tháng gần nhất (từ ${esc(dcy.last_12m_from)})</h3><div class="scroll"><table class="tbl"><thead><tr><th></th><th class="n">Tổng</th><th class="n">Sụt sâu nhất</th><th class="n">Sharpe</th><th class="n">12 tháng</th><th class="n">Sụt 12 tháng</th></tr></thead><tbody>${full}</tbody></table></div>
<p class="meta">Luật giữ nguyên, không dò tham số: mua khi RSI ${nf(ru.rsi_period)} cắt lên ${nf(ru.buy_level)} và giá trên EMA ${nf(ru.ema_period)}, bán khi RSI cắt xuống ${nf(ru.sell_level)} và giá dưới EMA; dừng lỗ ${nf(ru.sl_atr, 1)} ATR, dời dừng lỗ theo ${nf(ru.trail_atr, 1)} ATR. Tín hiệu ở giá đóng cửa, vào lệnh giá mở hôm sau, phí ${nf(ru.cost_pct, 2)}% mỗi chiều. Phí qua đêm giả định ${nf(dcy.swap.long_pct_yr, 0)}%/năm cho lệnh mua và ${nf(dcy.swap.short_pct_yr, 0)}%/năm cho lệnh bán; sàn thật mỗi nơi một mức. Chu kỳ 1 năm là 365 ngày lịch. ${esc(dcy.data)}. Cập nhật ${esc(dcy.generated_at)}.</p></div>`;
}
function botCard() {
  if (!bres || !bres.compare) return "";
  const c = bres.compare, S = (x) => (x ? `${cpct(x.total_pct, 0)}</td><td class="n">${pct(x.cagr_pct, 1)}</td><td class="n">${pct(x.max_dd_pct, 0, false)}</td><td class="n">${nf(x.sharpe, 2)}` : "–");
  const span = bres.picks && bres.picks.length ? `${bres.picks[0].year}–${bres.picks[bres.picks.length - 1].year}` : "";
  const rv = (bres.risk_variants || []);
  const rvName = { "r0.25": "Rủi ro 0,25% mỗi lệnh", "r0.5": "Rủi ro 0,5% mỗi lệnh", "r1.0": "Rủi ro 1% mỗi lệnh", "r0.5_chan_ngay_2": "0,5% + chặn lỗ ngày 2%", "r0.5_chan_ngay_3": "0,5% + chặn lỗ ngày 3%", "r0.5_swap": "0,5% có tính phí qua đêm" };
  const rvRows = rv.map((r) => `<tr><td>${esc(rvName[r.key] || r.key)}${r.blown ? " <b class=\"down\">(cháy tài khoản)</b>" : ""}</td><td class="n">${S(r)}</td></tr>`).join("");
  const picks = (bres.picks || []).map((p) => `<tr><td>${p.year}</td><td><code>${esc(p.pick)}</code></td><td class="n">${cpct(p.year_pct, 0)}</td><td class="n">${cpct(p.default_pct, 0)}</td><td class="n">${cpct(p.gold_pct, 0)}</td></tr>`).join("");
  const d1 = (bres.default || {}).mac_dinh_1lot || {};
  return `<h2>Kiểm chứng 10 năm: tối ưu tham số có giúp không</h2>
<div class="card"><p><b>Không.</b> Mình chạy lại EA trên nến OANDA từ 2016 tới nay với ${nf(bres.setup.n_combos)} bộ tham số khai báo trước, rồi mỗi đầu năm chọn bộ tốt nhất từ các năm trước để dùng cho năm sau (walk-forward). Cách chọn lại này thua hẳn bộ mặc định của hướng dẫn EA, nên EA giữ tham số mặc định. Điều quyết định là cỡ lệnh: 1 lot cố định trên 10.000 USD như người bán ${d1.blown ? "cháy tài khoản" : "lỗ nặng"}, còn cỡ lệnh theo % rủi ro thì sống được.</p>
<div class="scroll"><table class="tbl"><thead><tr><th>${esc(span)}</th><th class="n">Tổng</th><th class="n">Mỗi năm</th><th class="n">Sụt sâu nhất</th><th class="n">Sharpe</th></tr></thead><tbody>
<tr><td>Chọn lại tham số mỗi năm</td><td class="n">${S(c.walk_forward)}</td></tr>
<tr><td>Tham số mặc định, rủi ro ${nf(bres.setup.risk_pct, 1)}% mỗi lệnh</td><td class="n">${S(c.mac_dinh)}</td></tr>
<tr><td>Giữ vàng</td><td class="n">${S(c.giu_vang)}</td></tr></tbody></table></div>
${rv.length ? `<h3>Luật rủi ro cho tham số mặc định (2018–2026)</h3><div class="scroll"><table class="tbl"><thead><tr><th>Luật</th><th class="n">Tổng</th><th class="n">Mỗi năm</th><th class="n">Sụt sâu nhất</th><th class="n">Sharpe</th></tr></thead><tbody>${rvRows}</tbody></table></div>
<p class="meta">Rủi ro 1% mỗi lệnh cháy tài khoản vì cụm DCA có tới 6 lệnh. Chặn lỗ trong ngày làm kết quả kém đi (cắt đúng lúc giá hồi) nên để tắt. EA bản 1.10 đặt mặc định 0,25% mỗi lệnh: lãi ít hơn 0,5% nhưng sụt sâu nhất khoảng một nửa vốn thay vì ba phần tư. Sharpe vẫn thấp hơn giữ vàng, tức bot chưa hơn việc chỉ giữ vàng.</p>` : ""}
${bres.rules ? (() => { const R = bres.rules.rows, L = bres.rules.long_only_wf; const nm = { goc: "EA 1.10, rủi ro 0,25%", chan_tin: "+ không vào lệnh quanh giờ tin Mỹ", chi_mua: "Chỉ mua", chi_ban: "Chỉ bán" };
  return `<h3>Hai luật thêm (2018–2026, rủi ro 0,25%)</h3><div class="scroll"><table class="tbl"><thead><tr><th>Luật</th><th class="n">Tổng</th><th class="n">Mỗi năm</th><th class="n">Sụt sâu nhất</th><th class="n">Sharpe</th></tr></thead><tbody>${["goc", "chan_tin", "chi_mua", "chi_ban"].map((k) => `<tr><td>${esc(nm[k])}</td><td class="n">${S(R[k])}</td></tr>`).join("")}</tbody></table></div>
<p class="meta">Không vào lệnh mới quanh giờ công bố CPI, việc làm và quyết định của Fed qua cổng (Sharpe ${nf(R.goc.sharpe, 2)} lên ${nf(R.chan_tin.sharpe, 2)}, sụt sâu nhất ${pct(R.goc.max_dd_pct, 0, false)} còn ${pct(R.chan_tin.max_dd_pct, 0, false)}), nên EA 1.10 bật sẵn: từ 30 phút trước tới 90 phút sau tin, theo lịch kinh tế của MT5. Chỉ mua tốt hơn rõ trên giấy nhưng p = ${nf(L.test.p, 2)}, chưa dưới 0,05, và giai đoạn này vàng tăng mạnh nên kết quả có thể chỉ phản ánh xu hướng đó; EA vẫn để cả hai chiều, bạn có thể tắt bán bằng InpAllowSell = false nếu muốn.</p>`; })() : ""}
${bres.robust ? (() => { const Y = bres.robust.yearly, C = bres.robust.costs;
  const rows = Y.map((r) => `<tr><td>${r.year}</td><td class="n">${cpct(r.chuan, 0)}</td><td class="n">${cpct(r["spread_0.5"], 0)}</td><td class="n">${cpct(r["spread_0.8_truot_0.2"], 0)}</td><td class="n">${cpct(r.giu_vang, 0)}</td></tr>`).join("");
  return `<h3>Độ bền của EA 1.10: từng năm và khi chi phí cao hơn</h3><p><b>EA 1.10 lỗ ${nf(bres.robust.losing_years)}/${nf(Y.length)} năm</b>; lãi dồn vào vài năm vàng biến động mạnh (2020, 2025, 2026). Năm 2026 người bán dùng để quảng cáo là năm tốt nhất. Kết quả cũng rất nhạy với chi phí: spread 0,5 USD/oz thì Sharpe từ ${nf(C.chuan.sharpe, 2)} còn ${nf(C["spread_0.5"].sharpe, 2)}, spread 0,8 cộng trượt giá 0,2 thì cháy tài khoản. Chỉ nên chạy trên tài khoản spread thấp, và thử demo trước.</p>
<div class="scroll"><table class="tbl"><thead><tr><th>Năm</th><th class="n">Spread 0,25</th><th class="n">Spread 0,5</th><th class="n">Spread 0,8 + trượt 0,2</th><th class="n">Giữ vàng</th></tr></thead><tbody>${rows}</tbody></table></div>`; })() : ""}
${bres.spread ? (() => { const P = bres.spread.profile, R = bres.spread.rows;
  const nm = { "co_dinh_0.25": "Spread cố định 0,25 USD/oz (giả định cũ)", that: "Spread thật từ dữ liệu tick", "that_loc_0.5": "Spread thật + không vào khi spread trên 0,5", "that_loc_0.8": "Spread thật + không vào khi spread trên 0,8" };
  const keys = ["co_dinh_0.25", "that", "that_loc_0.5", "that_loc_0.8"].filter((k) => R[k]);
  const yrs = (P.by_year || []).map(([y, v]) => `${y}: ${nf(v, 2)}`).join(" · ");
  return `<h3>Chạy lại EA 1.10 với spread thật (${esc(bres.spread.period[0].slice(0, 7))} → ${esc(bres.spread.period[1].slice(0, 7))})</h3>
<p>Spread thật đắt hơn giả định cũ: trung vị ${nf(P.median, 2)} USD/oz, tăng theo giá vàng (${esc(yrs)}). Spread cao nhất khoảng 21–23 giờ UTC, lúc chuyển ngày giao dịch. Với spread thật, EA 1.10 lãi ít hơn và sụt sâu hơn hẳn, trong khi giữ vàng cùng kỳ tăng khoảng 138%, sụt sâu nhất khoảng 21%. Lọc spread khi vào lệnh làm kết quả kém đi nên EA để tắt.</p>
<div class="scroll"><table class="tbl"><thead><tr><th>Cách tính chi phí</th><th class="n">Tổng</th><th class="n">Mỗi năm</th><th class="n">Sụt sâu nhất</th><th class="n">Sharpe</th></tr></thead><tbody>${keys.map((k) => `<tr><td>${esc(nm[k] || k)}</td><td class="n">${S(R[k])}</td></tr>`).join("")}</tbody></table></div>
<p class="meta">Spread lấy từ dữ liệu giá mua/bán từng tick của bộ ${esc(bres.spread.source)}, lấy trung vị trong mỗi nến M15; đây là spread của một sàn, sàn khác có thể khác. Giá nến vẫn là OANDA.</p>`; })() : ""}
${bres.vote ? (() => { const V = bres.vote, R = V.rows, G = V.gates, K = V.check || {}, A = K.A_rows || {}, Bm = K.B_chi_mua || {};
  const nm = { that: "EA 1.10 (spread thật, chặn tin)", bo_phieu_loc: "EA + bỏ phiếu D1, lọc chặt", bo_phieu_mem: "EA + bỏ phiếu D1, lọc mềm", giu_vang: "Giữ vàng" };
  const rows = ["that", "bo_phieu_loc", "bo_phieu_mem", "giu_vang"].map((k) => `<tr><td>${esc(nm[k])}</td><td class="n">${S(R[k])}</td></tr>`).join("") + (Bm.sharpe != null ? `<tr><td>EA chỉ mua (đối chứng)</td><td class="n">${S(Bm)}</td></tr>` : "");
  const yrs = (K.A_yearly || []).map((y) => `<tr class="dimrow"><td>${y.year}*</td><td class="n">${cpct(y.ea_110, 0)}</td><td class="n">${cpct(y.bo_phieu_loc, 0)}</td><td class="n">${cpct(y.giu_vang, 0)}</td></tr>`).join("") + (V.yearly || []).map((y) => `<tr><td>${y.year}</td><td class="n">${cpct(y.that, 0)}</td><td class="n">${cpct(y.bo_phieu_loc, 0)}</td><td class="n">${cpct(y.giu_vang, 0)}</td></tr>`).join("");
  return `<h3>EA 1.20: lọc chiều bằng bỏ phiếu 4 bot khung ngày</h3>
<p><b>${K.adopt ? "Qua cổng và qua cả hai lần kiểm tra thêm, nên EA 1.20 bật sẵn bộ lọc này." : "Chưa qua đủ cổng, EA để tắt."}</b> Mỗi ngày 4 bot (RSI ngày, EMA50/200, Supertrend 10/3, Donchian 20/10) bỏ phiếu; từ 2 phiếu mua thì EA chỉ được mở lệnh mua, từ 2 phiếu bán thì chỉ bán, còn lại không mở lệnh mới. Với spread thật ${esc(V.period[0].slice(0, 7))} → ${esc(V.period[1].slice(0, 7))}: Sharpe ${nf(R.that.sharpe, 2)} lên ${nf(R.bo_phieu_loc.sharpe, 2)}, sụt sâu nhất ${pct(R.that.max_dd_pct, 0, false)} còn ${pct(R.bo_phieu_loc.max_dd_pct, 0, false)}, p = ${nf(G.bo_phieu_loc.p, 3)} (ngưỡng ${nf(V.alpha, 3)} vì thử 2 bản).</p>
<div class="scroll"><table class="tbl"><thead><tr><th>${esc(V.period[0].slice(0, 7))} → ${esc(V.period[1].slice(0, 7))}</th><th class="n">Tổng</th><th class="n">Mỗi năm</th><th class="n">Sụt sâu nhất</th><th class="n">Sharpe</th></tr></thead><tbody>${rows}</tbody></table></div>
<p class="meta">Kiểm tra thêm, khai báo trước khi chạy: (A) ${esc((K.A_period || [])[0] || "")} → ${esc((K.A_period || [])[1] || "")}, vàng đi ngang rồi giảm, spread cố định 0,25: EA 1.10 ${cpct((A.ea_110 || {}).total_pct, 0)} (Sharpe ${nf((A.ea_110 || {}).sharpe, 2)}), có bộ lọc ${cpct((A.bo_phieu_loc || {}).total_pct, 0)} (Sharpe ${nf((A.bo_phieu_loc || {}).sharpe, 2)}), giữ vàng ${cpct((A.giu_vang || {}).total_pct, 0)} (Sharpe ${nf((A.giu_vang || {}).sharpe, 2)}). (B) Hơn bản EA chỉ mua (Sharpe ${nf(Bm.sharpe, 2)}), nên phần hơn không chỉ là bỏ lệnh bán khi vàng tăng. Phần lớn thời gian bộ lọc cho mua (${nf(V.share_strict_pct.long_only, 0)}%), đứng ngoài ${nf(V.share_strict_pct.none, 0)}%, chỉ bán ${nf(V.share_strict_pct.short_only, 0)}%. Ý tưởng bỏ phiếu được chọn sau khi xem Bot Arena ngày, nên vẫn có thể lạc quan hơn thực tế: hãy chạy demo trước.</p>
<details><summary>Từng năm (* là giai đoạn kiểm tra thêm, spread cố định)</summary><div class="scroll"><table class="tbl"><thead><tr><th>Năm</th><th class="n">EA 1.10</th><th class="n">EA + bỏ phiếu</th><th class="n">Giữ vàng</th></tr></thead><tbody>${yrs}</tbody></table></div></details>`; })() : ""}
<details><summary>Bộ được chọn từng năm</summary><div class="scroll"><table class="tbl"><thead><tr><th>Năm</th><th>Bộ chọn từ các năm trước</th><th class="n">Năm đó</th><th class="n">Mặc định</th><th class="n">Giữ vàng</th></tr></thead><tbody>${picks}</tbody></table></div></details>
<p class="meta">Vốn 10.000 USD, spread ${nf(bres.setup.spread, 2)} + trượt giá ${nf(bres.setup.slippage, 2)} USD/oz, khớp giá mở nến sau tín hiệu. Cổng viết trước khi chạy: chỉ đổi tham số khi lợi nhuận tháng của cách chọn lại hơn mặc định với p một phía dưới ${nf(bres.setup.alpha, 2)}; kết quả p = ${nf((bres.test_vs_default || {}).p, 2)}. ${esc(bres.data)}. Cập nhật ${esc(bres.generated_at)}.</p></div>`;
}
function taskEvoCard() {
  if (!tev || !tev.holdout) return "";
  const NAMES = { vong_0: "Agent vòng 0 (gốc)", vong_1: "Agent vòng 1", vong_2: "Agent vòng 2", luat_vn: "Luật RSI VN hiện tại", giu_deu: "Giữ đều 27 mã" };
  const row = (k) => { const d = tev.dev[k] || {}, h = tev.holdout[k] || {}; return `<tr><td>${NAMES[k]}</td><td class="n">${cpct(d.total_pct, 0)}</td><td class="n">${nf(d.sharpe, 2)}</td><td class="n">${cpct(h.total_pct, 0)}</td><td class="n">${nf(h.sharpe, 2)}</td><td class="n">${pct(h.max_dd_pct, 0, false)}</td></tr>`; };
  const g = tev.gate.r2_vs_r0_holdout, gd = tev.gate.r2_vs_r0_dev;
  const yrs = tev.yearly.map((y) => `<tr${y.year >= 2024 ? "" : ' class="dimrow"'}><td>${y.year}</td>${["vong_0", "vong_2", "luat_vn", "giu_deu"].map((k) => `<td class="n">${cpct(y[k], 0)}</td>`).join("")}</tr>`).join("");
  return `<h2>Task evolution: học lại từ những lần agent lỗ trên VN30</h2>
<div class="card"><p>${tev.passed ? "Qua cổng." : "Không qua cổng, không dùng."} Lấy những lần agent chọn mua mà lỗ làm kịch bản học mới, hai vòng liên tiếp (ý tưởng Recursive Task Evolution). Ở các tháng giữ riêng từ 2024, agent vòng 2 kém vòng 0 trung bình ${nf(Math.abs(g.mean_diff_pct), 2)}% mỗi tháng (p = ${nf(g.p, 2)}); ở giai đoạn phát triển nó nhỉnh hơn ${nf(gd.mean_diff_pct, 2)}% mỗi tháng nhưng không chắc (p = ${nf(gd.p, 2)}). Nghĩa là nó học thuộc những ngày lỗ cũ chứ không mang sang được tháng mới. Cả ba vòng đều thua luật RSI hiện tại và thua giữ đều rổ.</p>
<div class="scroll"><table class="tbl"><thead><tr><th>Cách</th><th class="n">2019–2023</th><th class="n">Sharpe</th><th class="n">Từ 2024</th><th class="n">Sharpe</th><th class="n">Sụt tối đa</th></tr></thead><tbody>${["vong_0", "vong_1", "vong_2", "luat_vn", "giu_deu"].map(row).join("")}</tbody></table></div>
<details><summary>Từng năm (mờ là giai đoạn phát triển)</summary><div class="scroll"><table class="tbl"><thead><tr><th>Năm</th><th class="n">Vòng 0</th><th class="n">Vòng 2</th><th class="n">Luật RSI</th><th class="n">Giữ đều</th></tr></thead><tbody>${yrs}</tbody></table></div></details>
<p class="meta">Agent ở đây là mô hình gradient boosting nhỏ thay cho Qwen3-4B, vì huấn luyện Qwen3-4B cần GPU. Mỗi 5 phiên mua tối đa 3 mã có xác suất lãi trên 55%, phí 0,4% mỗi vòng mua bán, học lại mỗi quý, chấm từng tháng. Ngày lỗ tìm bằng dự đoán chéo, kịch bản mới gồm ngày đó và ±2 phiên quanh nó. ${tev.n_tickers} mã VN30 hiện tại từ Yahoo, ${esc(tev.period[0])} đến ${esc(tev.period[1])}; chỉ có mã còn trong rổ hôm nay nên luật RSI và giữ đều có thể đẹp hơn thực tế. Bài học về giáo dục, không phải khuyến nghị mua. Cập nhật ${esc(tev.generated_at)}.</p></div>`;
}
function harnessCard() {
  if (!hxm) return "";
  const r = hxr || {};
  const done = r.weeks_done || 0, total = hxm.n_weeks;
  const NAMES = { arm_a: "LLM, bộ khung cố định", arm_b: "LLM, bộ khung tiến hoá theo quy tắc", te_r0: "Task evolution vòng 0", te_r2: "Task evolution vòng 2", rule: "Luật RSI VN hiện tại", hold: "Giữ đều 27 mã" };
  const rows = r.holdout && r.holdout.arm_b && r.holdout.arm_b.weeks ? Object.keys(NAMES).map((k) => { const h = r.holdout[k] || {}; return `<tr><td>${NAMES[k]}</td><td class="n">${cpct(h.total_pct, 1)}</td><td class="n">${nf(h.sharpe, 2)}</td><td class="n">${pct(h.max_dd_pct, 1, false)}</td><td class="n">${nf(h.weeks)}</td></tr>`; }).join("") : "";
  const last = (r.rubrics || []).slice(-1)[0];
  const rub = last && last.rubrics.length ? `<details><summary>Quy tắc hành vi mới nhất (phiên bản ${nf(last.version)}, từ tuần ${nf(last.week)})</summary><ol>${last.rubrics.map((x) => `<li>${esc(x.behavior)} <span class="dim">Khi: ${esc(x.context)}. Không áp dụng: ${esc(x.boundary)}.</span></li>`).join("")}</ol><p class="meta">Quy tắc do mô hình viết bằng tiếng Anh từ những lần nó chọn mã lỗ; giữ nguyên văn để không làm sai nghĩa.</p></details>` : "";
  const g = (r.gate || {}).b_vs_a || {};
  const verdict = !r.complete ? `Đang chạy: ${nf(done)}/${nf(total)} tuần đã có quyết định của cả hai nhánh. Mỗi ngày thí nghiệm dùng tối đa 5.000 neuron miễn phí của Workers AI, nên cần vài ngày để chạy hết.` : r.passed ? "Qua cổng." : `Không qua cổng. Ở các tuần giữ riêng từ 2025, bộ khung tiến hoá ${g.mean_diff_pct > 0 ? "hơn" : "kém"} bộ khung cố định trung bình ${nf(Math.abs(g.mean_diff_pct || 0), 2)}% mỗi tuần (p = ${nf(g.p, 2)}), chưa đủ chắc.`;
  return `<h2>Behavioral Rubrics: agent LLM tự sửa bộ khung từ những lần lỗ</h2>
<div class="card"><p>${verdict}</p>
<p>Mô hình giữ nguyên trọng số. Mỗi tuần (5 phiên) nó chọn tối đa 3 mã VN30 hoặc để tiền. Nhánh tiến hoá cứ 4 tuần đọc lại những lần chọn lỗ và lãi của chính nó, rồi viết lại tối đa 6 quy tắc hành vi (làm gì, khi nào, khi nào không) để thêm vào prompt. Nhánh cố định không đổi gì.</p>
${rows ? `<div class="scroll"><table class="tbl"><thead><tr><th>Từ 2025 (giữ riêng)</th><th class="n">Tổng</th><th class="n">Sharpe</th><th class="n">Sụt tối đa</th><th class="n">Số tuần</th></tr></thead><tbody>${rows}</tbody></table></div>` : ""}
${rub}
<p class="meta">Ý tưởng từ bài "From Failures to Evolution: Behavioral Rubrics for Self-Evolving Agent Harnesses" (arXiv 2612.33053). Mô hình: ${esc(r.model || "chưa chọn")} trên Cloudflare Workers AI, phần miễn phí. Tên mã bị thay bằng nhãn ngẫu nhiên mỗi tuần và không có ngày, để mô hình khó nhớ giá cũ; dù vậy mô hình có thể đã đọc dữ liệu tới ngày cắt của nó. Phí 0,4% mỗi tuần có mã. Cổng viết trước: nhánh tiến hoá phải hơn nhánh cố định trên các tuần từ 2025 với p một phía dưới 0,05 và Sharpe cao hơn. ${hxm.first} → ${hxm.last}, ${nf(total)} tuần. Không phải khuyến nghị mua.${r.generated_at ? ` Cập nhật ${esc(r.generated_at)}.` : ""}</p></div>`;
}
function vnRuleCard() {
  if (!vres || !vres.compare) return "";
  const c = vres.compare, S = (x) => `${cpct(x.total_pct, 0)}</td><td class="n">${pct(x.max_dd_pct, 0, false)}</td><td class="n">${nf(x.sharpe, 2)}</td><td class="n">${nf(x.time_in_market_pct, 0)}%`;
  const span = vres.picks.length ? `${vres.picks[0].year}–${vres.picks[vres.picks.length - 1].year}` : "";
  const fb = vres.family_best_full_period_hindsight || {};
  return `<h2>Luật RSI cho VN-Index: thử ${nf(vres.n_rules)} luật, chọn theo walk-forward</h2>
<div class="card"><p>Mỗi đầu năm chọn luật tốt nhất từ các năm trước rồi dùng cho năm sau. Kết quả: luật theo xu hướng (giữ khi VN-Index đóng cửa trên đường EMA) thường được chọn và hơn luật RSI hiện tại, nhưng chưa đủ chắc để đổi (p = ${nf(vres.test_vs_current.p, 2)}, cần dưới 0,05). Cả hai đều thua việc giữ VN-Index về lợi nhuận; điểm được là sụt giảm nhỏ hơn.</p>
<div class="scroll"><table class="tbl"><thead><tr><th>${esc(span)}</th><th class="n">Tổng</th><th class="n">Sụt sâu nhất</th><th class="n">Sharpe</th><th class="n">Thời gian có hàng</th></tr></thead><tbody>
<tr><td>Chọn luật mỗi năm (walk-forward)</td><td class="n">${S(c.walk_forward)}</td></tr>
<tr><td>Luật RSI hiện tại</td><td class="n">${S(c.luat_hien_tai)}</td></tr>
<tr><td>Giữ VN-Index</td><td class="n">${S(c.giu_vnindex)}</td></tr></tbody></table></div>
<p class="meta">Ba họ luật: RSI cắt lên (${nf((fb.rsi_pk || {}).n_rules)} biến thể), theo xu hướng EMA (${nf((fb.xu_huong || {}).n_rules)}), hồi ngắn RSI 2 ngày (${nf((fb.rsi2 || {}).n_rules)}). Chỉ mua hoặc đứng ngoài, phí ${nf(vres.cost_pct, 1)}% mỗi chiều, khớp giá mở phiên sau. VN-Index không mua trực tiếp được; gần nhất là quỹ ETF theo chỉ số. ${esc(vres.data)}. Cập nhật ${esc(vres.generated_at)}.</p></div>`;
}
function pageXauReports() {
  if (!xd) return layout({ href: "/xauusd-bao-cao", section: "xau", title: "Báo cáo", desc: "", body: `<h1>Báo cáo vàng</h1>${xauMissing()}` });
  const rep = (list, label) => `<div class="scroll"><table class="tbl"><thead><tr><th>${label}</th><th class="n">Đóng kỳ trước</th><th class="n">Cao</th><th class="n">Thấp</th><th class="n">Đóng</th><th class="n">Thay đổi</th><th class="n">Biên độ/ATR</th><th>Ngày tốt nhất</th><th>Ngày xấu nhất</th><th class="n">RSI cuối</th><th>Yếu tố cùng kỳ</th></tr></thead><tbody>${list.map((w) => `<tr><td><b>${esc(w.start)} → ${esc(w.end)}</b></td><td class="n">${nf(w.prev_close, 2)}</td><td class="n">${nf(w.high, 2)}</td><td class="n">${nf(w.low, 2)}</td><td class="n">${nf(w.close, 2)}</td><td class="n">${cpct(w.chg_pct)}</td><td class="n">${nf(w.range_vs_atr, 1)}</td><td>${w.best_day ? `${esc(w.best_day.date.slice(5))} ${cpct(w.best_day.pct)}` : "–"}</td><td>${w.worst_day ? `${esc(w.worst_day.date.slice(5))} ${cpct(w.worst_day.pct)}` : "–"}</td><td class="n">${nf(w.rsi_end, 0)}</td><td class="meta">${(w.factors || []).map((f) => `${esc(f.key)} <span class="${dir(f.chg)}">${f.chg > 0 ? "+" : ""}${nf(f.chg, f.unit === "%" ? 1 : 2)}${f.unit === "%" ? "%" : ""}</span>`).join(" · ")}</td></tr>`).join("")}</tbody></table></div>`;
  const s = xd.seasonality;
  const maxM = Math.max(...s.by_month.map((m) => Math.abs(m.avg_pct)));
  const mo = s.by_month.map((m) => `<tr><td>Tháng ${m.month}</td><td style="width:50%"><div class="bar"><i style="width:${((Math.abs(m.avg_pct) / maxM) * 100).toFixed(0)}%;background:var(--${m.avg_pct >= 0 ? "up" : "down"})"></i></div></td><td class="n">${cpct(m.avg_pct)}</td><td class="n">${nf(m.up_pct, 0)}% tăng</td><td class="n dim">${m.n} năm</td></tr>`).join("");
  const dw = s.by_dow.map((d) => `<tr><td>${esc(d.dow)}</td><td class="n">${cpct(d.avg_pct, 3)}</td><td class="n">${nf(d.up_pct, 1)}% tăng</td></tr>`).join("");
  const years = Object.keys(s.calendar).sort().reverse();
  const cal = `<table class="tbl cal"><thead><tr><th>Năm</th>${[...Array(12)].map((_, i) => `<th class="n">T${i + 1}</th>`).join("")}</tr></thead><tbody>${years.map((y) => `<tr><th>${y}</th>${[...Array(12)].map((_, i) => {
    const v = s.calendar[y][String(i + 1)];
    return v == null ? '<td class="n dim">·</td>' : `<td class="n" style="background:${v >= 0 ? `rgba(34,197,94,${Math.min(Math.abs(v) / 10, 1) * 0.6})` : `rgba(239,68,68,${Math.min(Math.abs(v) / 10, 1) * 0.6})`}">${nf(v, 1)}</td>`;
  }).join("")}</tr>`).join("")}</tbody></table>`;
  const w0 = xd.weekly_reports[0];
  const body = `
<h1>Báo cáo vàng theo tuần và tháng</h1>
<p class="lede">Mỗi kỳ: giá mở so với đóng kỳ trước, biên độ so với ATR (trên 1,5 là kỳ biến động mạnh), ngày tốt và xấu nhất, RSI cuối kỳ, và các yếu tố đi kèm thay đổi bao nhiêu trong cùng kỳ.</p>
${srcNote()}
${w0 ? `<div class="note">Tuần gần nhất (${esc(w0.start)} → ${esc(w0.end)}): vàng ${pct(w0.chg_pct)}, biên độ bằng ${nf(w0.range_vs_atr, 1)} lần ATR ngày, RSI cuối tuần ${nf(w0.rsi_end, 0)}.</div>` : ""}
<h2>Theo tuần (8 tuần)</h2>
<div class="card">${rep(xd.weekly_reports, "Tuần")}</div>
<h2>Theo tháng (6 tháng)</h2>
<div class="card">${rep(xd.monthly_reports, "Tháng")}</div>
<h2>Lịch lợi nhuận theo tháng (%)</h2>
<div class="card scroll">${cal}</div>
<h2>Tính mùa vụ</h2>
<div class="grid g2">
  <div class="card"><h3>Theo tháng trong năm</h3><table class="tbl"><tbody>${mo}</tbody></table></div>
  <div class="card"><h3>Theo thứ trong tuần</h3><table class="tbl"><tbody>${dw}</tbody></table><p class="meta">Chênh lệch giữa các thứ rất nhỏ so với biến động ngày; không đủ làm căn cứ giao dịch.</p></div>
</div>
<p class="note">Số năm ít nên trung bình theo tháng dễ bị một năm đặc biệt kéo lệch; xem cột tỉ lệ tăng và lịch ở trên trước khi tin vào một “tháng tốt”.</p>`;
  return layout({ href: "/xauusd-bao-cao", section: "xau", title: "Báo cáo tuần, tháng", desc: "Báo cáo vàng theo tuần, tháng, lịch lợi nhuận và mùa vụ", body });
}

function pageXauBots() {
  const botGroups = ((bots && bots.groups) || []).map((g) => {
    const rows = g.items.map((it) => {
      const u = safeUrl(it.url);
      const name = u ? `<a href="${esc(u)}" rel="noopener" target="_blank">${esc(it.name)}</a>` : esc(it.name);
      const extra = [it.price_usd != null ? `${nf(it.price_usd, it.price_usd % 1 ? 2 : 0)} USD` : "", it.rating ? `đánh giá ${esc(it.rating)}` : "", it.stop_loss ? `SL: ${esc(it.stop_loss)}` : "", it.grid_martingale ? `Grid/martingale: ${esc(it.grid_martingale)}` : ""].filter(Boolean).join(" · ");
      return `<tr><td><b>${name}</b><br><span class="meta">${extra}</span></td><td>${esc(it.style)}</td><td>${esc(it.verified)}</td></tr>`;
    }).join("");
    return `<h2>${esc(g.group)}</h2>${g.source ? `<p class="meta">${esc(g.source)}</p>` : ""}<div class="card scroll"><table class="tbl"><thead><tr><th style="width:28%">Tên</th><th>Cách đánh</th><th style="width:30%">Kiểm chứng</th></tr></thead><tbody>${rows}</tbody></table></div>`;
  }).join("");
  const take = ((bots && bots.takeaways) || []).map((t) => `<li>${esc(t)}</li>`).join("");
  const body = `
<h1>So với các bot vàng nổi tiếng</h1>
<p class="lede">EA vàng bán chạy trên MQL5 Market, các dự án mở trên GitHub và mô hình dự báo trên Hugging Face, đặt cạnh chiến lược RSI PK · DCA dương.</p>
<p class="dim">${esc(bots ? bots.note : "")}</p>
${botGroups}
${take ? `<h2>Rút ra</h2><ul class="tight">${take}</ul>` : ""}`;
  return layout({ href: "/xauusd-bot", section: "xau", title: "So sánh bot", desc: "EA vàng nổi tiếng, dự án mở và mô hình Hugging Face", body });
}

// ---------- page: Chứng khoán VN ----------
function pageVN() {
  if (!vn) return layout({ href: "/chung-khoan-vn", section: "vn", title: "Chứng khoán VN", desc: "", body: "<h1>Chứng khoán Việt Nam</h1><p>Chưa có web/data/vn_stocks.json.</p>" });
  const sc = vn.scenarios.phi_015, free = vn.scenarios.mien_phi;
  const R = sc.results;
  const names = { rsi14_oversold: "RSI14 quá bán", rsi2_pullback: "RSI2 nhịp chỉnh", buy_hold_basket: "Mua và giữ cả rổ" };
  const kpi = (k) => {
    const r = R[k];
    return `<div class="card kpi"><div class="label">${esc(names[k])}</div><div class="value">${vnd(r.final_vnd)}</div><div class="sub">${cpct(r.total_return_pct, 1)} tổng · CAGR ${pct(r.cagr_pct, 1)} · sụt tối đa ${pct(r.max_drawdown_pct, 1, false)}</div></div>`;
  };
  const navPts = (k) => (R[k].nav_monthly || []).map((p) => [p[0], p[1]]);
  const cmpRows = Object.keys(R).map((k) => {
    const r = R[k], f = free.results[k];
    return `<tr><td><b>${esc(names[k])}</b></td><td class="n">${vnd(r.final_vnd)}</td><td class="n">${pct(r.cagr_pct, 1)}</td><td class="n">${pct(r.max_drawdown_pct, 1, false)}</td><td class="n">${nf(r.trades)}</td><td class="n">${r.win_rate_pct == null ? "–" : nf(r.win_rate_pct, 1) + "%"}</td><td class="n">${vnd(r.fees_and_slippage_vnd)}</td><td class="n">${vnd(f.final_vnd)}</td></tr>`;
  }).join("");
  const trades = (R.rsi14_oversold.last_trades || []).slice().reverse().map((t) => `<tr><td><b>${esc(t.sym)}</b></td><td class="n">${nf(t.shares)}</td><td class="n">${esc(t.entry_date)}</td><td class="n">${nf(t.entry)}</td><td class="n">${esc(t.exit_date)}</td><td class="n">${nf(t.exit)}</td><td class="n">${nf(t.held)}</td><td class="n"><span class="${dir(t.pnl)}">${nf(t.pnl)}</span></td></tr>`).join("");
  const crit = { mua_duoc_it_nhat_2_cp: "Mua được ≥2 cp", tren_sma200: "Trên SMA200", rsi2_duoi_10: "RSI2 < 10", thanh_khoan_20p_tren_50ty: "GT20 ≥ 50 tỷ" };
  const screen = (vn.screen || []).slice(0, 12).map((r) => `<tr><td><b>${esc(r.symbol)}</b></td><td class="n">${nf(r.close)}</td><td class="n">${cpct(r.change_pct)}</td><td class="n">${nf(r.shares_with_capital)}</td><td class="n">${nf(r.rsi14, 1)}</td><td class="n">${nf(r.rsi2, 1)}</td><td>${Object.keys(crit).map((k) => `<span class="pill ${r.criteria[k] ? "ok" : "no"}">${crit[k]}</span>`).join(" ")}</td><td class="dim">${esc(r.zone)}</td></tr>`).join("");
  const acc = sc.account;
  const scrDate = (vn.screen && vn.screen[0] && vn.screen[0].date) || vn.data_end;

  const body = `
<h1>Chứng khoán Việt Nam với 100.000 đồng</h1>
<p class="lede">Tab này trả lời: với 100.000 đồng thì đánh RSI thế nào, chi phí ăn bao nhiêu, và nhóm cổ phiếu nào đáng theo dõi. Số liệu là backtest trên dữ liệu ngày của repo, để học cách đánh, không phải khuyến nghị mua bán.</p>
<p class="meta">${esc(vn.assumption_capital)} · dữ liệu tới ${esc(vn.data_end)} · rổ ${esc((vn.universe || []).join(", "))}</p>

<h2>Vốn 100.000 đồng mua được gì</h2>
<div class="grid g3">
  <div class="card"><h3>Chỉ mua được lô lẻ</h3><p>Lô chẵn 100 cổ phiếu giá 25.000 đồng cần 2,5 triệu. Với 100.000 đồng, bạn mua lô lẻ: 4 cổ phiếu giá 24.500 hoặc 2 cổ phiếu giá 45.000. Mã giá trên 50.000 chỉ mua được 1 cổ, mã trên 100.000 không mua được.</p></div>
  <div class="card"><h3>Chi phí là kẻ thù chính</h3><p>Backtest giả định phí ${nf(acc.commission_bps / 100, 2)}% mỗi chiều, thuế bán ${nf(acc.sell_tax_bps / 100, 2)}%, và mua bán lô lẻ kém giá thêm ${nf(acc.odd_lot_spread_bps / 100, 2)}% mỗi chiều. Cộng lại một vòng khoảng ${nf((acc.commission_bps * 2 + acc.sell_tax_bps + acc.odd_lot_spread_bps * 2) / 100, 2)}%. Lệnh càng nhiều thì càng mất.</p></div>
  <div class="card"><h3>Kỳ vọng thực tế</h3><p>Nếu cách đánh tốt nhất ở dưới lặp lại như quá khứ (không chắc), 100.000 đồng sau 6 năm thành khoảng ${vnd(R.rsi14_oversold.final_vnd)}. Số tiền lãi nhỏ, nên giá trị chính của vốn 100.000 là học quy trình trước khi tăng vốn.</p></div>
</div>

<h2>Ba cách đánh đã backtest (2021 → ${esc(R.rsi14_oversold.end)})</h2>
<div class="grid g3">${kpi("rsi14_oversold")}${kpi("rsi2_pullback")}${kpi("buy_hold_basket")}</div>
<div class="card" style="margin-top:16px"><h3>Giá trị tài khoản theo tháng</h3>
${lineChart([{ name: "RSI14 quá bán", points: navPts("rsi14_oversold") }, { name: "Mua và giữ cả rổ", points: navPts("buy_hold_basket") }], { fmt: (v) => nf(v / 1000, 0) + "k" })}</div>
<div class="card scroll" style="margin-top:16px"><table class="tbl"><thead><tr><th>Cách đánh</th><th class="n">Cuối kỳ</th><th class="n">CAGR</th><th class="n">Sụt tối đa</th><th class="n">Số lệnh</th><th class="n">Thắng</th><th class="n">Phí + trượt giá</th><th class="n">Nếu miễn phí</th></tr></thead><tbody>${cmpRows}</tbody></table></div>

<h2>Phương pháp RSI cho tài khoản nhỏ</h2>
<div class="grid g2">
  <div class="card"><h3>Luật chính: RSI14 quá bán, giữ vài tuần</h3><ol class="steps">
    <li>Chỉ xét mã mua được ít nhất 2 cổ phiếu với vốn hiện có.</li>
    <li>Chỉ xét mã có giá đóng cửa trên SMA200 (xu hướng dài hạn còn đi lên).</li>
    <li>Tín hiệu mua: RSI14 hôm trước dưới 30, hôm nay cắt lên lại từ 30 trở lên.</li>
    <li>Mua giá mở cửa phiên sau. Không mua khi giá đang ở trần.</li>
    <li>Bán khi RSI14 trên 70, hoặc lỗ 7%, hoặc giữ đủ 30 phiên. Sớm nhất bán sau T+2,5.</li>
    <li>Mỗi lúc chỉ giữ 1 mã; nhiều tín hiệu thì chọn mã có RSI thấp nhất.</li>
  </ol></div>
  <div class="card"><h3>Vì sao RSI2 lướt ngắn thua</h3><p>RSI2 dưới 10 có lợi thế khoảng 0,6% sau 5 phiên khi giá trên SMA200, nhưng mỗi vòng lô lẻ tốn khoảng 1%. Kết quả ${nf(R.rsi2_pullback.trades)} lệnh trong 6 năm làm tài khoản còn ${vnd(R.rsi2_pullback.final_vnd)}. Muốn dùng RSI2 cần lô chẵn và phí 0%.</p>
  <h3>Bộ lọc xu hướng</h3><p>Cả hai luật chỉ mua khi giá trên SMA200, vì dữ liệu cho thấy RSI thấp khi giá dưới SMA200 gần như không có lợi thế (xem bảng luật ở mục Thị trường, Cổ phiếu VN).</p></div>
</div>

${extSummary("vn")}
<h2>Cổ phiếu nên theo dõi</h2>
<p>Đây là danh sách lọc theo tiêu chí, xếp theo số tiêu chí đạt, không phải lệnh mua. Tiêu chí: mua được ít nhất 2 cổ với 100.000 đồng, giá trên SMA200, RSI2 dưới 10, thanh khoản 20 phiên trên 50 tỷ. Dữ liệu ngày ${esc(scrDate)}.</p>
<div class="card scroll"><table class="tbl"><thead><tr><th>Mã</th><th class="n">Giá</th><th class="n">Phiên</th><th class="n">Mua được</th><th class="n">RSI14</th><th class="n">RSI2</th><th>Tiêu chí</th><th>Vùng</th></tr></thead><tbody>${screen}</tbody></table></div>
<div class="note">Một lựa chọn khác cho vốn rất nhỏ là chứng chỉ quỹ mở hoặc ETF mô phỏng VN30/VN-Index: mua được từ vài chục nghìn đồng, phân tán sẵn, không phải canh RSI. Hợp với người muốn tích luỹ đều hằng tháng.</div>

<h2>Lệnh gần nhất của luật RSI14</h2>
<div class="card scroll"><table class="tbl"><thead><tr><th>Mã</th><th class="n">SL</th><th class="n">Ngày mua</th><th class="n">Giá mua</th><th class="n">Ngày bán</th><th class="n">Giá bán</th><th class="n">Số phiên</th><th class="n">Lãi/lỗ (đ)</th></tr></thead><tbody>${trades}</tbody></table></div>

${vnRuleCard()}
${taskEvoCard()}
${harnessCard()}
<h2>Giới hạn của kết quả</h2>
<ul class="tight">
  <li>Rổ là ${esc((vn.universe || []).length)} mã lớn đang còn niêm yết hôm nay, nên có thiên lệch sống sót: những mã đã huỷ niêm yết không có trong dữ liệu.</li>
  <li>Giá đã điều chỉnh cổ tức và chia tách theo nguồn dữ liệu của repo; khớp lô lẻ thực tế có thể kém hơn giả định.</li>
  <li>Mã nguồn: <code>src/trading_channels/vn_stocks</code>, chạy lại bằng <code>python scripts/export_web_data.py</code>.</li>
</ul>`;
  return layout({ href: "/chung-khoan-vn", section: "vn", title: "Chứng khoán VN", desc: "RSI cho tài khoản 100.000 đồng: luật, chi phí, backtest và bộ lọc cổ phiếu", body });
}

// ---------- page: Bot Arena ----------
function pageArena() {
  if (!arena) return layout({ href: "/bot-arena", section: "arena", title: "Bot Arena", desc: "Các bot vàng đấu trên cùng dữ liệu", body: `<h1>Bot Arena</h1>${missing("web/data/arena.json", "Chạy <code>python scripts/research_arena.py</code>.")}` });
  const B = arena.bots, order = arena.order, top = order[0], mine = "rsi_kw";
  const rankOf = (k) => order.indexOf(k) + 1;
  const grpPill = (g) => `<span class="pill${g === "của mình" ? " ok" : ""}">${esc(g)}</span>`;
  const rows = order.map((k, i) => { const b = B[k];
    return `<tr data-bot="${esc(k)}"><td class="n">${i + 1}</td><td><b>${esc(b.name)}</b><div class="meta">${esc(b.src)}</div></td><td>${grpPill(b.group)}</td><td class="n">${nf(b.mean_rank, 2)}</td><td class="n">${nf(b.month_wins)}</td><td class="n">${cpct(b.month_avg_pct, 2)}</td><td class="n">${nf(b.month_pos_pct, 0)}%</td><td class="n">${b.beat_hold_months_pct == null ? "–" : nf(b.beat_hold_months_pct, 0) + "%"}</td><td class="n">${cpct(b.total_pct, 0)}</td><td class="n">${pct(b.max_dd_pct, 0, false)}</td><td class="n">${nf(b.sharpe, 2)}</td><td class="n">${nf(b.in_market_pct, 0)}%</td><td><button type="button" class="follow" data-bot="${esc(k)}" aria-pressed="false" title="Theo dõi bot này">☆</button></td></tr>`; }).join("");
  const last = arena.monthly.slice(-24);
  const heat = `<div class="scroll"><table class="tbl heat"><thead><tr><th>Bot</th>${last.map((m) => `<th class="n">${esc(m.month.slice(2).replace("-", "/"))}</th>`).join("")}</tr></thead><tbody>${order.map((k) => `<tr data-bot="${esc(k)}"><td>${esc(B[k].name)}</td>${last.map((m) => { const v = m[k], best = Math.max(...order.map((x) => m[x])); const a = Math.min(Math.abs(v) / 8, 1); return `<td class="n hc${v === best ? " win" : ""}" style="--a:${a.toFixed(2)}" data-s="${v > 0 ? "u" : v < 0 ? "d" : "z"}">${nf(v, 1)}</td>`; }).join("")}</tr>`).join("")}</tbody></table></div>`;
  const yk = order.slice(0, 10).concat(["giu_vang", "rsi_kw"].filter((k) => order.indexOf(k) >= 10));
  const yr = `<div class="scroll"><table class="tbl"><thead><tr><th>Năm</th>${yk.map((k) => `<th class="n" title="${esc(B[k].name)}">${esc(B[k].name.split(" (")[0].replace("trading_rsi", "RSI").slice(0, 16))}</th>`).join("")}</tr></thead><tbody>${arena.yearly.map((y) => { const best = Math.max(...yk.map((k) => y[k])); return `<tr><td>${y.year}</td>${yk.map((k) => `<td class="n${y[k] === best ? " win" : ""}">${cpct(y[k], 1)}</td>`).join("")}</tr>`; }).join("")}</tbody></table></div>`;
  const G = arena.gates, mlName = { rsi_loc_ml: "RSI + bộ lọc hướng 10 phiên (gradient boosting)", mo_hinh_ml: "Mô hình lớn, RSI là đặc trưng (gradient boosting)", rsi_meta_tb: "RSI + meta-label ba rào (López de Prado)", sharpe_net: "Học thẳng Sharpe sau phí (Lim, Zohren, Roberts)" };
  const MLG = Object.fromEntries(Object.entries(G).filter(([, g]) => g.group !== "chỉ báo"));
  const INDG = Object.fromEntries(Object.entries(G).filter(([, g]) => g.group === "chỉ báo"));
  const gateRows = Object.entries(MLG).map(([k, g]) => `<tr><td>${esc(mlName[k] || k)}</td><td class="n">${nf(g.sharpe, 2)}</td><td class="n">${cpct(g.mean_diff_pct, 2)}</td><td class="n">${nf(g.p, 3)}</td><td>${g.passed ? '<span class="pill ok">Qua cổng</span>' : '<span class="pill no">Không qua</span>'}</td></tr>`).join("");
  const anyPass = Object.values(G).some((g) => g.passed), ml = arena.ml, mt = arena.meta_tb;
  const IO = arena.ind_old || {}, ioP = arena.ind_old_period || ["", ""];
  const indRows = Object.entries(INDG).map(([k, g]) => { const o = IO[k] || {}; return `<tr><td>${esc(B[k].name)}<div class="meta">${esc(B[k].src)}</div></td><td class="n">${cpct(B[k].total_pct, 0)}</td><td class="n">${nf(g.sharpe, 2)}</td><td class="n">${nf(g.p, 3)}</td><td class="n">${cpct(o.total_pct, 0)}</td><td class="n">${nf(o.sharpe, 2)}</td><td>${g.passed ? '<span class="pill ok">Qua cổng</span>' : '<span class="pill no">Không qua</span>'}</td></tr>`; }).join("");
  const ia = Object.values(INDG)[0] || {};
  const body = `
<h1>Bot Arena</h1>
<p class="lede">${nf(order.length)} bot vàng đấu trên cùng dữ liệu nến ngày, cùng phí ${nf(arena.cost_pct_side, 2)}% mỗi chiều, cùng cách khớp lệnh, từ ${esc(arena.period[0].slice(0, 7))} tới ${esc(arena.period[1].slice(0, 7))} (${nf(arena.months)} tháng). Mỗi tháng xếp hạng theo lãi tháng đó; bảng dưới xếp theo hạng trung bình.</p>
<div class="grid g4">
  <div class="kpi"><div class="label">Hạng trung bình tốt nhất</div><div class="value" style="font-size:20px">${esc(B[top].name)}</div><div class="sub">hạng ${nf(B[top].mean_rank, 2)} · Sharpe ${nf(B[top].sharpe, 2)}</div></div>
  <div class="kpi"><div class="label">Sharpe cao nhất</div><div class="value" style="font-size:20px">${esc(B[arena.best_sharpe].name)}</div><div class="sub">${nf(B[arena.best_sharpe].sharpe, 2)} · sụt sâu nhất ${pct(B[arena.best_sharpe].max_dd_pct, 0, false)}</div></div>
  <div class="kpi"><div class="label">Bot của mình</div><div class="value">hạng ${nf(rankOf(mine))}/${nf(order.length)}</div><div class="sub">Sharpe ${nf(B[mine].sharpe, 2)} · sụt ${pct(B[mine].max_dd_pct, 0, false)}</div></div>
  <div class="kpi"><div class="label">Cải tiến qua cổng</div><div class="value">${nf(Object.values(G).filter((g) => g.passed).length)}/${nf(Object.keys(G).length)}</div><div class="sub">${nf(Object.keys(MLG).length)} cách học máy, ${nf(Object.keys(INDG).length)} bản chỉ báo</div></div>
</div>
<div class="note">${anyPass ? "Có cách học máy qua cổng, xem bảng bên dưới." : `Chưa bot nào thắng chắc giữ vàng. Bot RSI của mình sụt ít hơn giữ vàng (${pct(B[mine].max_dd_pct, 0, false)} so với ${pct(B.giu_vang.max_dd_pct, 0, false)}) nhưng lãi ít hơn nhiều. Không cách học máy hay bản chỉ báo nào thắng bot RSI gốc một cách chắc chắn.`}</div>

<h2>Bảng xếp hạng</h2>
<div class="card scroll" id="arena"><table class="tbl" id="arena-table"><thead><tr><th class="n">#</th><th>Bot</th><th>Nhóm</th><th class="n">Hạng TB</th><th class="n">Tháng nhất</th><th class="n">Lãi tháng TB</th><th class="n">Tháng lãi</th><th class="n">Hơn giữ vàng</th><th class="n">Tổng</th><th class="n">Sụt sâu nhất</th><th class="n">Sharpe</th><th class="n">Có lệnh</th><th></th></tr></thead><tbody>${rows}</tbody></table>
<p class="meta arena-acct">Bấm ☆ để theo dõi bot. <a href="${link("/tai-khoan")}">Đăng nhập</a> để lưu danh sách theo dõi vào tài khoản; chưa đăng nhập thì lưu trên trình duyệt này.</p></div>

<h2>Đường tài sản</h2>
<div class="card"><div class="arena-legend" role="group" aria-label="Chọn bot để vẽ"></div><div class="arena-chart" aria-label="Đường tài sản các bot"></div><p class="meta">Bắt đầu = 1, giá trị cuối tuần. Bấm tên bot để bật, tắt. Thang log.</p></div>

<h2>24 tháng gần nhất</h2>
<div class="card">${heat}<p class="meta">Lãi mỗi tháng (%). Ô viền sáng là bot đứng nhất tháng đó.</p></div>

<h2>Từng năm (10 bot hạng cao nhất)</h2>
<div class="card">${yr}</div>

<h2>Thêm chỉ báo cho bot RSI</h2>
<div class="card"><p>Theo hướng algo trading, mình thử 7 cách gắn thêm chỉ báo vào bot RSI, khai báo trước khi chạy, tham số mặc định của tác giả, không dò. Thử 7 bản cùng lúc thì dễ có bản thắng nhờ may, nên ngưỡng p chia 7: phải dưới ${nf(ia.alpha, 4)} và Sharpe cao hơn bot RSI gốc (${nf(B[mine].sharpe, 2)}). Cột bên phải chạy lại trên ${esc(ioP[0])} → ${esc(ioP[1])}, giai đoạn vàng đi ngang và giảm, để xem cải tiến có còn khi thị trường đổi tính.</p>
<div class="scroll"><table class="tbl"><thead><tr><th>Bản</th><th class="n">Tổng 2019–2026</th><th class="n">Sharpe</th><th class="n">p so với RSI</th><th class="n">Tổng 2011–2018</th><th class="n">Sharpe</th><th>Kết quả</th></tr></thead><tbody>${indRows}<tr><td>Bot RSI gốc</td><td class="n">${cpct(B[mine].total_pct, 0)}</td><td class="n">${nf(B[mine].sharpe, 2)}</td><td class="n">–</td><td class="n">${cpct((IO.rsi_kw || {}).total_pct, 0)}</td><td class="n">${nf((IO.rsi_kw || {}).sharpe, 2)}</td><td></td></tr><tr><td>Giữ vàng</td><td class="n">${cpct(B.giu_vang.total_pct, 0)}</td><td class="n">${nf(B.giu_vang.sharpe, 2)}</td><td class="n">–</td><td class="n">${cpct((IO.giu_vang || {}).total_pct, 0)}</td><td class="n">${nf((IO.giu_vang || {}).sharpe, 2)}</td><td></td></tr></tbody></table></div>
<ul class="tight">
  <li><b>Phá đỉnh 20 phiên</b> lãi nhiều nhất giai đoạn 2019–2026 (${cpct(B.rsi_breakout.total_pct, 0)}, Sharpe ${nf(B.rsi_breakout.sharpe, 2)}) nhưng p = ${nf(INDG.rsi_breakout.p, 2)}, và ở 2011–2018 lại thua bot gốc. Phần lãi thêm đến từ nhịp vàng tăng dài, không phải lợi thế bền.</li>
  <li><b>Bỏ phiếu 4 bot</b> ổn định nhất qua hai giai đoạn: 2011–2018 lãi ${cpct((IO.bo_phieu || {}).total_pct, 0)} khi giữ vàng lỗ, nhưng 2019–2026 Sharpe thấp hơn bot gốc. Đây là ứng viên đáng theo dõi tiếp, chưa đủ bằng chứng để thay.</li>
  <li><b>ADX và thoát theo Supertrend</b> làm bot kém hẳn: lọc ADX bỏ mất nhiều lệnh hồi trong xu hướng; Supertrend thoát quá sớm.</li>
</ul>
<p class="meta">Nguồn chỉ báo: ADX của J. Welles Wilder ("New Concepts in Technical Trading Systems", 1978); MACD của Gerald Appel; Supertrend và Donchian theo công thức công khai; tự viết lại, không chép script.</p></div>

<h2>Huấn luyện mô hình theo tác vụ trading: kết quả</h2>
<div class="card"><p>Mình thử 4 cách dùng học máy với RSI, đều huấn luyện lại đầu mỗi năm chỉ bằng dữ liệu trước năm đó, cấu hình cố định không dò. Cổng viết trước khi chạy: chỉ thay bot RSI nếu lãi tháng hơn với p một phía dưới ${nf(arena.alpha, 2)} và Sharpe cao hơn (bot RSI: ${nf(B[mine].sharpe, 2)}).</p>
<div class="scroll"><table class="tbl"><thead><tr><th>Cách</th><th class="n">Sharpe</th><th class="n">Lãi tháng hơn RSI</th><th class="n">p</th><th>Kết quả</th></tr></thead><tbody>${gateRows}</tbody></table></div>
<ul class="tight">
  <li><b>Dự báo hướng 10 phiên</b> từ ${nf(ml.n_features)} đặc trưng (RSI, EMA, ATR, MACD, Bollinger, lợi suất, DXY, VIX, bạc, dầu): AUC ngoài mẫu ${nf(ml.auc, 3)}, đoán đúng ${nf(ml.hit_pct, 1)}%, trong khi chỉ đoán "tăng" đã đúng ${nf(ml.base_up_pct, 1)}%. Gần như không có tín hiệu.</li>
  <li><b>Meta-label ba rào:</b> ${nf(mt.n_events)} sự kiện RSI, tỷ lệ thắng gốc ${nf(mt.win_base_pct, 1)}%; mô hình phụ chọn ${nf(mt.taken_pct, 1)}% sự kiện và tỷ lệ thắng của nhóm được chọn chỉ lên ${nf(mt.win_taken_pct, 1)}% (AUC ${nf(mt.auc, 3)}). Vì lãi của bot RSI dồn vào vài lệnh lớn, lọc bớt lệnh thì dễ bỏ mất đúng các lệnh đó.</li>
  <li><b>Học thẳng Sharpe:</b> mô hình tự học cách đứng gần như ngoài thị trường (vị thế trung bình gần 0), sụt ít nhưng gần như không lãi.</li>
</ul>
<p class="meta">Cách làm theo López de Prado, "Advances in Financial Machine Learning" (2018, chương 3: nhãn ba rào và meta-labeling); Lim, Zohren, Roberts, "Enhancing Time Series Momentum Strategies Using Deep Neural Networks" (2019); Zhang, Zohren, Roberts, "Deep Learning for Portfolio Optimization" (2020). Tự cài lại bằng scikit-learn và numpy, chạy trên máy miễn phí.</p></div>

<h2>Luật chơi</h2>
<div class="card"><ul class="tight">
  <li>Tín hiệu ở giá đóng cửa, vào lệnh giá mở hôm sau; phí ${nf(arena.cost_pct_side, 2)}% mỗi chiều; không đòn bẩy; chưa tính phí qua đêm.</li>
  <li>Bot TradingView là bản tự viết lại của các chiến lược mẫu có sẵn (MA Cross, MACD Strategy, Supertrend Strategy, Bollinger Bands Strategy) với tham số mặc định. Script trả phí hoặc đóng mã không lấy được.</li>
  <li>EA M15 chạy trên khung khác nên ở trang <a href="${link("/xauusd-backtest")}">Backtest</a>, không đưa vào bảng này.${bres && bres.vote && bres.vote.check && bres.vote.check.adopt ? ` Bỏ phiếu 4 bot ở đây không thắng bot RSI ngày, nhưng khi dùng làm bộ lọc chiều cho EA M15 thì qua cổng (Sharpe ${nf(bres.vote.rows.that.sharpe, 2)} lên ${nf(bres.vote.rows.bo_phieu_loc.sharpe, 2)} với spread thật), nên EA 1.20 dùng nó.` : ""}</li>
  <li>${esc(arena.data)}. Mã nguồn <code>scripts/research_arena.py</code>. Cập nhật ${esc(arena.generated_at)}.</li>
</ul></div>`;
  return layout({ href: "/bot-arena", section: "arena", title: "Bot Arena", desc: "Các bot vàng đấu trên cùng dữ liệu, xếp hạng theo tháng", body });
}

// ---------- page: Kiến trúc ----------
const ARCH = {
  cols: ["Dữ liệu", "Đặc trưng", "Tín hiệu và bộ lọc", "Quản lý lệnh", "Chạy lệnh", "Kiểm chứng và đầu ra"],
  nodes: [
    ["d_oanda", 0, "Nến OANDA", "M15 và ngày, 2010–nay", "dùng", "Giá vàng OANDA 5 phút trên Hugging Face, gộp lên M15 cho EA và lên ngày cho bot ngày."],
    ["d_tick", 0, "Spread thật", "tick 2021–2026", "dùng", "Bộ tick CarlosSilva1/xauusd-ticks (CC-BY-4.0): spread trung vị 0,38 USD/oz, cao nhất 21–23 giờ UTC."],
    ["d_macro", 0, "Vĩ mô", "DXY, lợi suất, VIX", "dùng", "Dùng cho dự báo vĩ mô và 28 đặc trưng học máy."],
    ["d_cal", 0, "Lịch tin Mỹ", "CPI, NFP, FOMC", "dùng", "383 khung giờ tin quan trọng từ 2016; EA đọc lịch kinh tế của MT5."],
    ["f_rsi", 1, "RSI14", "và phân kỳ", "dùng", "Lõi của bot: vào lệnh khi RSI hồi rồi cắt lại 45 (mua) hoặc 55 (bán)."],
    ["f_trend", 1, "EMA200", "H1, H4, ngày", "dùng", "Lọc xu hướng: chỉ mua trên EMA200, chỉ bán dưới. Chỉ dùng nến đã đóng."],
    ["f_atr", 1, "ATR14", "đo biến động", "dùng", "Đặt dừng lỗ và khoảng nhồi lệnh theo biến động thật."],
    ["f_ml", 1, "28 đặc trưng", "cho học máy", "thử, bỏ", "RSI, EMA, MACD, Bollinger, lợi suất, DXY, VIX... đưa vào gradient boosting. AUC ngoài mẫu khoảng 0,5."],
    ["s_rule", 2, "Luật RSI PK", "tín hiệu vào lệnh", "dùng", "Tham số mặc định của hướng dẫn EA. Dò lại tham số mỗi năm (walk-forward) thua bộ mặc định."],
    ["flt_news", 2, "Chặn giờ tin", "trước 30, sau 90 phút", "dùng", "Sharpe 0,59 lên 0,70, sụt sâu nhất −53% còn −45% (2018–2026)."],
    ["flt_ml", 2, "Bộ lọc học máy", "meta-label, ba rào", "thử, bỏ", "4 cách thử đều kém RSI gốc, không qua cổng p < 0,05."],
    ["flt_vote", 2, "Bỏ phiếu D1", "4 bot, từ 2 phiếu", "dùng", "EA 1.20: từ 2 phiếu cùng chiều mới mở lệnh theo chiều đó. Spread thật 2021–2026: Sharpe 0,53 lên 1,35, sụt sâu nhất −57% còn −22%; qua thêm kiểm tra 2016–2021."],
    ["flt_ind", 2, "6 chỉ báo khác", "ADX, MACD, phá đỉnh…", "thử, bỏ", "Thử thêm ADX, EMA50/200, thoát Supertrend, phá đỉnh 20 phiên, MACD, lọc biến động trên bot ngày; ngưỡng p chia 7, không bản nào qua cổng."],
    ["flt_spread", 2, "Lọc spread", "ngưỡng 0,5 và 0,8", "tắt", "Với spread thật, lọc spread làm kết quả kém đi nên EA để tắt."],
    ["r_size", 3, "Lot theo rủi ro", "0,25% mỗi lệnh", "dùng", "1 lot cố định như người bán cháy tài khoản trong 10 năm; rủi ro 1% cũng cháy."],
    ["r_dca", 3, "DCA dương", "tối đa 6 lệnh", "dùng", "Chỉ nhồi khi giá đã đi đúng hướng; mỗi cụm có dừng lỗ chặn."],
    ["r_exit", 3, "Thoát lệnh", "dừng lỗ, bám 3 ATR", "dùng", "Chặn lỗ khoảng 1 ATR từ điểm vào; khi có lãi, dời dừng lỗ theo 3 ATR."],
    ["r_cap", 3, "Chặn lỗ ngày", "2% và 3%", "tắt", "Cắt đúng lúc giá hồi nên làm kết quả kém đi; để tắt."],
    ["x_py", 4, "Engine Python", "backtest M15 và ngày", "dùng", "Khớp giá mở nến sau, ask = bid + spread, có test chống nhìn trước tương lai."],
    ["x_mt5", 4, "EA MT5 1.20", "KW_RSI_PK_DCA.mq5", "chờ", "Mã đã sẵn (có bộ lọc bỏ phiếu D1), chờ compile (F7) và chạy trên MT5 demo."],
    ["v_gate", 5, "Cổng kiểm chứng", "walk-forward, p < 0,05", "dùng", "Mọi thay đổi phải hơn bản cũ ngoài mẫu với p một phía dưới 0,05, cổng viết trước khi chạy."],
    ["o_arena", 5, "Bot Arena", "19 bot, xếp theo tháng", "dùng", "So bot của mình và các bản cải tiến với giữ vàng, chiến lược mẫu TradingView và luật kinh điển."],
    ["o_live", 5, "MT5 chạy thật", "tài khoản demo", "chờ", "EA KW_LivePublisher gửi lệnh lên web khi có secret LIVE_PUSH_TOKEN."],
  ],
  edges: [["d_oanda", "f_rsi"], ["d_oanda", "f_trend"], ["d_oanda", "f_atr"], ["d_macro", "f_ml"], ["d_oanda", "f_ml"], ["d_cal", "flt_news"], ["d_tick", "flt_spread"], ["d_tick", "x_py"],
    ["f_rsi", "s_rule"], ["f_trend", "s_rule"], ["f_ml", "flt_ml"], ["f_rsi", "flt_ml"], ["f_atr", "r_exit"], ["f_atr", "r_dca"],
    ["s_rule", "flt_news"], ["s_rule", "flt_ml"], ["s_rule", "flt_spread"], ["s_rule", "flt_ind"], ["flt_ind", "r_size"], ["s_rule", "flt_vote"], ["flt_vote", "r_size"], ["d_oanda", "flt_vote"], ["flt_news", "r_size"], ["flt_ml", "r_size"], ["flt_spread", "r_size"], ["r_size", "r_dca"], ["r_dca", "r_exit"], ["r_exit", "r_cap"],
    ["r_exit", "x_py"], ["r_exit", "x_mt5"], ["r_cap", "x_py"], ["x_py", "v_gate"], ["x_mt5", "o_live"], ["v_gate", "o_arena"], ["v_gate", "s_rule"]],
};
// ---------- pipeline lướt sóng: RSI làm bộ lọc, mô hình lớn hơn quyết định ----------
const swr = readJson(path.join(ROOT, "data/swing_research.json"));
function swingArch() {
  const T = swr ? Object.fromEntries(swr.tasks.map((t) => [t.h, t])) : {};
  const t12 = T[12] || {}, t24 = T[24] || {};
  const ev = (t) => (t.su_kien || {}), cv = (t, c) => (t.su_kien_theo_do_tin || []).find((x) => x.coverage === c) || {};
  const big = (t) => (t.gbm_lon || []).find((x) => x.coverage === 1) || {};
  const pc = (x) => (x == null ? "–" : nf(x * 100, 1) + "%");
  const passed = !!(t12.passed || t24.passed);
  const SW = {
    cols: ["Dữ liệu", "Tầng 1: bộ lọc", "Tầng 2: đặc trưng", "Tầng 3: mô hình", "Quyết định", "Kiểm chứng"],
    nodes: [
      ["p_h1", 0, "Nến H1", "OANDA 2015–2026", "dùng", "Giá vàng theo giờ, dùng cho RSI, EMA200, ATR và đặc trưng giờ."],
      ["p_d1", 0, "Nến ngày", "cho 4 bot bỏ phiếu", "dùng", "Nến ngày OANDA cho RSI ngày, EMA50/200, Supertrend, Donchian."],
      ["p_news", 0, "Tin tức, lịch Mỹ", "văn bản theo giờ", "chờ", "Web mới lưu tin từ 17/12/2026. Chưa có kho tin theo giờ miễn phí cho 2019–2026."],
      ["p_rsi", 1, "RSI H1 cắt 45/55", "theo EMA200 H1", "dùng", `Sự kiện vào lệnh: khoảng ${nf(ev(t12).per_year, 0)} lần mỗi năm.`],
      ["p_vote", 1, "Bỏ phiếu 4 bot D1", "từ 2 phiếu cùng chiều", "dùng", `Chỉ giữ tín hiệu cùng chiều phiếu. Một mình phiếu đoán đúng ${pc((t12.bo_phieu || {}).acc)} ở 12 giờ, ${pc((t24.bo_phieu || {}).acc)} ở 24 giờ, trên ${nf((t12.bo_phieu || {}).coverage_pct, 0)}% số giờ.`],
      ["p_feat", 2, "Đặc trưng giờ", "RSI, ATR, biên 24h, giờ", "dùng", "Lợi nhuận nhiều khung, RSI và độ dốc, khoảng cách EMA50/200, ATR%, vị trí trong biên 24 giờ, giờ trong ngày, thứ, phiếu ngày."],
      ["p_llm", 2, "LLM chấm tin", "gpt-oss-120b, Workers AI", "ghi", "Mỗi 3 giờ chấm tin mới thành điểm -2..2 cho vàng và chứng khoán VN, kèm mức liên quan. Chạy trên Workers AI bằng mô hình miễn phí, tự giới hạn 3.000 neuron mỗi ngày. Không backtest được cho quá khứ vì mô hình đã đọc dữ liệu tới ngày cắt; chỉ kiểm tra tới bằng nhật ký."],
      ["p_meta", 3, "Mô hình phụ", "chấm tín hiệu đúng, sai", passed ? "dùng" : "thử, bỏ", `Gradient boosting học trên sự kiện các năm trước. 12 giờ: nhóm tự tin nhất 10% đúng ${pc(cv(t12, 0.1).acc)} trên ${nf(cv(t12, 0.1).n)} lệnh, nhưng luôn đoán tăng trên cùng các lệnh đó cũng đúng ${pc(cv(t12, 0.1).maj_acc)}.`],
      ["p_big", 3, "Mô hình giờ", "đoán mọi giờ", "thử, bỏ", `Đúng ${pc(big(t12).acc)} ở 12 giờ và ${pc(big(t24).acc)} ở 24 giờ, so với luôn đoán tăng ${pc((t12.luon_tang || {}).acc)} và ${pc((t24.luon_tang || {}).acc)}.`],
      ["p_dec", 4, "Vào khi tự tin", "ngưỡng đặt từ năm trước", passed ? "dùng" : "thử, bỏ", "Chỉ vào lệnh khi mô hình phụ tự tin; ngưỡng lấy từ các năm trước, không từ chính năm kiểm tra."],
      ["p_ea", 4, "EA 1.20", "lọc chiều bỏ phiếu D1", "dùng", "Bản đang dùng: EA M15 chỉ mở lệnh theo chiều phiếu ngày, đã qua cổng ngày 20/12."],
      ["p_gate", 5, "Cổng walk-forward", "2019–2026, p < 0,05", "dùng", "Hơn luôn đoán tăng trên cùng sự kiện, p một phía dưới 0,05, nhóm có ít nhất 100 sự kiện."],
      ["p_fwd", 5, "Nhật ký tới", "ghi điểm LLM từ 22/12", "ghi", "Điểm LLM được lưu mỗi 3 giờ và chép về repo mỗi ngày. Sau khoảng 120 phiên chấm lại: điểm vàng của ngày có đoán đúng chiều vàng phiên sau hơn đoán luôn tăng và hơn điểm từ khoá hay không. Chưa qua thì không vào lệnh. Đây là cách duy nhất kiểm LLM mà không nhìn trước."],
    ],
    edges: [["p_h1", "p_rsi"], ["p_h1", "p_feat"], ["p_d1", "p_vote"], ["p_news", "p_llm"], ["p_rsi", "p_meta"], ["p_vote", "p_meta"], ["p_feat", "p_meta"], ["p_llm", "p_meta"],
      ["p_feat", "p_big"], ["p_vote", "p_big"], ["p_meta", "p_dec"], ["p_big", "p_dec"], ["p_vote", "p_ea"], ["p_dec", "p_gate"], ["p_ea", "p_gate"], ["p_llm", "p_fwd"], ["p_gate", "p_rsi"]],
  };
  const row = (t, label) => { const e = ev(t), a = cv(t, 0.5), b = cv(t, 0.1); return `<tr><td>${label}</td><td class="n">${pc((t.luon_tang || {}).acc)}</td><td class="n">${pc(big(t).acc)}</td><td class="n">${pc((t.bo_phieu || {}).acc)}</td><td class="n">${pc(e.acc)} <span class="meta">(${nf(e.n)})</span></td><td class="n">${pc(a.acc)} <span class="meta">(${nf(a.n)}, tăng ${pc(a.maj_acc)})</span></td><td class="n">${pc(b.acc)} <span class="meta">(${nf(b.n)}, tăng ${pc(b.maj_acc)})</span></td></tr>`; };
  return `<h2>Pipeline lướt sóng: RSI làm bộ lọc, mô hình lớn quyết định</h2>
<p class="lede">Thiết kế cho lướt sóng nửa ngày và 1 ngày. RSI và bỏ phiếu khung ngày lọc ra thời điểm đáng xét, mô hình lớn hơn chấm từng tín hiệu, LLM đọc tin để thêm đặc trưng. Phần LLM đã bắt đầu ghi nhật ký trên Workers AI từ 22/12 và chỉ kiểm được từ nay về sau.</p>
${archBlock(SW, "arch-swing", "p_meta", ["p_gate", "p_rsi"], "Pipeline lướt sóng")}
${swr ? `<div class="card"><h3>${passed ? "Có tầng qua cổng" : "Kết quả walk-forward 2019–2026: chưa tầng nào qua cổng"}</h3>
<div class="scroll"><table class="tbl"><thead><tr><th>Chân trời</th><th class="n">Luôn đoán tăng</th><th class="n">Mô hình giờ</th><th class="n">Bỏ phiếu D1</th><th class="n">Pipeline, mọi tín hiệu</th><th class="n">Tự tin 50%</th><th class="n">Tự tin 10%</th></tr></thead><tbody>${row(t12, "12 giờ")}${row(t24, "24 giờ")}</tbody></table></div>
<p>Trong ngoặc là số lệnh, và tỷ lệ đúng nếu chỉ đoán tăng trên đúng các lệnh đó. Nhóm tự tin đúng nhiều hơn vì nó chọn lúc vàng đang tăng, không phải vì đoán giỏi hơn: so với đoán tăng trên cùng lệnh thì không hơn rõ (p ${nf(cv(t12, 0.5).p_vs_maj, 2)} ở 12 giờ). 90% ở khung nửa ngày tới 1 ngày không thấy ở đâu trong dữ liệu; một kết quả như vậy thường là dấu hiệu rò dữ liệu tương lai.</p>
<p class="meta">So với trước: theo giờ tốt nhất 55%, theo ngày 63% ở nhóm tự tin nhỏ. Khung ${esc(swr.range[0].slice(0, 10))} → ${esc(swr.range[1].slice(0, 10))}, năm kiểm tra ${esc(swr.test_years[0])}–${esc(swr.test_years[swr.test_years.length - 1])}, ngưỡng tự tin đặt từ các năm trước. Mã nguồn <code>scripts/research_swing.py</code>. Cập nhật ${esc(swr.generated_utc)}.</p></div>` : ""}`;
}

function archBlock(DEF, domId, first, loop, label) {
  const W = 1260, colW = W / DEF.cols.length, nw = 184, nh = 56, top = 64, gap = 22;
  const pos = {};
  const byCol = DEF.cols.map((_, c) => DEF.nodes.filter((n) => n[1] === c));
  const H = top + Math.max(...byCol.map((l) => l.length)) * (nh + gap) + 20;
  byCol.forEach((list, c) => { const total = list.length * (nh + gap) - gap, y0 = top + (H - top - 20 - total) / 2; list.forEach((n, i) => { pos[n[0]] = { x: c * colW + (colW - nw) / 2, y: y0 + i * (nh + gap) }; }); });
  const st = { "dùng": "on", "thử, bỏ": "off", "tắt": "mute", "chờ": "wait", "ghi": "wait" };
  const edges = DEF.edges.map(([a, b], i) => { const A = pos[a], Bp = pos[b]; let d;
    if (loop && a === loop[0] && b === loop[1]) { const x1 = A.x + nw / 2, y1 = A.y, x2 = Bp.x + nw / 2, y2 = Bp.y; d = `M${x1},${y1} C${x1},${18} ${x2},${18} ${x2},${y2}`; }
    else { const x1 = A.x + nw, y1 = A.y + nh / 2, x2 = Bp.x, y2 = Bp.y + nh / 2; if (x2 <= x1) { d = `M${A.x + nw / 2},${A.y + nh} L${Bp.x + nw / 2},${Bp.y}`; } else { const mx = (x1 + x2) / 2; d = `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`; } }
    return `<path class="edge" data-a="${a}" data-b="${b}" d="${d}" style="--d:${(i % 7) * 0.35}s"/>`; }).join("");
  const nodes = DEF.nodes.map(([id, , t, sub, s]) => { const p = pos[id]; return `<g class="node ${st[s]}" data-id="${id}" tabindex="0" role="button" aria-label="${esc(t)}: ${esc(sub)}, ${esc(s)}" transform="translate(${p.x.toFixed(1)},${p.y.toFixed(1)})"><rect width="${nw}" height="${nh}" rx="6"/><path class="corner" d="M0,12 V0 H12 M${nw - 12},${nh} H${nw} V${nh - 12}"/><text class="nt" x="12" y="23">${esc(t)}</text><text class="ns" x="12" y="42">${esc(sub)}</text><circle class="dot" cx="${nw - 14}" cy="16" r="4"/></g>`; }).join("");
  const heads = DEF.cols.map((c, i) => `<text class="colh" x="${(i * colW + colW / 2).toFixed(1)}" y="40" text-anchor="middle">${String(i + 1).padStart(2, "0")} · ${esc(c.toUpperCase())}</text>`).join("");
  const data = Object.fromEntries(DEF.nodes.map(([id, , t, sub, s, d]) => [id, { t, sub, s, d }]));
  const f = data[first];
  return `<div class="card arch" id="${domId}" data-first="${esc(first)}" data-nodes="${esc(JSON.stringify(data))}">
<div class="arch-legend"><span class="lg on">đang dùng</span><span class="lg wait">chờ chạy hoặc đang ghi nhật ký</span><span class="lg off">thử, không qua cổng</span><span class="lg mute">đang tắt</span><button type="button" class="arch-play" aria-pressed="true">Dừng dòng chảy</button></div>
<div class="arch-scroll"><svg class="arch-svg" viewBox="0 0 ${W} ${H.toFixed(0)}" role="img" aria-label="${esc(label)}">
<defs><pattern id="${domId}-grid" width="24" height="24" patternUnits="userSpaceOnUse"><path d="M24 0H0V24" fill="none" class="gridl"/></pattern><filter id="glow" x="-30%" y="-30%" width="160%" height="160%"><feGaussianBlur stdDeviation="3" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter></defs>
<rect width="${W}" height="${H.toFixed(0)}" fill="url(#${domId}-grid)"/>${heads}<g class="edges">${edges}</g><g class="nodes">${nodes}</g></svg></div>
<div class="arch-info" aria-live="polite"><div class="ai-k">// chọn một khối</div><div class="ai-t">${esc(f.t)}</div><p class="ai-d">${esc(f.d)}</p></div>
</div>`;
}
function pageArch() {
  const body = `
<h1>Kiến trúc trading_rsi</h1>
<p class="lede">Đường đi của một lệnh, từ dữ liệu tới MT5. Bấm vào từng khối để xem nó làm gì và đã được kiểm chứng ra sao. Khối mờ là thứ đã thử rồi bỏ hoặc đang tắt.</p>
${archBlock(ARCH, "arch", "s_rule", ["v_gate", "s_rule"], "Sơ đồ kiến trúc trading_rsi")}
${swingArch()}
<h2>Đọc sơ đồ thế nào</h2>
<div class="grid g2">
<div class="card"><h3>Luồng chính</h3><p>Nến OANDA cho RSI, EMA200 và ATR. Luật RSI PK sinh tín hiệu; tín hiệu qua bộ chặn giờ tin Mỹ, rồi tới phần quản lý lệnh: lot theo 0,25% rủi ro, nhồi DCA dương, dừng lỗ ATR. Từ bản 1.20, EA chỉ mở lệnh theo chiều bỏ phiếu khung ngày. Cùng một luật chạy ở engine Python để backtest và ở EA MT5 để chạy thật.</p></div>
<div class="card"><h3>Vòng kiểm chứng</h3><p>Đường cong trên cùng là vòng lặp: mọi thay đổi (tham số, bộ lọc, mô hình) phải qua cổng walk-forward rồi mới quay lại luật. Đã thử dò tham số mỗi năm, chặn lỗ ngày, lọc spread và 4 cách học máy và 7 bản chỉ báo; qua cổng có bộ chặn giờ tin và bộ lọc bỏ phiếu khung ngày cho EA M15. Kết quả từng bot ở <a href="${link("/bot-arena")}">Bot Arena</a>.</p></div>
</div>`;
  return layout({ href: "/kien-truc", section: "research", title: "Kiến trúc trading_rsi", desc: "Sơ đồ tương tác: dữ liệu, tín hiệu, bộ lọc, quản lý lệnh, MT5", body });
}

// ---------- page: Tài khoản ----------
function pageAccount() {
  const body = `
<h1>Tài khoản</h1>
<div class="acct-page" id="acct">
<div class="card acct-out" hidden><p>Đang đăng nhập với tên <b class="acct-u"></b>.</p><p class="meta">Bot đang theo dõi: <span class="acct-f">chưa có</span>. Chọn bot ở <a href="${link("/bot-arena")}">Bot Arena</a>.</p><button type="button" class="btn acct-logout">Đăng xuất</button></div>
<div class="grid g2 acct-in">
<form class="card acct-form" data-mode="login"><h3>Đăng nhập</h3><label>Tên<input name="username" autocomplete="username" required minlength="3" maxlength="24" pattern="[A-Za-z0-9_]{3,24}"></label><label>Mật khẩu<input name="password" type="password" autocomplete="current-password" required minlength="8" maxlength="128"></label><button class="btn" type="submit">Đăng nhập</button><p class="acct-msg" role="alert"></p></form>
<form class="card acct-form" data-mode="register"><h3>Đăng ký</h3><label>Tên<input name="username" autocomplete="username" required minlength="3" maxlength="24" pattern="[A-Za-z0-9_]{3,24}"></label><label>Mật khẩu (ít nhất 8 ký tự)<input name="password" type="password" autocomplete="new-password" required minlength="8" maxlength="128"></label><button class="btn" type="submit">Tạo tài khoản</button><p class="acct-msg" role="alert"></p></form>
</div>
<p class="meta">Chỉ cần tên và mật khẩu, không cần email. Mật khẩu được băm (PBKDF2-SHA256, 100.000 vòng, muối riêng) trước khi lưu, không ai đọc lại được. Vì không có email nên chưa có cách lấy lại mật khẩu: hãy ghi nhớ hoặc dùng trình quản lý mật khẩu. Tài khoản hiện dùng để lưu bot bạn theo dõi trong Bot Arena.</p>
</div>`;
  return layout({ href: "/tai-khoan", section: "", title: "Tài khoản", desc: "Đăng nhập, đăng ký", body });
}

// ---------- page: Nghiên cứu ----------
function pageResearch() {
  const body = `
<h1>Nghiên cứu ý tưởng kỹ thuật</h1>
<p class="lede">Những ý tưởng đang thử, kèm cách kiểm chứng. Mỗi mục ghi rõ đã có bằng chứng hay mới là giả thuyết.</p>

<h2>1. Backtest không nhìn trước tương lai</h2>
<div class="card"><p>Lỗi phổ biến nhất khi backtest đa khung là dùng EMA H4 của nến H4 chưa đóng. Engine chỉ đưa vào giá trị khung lớn sau khi nến đó đã đóng, và có test cắt cụt lịch sử: kết quả tới ngày X không đổi khi thêm dữ liệu sau ngày X.</p>
<pre><code>python -m pytest tests/test_xauusd_channel.py tests/test_vn_stocks_channel.py</code></pre><p><span class="pill ok">Đã có test</span></p></div>

<h2>2. Nến M15 so với tick thật</h2>
<div class="card"><p>Backtest nến giả định thứ tự giá trong nến và spread cố định. Strategy Tester với tick thật mô phỏng spread giãn lúc ra tin. Cách làm: chạy cùng chiến lược ở cả hai, so số cụm và lãi ròng; lệch trên 10% thì tin MT5 và tìm nguyên nhân (thường là spread và swap).</p><p><span class="pill">Chờ chạy MT5 trên Windows</span></p></div>

<h2>3. Chống tối ưu quá mức</h2>
<div class="card"><p>Mỗi tham số (45/55, 1 ATR, 6 lệnh, 3 ATR) tìm trên cùng một năm dữ liệu dễ khớp may mắn. Repo đã có thước đo ở bản nghiên cứu v10: Deflated Sharpe Ratio (phạt số lần thử) và Probability of Backtest Overfitting (chia dữ liệu nhiều cách, xem cấu hình tốt nhất trong mẫu có còn tốt ngoài mẫu). Bước tiếp theo là áp hai thước đo này cho lưới tham số XAUUSD, kiểm tra theo từng năm 2019–2026 thay vì chỉ 2026.</p><p><span class="pill">Giả thuyết, chưa chạy</span></p></div>

<h2>4. Mô hình dự báo làm bộ lọc, không làm bot</h2>
<div class="card"><p>Kronos (mô hình nền cho nến, 102 triệu tham số) và Chronos-2 dự báo được đường giá, nhưng tự nó không quản lý lệnh. Ý tưởng: giữ nguyên bộ quản lý lệnh của EA (dừng lỗ, nhồi, trailing), chỉ thay lọc EMA200 bằng hướng dự báo của mô hình, rồi so trên cùng dữ liệu và cùng chi phí. Nếu không hơn EMA200 sau phí thì bỏ.</p><p><span class="pill">Giả thuyết, chưa chạy</span></p></div>

<h2>5. Rủi ro của grid và martingale</h2>
<div class="card"><p>Grid DCA âm nhồi khi giá đi ngược nên đường equity mượt cho tới khi gặp một xu hướng dài thì mất gần hết. Trên dữ liệu giả lập, cấu hình grid trong repo cháy tài khoản ở một nhịp giật mạnh, trong khi DCA dương (chỉ nhồi khi giá đã đi đúng) luôn có dừng lỗ chặn mức lỗ của mỗi cụm. Đó là lý do bản mở tắt grid mặc định.</p><p><span class="pill ok">Đã thấy trên dữ liệu giả lập</span></p></div>

<h2>6. Vốn nhỏ ở chứng khoán VN</h2>
<div class="card"><p>Với 100.000 đồng, chi phí lô lẻ (khoảng 1% mỗi vòng) lớn hơn lợi thế ngắn hạn của hầu hết tín hiệu. Hướng tiếp: đo chênh giá lô lẻ thật từ bảng giá, thử luật “tích luỹ đều + chỉ bán khi RSI14 &gt; 80”, và mở rộng rổ để giảm thiên lệch sống sót.</p><p><span class="pill">Đang làm</span></p></div>

<h2>Thử nghiệm tiếp theo</h2>
<ol class="steps">
  <li>Chạy backtest XAUUSD 2026 trên dữ liệu OANDA và so với số người bán.</li>
  <li>Biên dịch EA mở, chạy Strategy Tester tick thật, so với engine Python.</li>
  <li>Kiểm tra từng năm 2019–2026 và tính DSR/PBO cho lưới tham số.</li>
  <li>Thử Kronos làm bộ lọc hướng với cùng bộ quản lý lệnh.</li>
</ol>`;
  return layout({ href: "/nghien-cuu", section: "research", title: "Nghiên cứu", desc: "Ý tưởng kỹ thuật và cách kiểm chứng", body });
}


// ---------- tín hiệu học từ hikyuu và AI-Trader ----------
const HIKYUU = "https://github.com/fasiondog/hikyuu";
const AITRADER = "https://github.com/HKUDS/AI-Trader";
const voteTxt = (v) => (v > 0 ? '<span class="up">ưa rủi ro</span>' : v < 0 ? '<span class="down">phòng thủ</span>' : '<span class="flat">trung tính</span>');
function extTests(rows, withTrades = true) {
  return `<div class="tbl"><table><thead><tr><th>Cách giao dịch</th><th class="n">Tổng</th><th class="n">Mỗi năm</th><th class="n">Sụt sâu nhất</th>${withTrades ? '<th class="n">Số lần vào</th><th class="n">Thời gian có hàng</th>' : ""}</tr></thead><tbody>${rows.map((r) => `<tr><td>${esc(r.name)}</td><td class="n">${cpct(r.total_pct, 1)}</td><td class="n">${pct(r.cagr_pct, 1)}</td><td class="n">${pct(r.max_dd_pct, 1, false)}</td>${withTrades ? `<td class="n">${nf(r.trades)}</td><td class="n">${nf(r.time_in_pct)}%</td>` : ""}</tr>`).join("")}</tbody></table></div>`;
}
function extFwd(rows, title) {
  return `<h3>${esc(title)}</h3><div class="tbl"><table><thead><tr><th>Nhãn</th><th class="n">Số ngày</th><th class="n">Giá 20 phiên sau, TB</th><th class="n">Tỉ lệ tăng</th></tr></thead><tbody>${rows.map((r) => `<tr><td>${esc(r.label)}</td><td class="n">${nf(r.n)}</td><td class="n">${cpct(r.avg, 2)}</td><td class="n">${nf(r.win, 1)}%</td></tr>`).join("")}</tbody></table></div>`;
}
function extNavChart(nav) {
  const cls = ["c1", "c2", "c3", "c4"];
  return lineChart(Object.entries(nav).map(([k, pts], i) => ({ name: k, points: pts.map((p) => [p[0], p[1] * 100]), cls: cls[i] })), { fmt: (v) => nf(v, 0) });
}
function extTodaySeries(s) {
  return `<div class="card"><h3>${esc(s.name)} · ${esc(s.date)}</h3>
<p>Điểm xu hướng kiểu AI-Trader: <b>${nf(s.trend.score, 1)}</b>, nhãn <b>${esc(s.trend.label)}</b>. Giá ${nf(s.close, 2)}, MA20 ${nf(s.trend.ma20, 2)}, MA60 ${nf(s.trend.ma60, 2)}, 5 phiên ${pct(s.trend.r5, 1)}, 20 phiên ${pct(s.trend.r20, 1)}, đáy 20 phiên ${nf(s.trend.support, 2)}, đỉnh 20 phiên ${nf(s.trend.resistance, 2)}.</p>
<p>Đường EMA5 kiểu hikyuu đang ${s.flex.ema_up ? "<b>trên</b>" : "<b>dưới</b>"} đường EMA10 của nó; lệnh mẫu SG_Flex có dừng ${s.flex.in_market ? "<b>đang giữ</b>" : "<b>đang đứng ngoài</b>"}. Mức dừng vùng an toàn hôm nay ${nf(s.flex.stop, 2)}.</p>
<p class="meta">${esc(s.date_note)}</p></div>`;
}
function extIcirToday(ic) {
  return `<div class="card"><h3>Xếp hạng cổ phiếu kiểu ICIR của hikyuu · ${esc(ic.date)}</h3>
<p>Điểm cao nhất: ${ic.top.map((t) => `<b>${esc(t.symbol)}</b> ${nf(t.score, 2)}`).join(" · ")}. Thấp nhất: ${ic.bottom.map((t) => `${esc(t.symbol)} ${nf(t.score, 2)}`).join(" · ")}.</p>
<p class="meta">Rổ ${ic.universe.length} mã của trang Chứng khoán VN. Đây là thứ hạng để học cách chấm điểm, không phải khuyến nghị mua.</p></div>`;
}
function extSummary(kind) {
  if (!ext) return "";
  const s = (ext.series || []).find((x) => (kind === "xau" ? x.name.startsWith("Vàng") : x.name === "VN-Index"));
  const reg = ext.regime;
  const parts = [];
  if (reg) parts.push(`Chế độ vĩ mô kiểu AI-Trader (${esc(reg.date)}): <b>${esc(reg.verdict)}</b>.`);
  if (s) parts.push(`${esc(s.name)}: điểm xu hướng ${nf(s.trend.score, 1)} (${esc(s.trend.label)}), EMA5 ${s.flex.ema_up ? "trên" : "dưới"} EMA10 của nó, dừng vùng an toàn ${nf(s.flex.stop, 2)}.`);
  if (kind === "vn" && ext.icir) parts.push(`Xếp hạng ICIR cao nhất: ${ext.icir.top.slice(0, 3).map((t) => esc(t.symbol)).join(", ")}.`);
  return `<div class="card"><h3>Tín hiệu học từ hikyuu và AI-Trader</h3><p>${parts.join(" ")}</p><p class="meta">Kiểm chứng từ 2021, cách tính và kết quả: <a href="${link("/tin-hieu-mo-hinh")}">Tín hiệu hikyuu, AI-Trader</a>.</p></div>`;
}
function pageExt() {
  if (!ext) return layout({ href: "/tin-hieu-mo-hinh", section: "research", title: "Tín hiệu hikyuu, AI-Trader", desc: "", body: `<h1>Tín hiệu học từ hikyuu và AI-Trader</h1><p class="note">Chưa có web/data/ext_signals.json. ${EXPORT}</p>` });
  const reg = ext.regime, ic = ext.icir;
  const body = `
<h1>Tín hiệu học từ hikyuu và AI-Trader</h1>
<p class="lede">Hai dự án mã nguồn mở về giao dịch định lượng. Web lấy ý tưởng tín hiệu của từng dự án, viết lại trên dữ liệu của mình, rồi kiểm chứng từ 2021 chỉ bằng dữ liệu có trước mỗi ngày. Tín hiệu nào không hơn cách đơn giản thì ghi rõ là không hơn.</p>
<p class="meta">Cập nhật ${esc((ext.generated_at_utc || "").slice(0, 16).replace("T", " "))} UTC</p>

<h2>Hôm nay</h2>
<div class="grid g2">
<div class="card"><h3>Chế độ vĩ mô kiểu AI-Trader · ${esc(reg.date)}: ${esc(reg.verdict)}</h3>
<div class="tbl"><table><thead><tr><th>Phiếu</th><th class="n">Giá trị</th><th>Bỏ phiếu</th></tr></thead><tbody>${reg.votes.map((v) => `<tr><td>${esc(v.name)}</td><td class="n">${pct(v.value, 2)}</td><td>${voteTxt(v.vote)}</td></tr>`).join("")}</tbody></table></div>
<p class="meta">Mỗi phiếu là ưa rủi ro, trung tính hoặc phòng thủ theo ngưỡng của AI-Trader: BTC 7 ngày ±4%, QQQ 20 phiên ±3%, QQQ hơn nhóm phòng thủ ±2 điểm, vàng hoặc đô la tăng từ 3% là phòng thủ. Bên nào hơn bên kia từ 2 phiếu thì thắng, còn lại là trung tính. Thiếu dữ liệu XLP và UUP nên web dùng XLV (y tế) và chỉ số DXY.</p></div>
${ic ? extIcirToday(ic) : ""}
</div>
<div class="grid g2">${ext.series.map(extTodaySeries).join("")}</div>

<h2>Kiểm chứng từ 2021</h2>
<p>Mỗi tín hiệu tính ở giá đóng cửa và chỉ dùng từ phiên sau, có trừ phí. Ngưỡng lấy nguyên từ hai dự án, không chỉnh cho đẹp trên dữ liệu này, nên kết quả là kết quả ngoài mẫu.</p>
${ext.series.map((s) => `<h3>${esc(s.name)}</h3>
<div class="card">${extTests(s.tests)}<p class="meta">Phí giả định: mua ${nf(s.costs.buy_pct, 2)}%, bán ${nf(s.costs.sell_pct, 2)}% mỗi lần.</p>
${extNavChart(s.nav)}
<div class="grid g2"><div>${extFwd(s.by_regime, "Sau mỗi phiếu vĩ mô")}</div><div>${extFwd(s.by_trend_label, "Sau mỗi nhãn điểm xu hướng")}</div></div></div>`).join("")}
${ic ? `<h3>Xếp hạng cổ phiếu VN theo ICIR</h3>
<div class="card"><p>Cách hikyuu (MF_ICIRWeight): mỗi ngày đo tương quan hạng (IC) giữa từng yếu tố và lợi nhuận ${ic.horizon} phiên sau trên cả rổ. IC chỉ biết sau ${ic.horizon} phiên nên web dùng IC đã biết. Trọng số yếu tố = IC trung bình ${ic.ir_window} phiên ÷ độ lệch chuẩn của IC. Điểm mã = tổng độ lệch z của các yếu tố nhân trọng số. Đầu mỗi tháng mua đều các mã điểm cao nhất, phí mua 0,15%, bán 0,25%.</p>
${extTests(ic.tests, false)}
${extNavChart(ic.nav)}
<div class="tbl"><table><thead><tr><th>Yếu tố</th><th class="n">Trọng số ICIR hôm nay</th><th class="n">IC trung bình từ 2020</th></tr></thead><tbody>${ic.weights.map((w) => `<tr><td>${esc(w.factor)}</td><td class="n">${w.icir == null ? "–" : nf(w.icir, 2)}</td><td class="n">${nf(w.mean_ic, 3)}</td></tr>`).join("")}</tbody></table></div></div>` : ""}

<h2>Đọc kết quả (kiểm chứng 17/12/2026)</h2>
<ul class="tight">
  <li><b>Phiếu vĩ mô của AI-Trader có ích cho VN-Index như bộ lọc rủi ro:</b> đứng ngoài khi phiếu là Phòng thủ cho lợi nhuận gần bằng mua và giữ nhưng mức sụt sâu nhất chỉ còn khoảng một nửa, chủ yếu nhờ né năm 2022. Sau ngày Phòng thủ, VN-Index 20 phiên sau giảm trung bình, còn mọi ngày thì tăng.</li>
  <li><b>Với vàng thì ngược lại:</b> ngày Ưa rủi ro mới là lúc vàng yếu, nên luật đứng ngoài khi Phòng thủ làm vàng kém hơn hẳn mua và giữ. Web không dùng phiếu này để giao dịch vàng.</li>
  <li><b>Điểm xu hướng của AI-Trader không hợp VN-Index:</b> nhãn Bán thường được theo sau bởi nhịp hồi, vì VN-Index hay đảo chiều sau nhịp giảm. Với vàng, điểm này giảm mức sụt nhưng cũng giảm lời so với giữ.</li>
  <li><b>SG_Flex của hikyuu giảm mạnh mức sụt</b> ở cả hai chuỗi nhưng lời ít hơn mua và giữ. Thêm dừng vùng an toàn thì sụt còn nhỏ hơn nữa, đổi lại thời gian có hàng chỉ khoảng một phần tư.</li>
  <li><b>Xếp hạng ICIR:</b> giữ 3 mã điểm cao nhất lời hơn chia đều cả rổ và hơn chỉ dùng động lượng, nhưng có lúc sụt hơn một nửa, và giữ 5 mã thì không còn hơn. Chưa đủ chắc để dùng thay luật RSI của trang Chứng khoán VN.</li>
  <li>Chưa đưa các tín hiệu này vào đường dự báo 4 tháng. Phiếu vĩ mô là ứng viên đầu tiên để thử làm một yếu tố.</li>
</ul>

<h2>Hai dự án làm gì</h2>
<div class="grid g2">
<div class="card"><h3><a href="${HIKYUU}" rel="noopener">fasiondog/hikyuu</a></h3>
<p>Khung nghiên cứu định lượng viết bằng C++ có giao diện Python, giấy phép Apache-2.0, làm cho chứng khoán Trung Quốc. Một hệ thống giao dịch được tách thành các phần thay được độc lập: môi trường thị trường (EV), điều kiện (CN), tín hiệu (SG), quản lý vốn (MM), dừng lỗ (ST), chốt lời (PG), trượt giá (SP). Danh mục cũng là một chiến lược: chọn mã (SE), chia vốn (AF), chấm điểm nhiều yếu tố (MF). Điểm mạnh là tính đúng phí, khớp lệnh, chia tách cổ tức theo luật thật, và chạy rất nhanh.</p>
<p>Web lấy: tín hiệu SG_Flex, dừng ST_Saftyloss, chấm điểm MF_ICIRWeight. Không cài cả khung vào web vì gói nặng khoảng 80 MB và dữ liệu, luật mặc định là của sàn Trung Quốc; luật sàn Việt Nam (T+2,5, biên độ 7%, lô lẻ, thuế bán) đã có trong engine của repo này.</p></div>
<div class="card"><h3><a href="${AITRADER}" rel="noopener">HKUDS/AI-Trader</a></h3>
<p>Nền tảng để các tác tử AI đăng tín hiệu, bàn luận, sao chép lệnh của nhau, chủ yếu giao dịch giấy (tiền ảo 100.000 USD) trên cổ phiếu Mỹ, tiền số và Polymarket. Máy chủ FastAPI có thêm bảng tin thị trường: phiếu chế độ vĩ mô và điểm xu hướng từng mã, tính bằng luật đơn giản trên dữ liệu Alpha Vantage, phần tóm tắt chữ thì gọi mô hình ngôn ngữ qua OpenRouter.</p>
<p>Web lấy: luật phiếu vĩ mô và điểm xu hướng, viết lại trên dữ liệu miễn phí của web. Không lấy luồng tín hiệu của cộng đồng: đó là lệnh giấy do tác tử của người lạ đăng, chưa có lịch sử để kiểm chứng, và muốn nhận phải đăng ký tài khoản trên nền tảng. Repo ghi giấy phép MIT ở huy hiệu nhưng chưa có tệp giấy phép, nên web chỉ học ý tưởng, không chép mã.</p></div>
</div>
<p class="meta">Mã của web: <code>src/trading_channels/market/ext_signals.py</code>. Đây là kiểm chứng để học, không phải tín hiệu mua bán.</p>`;
  return layout({ href: "/tin-hieu-mo-hinh", section: "research", title: "Tín hiệu hikyuu, AI-Trader", desc: "Tín hiệu học từ hikyuu và AI-Trader, kiểm chứng từ 2021", body });
}

// ---------- Vàng theo giờ + kiểm chứng độ đúng hướng ----------
const DR_NAME = { luon_tang: "Luôn đoán tăng", dong_luong: "Theo hướng cũ (động lượng)", logistic: "Hồi quy logistic", gbm: "Gradient boosting", chronos: "Chronos-Bolt (Amazon, mở sẵn)" };

const MODEL_VI = { giu_nguyen: "Giữ nguyên giá", trung_vi: "Trung vị của dải", dong_luong: "Động lượng 6 tháng", ve_sma200: "Quay về SMA200", yeu_to: "Mô hình yếu tố", ket_hop: "Kết hợp 5 mô hình" };
function expertsCard() {
  if (!xres || !Array.isArray(xres.direct)) return "";
  const e2 = (x, u) => (x == null ? "–" : u === "%" ? nf(x, 1) + "%" : nf(x, 2) + " điểm");
  const p1 = (x) => (x == null ? "–" : nf(x * 100, 0) + "%");
  const src = (k) => (k === "SPF" ? "SPF (Fed Philadelphia)" : "EIA");
  const drows = xres.direct.map((d) => `<tr><td>${esc(src(d.source))}</td><td>${esc(d.label)}, ${esc(d.horizon)}</td><td class="n">${nf(d.all.n, 0)}</td><td class="n"><span class="${d.all.mae_exp < d.all.mae_base ? "up" : "down"}">${e2(d.all.mae_exp, d.unit)}</span></td><td class="n">${e2(d.all.mae_base, d.unit)}</td><td class="n">${p1(d.all.dir_hit)}</td></tr>`).join("");
  const frows = (xres.factor || []).map((f) => `<tr><td>${esc(f.name)}</td><td class="n">${nf(f.n, 0)}</td><td class="n">${nf(f.mae_path_off, 2)}% · ${p1(f.dir_off)}</td><td class="n"><span class="${f.mae_path_on < f.mae_path_off ? "up" : "down"}">${nf(f.mae_path_on, 2)}%</span> · ${p1(f.dir_on)}</td><td class="n">${nf(f.vs_off.p, 2)} / ${nf(xres.alpha, 3)}</td><td>${f.adopt ? "<b>đã bật</b>" : "chưa bật"}</td></tr>`).join("");
  const L = xres.latest || {};
  const sp = L.spf && L.spf.vars ? L.spf.vars : null;
  const path5 = (a) => a.map((v) => nf(v, 2)).join(" → ");
  const spTxt = sp ? `<li>SPF quý ${esc(L.spf.survey.replace("Q", "/"))} (biết từ ${esc(L.spf.avail)}): lợi suất Mỹ 10 năm từ quý này tới 4 quý sau ${sp.TBOND ? path5(sp.TBOND) : "–"}%; lãi suất 3 tháng ${sp.TBILL ? path5(sp.TBILL) : "–"}%; lạm phát CPI ${sp.CPI ? path5(sp.CPI) : "–"}%.</li>` : "";
  const ei = L.eia && L.eia.wti ? L.eia.wti : null;
  const eiTxt = ei ? `<li>EIA bản ${esc(L.eia.vintage)} (biết từ ${esc(L.eia.avail)}): dầu WTI ${ei.filter((_, i) => i === 0 || i === 4 || i === ei.length - 1).map(([m, v]) => `${esc(m)}: ${nf(v, 0)} USD`).join(", ")}.</li>` : "";
  const srcs = (xres.sources || []).map((s) => `<li><a href="${esc(s.url)}" rel="noopener" target="_blank">${esc(s.name)}</a>: ${esc(s.who)}, ${esc(s.freq)}, từ ${esc(s.first)} tới ${esc(s.last)}.</li>`).join("");
  const anyAdopt = (xres.factor || []).some((f) => f.adopt);
  return `<h2>Thêm dự báo của chuyên gia có giúp không</h2>
<div class="card"><p>${anyAdopt ? "Một phần có: xem cột kết quả." : "Chưa đủ chắc."} Mình lấy dự báo công khai, có ngày phát hành từng bản, của các nhà kinh tế trong khảo sát SPF và của cơ quan năng lượng Mỹ EIA, rồi chấm theo hai cách. Mỗi bản chỉ được dùng từ sau ngày nó công bố, nên không nhìn trước.</p>
<h3>1. Dự báo của chuyên gia so với đoán giữ nguyên mức hiện tại</h3>
<div class="scroll"><table class="tbl"><thead><tr><th>Nguồn</th><th>Dự báo</th><th class="n">Số bản</th><th class="n">Sai số chuyên gia</th><th class="n">Sai số giữ nguyên</th><th class="n">Đúng chiều</th></tr></thead><tbody>${drows}</tbody></table></div>
<p class="meta">Sai số bình quân so với mức trung bình thật của quý (hoặc tháng) được dự báo. Màu xanh là chuyên gia sai ít hơn giữ nguyên. Lợi suất 10 năm: các nhà kinh tế sai nhiều hơn đoán giữ nguyên ở cả hai kỳ trên toàn giai đoạn từ 1992. Dầu: EIA kém giữ nguyên ở 4 tháng, nhỉnh hơn một chút ở 12 tháng nhưng chưa chắc.</p>
<h3>2. Đưa dự báo chuyên gia vào đường yếu tố của engine</h3>
<div class="scroll"><table class="tbl"><thead><tr><th>Chuỗi</th><th class="n">Số bản</th><th class="n">Không có chuyên gia (sai số · đúng chiều)</th><th class="n">Có chuyên gia</th><th class="n">p / ngưỡng</th><th>Kết quả</th></tr></thead><tbody>${frows}</tbody></table></div>
<p class="meta">Dựng lại các bản dự báo 4 tháng hằng tháng từ cuối 2020, cùng quy tắc với web, một lần không và một lần có 5 yếu tố chuyên gia (SPF: lợi suất 10 năm, lãi suất 3 tháng và thất nghiệp kỳ vọng đổi trong 1 năm, lạm phát kỳ vọng; EIA: giá dầu kỳ vọng sau 4 tháng). Quy tắc viết trước khi chạy: chỉ bật khi bản có chuyên gia sai ít hơn với p một phía dưới ${nf(xres.alpha, 3)} (0,05 chia 2 chuỗi), số mẫu hiệu dụng chia 4 vì các bản chồng nhau. ${(xres.factor || []).filter((f) => !f.adopt && f.vs_off.gain > 0).map((f) => `${esc(f.name)} sai ít hơn khoảng ${nf((1 - f.mae_path_on / f.mae_path_off) * 100, 0)}% khi có chuyên gia, nhưng với khoảng ${nf(f.vs_off.n_eff, 0)} mẫu độc lập thì mức này vẫn có thể do may (p ${nf(f.vs_off.p, 2)}), nên chưa bật.`).join(" ")} Khi có thêm vài tháng dữ liệu mới, chạy lại phép thử này với đúng quy tắc trên.</p>
<h3>Chuyên gia đang nói gì</h3>
<ul>${spTxt}${eiTxt}</ul>
<p class="meta">Nguồn, miễn phí và công khai:</p><ul class="meta">${srcs}</ul>
<p class="meta">${esc(xres.not_available || "")} Dữ liệu từng bản lưu trong data/experts/ của repo, mỗi dòng ghi ngày phát hành và tệp gốc. Cập nhật ${esc(xres.generated_at || "")}.</p></div>`;
}
function guardCard() {
  const rows = (mf && mf.series || []).filter((s) => s.latest && s.latest.guard);
  if (!rows.length) return "";
  const g0 = rows[0].latest.guard;
  const tr = rows.map((s) => {
    const g = s.latest.guard, w = g.walk_forward || {}, a = g.anchor || {};
    const plain = g.model === "trung_vi" && !g.gated;
    const unit = s.kind === "rate" ? " điểm" : "%";
    const gain = plain || w.gain == null ? "–" : `<span class="${w.gain > 0 ? "up" : "down"}">${w.gain > 0 ? "+" : ""}${nf(w.gain, 2)}${unit}</span>`;
    const thr = g.alpha;
    const pv = plain || w.p == null ? "–" : `${nf(w.p, 3)} / ${nf(thr, 3)}`;
    const clip = Object.values(g.clipped_steps || {}).reduce((x, y) => x + y, 0);
    const st = g.model === "trung_vi" && !g.gated ? `<span class="meta">trung vị sẵn</span>` : g.gated ? `<span class="down">chưa qua, dùng trung vị</span>` : `<span class="up">qua cổng</span>`;
    return `<tr><td>${esc(s.name)}</td><td>${esc(MODEL_VI[g.gated_from || g.model] || g.gated_from || g.model || "–")}</td><td class="n">${w.n || 0}</td><td class="n">${gain}</td><td class="n">${pv}</td><td class="n">${a.n || 0}</td><td class="n">${clip}</td><td>${st}</td></tr>`;
  }).join("");
  const nG = rows.filter((s) => s.latest.guard.gated).length;
  return `<h2>Cổng kiểm định khoá</h2>
<div class="card scroll"><p>Đường đỏ chỉ được thay trung vị của dải khi nó thắng trung vị đủ chắc trên các bản dự báo đã đủ 4 tháng. Cổng này viết cố định từ ${esc(g0.seal_from)} (phiên bản ${esc(g0.version)}), nằm ngoài vòng tự học, nên engine không thể tự sửa thước đo để trông đẹp hơn. Hôm nay ${nG}/${rows.length} chuỗi chưa qua cổng và đang dùng trung vị.</p>
<table class="tbl"><thead><tr><th>Chuỗi</th><th>Mô hình được chọn</th><th class="n">Số bản kiểm chứng</th><th class="n">Hơn trung vị</th><th class="n">p / ngưỡng</th><th class="n">Bản sau ngày khoá</th><th class="n">Bước bị kẹp</th><th>Kết quả</th></tr></thead><tbody>${tr}</tbody></table>
<ul class="meta">
<li>Kiểm chứng: so sai số cuối kỳ của mô hình với trung vị trên cùng các bản, kiểm định một phía. Các bản phát hành mỗi tháng chồng nhau 4 tháng nên số mẫu thực chia 4. Ngưỡng 5% được chia cho số mô hình đã thử (hiệu chỉnh Bonferroni) vì chọn mô hình tốt nhất trong nhiều cái dễ trúng may.</li>
<li>Bản sau ngày khoá là bộ thử giữ riêng: các bản phát hành từ ${esc(g0.seal_from)} chưa bao giờ dùng để chọn hay chỉnh mô hình. Khi đủ 6 bản, nếu mô hình thua trung vị ở đây thì cũng bị loại.</li>
<li>Chống tự bịa: đường đỏ và đường yếu tố bị kẹp vào vùng 80% và vào mức thay đổi lớn nhất từng thấy trong lịch sử cùng số phiên. Dữ liệu cũ quá 10 ngày thì không vẽ đường đỏ riêng.</li>
<li>Ý tưởng lấy từ bài Sage-Evolve-Preview (arXiv 2611.26132): bộ chấm điểm và cổng kiểm định đóng băng từ đầu, vòng tự học không được chạm vào.</li></ul></div>`;
}
function scalingCard() {
  if (!scal || !Array.isArray(scal.tasks)) return "";
  const p1 = (x) => (x == null ? "–" : nf(x * 100, 1) + "%");
  const size = (r) => (r.family === "chronos" ? `${r.params_m} triệu tham số` : `${nf(r.size, 0)} nút cây`);
  const order = ["gbm_nho", "gbm_vua", "gbm_lon", "chronos-bolt-tiny", "chronos-bolt-small", "chronos-2", "chronos-bolt-base"];
  const head = scal.tasks.map((t) => `<th class="n">${esc(t.label)}</th>`).join("");
  const base = scal.tasks.map((t) => `<td class="n">${p1(t.up_rate)}</td>`).join("");
  const body = order.map((k) => {
    const cells = scal.tasks.map((t) => {
      const r = t.rows.find((x) => x.key === k);
      if (!r) return `<td class="n">–</td>`;
      return `<td class="n"><span class="${r.acc_all > t.up_rate ? "up" : "down"}">${p1(r.acc_all)}</span></td>`;
    }).join("");
    const r0 = scal.tasks[0].rows.find((x) => x.key === k);
    return r0 ? `<tr><td>${esc(r0.name)}</td><td class="n">${size(r0)}</td>${cells}</tr>` : "";
  }).join("");
  return `<h2>Mô hình to hơn có đoán đúng hướng hơn không</h2>
<div class="card scroll"><p>Không. Cùng dữ liệu vàng và cùng cách kiểm chứng tiến dần ${scal.test_years[0]}–${scal.test_years[scal.test_years.length - 1]}, mô hình to hơn không đoán đúng hướng tốt hơn. Gradient boosting càng lớn càng kém vì học thuộc nhiễu, và mô hình nền Chronos từ 9 đến 205 triệu tham số đều quanh 50–57%, không vượt rõ cách luôn đoán tăng.</p>
<table class="tbl"><thead><tr><th>Mô hình</th><th class="n">Cỡ</th>${head}</tr></thead><tbody><tr><td>Luôn đoán tăng</td><td class="n">–</td>${base}</tr>${body}</tbody></table>
<p class="meta">Số là tỷ lệ đoán đúng hướng trên mọi điểm kiểm chứng, màu xanh là cao hơn cách luôn đoán tăng. Chronos chạy không huấn luyện thêm, trên GitHub Actions miễn phí. Kết luận: muốn đoán tốt hơn cần thông tin mới (dữ liệu, sự kiện), không phải mô hình to hơn. Cập nhật ${when(scal.generated_utc)} UTC.</p></div>`;
}
function researchCard() {
  if (!dres || !Array.isArray(dres.tasks)) return "";
  const cov = (m, c) => (m.by_coverage || []).find((x) => x.coverage === c);
  const rows = dres.tasks.map((t) => {
    const all = Object.entries(t.models).filter(([k]) => DR_NAME[k] && k !== "luon_tang").map(([k, m]) => ({ k, a: cov(m, 1) }));
    const top = all.sort((a, b) => (b.a ? b.a.acc : 0) - (a.a ? a.a.acc : 0))[0];
    const filt = Object.entries(t.models).filter(([k]) => DR_NAME[k] && k !== "luon_tang").flatMap(([k, m]) => (m.by_coverage || []).filter((c) => c.coverage < 1 && c.acc != null && c.n_eff >= 100).map((c) => ({ k, c })))
      .sort((a, b) => b.c.acc - a.c.acc)[0];
    const base = cov(t.models.luon_tang, 1);
    return `<tr><td>${esc(t.label)}</td><td class="n">${pct(base.acc * 100, 1, false)}</td><td>${top ? `${esc(DR_NAME[top.k])}: <b>${pct(top.a.acc * 100, 1, false)}</b>` : "–"}</td><td>${filt ? `${esc(DR_NAME[filt.k])}, ${Math.round(filt.c.coverage * 100)}% lần tự tin nhất: <b>${pct(filt.c.acc * 100, 1, false)}</b> (khoảng tin cậy ${pct(filt.c.ci95[0] * 100, 0, false)}–${pct(filt.c.ci95[1] * 100, 0, false)})` : "–"}</td></tr>`;
  }).join("");
  return `<h2>Độ đúng hướng: có lên được 70% không?</h2>
<div class="card"><div class="scroll"><table class="tbl"><thead><tr><th>Chân trời</th><th class="n">Luôn đoán tăng</th><th>Mô hình tốt nhất, mọi lần</th><th>Chỉ đoán khi tự tin (mẫu đủ lớn)</th></tr></thead><tbody>${rows}</tbody></table></div>
<p class="meta">Kiểm chứng walk-forward ${dres.test_years[0]}–${dres.test_years[dres.test_years.length - 1]}: mỗi năm chỉ học từ dữ liệu trước năm đó, ngưỡng "tự tin" lấy từ các năm trước. Vàng ngày từ ${esc(dres.daily_range[0])}, vàng giờ OANDA từ ${esc(String(dres.hourly_range ? dres.hourly_range[0] : "").slice(0, 10))}. Khoảng tin cậy 95% tính trên số mẫu không chồng nhau. Chạy lại bằng workflow "Kiểm chứng độ đúng hướng" trong GitHub Actions (miễn phí vì repo công khai, tương đương huấn luyện trên Kaggle).</p>
<div class="note warn" style="margin-top:12px"><b>Chưa mô hình nào đạt 70% một cách đáng tin.</b> Theo giờ, gradient boosting đúng khoảng 55% ở 10% số giờ nó tự tin nhất (hơn hẳn 51% của đoán bừa, mẫu rất lớn), nhưng xa 70%. Theo ngày, logistic có lúc 63% ở 10% ngày tự tin nhất, nhưng mẫu nhỏ nên khoảng tin cậy rộng từ khoảng 53% tới 72%. Mô hình mở sẵn Chronos-Bolt của Amazon, chưa huấn luyện thêm, đúng khoảng 50–53%. Các con số 70–90% hay thấy trên mạng thường do nhìn trước dữ liệu tương lai khi kiểm tra. Vì vậy web dùng dải xác suất thay vì chỉ một mũi tên lên hay xuống.</div></div>`;
}
function pageXauH1() {
  const ok = xh1 && Array.isArray(xh1.bars) && xh1.bars.length > 48;
  const rng = `<div class="h1range tvtabs" role="group" aria-label="Khoảng thời gian">${[["1 ngày", 24], ["3 ngày", 72], ["7 ngày", 168], ["1 tháng", 720]].map(([l, h]) => `<button type="button" class="tvtab" data-h="${h}" aria-pressed="false">${l}</button>`).join("")}</div>`;
  const chk = ok && xh1.check && xh1.check.inside_pct != null ? `Kiểm chứng ${xh1.check.days} ngày gần nhất: ${pct(xh1.check.inside_pct, 1, false)} số giờ giá nằm trong dải 80%.` : "";
  const body = `<p class="lead">Nến vàng 60 phút chạy thật cạnh dải dự báo 24 giờ. Mỗi ngày dải mới phát hành lúc 0 giờ giờ Việt Nam từ giá lúc đó; đường đỏ là dải tính từ giờ mới nhất cho 24 giờ tới. So nến với dải để xem dự báo đúng hay lệch.</p>
${ok ? `<div class="card xauh1 lwbox" data-src="${asset("xau_h1.json")}" data-live="/api/xau/h1"><h3>Vàng theo giờ, giờ Việt Nam</h3>${rng}<div class="lwlegend meta"></div><div class="lwchart"><p class="meta">Đang tải biểu đồ… ${chk}</p></div><div class="grid g3 h1stat" style="margin-top:12px;gap:10px"></div>
<p class="meta">Dải chấm là khoảng 80% khả năng, nét đứt xanh là giữa dải của từng ngày, nét đứt đỏ là 24 giờ tới. Dải học từ độ dao động của từng giờ trong ngày (giờ Mỹ mở cửa dao động mạnh hơn hẳn), nới hoặc thu theo mức dao động 10 ngày gần nhất, cập nhật mỗi ngày; nó cho biết giá thường đi xa tới đâu chứ không đoán hướng. Nến mới tải lại 5 phút một lần. <span class="h1src">${esc(xh1.source || "")}</span></p></div>` : `<div class="card"><p class="note">Biểu đồ theo giờ hiện sau lần chạy kế tiếp của job dữ liệu.</p></div>`}
${researchCard()}
${scalingCard()}`;
  return layout({ href: "/xauusd-theo-gio", section: "xau", title: "Vàng theo giờ", desc: "Nến vàng 60 phút chạy thật so với dải dự báo 24 giờ, và kiểm chứng độ đúng hướng", body });
}
function page404() {
  return layout({ href: "", title: "Không tìm thấy", desc: "", body: `<h1>Không tìm thấy trang</h1><p><a href="${link("/")}">Về trang Thị trường</a></p>` });
}

const GH = "https://github.com/KenyaWashed/trading_rsi/blob/main/";
const EVN = { cpi: "CPI (lạm phát Mỹ)", nfp: "Bảng lương phi nông nghiệp (NFP)", fomc: "Quyết định lãi suất Fed (FOMC)" };
function pageSwingDay() {
  const H = { href: "/xauusd-luot-song", section: "xau", title: "Lướt sóng MT5 theo ngày", desc: "Mô phỏng lướt sóng theo ngày với vốn 20 USD, đòn bẩy 1:200: bot chọn mã tự tin nhất mỗi tối, kiểm chứng walk-forward" };
  if (!swd || !swd.system) return layout({ ...H, body: `<h1>Lướt sóng MT5 theo ngày</h1>${missing("web/data/swing_daily.json", "Chạy job <code>swing_daily.yml</code>.")}` });
  const S = swd.system, st = swd.setup, P = swd.plan, F = swd.forward || {};
  const warn = `<div class="note warn">Đây là mô phỏng để học, không phải khuyến nghị mua bán. Web không đặt lệnh và không đăng nhập sàn nào. Sàn ngoại hối nước ngoài như Exness không được cấp phép hoạt động ở Việt Nam, nên tiền nạp vào đó không được pháp luật Việt Nam bảo vệ. Với vốn 20 USD và đòn bẩy 1:200, một phiên xấu có thể làm mất hết tài khoản.</div>`;
  const pp = (x) => (x == null ? "–" : nf(x * 100, 0) + "%");
  const px = (x) => nf(x, P && P.ref < 10 ? 5 : P && P.ref < 1000 ? 3 : 2);
  const planCard = P ? `<div class="card"><h3>Lệnh đề xuất cho phiên ${esc(P.next_session)}: ${esc(P.side === "buy" ? "MUA" : "BÁN")} ${esc(P.sym)}</h3>
<div class="scroll"><table class="tbl"><tbody>
<tr><td>Vào lệnh</td><td>${esc(P.entry_window_vn)} giờ Việt Nam (${esc(P.entry_window_utc)} UTC), chỉ khi giá còn cách mốc ${px(P.ref)} không quá ${px(P.max_entry_gap)}</td></tr>
<tr><td>Dừng lỗ</td><td>${px(P.sl)}</td></tr><tr><td>Chốt lời</td><td>${px(P.tp)}</td></tr>
<tr><td>Khối lượng</td><td>${nf(P.lot, 2)} lot${P.risk_usd != null ? `, lỗ khoảng ${nf(P.risk_usd, 2)} USD nếu chạm dừng lỗ, ký quỹ ${nf(P.margin_usd, 2)} USD` : ", hợp đồng của mã này cần kiểm trong MT5 trước"}</td></tr>
${P.wipe_price != null ? `<tr><td>Giá cháy tài khoản</td><td>${px(P.wipe_price)}</td></tr>` : ""}
<tr><td>Đóng lệnh</td><td>trước ${esc(P.close_by_vn)} (${esc(P.close_by_utc)} UTC) nếu chưa chạm dừng lỗ hay chốt lời</td></tr></tbody></table></div></div>`
    : `<div class="card"><h3>Tối nay không có lệnh nào đạt ngưỡng</h3><p>${S.passed ? "Quy trình chọn mã đã qua kiểm chứng, nhưng mã tự tin nhất tối nay chưa đủ điều kiện riêng (độ tự tin từ 70% và 30 lần gần nhất đúng từ 70%)." : `Quy trình chọn mã chưa qua kiểm chứng: những ngày bot tự tin từ 70%, nó chỉ đúng ${nf(S.hit70, 1)}%, không ổn định ở 70%. Vì vậy bot không đề xuất lệnh, kể cả khi một mã báo tự tin cao.`}</p>
<div class="scroll"><table class="tbl"><thead><tr><th>Mã tự tin nhất tối nay</th><th>Nhóm</th><th>Chiều</th><th class="n">Độ tự tin</th><th class="n">30 lần gần nhất đúng</th><th>Phiên</th></tr></thead><tbody>${(swd.top || []).map((t) => `<tr><td>${esc(t.sym)}</td><td>${esc(t.group)}</td><td>${t.side === "buy" ? '<span class="up">mua</span>' : '<span class="down">bán</span>'}</td><td class="n">${pp(t.conf)}</td><td class="n">${t.last30_hit == null ? "chưa đủ 30 lần" : nf(t.last30_hit, 0) + "%"}</td><td>${esc(t.next_session)}</td></tr>`).join("")}</tbody></table></div>
<p class="meta">Bảng này chỉ để theo dõi, không phải lệnh.</p></div>`;
  const yrs = (S.years || []).map((y) => `<tr><td>${y.year}</td><td class="n">${nf(y.picks70)}/${nf(y.days)}</td><td class="n">${y.hit70 == null ? "–" : nf(y.hit70, 1) + "%"}</td><td class="n">${nf(y.random, 1)}%</td><td class="n">${cpct(y.ret70, 0)}</td></tr>`).join("");
  const bk = (swd.buckets || []).map((b) => `<tr><td>${nf(b.from * 100, 0)}–${nf(b.to * 100, 0)}%</td><td class="n">${nf(b.n)}</td><td class="n">${b.hit == null ? "–" : nf(b.hit, 1) + "%"}</td></tr>`).join("");
  const per = Object.entries(swd.per || {}).sort((a, b) => (b[1].conf_hit || 0) - (a[1].conf_hit || 0)).map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v.group)}</td><td class="n">${nf(v.acc_all, 1)}%</td><td class="n">${nf(v.always_up, 1)}%</td><td class="n">${nf(v.n_conf)}</td><td class="n">${v.conf_hit == null ? "–" : nf(v.conf_hit, 1) + "%"}</td><td class="n">${v.q_days ? nf(v.q_days) : "–"}</td><td class="n">${v.last30_hit == null ? "–" : nf(v.last30_hit, 0) + "%"}</td></tr>`).join("");
  const sz = Object.entries(swd.sizing || {}).map(([k, v]) => `<tr><td>${esc(k)}</td><td class="n">${nf(v.margin_001, 2)}${v.fits ? "" : ' <span class="down">vượt vốn</span>'}</td><td class="n">${nf(v.usd_per_atr_001, 2)}</td><td class="n"><span class="${v.risk_pct_sl >= 20 ? "down" : ""}">${nf(v.risk_pct_sl)}%</span></td><td class="n">${nf(v.move_to_wipe, v.price < 10 ? 4 : 2)}</td><td class="n">${nf(v.wipe_in_atr, 2)}</td></tr>`).join("");
  const news = (swd.news || []).map((n) => `<tr><td>${esc(EVN[n.event] || n.event)}</td><td>${esc(n.vn)}</td><td>${esc(n.block_vn)}</td></tr>`).join("");
  const rec = (F.recent || []).map((r) => `<tr><td>${esc(r.trade_date)}</td><td>${esc(r.sym)}</td><td>${r.dir === "buy" ? "mua" : "bán"}</td><td class="n">${pp(+r.conf)}</td><td>${r.correct === "" ? "chờ" : +r.correct === 1 ? '<span class="up">đúng</span>' : '<span class="down">sai</span>'}</td><td>${String(r.passed) === "True" ? "có" : "không"}</td></tr>`).join("");
  const body = `
<h1>Lướt sóng MT5 theo ngày: vốn 20 USD, đòn bẩy 1:200</h1>
<p class="lede">Mỗi sáng 05:20 giờ Việt Nam (22:20 UTC, sau khi phiên hôm trước đóng), bot quét ${nf(swd.n_symbols)} mã: ngoại hối, vàng, bạc, dầu, chỉ số, tiền số và cổ phiếu Mỹ. Nó chọn mã tự tin nhất cho phiên tới và chỉ đề xuất lệnh khi đủ chắc. Lệnh được đăng trước giờ vào ít nhất khoảng 2 tiếng 40 phút để bạn xem xu hướng rồi tự quyết.</p>
${warn}
<h2>Tối nay</h2>
${planCard}
<h2>Bot có giữ được 70% không: kiểm chứng cả quy trình chọn mã</h2>
<div class="card"><p>${S.passed ? "Qua cổng." : "Chưa qua cổng."} Từ ${st.oos_from} tới nay có ${nf(S.days)} phiên. Bot chọn mã tự tin nhất mỗi phiên; ${nf(S.n70)} phiên (${nf(S.pct_days70, 0)}%) mã đó tự tin từ 70%. Những phiên ấy bot đoán đúng chiều ${nf(S.hit70, 1)}% (cận dưới chắc chắn 95%: ${nf(S.wilson_lb70, 1)}%). Cùng những phiên đó, đoán luôn tăng đúng ${nf(S.always_up70, 1)}%, chọn ngẫu nhiên một mã đúng ${nf(S.random70, 1)}%.</p>
<div class="grid g4" style="gap:10px">
<div class="kpi"><div class="label">Phiên tự tin từ 70%</div><div class="value">${nf(S.n70)}</div><div class="sub">trên ${nf(S.days)} phiên</div></div>
<div class="kpi"><div class="label">Đúng chiều</div><div class="value">${nf(S.hit70, 1)}%</div><div class="sub">cần từ 70%</div></div>
<div class="kpi"><div class="label">Đoán luôn tăng</div><div class="value">${nf(S.always_up70, 1)}%</div><div class="sub">cùng phiên</div></div>
<div class="kpi"><div class="label">Lãi TB mỗi lệnh</div><div class="value">${cpct(S.ret70_mean, 2)}</div><div class="sub">sau phí, theo % giá</div></div></div>
<details><summary>Từng năm</summary><div class="scroll"><table class="tbl"><thead><tr><th>Năm</th><th class="n">Phiên tự tin từ 70%</th><th class="n">Đúng</th><th class="n">Chọn ngẫu nhiên</th><th class="n">Cộng lãi các lệnh</th></tr></thead><tbody>${yrs}</tbody></table></div></details>
<details><summary>Độ tự tin của mô hình có khớp thực tế không</summary><div class="scroll"><table class="tbl"><thead><tr><th>Độ tự tin</th><th class="n">Số lần</th><th class="n">Đúng thật</th></tr></thead><tbody>${bk}</tbody></table></div><p class="meta">Nếu mô hình tự tin đúng, dòng 70–75% phải đúng khoảng 70–75%.</p></details>
<details><summary>Từng mã: T+? và tỷ lệ đúng khi tự tin</summary><div class="scroll"><table class="tbl"><thead><tr><th>Mã</th><th>Nhóm</th><th class="n">Đúng mọi phiên</th><th class="n">Đoán luôn tăng</th><th class="n">Lần tự tin ≥70%</th><th class="n">Đúng khi tự tin</th><th class="n">T+? (phiên)</th><th class="n">30 lần gần nhất</th></tr></thead><tbody>${per}</tbody></table></div><p class="meta">T+? là số phiên bot cần nhìn lùi để gom đủ 30 lần tự tin từ 70% của mã đó; mã chưa gom đủ thì chưa được chấm.</p></details>
${S.consistent === false ? `<div class="note warn">Đúng chiều nhiều nhưng lệnh mô phỏng vẫn lỗ: dấu hiệu dữ liệu lệch giờ, nên không tin con số đúng chiều này.</div>` : ""}
<p class="meta">Bản đầu (22/12) dùng thêm giá cao, thấp trong ngày và ngoại hối đúng chiều tới 80% mà lệnh vẫn lỗ: nến ngày ngoại hối của Yahoo chốt giá đóng và khoảng cao thấp ở hai mốc giờ khác nhau, làm lộ giá phiên sau. Bản này bỏ hết đặc trưng cao thấp và thêm kiểm tra chéo với lãi lỗ mô phỏng.</p>
<p class="meta">Cổng viết trước khi chạy: những phiên mã được chọn tự tin từ 70% phải đúng từ 70%, cận dưới chắc chắn 95% từ ${nf(st.gate_lb * 100, 0)}%, năm nào có từ 20 lần chọn cũng đúng từ ${nf(st.gate_year * 100, 0)}%, và lệnh mô phỏng trên những phiên đó phải lãi trung bình. Ngưỡng không được hạ để có tín hiệu.</p></div>
<h2>Vốn 20 USD chịu được bao nhiêu</h2>
<div class="card"><p>Lot nhỏ nhất là 0,01. Với dừng lỗ 1 ATR ngày, một lệnh 0,01 lot đã có thể mất phần lớn tài khoản; vàng 0,01 lot gần như dùng hết ký quỹ.</p>
<div class="scroll"><table class="tbl"><thead><tr><th>Mã (0,01 lot)</th><th class="n">Ký quỹ USD</th><th class="n">USD mỗi 1 ATR</th><th class="n">Lỗ khi chạm dừng lỗ</th><th class="n">Giá đi ngược bao nhiêu thì cháy</th><th class="n">Bằng mấy ATR ngày</th></tr></thead><tbody>${sz}</tbody></table></div>
<p class="meta">Tài khoản Standard của Exness (trang chính thức, 12/2026): lot nhỏ nhất 0,01, gọi ký quỹ ở mức 60%, đóng lệnh bắt buộc ở 0%. Ký quỹ tính theo 1:200; sàn có thể đòi ký quỹ cao hơn quanh tin lớn và cuối tuần. Các mã khác cần kiểm hợp đồng trong MT5 (Đặc tả mã) trước.</p></div>
<h2>Giờ giao dịch và cách khớp lệnh</h2>
<div class="grid g2">
<div class="card"><h3>Giờ vào và giờ tránh</h3><ul>
<li>Vào lệnh 08:00–09:00 giờ Việt Nam: sau giờ nghỉ đầu ngày, spread đã bình thường, xa tin Mỹ (19:30–20:30 với CPI, NFP; 2:00 sáng với Fed).</li>
<li>Vàng nghỉ mỗi ngày khoảng 1 tiếng quanh lúc sàn chuyển ngày. Theo giờ nghỉ của sàn COMEX là 05:00–06:00 giờ Việt Nam vào mùa đông, 04:00–05:00 vào mùa hè. Giờ của từng sàn khác nhau, nên xem đúng giờ ở tab Phiên trong Đặc tả mã của MT5.</li>
<li>Vàng, ngoại hối, chỉ số đóng cửa cuối tuần (khoảng sáng thứ Bảy tới sáng thứ Hai giờ Việt Nam). Cổ phiếu và chỉ số chỉ giao dịch trong giờ sàn của chúng. Tiền số giao dịch cả tuần.</li>
<li>Phiên có CPI, NFP hay FOMC: bot đứng ngoài cả ngày.</li></ul></div>
<div class="card"><h3>Khớp lệnh ngoài đời</h3><ul>
<li>Độ trễ 20–200 ms không bao giờ bằng 0. Ở khung ngày, mô phỏng quy nó và spread thành chi phí mỗi chiều (vàng 0,008%, ngoại hối 0,007–0,015%, tiền số 0,05–0,07%); chạm dừng lỗ tính trượt gấp đôi.</li>
<li>Quanh tin lớn và lúc chuyển ngày, thanh khoản mỏng: khớp chậm, trượt giá với Market Execution, báo giá lại với Instant Execution.</li>
<li>Khi giá chạy quá mạnh, sàn có thể chỉ cho đóng lệnh (Close Only) hoặc tạm dừng mã.</li>
<li>Ngày chạm cả dừng lỗ lẫn chốt lời, mô phỏng tính là lỗ.</li></ul></div></div>
<h2>Lịch tin lớn của Mỹ 3 tuần tới</h2>
<div class="card scroll"><table class="tbl"><thead><tr><th>Tin</th><th>Giờ Việt Nam</th><th>Tránh vào lệnh</th></tr></thead><tbody>${news || '<tr><td colspan="3">Không có tin lớn trong 3 tuần tới.</td></tr>'}</tbody></table><p class="meta">Lịch BLS cho CPI, NFP và lịch họp của Fed. Bot đứng ngoài cả phiên có tin.</p></div>
<h2>Tài khoản demo mô phỏng (chạy tới từ ${esc(F.start || "hôm nay")})</h2>
<div class="card"><p>Mỗi tối bot ghi dự đoán của mọi mã, sáng sau chấm đúng sai. Tài khoản 20 USD chỉ vào lệnh khi có lệnh đề xuất. Đã chấm ${nf(F.calls)} dự đoán${F.hit != null ? `, đúng ${nf(F.hit, 1)}%` : ""}; mã tự tin nhất mỗi ngày đúng ${F.top_hit != null ? nf(F.top_hit, 1) + "%" : "–"} trên ${nf(F.top_calls)} ngày. Số lệnh đã vào: ${nf(F.passed_trades)}. Vốn hiện tại ${nf(F.equity_usd, 2)} USD.</p>
<div class="scroll"><table class="tbl"><thead><tr><th>Phiên</th><th>Mã</th><th>Chiều</th><th class="n">Tự tin</th><th>Kết quả</th><th>Vào lệnh</th></tr></thead><tbody>${rec}</tbody></table></div>
<p class="meta">Cập nhật ${esc(swd.generated_at)}. Nến ngày Yahoo (vàng và bạc là hợp đồng tương lai COMEX), nên giá trên MT5 sẽ lệch một chút.</p></div>`;
  return layout({ ...H, body });
}

function pageXauMT5() {
  if (xh1) fs.writeFileSync(path.join(DIST, "assets", "xau_h1.json"), JSON.stringify(xh1));
  for (const t of fcTabsAll()) fs.writeFileSync(path.join(DIST, "assets", t.file), JSON.stringify(t.data));
  const m15 = xau && xau.results ? (xau.results.rsi_pk_dca || Object.values(xau.results)[0]) : null;
  const bt = m15 && m15.metrics ? `<p>Backtest M15 cùng EA (${esc((xau.period || []).join(" → "))}): lãi ròng ${cpct(m15.metrics.net_profit_pct, 1)}, sụt equity ${pct(m15.metrics.max_equity_dd_pct, 2, false)}, ${nf((m15.clusters || []).length)} cụm lệnh. Khi chạy thật đủ vài tuần, so hai con số này để biết backtest có sát không.</p>` : `<p>Backtest M15 của cùng EA hiện ở trang <a href="${link("/xauusd-backtest")}">Backtest</a> sau lần chạy kế tiếp.</p>`;
  const body = `
<h1>MT5 chạy thật</h1>
<p class="lede">EA trading_rsi (KW_RSI_PK_DCA) đánh trên MetaTrader 5 của bạn, một EA thứ hai chỉ đọc lệnh và vốn rồi gửi lên đây mỗi phút. Trang này và biểu đồ XAUUSD hiện lệnh thật cạnh lệnh backtest.</p>
<div class="card livebox" data-live="${LIVE_API}"><h3>Tài khoản đang chạy</h3><p class="livestate meta">Đang đọc…</p><div class="livebody"></div><p class="meta">Chỉ hiện % so với vốn lúc bắt đầu, không hiện số tài khoản, tên sàn hay mật khẩu. Số tiền chỉ hiện khi bạn bật <code>InpShowMoney</code> trong EA gửi.</p></div>
<div style="margin-top:16px">${xauChartCard(`<p class="note">Biểu đồ hiện khi có dữ liệu giá ngày.</p>`)}</div>
<div class="card" style="margin-top:16px"><h3>So với backtest</h3>${bt}</div>

<h2>Cài đặt (làm trên máy của bạn)</h2>
<div class="grid g2">
  <div class="card"><h3>Cần gì</h3><ul class="tight">
    <li>Máy Windows bật suốt giờ thị trường vàng (thứ Hai tới sáng thứ Bảy), hoặc một VPS Windows. MetaTrader 5 không chạy được trên Cloudflare, nên phải có máy này.</li>
    <li>MetaTrader 5 tải từ sàn bạn dùng, đăng nhập tài khoản <b>demo</b> trước.</li>
    <li>Hai file EA trong repo: <a href="${GH}channels/xauusd/mql5/KW_RSI_PK_DCA.mq5" rel="noopener" target="_blank">KW_RSI_PK_DCA.mq5</a> (đánh lệnh) và <a href="${GH}channels/xauusd/mql5/KW_LivePublisher.mq5" rel="noopener" target="_blank">KW_LivePublisher.mq5</a> (chỉ đọc và gửi, không đặt lệnh).</li>
    <li>Một mã bí mật do bạn tự đặt, dài từ 24 ký tự, để web chỉ nhận số từ EA của bạn.</li>
  </ul></div>
  <div class="card"><h3>Bật web nhận số (một lần)</h3><ol class="steps">
    <li>Trên GitHub, mở repo trading_rsi, vào Settings, Secrets and variables, Actions, thêm secret <code>LIVE_PUSH_TOKEN</code> bằng mã bí mật của bạn.</li>
    <li>Vào tab Actions, chạy lại workflow “Deploy web trading”. Từ đó web nhận số tại <code>https://${SITE}${LIVE_API}</code>.</li>
  </ol></div>
</div>
<div class="card" style="margin-top:16px"><h3>Trong MetaTrader 5</h3><ol class="steps">
  <li>File, Open Data Folder, chép hai file .mq5 vào <code>MQL5/Experts</code>. Mở MetaEditor, mở từng file, bấm Compile (F7). Hai file chưa được biên dịch thử, báo lỗi thì gửi lại thông báo lỗi.</li>
  <li>Tools, Options, Expert Advisors: bật “Allow algorithmic trading”, tick “Allow WebRequest for listed URL” và thêm <code>https://${SITE}</code>.</li>
  <li>Mở biểu đồ XAUUSD khung M15, kéo KW_RSI_PK_DCA vào, kiểm tra lot (mặc định 0,02) rồi bấm OK. Nút Algo Trading trên thanh công cụ phải xanh.</li>
  <li>Mở thêm một biểu đồ bất kỳ, kéo KW_LivePublisher vào, dán mã bí mật vào <code>InpToken</code>, giữ <code>InpMagic</code> = 20261215 cho khớp EA đánh lệnh.</li>
  <li>Sau 1–2 phút, khung “Tài khoản đang chạy” ở trên hiện “tài khoản demo, đang chạy”.</li>
</ol></div>
<div class="note warn" style="margin-top:16px"><b>Tiền thật là bước của riêng bạn.</b> Web và repo này không mở tài khoản, không đăng nhập sàn, không giữ mật khẩu và không đặt, sửa hay huỷ lệnh nào; chỉ EA trên máy bạn đánh lệnh. Nên chạy demo vài tuần và so với backtest trước. Nếu chuyển sang tài khoản thật, trang này tự ghi “tài khoản thật”. Kiểu nhồi lệnh của EA có thể sụt sâu khi vàng đảo chiều mạnh; chỉ dùng số tiền chấp nhận mất.</div>`;
  return layout({ href: "/xauusd-mt5", section: "xau", title: "MT5 chạy thật", desc: "Lệnh EA trading_rsi đánh thật trên MetaTrader 5, cạnh lệnh backtest", body });
}

// ---------- write ----------
fs.rmSync(DIST, { recursive: true, force: true });
fs.mkdirSync(path.join(DIST, "assets"), { recursive: true });
for (const f of fs.readdirSync(path.join(ROOT, "assets"))) fs.copyFileSync(path.join(ROOT, "assets", f), path.join(DIST, "assets", f));
{
  if (VNI_OHLC) fs.writeFileSync(path.join(DIST, "assets", "vnindex.json"), JSON.stringify({
    symbol: "VNINDEX", source: "data/macro/VNINDEX.csv", digits: 2, ohlc: VNI_OHLC, forecast: chartForecast("VNINDEX"), quote: liveQuote("VNINDEX", VNI_OHLC),
    sets: vnRsi ? [{ key: "bt", label: "Luật RSI ngày, chỉ mua", unit: "%", trades: dailyTrades(vnRsi.trades_all) }] : [],
  }));
  const m15 = xau && xau.results ? (xau.results.rsi_pk_dca || Object.values(xau.results)[0]) : null;
  if (XAU_OHLC) fs.writeFileSync(path.join(DIST, "assets", "xauusd.json"), JSON.stringify({
    symbol: "XAUUSD", source: "data/macro/XAUUSD_D.csv", digits: 2, ohlc: XAU_OHLC, forecast: chartForecast("XAUUSD"), quote: liveQuote("XAUUSD_D", XAU_OHLC),
    sets: [
      ...(xd ? [{ key: "bt", label: "Luật RSI ngày", unit: "%", trades: dailyTrades(xd.daily_backtest.trades_all || xd.daily_backtest.last_trades) }] : []),
      ...(m15 && (m15.clusters || []).length ? [{ key: "m15", label: "Cụm lệnh EA M15", tag: "EA", unit: " $", trades: m15.clusters.map((c) => ({ s: c.side === "BUY" ? 1 : -1, ti: c.open_time, pi: c.entry, to: c.close_time, po: c.exit, pnl: c.pnl })) }] : []),
    ],
  }));
}

const out = {
  "index.html": pageMarket(),
  "co-phieu-vn.html": pageVNBoard(),
  "the-gioi.html": pageWorld(),
  "hang-hoa.html": pageCommod(),
  "vi-mo.html": pageMacro(),
  "du-bao-vi-mo.html": pageForecast(),
  "tin-tuc.html": pageNews(),
  "chi-bao-x.html": pageXIndicators(),
  "chung-khoan-vn.html": pageVN(),
  "xauusd.html": pageXau(),
  "xauusd-yeu-to.html": pageXauFactors(),
  "xauusd-du-bao.html": pageXauForecast(),
  "xauusd-backtest.html": pageXauBacktest(),
  "xauusd-bao-cao.html": pageXauReports(),
  "xauusd-bot.html": pageXauBots(),
  "xauusd-mt5.html": pageXauMT5(),
  "xauusd-luot-song.html": pageSwingDay(),
  "xauusd-theo-gio.html": pageXauH1(),
  "nghien-cuu.html": pageResearch(),
  "kien-truc.html": pageArch(),
  "bot-arena.html": pageArena(),
  "tai-khoan.html": pageAccount(),
  "tin-hieu-mo-hinh.html": pageExt(),
  "404.html": page404(),
};
{
  const hd = path.join(ROOT, "data", "harness");
  if (fs.existsSync(hd)) {
    fs.mkdirSync(path.join(DIST, "assets", "harness"), { recursive: true });
    for (const f of fs.readdirSync(hd)) if (f.endsWith(".json")) fs.copyFileSync(path.join(hd, f), path.join(DIST, "assets", "harness", f));
  }
}
if (news) fs.writeFileSync(path.join(DIST, "assets", "news.json"), JSON.stringify({ generated_at_utc: news.generated_at_utc, notable: (news.notable || []).map((n) => ({ title: n.title, source: n.source, published_utc: n.published_utc, topics: n.topics })), by_topic: Object.fromEntries(Object.entries(news.by_topic || {}).map(([k, v]) => [k, (v || []).map((n) => ({ title: n.title, source: n.source, published_utc: n.published_utc, topics: n.topics }))])) }));
if (arena) fs.writeFileSync(path.join(DIST, "assets", "arena.json"), JSON.stringify({ order: arena.order, bots: Object.fromEntries(Object.entries(arena.bots).map(([k, b]) => [k, { name: b.name, group: b.group }])), equity: arena.equity, monthly: arena.monthly }));
for (const [f, html] of Object.entries(out)) fs.writeFileSync(path.join(DIST, f), html);
console.log("built", Object.keys(out).map((f) => `${f} ${(out[f].length / 1024).toFixed(0)}KB`).join(", "));
