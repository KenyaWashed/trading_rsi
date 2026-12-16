// VN-Index chart drawn with TradingView Lightweight Charts (Apache-2.0), from the site's own VN-Index data.
// TradingView's embed widget can't show HOSE symbols, so this is the closest look and feel.
// If the library or the data fails, the SVG chart already in the box stays.
(function () {
  var box = document.querySelector(".lwbox");
  if (!box || !window.LightweightCharts || !window.fetch) return;
  var LW = window.LightweightCharts, el = box.querySelector(".lwchart"), legend = box.querySelector(".lwlegend");
  var MAS = [[20, "--acc"], [50, "--tc"], [200, "--san"]];

  function css(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
  function sma(rows, n) {
    var out = [], sum = 0;
    for (var i = 0; i < rows.length; i++) {
      sum += rows[i].close;
      if (i >= n) sum -= rows[i - n].close;
      if (i >= n - 1) out.push({ time: rows[i].time, value: +(sum / n).toFixed(2) });
    }
    return out;
  }
  var nf = new Intl.NumberFormat("vi-VN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

  fetch(box.getAttribute("data-src")).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); }).then(function (d) {
    var rows = (d.ohlc || []).map(function (x) { return { time: x[0], open: x[1], high: x[2], low: x[3], close: x[4] }; });
    if (rows.length < 30) return;
    el.innerHTML = "";
    box.classList.add("lw-ready");
    var chart = LW.createChart(el, {
      autoSize: true,
      localization: { locale: "vi-VN", priceFormatter: function (p) { return nf.format(p); } },
      rightPriceScale: { scaleMargins: { top: 0.08, bottom: 0.06 } },
      timeScale: { rightOffset: 4, minBarSpacing: 0.5 },
      crosshair: { mode: LW.CrosshairMode.Normal },
    });
    var candles = chart.addSeries(LW.CandlestickSeries, { borderVisible: false, priceLineVisible: true });
    candles.setData(rows);
    var lines = MAS.map(function (m) {
      var s = chart.addSeries(LW.LineSeries, { lineWidth: 1.5, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
      s.setData(sma(rows, m[0]));
      return s;
    });

    function theme() {
      var up = css("--tang"), down = css("--giam"), fg = css("--muted"), line = css("--line");
      chart.applyOptions({
        layout: { background: { type: "solid", color: css("--panel") }, textColor: fg, fontFamily: css("--mono") || "monospace", fontSize: 11, attributionLogo: true },
        grid: { vertLines: { color: line }, horzLines: { color: line } },
        rightPriceScale: { borderColor: css("--line2") },
        timeScale: { borderColor: css("--line2") },
      });
      candles.applyOptions({ upColor: up, downColor: down, wickUpColor: up, wickDownColor: down });
      lines.forEach(function (s, i) { s.applyOptions({ color: css(MAS[i][1]) }); });
    }
    function show(i) {
      if (!legend) return;
      var r = rows[i], p = i > 0 ? rows[i - 1].close : r.open, chg = (r.close / p - 1) * 100;
      var cls = chg > 0 ? "tang" : chg < 0 ? "giam" : "tc";
      var ma = MAS.map(function (m, k) {
        var v = i >= m[0] - 1 ? lines[k].data()[i - m[0] + 1] : null;
        return v ? '<span class="ma ma' + m[0] + '">MA' + m[0] + " " + nf.format(v.value) + "</span>" : "";
      }).join("");
      legend.innerHTML = "<b>" + r.time + "</b> O " + nf.format(r.open) + " H " + nf.format(r.high) + " L " + nf.format(r.low) +
        ' C <span class="' + cls + '">' + nf.format(r.close) + " (" + (chg > 0 ? "+" : "") + chg.toFixed(2).replace(".", ",") + "%)</span>" + ma;
    }
    chart.subscribeCrosshairMove(function (p) {
      var i = p && p.time != null && p.logical != null ? Math.round(p.logical) : rows.length - 1;
      show(Math.max(0, Math.min(rows.length - 1, i)));
    });
    theme();
    show(rows.length - 1);

    var last = new Date(rows[rows.length - 1].time + "T00:00:00Z");
    function range(months, btn) {
      if (!months) chart.timeScale().fitContent();
      else {
        var from = new Date(last); from.setUTCMonth(from.getUTCMonth() - months);
        chart.timeScale().setVisibleRange({ from: from.toISOString().slice(0, 10), to: rows[rows.length - 1].time });
      }
      box.querySelectorAll(".lwrange button").forEach(function (b) {
        var on = b === btn; b.classList.toggle("active", on); b.setAttribute("aria-pressed", on ? "true" : "false");
      });
    }
    var btns = box.querySelectorAll(".lwrange button");
    btns.forEach(function (b) { b.addEventListener("click", function () { range(+b.getAttribute("data-m"), b); }); });
    var def = box.querySelector('.lwrange button[data-m="24"]');
    range(24, def);

    new MutationObserver(theme).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  }).catch(function () { /* keep the SVG fallback */ });
})();
