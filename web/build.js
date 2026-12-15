// build.js · builds the static site for the Cloudflare Worker "trading" (trading.dktr.workers.dev).
// No dependencies: reads JSON written by the Python channels and writes plain HTML to ./dist.
//   node build.js            -> dist/
// Data inputs (all optional, a page says so when one is missing):
//   web/data/market.json            scripts/export_web_data.py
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
  const legend = series.length > 1 ? `<div class="legend">${series.map((s, i) => `<span><i class="${i ? "d" : ""}"></i>${esc(s.name)}</span>`).join("")}</div>` : "";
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
const NAV = [
  ["/", "Thị trường"],
  ["/chung-khoan-vn", "Chứng khoán VN"],
  ["/xauusd", "XAUUSD"],
  ["/nghien-cuu", "Nghiên cứu"],
];

function layout({ href, title, desc, body, before = "" }) {
  const nav = NAV.map(([h, t]) => `<a href="${link(h)}"${h === href ? ' class="active" aria-current="page"' : ""}>${esc(t)}</a>`).join("");
  return `<!doctype html>
<html lang="vi" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${esc(title)} · trading</title>
<meta name="description" content="${esc(desc)}">${REL ? `\n<meta name="claude:search" content="Bản xem trước web trading: bảng theo dõi thị trường Việt Nam, thế giới và vàng; kênh chứng khoán Việt Nam với luật RSI cho vốn 100.000 đồng; kênh XAUUSD so sánh EA RSI DCA với các bot vàng; trang nghiên cứu kỹ thuật. Nền tối đen trắng, bảng số và biểu đồ đường.">` : ""}
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=JetBrains+Mono:wght@400;500&family=Source+Serif+4:wght@400;700&family=Space+Grotesk:wght@400;500;600&display=swap">
<link rel="stylesheet" href="${asset("style.css")}">
<script>try{var t=localStorage.getItem("tr-theme");if(t)document.documentElement.setAttribute("data-theme",t);else if(matchMedia("(prefers-color-scheme: light)").matches)document.documentElement.setAttribute("data-theme","light")}catch(e){}</script>
</head>
<body>
<header class="topbar">
  <a class="brand" href="${link("/")}"><b>KenyaWashed</b><i>trading</i></a>
  <nav class="topnav">${nav}</nav>
  <div class="tools"><button class="iconbtn menu-btn" type="button" aria-label="Mở menu">Menu</button><button class="iconbtn theme-btn" type="button">Sáng</button></div>
</header>
${before}
<main class="wrap">
${body}
</main>
<footer><div class="inner">
<p>Trang này để học và nghiên cứu, không phải lời khuyên đầu tư hay lời mời mua bán. Kết quả backtest là quá khứ, có chi phí giả định và không đảm bảo lợi nhuận tương lai. Mã nguồn: repo <code>trading_rsi</code>.</p>
<p class="meta">${SITE} · dựng lúc ${esc(new Date().toISOString().slice(0, 16).replace("T", " "))} UTC</p>
</div></footer>
<script src="${asset("app.js")}" defer></script>
</body>
</html>`;
}

// ---------- data ----------
const market = readJson(path.join(ROOT, "data/market.json"));
const vn = readJson(path.join(ROOT, "data/vn_stocks.json"));
const xau = readJson(path.join(ROOT, "data/xauusd_backtest.json"));
const bots = readJson(path.join(REPO, "channels/xauusd/reference/bots.json"));
const seller = (xau && xau.seller_reference) || readJson(path.join(REPO, "channels/xauusd/reference/seller_backtest_2026.json"));

// ---------- page: Thị trường ----------
function pageMarket() {
  if (!market) return layout({ href: "/", title: "Thị trường", desc: "Dữ liệu thị trường", body: "<h1>Thị trường</h1><p>Chưa có web/data/market.json. Chạy <code>python scripts/export_web_data.py</code>.</p>" });
  const w = market.world || [];
  const tick = w.map((r) => `<span><b>${esc(r.symbol)}</b>${nf(r.last, 2)} ${cpct(r.d1)}</span>`).join("");
  const before = `<div class="ticker" aria-label="Thế giới">${tick}</div>`;
  const s = market.vn_proxy.series || [];
  const last = s.length ? s[s.length - 1] : null;
  const b = market.breadth || {};
  const tot = (b.up || 0) + (b.down || 0) + (b.flat || 0) || 1;

  const heat = (market.heatmap || []).map((r) => {
    const a = Math.min(Math.abs(r.d1) / 7, 1) * 0.55 + 0.08;
    const bg = r.d1 > 0 ? `rgba(52,211,153,${a.toFixed(2)})` : r.d1 < 0 ? `rgba(248,113,113,${a.toFixed(2)})` : "var(--panel2)";
    return `<div class="tile" style="background:${bg}"><b>${esc(r.symbol)}</b>${nf(r.close)}<br>${pct(r.d1)} · 1T ${pct(r.w1, 1)}<br><span class="dim">GT20 ${nf(r.value20_bn, 0)} tỷ</span></div>`;
  }).join("");

  const moverTbl = (rows) => `<table class="tbl"><thead><tr><th>Mã</th><th class="n">Giá</th><th class="n">Phiên</th><th class="n">1 tuần</th><th>3 tháng</th></tr></thead><tbody>${rows.map((r) => `<tr><td><b>${esc(r.symbol)}</b></td><td class="n">${nf(r.close)}</td><td class="n">${cpct(r.d1)}</td><td class="n">${cpct(r.w1, 1)}</td><td>${spark(r.spark)}</td></tr>`).join("")}</tbody></table>`;

  const worldTbl = `<div class="scroll"><table class="tbl"><thead><tr><th>Mã</th><th>Tên</th><th class="n">Giá</th><th class="n">Phiên</th><th class="n">1 tuần</th><th class="n">1 tháng</th><th class="n">Từ đầu năm</th><th class="n">1 năm</th><th class="n">Từ đỉnh</th><th class="n">Ngày</th></tr></thead><tbody>${w.map((r) => `<tr><td><b>${esc(r.symbol)}</b></td><td class="dim">${esc(r.name)}</td><td class="n">${nf(r.last, 2)}</td><td class="n">${cpct(r.d1)}</td><td class="n">${cpct(r.w1)}</td><td class="n">${cpct(r.m1)}</td><td class="n">${cpct(r.ytd)}</td><td class="n">${cpct(r.y1)}</td><td class="n">${cpct(r.from_peak)}</td><td class="n dim">${esc(r.date)}</td></tr>`).join("")}</tbody></table></div>`;

  const g = market.gold || {};
  const gs = (g.gld_series || []);
  const news = ((market.news || {}).items || []).map((n) => {
    const u = safeUrl(n.link);
    const t = u ? `<a href="${esc(u)}" rel="noopener nofollow" target="_blank">${esc(n.title)}</a>` : esc(n.title);
    return `<li>${t}<br><span class="meta">${esc(n.source)} · ${esc((n.published || "").slice(0, 22))} · cảm xúc ${cpct(n.sentiment * 100, 0)}</span></li>`;
  }).join("");

  const es = (vn && vn.event_study) || [];
  const esTbl = es.length ? `<div class="scroll"><table class="tbl"><thead><tr><th>Điều kiện cuối phiên</th><th class="n">Số lần</th><th class="n">TB 5 phiên</th><th class="n">Tỉ lệ tăng 5p</th><th class="n">TB 20 phiên</th><th class="n">Tỉ lệ tăng 20p</th></tr></thead><tbody>${es.map((r) => `<tr><td>${esc(r.condition)}</td><td class="n">${nf(r.events)}</td><td class="n">${cpct(r.avg_5d_pct)}</td><td class="n">${nf(r.win_5d_pct, 1)}%</td><td class="n">${cpct(r.avg_20d_pct)}</td><td class="n">${nf(r.win_20d_pct, 1)}%</td></tr>`).join("")}</tbody></table></div>` : "";

  const body = `
<div class="dash">
<aside class="side">
  <div class="grp">Việt Nam</div><a href="#tong-quan">Tổng quan</a><a href="#ban-do-nhiet">Bản đồ nhiệt</a><a href="#tang-giam">Tăng/giảm mạnh</a>
  <div class="grp">Thế giới</div><a href="#the-gioi">Chỉ số và cổ phiếu lớn</a><a href="#vang">Vàng</a>
  <div class="grp">Học từ dữ liệu</div><a href="#luat-san">Luật sàn VN</a><a href="#luat-du-lieu">Luật rút ra từ dữ liệu</a>
  <div class="grp">Tin</div><a href="#tin">Tin vĩ mô</a>
</aside>
<div>
<h1>Thị trường</h1>
<p class="lede">Bảng theo dõi nhanh từ dữ liệu của repo: rổ cổ phiếu Việt Nam, chỉ số và ETF thế giới, vàng và tin vĩ mô. Bố cục học theo trang dữ liệu thị trường của nmquan.vn, số liệu là của repo.</p>
<p class="meta">Dữ liệu tới ${esc(last ? last[0] : "?")} · xuất lúc ${esc((market.generated_at_utc || "").slice(0, 16).replace("T", " "))} UTC</p>

<h2 id="tong-quan">Tổng quan Việt Nam</h2>
<div class="grid g4">
  <div class="card kpi"><div class="label">Chỉ số đại diện</div><div class="value">${last ? nf(last[1], 0) : "–"}</div><div class="sub">không phải VN-Index chính thức</div></div>
  <div class="card kpi"><div class="label">Mã tăng / giảm / đứng</div><div class="value"><span class="up">${b.up || 0}</span> / <span class="down">${b.down || 0}</span> / <span class="flat">${b.flat || 0}</span></div><div class="bar" style="margin-top:8px"><i style="width:${((b.up || 0) / tot) * 100}%;background:var(--up)"></i><i style="width:${((b.flat || 0) / tot) * 100}%;background:var(--flat)"></i><i style="width:${((b.down || 0) / tot) * 100}%;background:var(--down)"></i></div></div>
  <div class="card kpi"><div class="label">Giá trị GD TB 20 phiên</div><div class="value">${nf(b.total_value20_bn, 0)}</div><div class="sub">tỷ đồng, cộng cả rổ</div></div>
  <div class="card kpi"><div class="label">Tâm lý tin</div><div class="value" style="font-size:18px">${esc(((market.news || {}).tone || "–").replace(/_/g, " "))}</div><div class="sub">theo điểm cảm xúc tiêu đề</div></div>
</div>
<div class="card" style="margin-top:16px">
  <h3>Chỉ số đại diện 2 năm</h3>
  ${lineChart([{ name: "Chỉ số đại diện", points: s.map((p) => [p[0], p[1]]) }], { area: true, label: "Chỉ số đại diện" })}
  <p class="note warn">${esc(market.proxy_note)}</p>
</div>

<h2 id="ban-do-nhiet">Bản đồ nhiệt rổ cổ phiếu</h2>
<p class="dim">Màu theo % thay đổi phiên gần nhất, xếp theo giá trị giao dịch bình quân 20 phiên (GT20).</p>
<div class="heat">${heat}</div>

<h2 id="tang-giam">Tăng và giảm mạnh nhất</h2>
<div class="grid g2"><div class="card"><h3>Tăng mạnh</h3>${moverTbl(market.top_gainers || [])}</div><div class="card"><h3>Giảm mạnh</h3>${moverTbl(market.top_losers || [])}</div></div>

<h2 id="the-gioi">Thế giới</h2>
<div class="card">${worldTbl}<p class="meta">Dùng ETF thay cho chỉ số: SPY ~ S&amp;P 500, QQQ ~ Nasdaq-100, URTH ~ MSCI World, EEM ~ thị trường mới nổi.</p></div>

<h2 id="vang">Vàng</h2>
<div class="grid g4">
  <div class="card kpi"><div class="label">${esc(g.symbol || "GLD")}</div><div class="value">${nf(g.last, 2)}</div><div class="sub">${cpct(g.d1)} phiên</div></div>
  <div class="card kpi"><div class="label">1 tháng</div><div class="value">${cpct(g.m1)}</div></div>
  <div class="card kpi"><div class="label">Từ đầu năm</div><div class="value">${cpct(g.ytd)}</div></div>
  <div class="card kpi"><div class="label">RSI14 ngày</div><div class="value">${nf(g.gld_rsi14, 1)}</div><div class="sub">&lt;30 quá bán, &gt;70 quá mua</div></div>
</div>
<div class="card" style="margin-top:16px">${lineChart([{ name: "GLD", points: gs }], { area: true, fmt: (v) => nf(v, 0) })}<p class="meta">GLD là quỹ ETF vàng, đi theo giá vàng thế giới. Giá XAUUSD M15 dùng cho backtest ở tab XAUUSD.</p></div>

<h2 id="luat-san">Luật sàn Việt Nam cần nhớ</h2>
<div class="grid g3">
  <div class="card"><h3>Biên độ giá</h3><p>HOSE ±7%, HNX ±10%, UPCoM ±15% mỗi phiên. Ngày đầu niêm yết rộng hơn (HOSE ±20%).</p></div>
  <div class="card"><h3>Lô và lô lẻ</h3><p>Lô chẵn 100 cổ phiếu. Lô lẻ 1–99 cổ phiếu, khớp ở bảng riêng, thanh khoản mỏng và giá thường kém hơn vài bước giá.</p></div>
  <div class="card"><h3>Thanh toán và chi phí</h3><p>T+2,5: mua hôm nay thì sớm nhất chiều T+2 mới bán được. Không bán khống. Thuế bán 0,1%, phí môi giới thường 0–0,15% mỗi chiều.</p></div>
</div>

<h2 id="luat-du-lieu">Luật rút ra từ dữ liệu</h2>
<p class="dim">Đo lợi nhuận từ giá mở cửa phiên kế tiếp sau mỗi điều kiện, trên rổ ${esc(((vn && vn.universe) || []).length)} mã từ 2021, chưa trừ phí. So với dòng “Mọi phiên” để biết điều kiện có hơn ngẫu nhiên không.</p>
<div class="card">${esTbl}</div>
<ul class="tight">
  <li>RSI2 dưới 10 chỉ có lợi thế khi giá còn trên SMA200: +0,63% sau 5 phiên so với −0,11% khi dưới SMA200. Lọc xu hướng quan trọng hơn bản thân RSI.</li>
  <li>RSI14 dưới 30 tăng tỉ lệ thắng 20 phiên lên 59%, nhưng sau 5 phiên gần như không hơn ngẫu nhiên. Đây là tín hiệu cho kỳ nắm giữ vài tuần, không phải lướt.</li>
  <li>Phiên đóng cửa giảm sàn thường hồi trong 20 phiên tiếp theo (trung bình +6%), nhưng mẫu nhỏ (308 lần) và có thiên lệch sống sót vì rổ là các mã lớn còn tồn tại.</li>
  <li>Một vòng mua bán lô lẻ tốn khoảng 1% (phí, thuế, chênh giá), lớn hơn lợi thế 5 phiên của mọi điều kiện ở trên. Vì vậy với vốn nhỏ, ít lệnh mà giữ lâu tốt hơn lướt nhiều.</li>
</ul>

<h2 id="tin">Tin vĩ mô</h2>
<div class="card"><ul class="news">${news || "<li class=dim>Chưa có tin.</li>"}</ul><p class="meta">Tiêu đề và đường dẫn lấy từ nguồn RSS mà pipeline của repo đọc. Điểm cảm xúc là ước lượng tự động.</p></div>
</div></div>`;
  return layout({ href: "/", title: "Thị trường", desc: "Bảng theo dõi thị trường Việt Nam, thế giới và vàng", body, before });
}

// ---------- page: Chứng khoán VN ----------
function pageVN() {
  if (!vn) return layout({ href: "/chung-khoan-vn", title: "Chứng khoán VN", desc: "", body: "<h1>Chứng khoán Việt Nam</h1><p>Chưa có web/data/vn_stocks.json.</p>" });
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
  <h3>Bộ lọc xu hướng</h3><p>Cả hai luật chỉ mua khi giá trên SMA200, vì dữ liệu cho thấy RSI thấp khi giá dưới SMA200 gần như không có lợi thế (xem bảng luật ở tab Thị trường).</p></div>
</div>

<h2>Cổ phiếu nên theo dõi</h2>
<p>Đây là danh sách lọc theo tiêu chí, xếp theo số tiêu chí đạt, không phải lệnh mua. Tiêu chí: mua được ít nhất 2 cổ với 100.000 đồng, giá trên SMA200, RSI2 dưới 10, thanh khoản 20 phiên trên 50 tỷ. Dữ liệu ngày ${esc(scrDate)}.</p>
<div class="card scroll"><table class="tbl"><thead><tr><th>Mã</th><th class="n">Giá</th><th class="n">Phiên</th><th class="n">Mua được</th><th class="n">RSI14</th><th class="n">RSI2</th><th>Tiêu chí</th><th>Vùng</th></tr></thead><tbody>${screen}</tbody></table></div>
<div class="note">Một lựa chọn khác cho vốn rất nhỏ là chứng chỉ quỹ mở hoặc ETF mô phỏng VN30/VN-Index: mua được từ vài chục nghìn đồng, phân tán sẵn, không phải canh RSI. Hợp với người muốn tích luỹ đều hằng tháng.</div>

<h2>Lệnh gần nhất của luật RSI14</h2>
<div class="card scroll"><table class="tbl"><thead><tr><th>Mã</th><th class="n">SL</th><th class="n">Ngày mua</th><th class="n">Giá mua</th><th class="n">Ngày bán</th><th class="n">Giá bán</th><th class="n">Số phiên</th><th class="n">Lãi/lỗ (đ)</th></tr></thead><tbody>${trades}</tbody></table></div>

<h2>Giới hạn của kết quả</h2>
<ul class="tight">
  <li>Rổ là ${esc((vn.universe || []).length)} mã lớn đang còn niêm yết hôm nay, nên có thiên lệch sống sót: những mã đã huỷ niêm yết không có trong dữ liệu.</li>
  <li>Giá đã điều chỉnh cổ tức và chia tách theo nguồn dữ liệu của repo; khớp lô lẻ thực tế có thể kém hơn giả định.</li>
  <li>Mã nguồn: <code>src/trading_channels/vn_stocks</code>, chạy lại bằng <code>python scripts/export_web_data.py</code>.</li>
</ul>`;
  return layout({ href: "/chung-khoan-vn", title: "Chứng khoán VN", desc: "RSI cho tài khoản 100.000 đồng: luật, chi phí, backtest và bộ lọc cổ phiếu", body });
}

// ---------- page: XAUUSD ----------
function pageXau() {
  const sm = (seller && seller.metrics) || {};
  const months = seller ? Object.entries(seller.monthly_pct || {}) : [];
  const maxM = Math.max(1, ...months.map((m) => Math.abs(m[1])));
  const monthRows = months.map(([m, v]) => barRow(m, v, maxM, v >= 0 ? "up" : "down")).join("");
  const presetName = { rsi_pk_dca: "RSI PK + DCA dương (như EA)", no_dca: "Một lệnh, không nhồi", no_filters: "Bỏ lọc EMA và phân kỳ", negative_grid: "Grid DCA âm (rủi ro cao)" };

  let ours = `<div class="card"><h3>Kết quả chạy lại của mình</h3><p>Chưa có số. Máy dựng web không tải được dữ liệu giá vàng, nên backtest M15 sẽ chạy trong GitHub Actions (workflow <code>xauusd_backtest.yml</code>, dữ liệu OANDA 5 phút trên Hugging Face) và trang này tự cập nhật sau lần chạy đầu. Hoặc chạy bằng MT5 trên máy Windows theo hướng dẫn ở dưới.</p></div>`;
  if (xau && xau.results) {
    const rows = Object.entries(xau.results).map(([k, r]) => {
      const m = r.metrics || {};
      return `<tr><td><b>${esc(presetName[k] || k)}</b></td><td class="n">${cpct(m.net_profit_pct, 1)}</td><td class="n">${nf(m.profit_factor, 2)}</td><td class="n">${pct(m.max_equity_dd_pct, 2, false)}</td><td class="n">${nf(m.recovery_factor, 2)}</td><td class="n">${nf(m.trades)}</td><td class="n">${nf(m.clusters)}</td><td class="n">${m.cluster_win_rate == null ? "–" : nf(m.cluster_win_rate, 1) + "%"}</td></tr>`;
    }).join("");
    const main = xau.results.rsi_pk_dca || Object.values(xau.results)[0];
    const series = [{ name: "RSI PK + DCA dương", points: (main.equity_daily || []).map((p) => [p[0], p[1]]) }];
    if (xau.results.no_dca) series.push({ name: "Một lệnh, không nhồi", points: (xau.results.no_dca.equity_daily || []).map((p) => [p[0], p[1]]) });
    ours = `<div class="card"><h3>Kết quả chạy lại của mình</h3><p class="meta">Nguồn ${esc(xau.data_source)} · ${nf(xau.bars_m15)} nến M15 · ${esc((xau.period || []).join(" → "))} · chạy lúc ${esc(xau.generated_at_utc)}</p>
<div class="scroll"><table class="tbl"><thead><tr><th>Cấu hình</th><th class="n">Lãi ròng</th><th class="n">PF</th><th class="n">Sụt equity</th><th class="n">RF</th><th class="n">Lệnh</th><th class="n">Cụm</th><th class="n">Cụm thắng</th></tr></thead><tbody>${rows}</tbody></table></div>
${lineChart(series, { fmt: (v) => nf(v, 0) })}
<ul class="tight">${(xau.caveats || []).map((c) => `<li>${esc(c)}</li>`).join("")}</ul></div>`;
  }

  const botGroups = ((bots && bots.groups) || []).map((g) => {
    const rows = g.items.map((it) => {
      const u = safeUrl(it.url);
      const name = u ? `<a href="${esc(u)}" rel="noopener" target="_blank">${esc(it.name)}</a>` : esc(it.name);
      const extra = [it.price_usd != null ? `${nf(it.price_usd, it.price_usd % 1 ? 2 : 0)} USD` : "", it.rating ? `đánh giá ${esc(it.rating)}` : "", it.stop_loss ? `SL: ${esc(it.stop_loss)}` : "", it.grid_martingale ? `Grid/martingale: ${esc(it.grid_martingale)}` : ""].filter(Boolean).join(" · ");
      return `<tr><td><b>${name}</b><br><span class="meta">${extra}</span></td><td>${esc(it.style)}</td><td>${esc(it.verified)}</td></tr>`;
    }).join("");
    return `<h3>${esc(g.group)}</h3>${g.source ? `<p class="meta">${esc(g.source)}</p>` : ""}<div class="card scroll"><table class="tbl"><thead><tr><th style="width:28%">Tên</th><th>Cách đánh</th><th style="width:30%">Kiểm chứng</th></tr></thead><tbody>${rows}</tbody></table></div>`;
  }).join("");
  const take = ((bots && bots.takeaways) || []).map((t) => `<li>${esc(t)}</li>`).join("");

  const body = `
<h1>XAUUSD</h1>
<p class="lede">Chiến lược RSI PK · DCA dương trên vàng M15, viết lại thành EA mở và engine backtest Python, so với số người bán công bố, với các EA vàng nổi tiếng trên MQL5 Market và các mô hình trên Hugging Face.</p>

<h2>Chiến lược đang đánh</h2>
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
<p class="note">Kiểu đánh này thua nhiều cụm nhỏ (chỉ khoảng 1/4 cụm thắng) và ăn vài cụm lớn khi vàng chạy xu hướng. Chuỗi thua 14 cụm liên tiếp là bình thường với nó, nên cần vốn và tâm lý chịu được.</p>

<h2>Số người bán công bố và số mình chạy lại</h2>
<div class="grid g2">
  <div class="card"><h3>Báo cáo MT5 của người bán</h3><p class="meta">${esc(seller ? seller.tester : "")} · ${esc(seller ? seller.period : "")} · vốn ${nf(seller ? seller.deposit : null)} · ${esc(seller ? seller.lot : "")}</p>
  <div class="grid g2" style="gap:10px">
    <div class="kpi"><div class="label">Lãi ròng</div><div class="value">${cpct(sm.net_profit_pct, 1)}</div></div>
    <div class="kpi"><div class="label">Sụt equity</div><div class="value">${pct(sm.max_equity_dd_pct, 2, false)}</div></div>
    <div class="kpi"><div class="label">Profit factor</div><div class="value">${nf(sm.profit_factor, 2)}</div></div>
    <div class="kpi"><div class="label">Cụm thắng</div><div class="value">${nf(sm.cluster_win_rate, 1)}%</div><div class="sub">${nf(sm.clusters)} cụm, ${nf(sm.trades)} lệnh</div></div>
  </div>
  <table class="tbl" style="margin-top:12px"><tbody>${monthRows}</tbody></table>
  <p class="note warn">${esc(seller ? seller.note : "")} Lãi tập trung vào tháng 1, 3 và 11; 5 tháng âm nhẹ, các tháng còn lại gần hoà vốn.</p></div>
  ${ours}
</div>

<h2>Backtest thế nào cho đúng</h2>
<div class="grid g2">
  <div class="card"><h3>Engine Python trong repo</h3><ul class="tight">
    <li>Tín hiệu tính ở giá đóng cửa M15, khớp ở giá mở nến sau.</li>
    <li>EMA H1/H4 và ATR H1 chỉ lấy từ nến đã đóng, có test chống nhìn trước tương lai.</li>
    <li>Giá Bid làm nến, Ask = Bid + spread; lệnh bán chạm dừng lỗ theo Ask.</li>
    <li>Dừng lỗ trong nến; giá mở nhảy qua dừng lỗ thì khớp ở giá mở.</li>
    <li>Sụt equity tính theo điểm xấu nhất trong nến, có mức cháy tài khoản.</li>
  </ul></div>
  <div class="card"><h3>Gắn MetaTrader 5</h3><ol class="steps">
    <li>Mở <code>channels/xauusd/mql5/KW_RSI_PK_DCA.mq5</code> trong MetaEditor, bấm Compile (F7).</li>
    <li>Strategy Tester: XAUUSD, M15, “Every tick based on real ticks”, cùng kỳ và vốn như người bán.</li>
    <li>Lưu báo cáo HTML, chạy <code>python scripts/xauusd_compare_mt5.py</code> để so với engine Python.</li>
    <li>Xuất nến và spread thật của sàn: <code>python scripts/xauusd_mt5_export.py</code> (Windows, gói MetaTrader5).</li>
  </ol></div>
</div>

<h2>So với các bot vàng nổi tiếng</h2>
<p class="dim">${esc(bots ? bots.note : "")}</p>
${botGroups}
${take ? `<h3>Rút ra</h3><ul class="tight">${take}</ul>` : ""}`;
  return layout({ href: "/xauusd", title: "XAUUSD", desc: "RSI PK DCA trên vàng M15: EA mở, backtest và so sánh với bot vàng nổi tiếng", body });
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
  return layout({ href: "/nghien-cuu", title: "Nghiên cứu", desc: "Ý tưởng kỹ thuật và cách kiểm chứng", body });
}

function page404() {
  return layout({ href: "", title: "Không tìm thấy", desc: "", body: '<h1>Không tìm thấy trang</h1><p><a href="${link("/")}">Về trang Thị trường</a></p>' });
}

// ---------- write ----------
fs.rmSync(DIST, { recursive: true, force: true });
fs.mkdirSync(path.join(DIST, "assets"), { recursive: true });
for (const f of fs.readdirSync(path.join(ROOT, "assets"))) fs.copyFileSync(path.join(ROOT, "assets", f), path.join(DIST, "assets", f));
const out = {
  "index.html": pageMarket(),
  "chung-khoan-vn.html": pageVN(),
  "xauusd.html": pageXau(),
  "nghien-cuu.html": pageResearch(),
  "404.html": page404(),
};
for (const [f, html] of Object.entries(out)) fs.writeFileSync(path.join(DIST, f), html);
console.log("built", Object.keys(out).map((f) => `${f} ${(out[f].length / 1024).toFixed(0)}KB`).join(", "));
