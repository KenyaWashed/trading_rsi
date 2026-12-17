// Vàng theo giờ: nến 60 phút chạy thật + dải dự báo 24 giờ (phát hành 0 giờ giờ Việt Nam mỗi ngày,
// và một dải tính từ giờ mới nhất). Dữ liệu tĩnh do job hằng ngày xuất (assets/xau_h1.json); nến mới
// lấy từ /api/xau/h1 của web, 5 phút một lần. Giờ trên biểu đồ là giờ Việt Nam (UTC+7).
(function () {
  var box = document.querySelector(".xauh1");
  var LW = window.LightweightCharts;
  if (!box || !LW || !window.fetch) return;
  var VN = 7 * 3600, Z80 = 1.2816, PAST_DAYS = 7;
  var nf = new Intl.NumberFormat("vi-VN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  var nf1 = new Intl.NumberFormat("vi-VN", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  var el = box.querySelector(".lwchart"), legend = box.querySelector(".lwlegend"), stat = box.querySelector(".h1stat");
  function css(n) { return getComputedStyle(document.documentElement).getPropertyValue(n).trim(); }
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function vnTime(t) { var d = new Date((t + VN) * 1000); return d.toISOString().slice(0, 16).replace("T", " "); }
  function get(url, fresh) { return fetch(url, { cache: fresh ? "no-store" : "default" }).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); }); }

  // Cùng công thức với src/trading_channels/market/intraday.py: band_path.
  function band(last, start, steps, prof, widen) {
    var out = [], cm = 0, cv = 0;
    for (var k = 1; k <= steps; k++) {
      var t = start + k * 3600, h = new Date((t - 3600) * 1000).getUTCHours();
      cm += prof.mu[h]; cv += prof.sd[h] * prof.sd[h];
      var s = Z80 * Math.sqrt(cv) * widen;
      out.push([t, last * Math.exp(cm - s), last * Math.exp(cm), last * Math.exp(cm + s)]);
    }
    return out;
  }
  function closeBefore(bars, t) { // giá đóng của nến cuối cùng mở trước t, và giờ đóng của nó
    for (var i = bars.length - 1; i >= 0; i--) if (bars[i][0] < t) return { c: bars[i][4], at: bars[i][0] + 3600 };
    return null;
  }

  var S = null, chart = null, candles = null, bandSeries = [], bars = [], src = "", issued = [];
  function merge(live) {
    if (!live || live.status !== "ok" || !live.bars || !live.bars.length) return;
    var map = {};
    bars.forEach(function (b) { map[b[0]] = b; });
    var k = 1;
    if (live.source_key !== "yahoo") { // Binance PAXG: đưa về mức giá của nguồn tĩnh qua các giờ trùng
      var r = [];
      live.bars.forEach(function (b) { if (map[b[0]]) r.push(map[b[0]][4] / b[4]); });
      if (r.length < 5) { bars = []; map = {}; } else { r.sort(); k = r[r.length >> 1]; }
    }
    live.bars.forEach(function (b) { map[b[0]] = [b[0], b[1] * k, b[2] * k, b[3] * k, b[4] * k]; });
    bars = Object.keys(map).map(Number).sort(function (a, b) { return a - b; }).map(function (t) { return map[t]; });
    src = live.source;
  }

  function draw() {
    var up = css("--tang"), down = css("--giam");
    if (!chart) {
      el.innerHTML = "";
      box.classList.add("lw-ready");
      chart = LW.createChart(el, {
        autoSize: true,
        localization: { locale: "vi-VN", priceFormatter: function (p) { return nf.format(p); } },
        timeScale: { timeVisible: true, secondsVisible: false, rightOffset: 6 },
        crosshair: { mode: LW.CrosshairMode.Normal },
        rightPriceScale: { scaleMargins: { top: 0.08, bottom: 0.06 } },
      });
      candles = chart.addSeries(LW.CandlestickSeries, { borderVisible: false });
      chart.subscribeCrosshairMove(function (p) { show(p && p.time != null ? p.time - VN : null); });
    }
    chart.applyOptions({
      layout: { background: { type: "solid", color: css("--panel") }, textColor: css("--muted"), fontFamily: css("--mono") || "monospace", fontSize: 11, attributionLogo: true },
      grid: { vertLines: { color: css("--line") }, horzLines: { color: css("--line") } },
    });
    candles.applyOptions({ upColor: up, downColor: down, wickUpColor: up, wickDownColor: down });
    candles.setData(bars.map(function (b) { return { time: b[0] + VN, open: b[1], high: b[2], low: b[3], close: b[4] }; }));
    bandSeries.forEach(function (s) { chart.removeSeries(s); });
    bandSeries = []; issued = [];
    var last = bars[bars.length - 1], lastClose = last[0] + 3600;
    // các dải phát hành lúc 0 giờ giờ Việt Nam (17:00 UTC) của 7 ngày gần nhất
    var day = Math.floor((lastClose - 17 * 3600) / 86400) * 86400 + 17 * 3600;
    for (var d = PAST_DAYS; d >= 0; d--) {
      var t0 = day - d * 86400, cb = closeBefore(bars, t0);
      if (!cb || t0 - cb.at > 3 * 3600) continue; // thị trường đóng cửa lúc đó
      var ks = (S.day_scales || {})[String(t0)] || S.scale || 1;
      issued.push({ t: t0, last: cb.c, path: band(cb.c, t0, 24, S.profile, S.widen * ks), kind: "day" });
    }
    issued.push({ t: lastClose, last: last[4], path: band(last[4], lastClose, 24, S.profile, S.widen * (S.scale || 1)), kind: "now" });
    issued.forEach(function (f) {
      var now = f.kind === "now";
      var mk = function (i) { return [{ time: f.t + VN, value: f.last }].concat(f.path.map(function (p) { return { time: p[0] + VN, value: +p[i].toFixed(2) }; })); };
      [[1, "--muted", 1, 1], [3, "--muted", 1, 1], [2, now ? "--giam" : "--acc", now ? 2 : 1.5, 2]].forEach(function (sp) {
        var s = chart.addSeries(LW.LineSeries, { color: css(sp[1]), lineWidth: sp[2], lineStyle: sp[3], priceLineVisible: false, lastValueVisible: now && sp[0] === 2, crosshairMarkerVisible: false, title: now && sp[0] === 2 ? "24 giờ tới" : "" });
        s.setData(mk(sp[0]));
        bandSeries.push(s);
      });
    });
    summary();
  }

  function bandAt(t) { // dải ngày chứa giờ đóng t
    for (var i = issued.length - 1; i >= 0; i--) {
      var f = issued[i];
      if (t > f.t && t <= f.t + 24 * 3600) for (var j = 0; j < f.path.length; j++) if (f.path[j][0] === t) return { f: f, p: f.path[j] };
    }
    return null;
  }
  function show(t) {
    var b = null;
    if (t != null) for (var i = bars.length - 1; i >= 0; i--) if (bars[i][0] === t) { b = bars[i]; break; }
    if (!b && t == null) b = bars[bars.length - 1];
    if (!b) {
      var fb = t != null ? bandAt(t) : null;
      legend.innerHTML = fb ? "<b>" + vnTime(t) + "</b> dự báo: giữa " + nf.format(fb.p[2]) + " · dải 80% " + nf.format(fb.p[1]) + " – " + nf.format(fb.p[3]) : "";
      return;
    }
    var chg = (b[4] / b[1] - 1) * 100, cls = chg > 0 ? "tang" : chg < 0 ? "giam" : "tc";
    var bb = bandAt(b[0] + 3600), inside = bb ? b[4] >= bb.p[1] && b[4] <= bb.p[3] : null;
    legend.innerHTML = "<b>" + vnTime(b[0]) + "</b> O " + nf.format(b[1]) + " H " + nf.format(b[2]) + " L " + nf.format(b[3]) + ' C <span class="' + cls + '">' + nf.format(b[4]) + "</span>" +
      (bb ? " · dự báo phát hành " + vnTime(bb.f.t) + ": giữa " + nf.format(bb.p[2]) + ", dải " + nf.format(bb.p[1]) + " – " + nf.format(bb.p[3]) + (inside ? ' <span class="tang">trong dải</span>' : ' <span class="giam">ngoài dải</span>') : "");
  }

  function summary() {
    var today = null;
    for (var i = issued.length - 1; i >= 0; i--) if (issued[i].kind === "day") { today = issued[i]; break; }
    var last = bars[bars.length - 1], html = "";
    if (today) {
      var inn = 0, n = 0;
      bars.forEach(function (b) {
        var t = b[0] + 3600;
        if (t <= today.t || t > today.t + 86400) return;
        var p = today.path[(t - today.t) / 3600 - 1]; if (!p) return;
        n++; if (b[4] >= p[1] && b[4] <= p[3]) inn++;
      });
      var end = today.path[today.path.length - 1];
      html += '<div class="kpi"><div class="label">Dải hôm nay (phát hành ' + vnTime(today.t).slice(11) + " " + vnTime(today.t).slice(0, 10) + ')</div><div class="value">' + nf.format(end[1]) + " – " + nf.format(end[3]) + '</div><div class="sub">từ ' + nf.format(today.last) + "; " + n + " giờ đã chạy, " + inn + " giờ nằm trong dải</div></div>";
    }
    var now = issued[issued.length - 1], e2 = now.path[now.path.length - 1];
    html += '<div class="kpi"><div class="label">24 giờ tới, tính từ ' + vnTime(now.t) + '</div><div class="value">' + nf.format(e2[1]) + " – " + nf.format(e2[3]) + '</div><div class="sub">giá hiện tại ' + nf.format(last[4]) + ", 80% khả năng nằm trong khoảng này</div></div>";
    var c = S.check || {};
    if (c.inside_pct != null) html += '<div class="kpi"><div class="label">Kiểm chứng ' + c.days + ' ngày gần nhất</div><div class="value">' + nf1.format(c.inside_pct) + '%</div><div class="sub">số giờ giá nằm trong dải 80% (mục tiêu 80%)</div></div>';
    stat.innerHTML = html;
    var srcEl = box.querySelector(".h1src");
    if (srcEl) srcEl.textContent = "Nguồn nến: " + (src || S.source) + ". Nến cuối: " + vnTime(last[0]) + " giờ Việt Nam.";
    show(null);
  }

  function range(hours, btn) {
    if (!chart || !bars.length) return;
    var end = bars[bars.length - 1][0] + VN + 25 * 3600;
    chart.timeScale().setVisibleRange({ from: end - hours * 3600 - 25 * 3600, to: end });
    box.querySelectorAll(".h1range button").forEach(function (b) { var a = b === btn; b.classList.toggle("active", a); b.setAttribute("aria-pressed", a ? "true" : "false"); });
  }
  var curH = 72;
  box.querySelectorAll(".h1range button").forEach(function (b) { b.addEventListener("click", function () { curH = +b.getAttribute("data-h"); range(curH, b); }); });

  get(box.getAttribute("data-src")).then(function (s) {
    S = s; bars = (s.bars || []).slice(); src = s.source;
    return get(box.getAttribute("data-live"), true).then(merge).catch(function () {});
  }).then(function () {
    if (!S || bars.length < 48) return;
    draw();
    range(curH, box.querySelector('.h1range button[data-h="' + curH + '"]'));
    new MutationObserver(draw).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    setInterval(function () {
      get(box.getAttribute("data-live"), true).then(function (l) { merge(l); draw(); }).catch(function () {});
    }, 5 * 60 * 1000);
  }).catch(function () { /* giữ phần chữ dự phòng */ });
})();
