// Candle charts drawn with TradingView Lightweight Charts (Apache-2.0) from the site's own data:
// candles + MA20/50/200, the 4-month forecast (band, median, red best-model line),
// backtest trades of trading_rsi as buy/sell markers, and live trades sent by the MT5 EA.
// If the library or the data fails, the SVG chart already in the box stays.
(function () {
  if (!window.fetch) return;
  var LW = window.LightweightCharts;
  var MAS = [[20, "--acc"], [50, "--tc"], [200, "--san"]];
  var nf2 = new Intl.NumberFormat("vi-VN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  var nf1 = new Intl.NumberFormat("vi-VN", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  var cache = {};

  function css(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
  function getJson(url, fresh) {
    if (!fresh && cache[url]) return cache[url];
    var p = fetch(url, { cache: fresh ? "no-store" : "default" }).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); });
    cache[url] = p;
    return p;
  }
  function sma(rows, n) {
    var out = [], sum = 0;
    for (var i = 0; i < rows.length; i++) {
      sum += rows[i].close;
      if (i >= n) sum -= rows[i - n].close;
      if (i >= n - 1) out.push({ time: rows[i].time, value: +(sum / n).toFixed(2) });
    }
    return out;
  }
  function signed(v, unit) {
    if (v == null || !isFinite(v)) return "–";
    return (v > 0 ? "+" : "") + (unit === "%" ? nf1.format(v) + "%" : nf2.format(v) + (unit || ""));
  }
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function day(t) {
    if (typeof t === "number") return new Date(t * 1000).toISOString().slice(0, 10);
    return String(t || "").slice(0, 10);
  }

  // Live MT5 payload -> closed trades + open positions, same shape as backtest trades.
  function liveTrades(live) {
    var byPos = {}, out = [];
    (live.deals || []).forEach(function (d) {
      var k = String(d.position || d.ticket);
      (byPos[k] = byPos[k] || []).push(d);
    });
    Object.keys(byPos).forEach(function (k) {
      var ds = byPos[k].sort(function (a, b) { return a.time - b.time; });
      var ins = ds.filter(function (d) { return d.entry === "in"; }), outs = ds.filter(function (d) { return d.entry !== "in"; });
      if (!ins.length || !outs.length) return;
      var pnl = outs.reduce(function (s, d) { return s + (d.profit_pct || 0); }, 0);
      out.push({ s: ins[0].side === "buy" ? 1 : -1, ti: day(ins[0].time), pi: ins[0].price, to: day(outs[outs.length - 1].time), po: outs[outs.length - 1].price, pnl: +pnl.toFixed(2) });
    });
    (live.positions || []).forEach(function (p) {
      out.push({ s: p.side === "buy" ? 1 : -1, ti: day(p.open_time), pi: p.open_price, to: null, po: null, pnl: p.profit_pct, open: true });
    });
    return out;
  }

  function chartBox(box) {
    if (!LW) return;
    var el = box.querySelector(".lwchart"), legend = box.querySelector(".lwlegend");
    getJson(box.getAttribute("data-src")).then(function (d) {
      var rows = (d.ohlc || []).map(function (x) { return { time: x[0], open: x[1], high: x[2], low: x[3], close: x[4] }; });
      if (rows.length < 30) return;
      var digits = d.digits == null ? 2 : d.digits;
      var nfp = new Intl.NumberFormat("vi-VN", { minimumFractionDigits: digits, maximumFractionDigits: digits });
      el.innerHTML = "";
      box.classList.add("lw-ready");
      var chart = LW.createChart(el, {
        autoSize: true,
        localization: { locale: "vi-VN", priceFormatter: function (p) { return nfp.format(p); } },
        rightPriceScale: { scaleMargins: { top: 0.08, bottom: 0.06 } },
        timeScale: { rightOffset: 4, minBarSpacing: 0.5 },
        crosshair: { mode: LW.CrosshairMode.Normal },
      });
      box._lw = chart;
      var candles = chart.addSeries(LW.CandlestickSeries, { borderVisible: false, priceLineVisible: true });
      candles.setData(rows);
      var lines = MAS.map(function (m) {
        var s = chart.addSeries(LW.LineSeries, { lineWidth: 1.5, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
        s.setData(sma(rows, m[0]));
        return s;
      });
      var times = rows.map(function (r) { return r.time; });
      var lastRow = rows[rows.length - 1];

      // ---- forecast: band q10–q90 dotted, median dashed, best model red ----
      var fc = d.forecast, fcSeries = [];
      if (fc && fc.path && fc.path.length) {
        var anchor = { time: lastRow.time, value: lastRow.close };
        var fpts = fc.path.filter(function (p) { return p[0] > lastRow.time; });
        var mk = function (idx) { return [anchor].concat(fpts.map(function (p) { return { time: p[0], value: p[idx] }; })); };
        var spec = [
          [1, "--muted", 1, 1, "q10"], [5, "--muted", 1, 1, "q90"], [3, "--acc", 1.5, 2, "q50"],
        ];
        spec.forEach(function (sp) {
          var s = chart.addSeries(LW.LineSeries, { lineWidth: sp[2], lineStyle: sp[3], priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
          s.setData(mk(sp[0]));
          fcSeries.push([s, sp[1]]);
        });
        if (fc.best && fc.best.path && fc.best.path.length === fc.path.length) {
          var off = fc.path.length - fpts.length;
          var bs = chart.addSeries(LW.LineSeries, { lineWidth: 2, priceLineVisible: false, lastValueVisible: true, crosshairMarkerVisible: false, title: "dự báo" });
          bs.setData([anchor].concat(fpts.map(function (p, i) { return { time: p[0], value: fc.best.path[i + off] }; })));
          fcSeries.push([bs, "--giam"]);
        }
        if (fc.factor && fc.factor.length === fc.path.length) {
          var offf = fc.path.length - fpts.length;
          var fs = chart.addSeries(LW.LineSeries, { lineWidth: 2, lineStyle: 2, priceLineVisible: false, lastValueVisible: true, crosshairMarkerVisible: false, title: "yếu tố" });
          fs.setData([anchor].concat(fpts.map(function (p, i) { return { time: p[0], value: fc.factor[i + offf] }; })));
          fcSeries.push([fs, "--warn", "factor"]);
        }
      }

      // ---- trade markers ----
      function snap(t) { // nearest bar on or before t
        var lo = 0, hi = times.length - 1;
        if (t < times[0]) return null;
        while (lo < hi) { var mid = (lo + hi + 1) >> 1; if (times[mid] <= t) lo = mid; else hi = mid - 1; }
        return times[lo];
      }
      var sets = (d.sets || []).slice();
      var markersApi = LW.createSeriesMarkers ? LW.createSeriesMarkers(candles, []) : null;
      var tradeAt = {};
      var on = {};
      box.querySelectorAll(".lwlayers input").forEach(function (c) { on[c.getAttribute("data-layer")] = c.checked; });
      function setMarkers() {
        tradeAt = {};
        var up = css("--tang"), down = css("--giam"), acc = css("--acc");
        var list = [];
        sets.forEach(function (set) {
          if (on[set.key] === false) return;
          var tag = set.tag ? set.tag + " " : "";
          (set.trades || []).forEach(function (t) {
            var ti = snap(day(t.ti));
            if (ti) {
              list.push({ time: ti, position: t.s > 0 ? "belowBar" : "aboveBar", shape: t.s > 0 ? "arrowUp" : "arrowDown", color: set.key === "live" ? acc : t.s > 0 ? up : down, text: tag + (t.s > 0 ? "Mua" : "Bán") });
              (tradeAt[ti] = tradeAt[ti] || []).push(tag + (t.s > 0 ? "mua " : "bán ") + nfp.format(t.pi) + (t.open ? " (đang giữ " + signed(t.pnl, set.unit) + ")" : ""));
            }
            var to = t.to ? snap(day(t.to)) : null;
            if (to) {
              list.push({ time: to, position: t.s > 0 ? "aboveBar" : "belowBar", shape: "circle", color: t.pnl >= 0 ? up : down, text: signed(t.pnl, set.unit) });
              (tradeAt[to] = tradeAt[to] || []).push(tag + "đóng " + nfp.format(t.po) + " " + signed(t.pnl, set.unit));
            }
          });
        });
        list.sort(function (a, b) { return a.time < b.time ? -1 : a.time > b.time ? 1 : 0; });
        if (markersApi) markersApi.setMarkers(list);
      }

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
        fcSeries.forEach(function (x) { x[0].applyOptions({ color: css(x[1]), visible: on[x[2] || "forecast"] !== false }); });
        setMarkers();
      }

      function show(i) {
        if (!legend) return;
        if (i > rows.length - 1 && fc && fc.path) {
          var fpts2 = fc.path.filter(function (p) { return p[0] > lastRow.time; });
          var k = Math.min(i - rows.length, fpts2.length - 1), p = fpts2[k], off2 = fc.path.length - fpts2.length;
          var b = fc.best && fc.best.path ? fc.best.path[k + off2] : null;
          legend.innerHTML = "<b>" + p[0] + "</b> dự báo phát hành " + esc(fc.issued) + ": trung vị " + nfp.format(p[3]) +
            (b != null ? ' · <span class="giam">đường đỏ ' + nfp.format(b) + "</span>" : "") +
            (fc.factor ? ' · <span class="fcfac">yếu tố ' + nfp.format(fc.factor[k + off2]) + "</span>" : "") + " · dải 80% " + nfp.format(p[1]) + " – " + nfp.format(p[5]);
          return;
        }
        var r = rows[i], prev = i > 0 ? rows[i - 1].close : r.open, chg = (r.close / prev - 1) * 100;
        var cls = chg > 0 ? "tang" : chg < 0 ? "giam" : "tc";
        var ma = MAS.map(function (m, k) {
          var v = i >= m[0] - 1 ? lines[k].data()[i - m[0] + 1] : null;
          return v ? '<span class="ma ma' + m[0] + '">MA' + m[0] + " " + nfp.format(v.value) + "</span>" : "";
        }).join("");
        var tr = tradeAt[r.time] ? '<span class="lwtrade">' + esc(tradeAt[r.time].join(" · ")) + "</span>" : "";
        legend.innerHTML = "<b>" + r.time + "</b> O " + nfp.format(r.open) + " H " + nfp.format(r.high) + " L " + nfp.format(r.low) +
          ' C <span class="' + cls + '">' + nfp.format(r.close) + " (" + (chg > 0 ? "+" : "") + chg.toFixed(2).replace(".", ",") + "%)</span>" + ma + tr;
      }
      chart.subscribeCrosshairMove(function (p) {
        var i = p && p.time != null && p.logical != null ? Math.round(p.logical) : rows.length - 1;
        var max = rows.length - 1 + (fc && fc.path ? fc.path.length : 0);
        show(Math.max(0, Math.min(max, i)));
      });

      var lastDate = new Date(lastRow.time + "T00:00:00Z");
      var fcEnd = fc && fc.path && fc.path.length ? fc.path[fc.path.length - 1][0] : null;
      var curMonths = 24;
      function range(months, btn) {
        curMonths = months;
        if (!months) chart.timeScale().fitContent();
        else {
          var from = new Date(lastDate); from.setUTCMonth(from.getUTCMonth() - months);
          var to = on.forecast !== false && fcEnd && months >= 6 ? fcEnd : lastRow.time;
          chart.timeScale().setVisibleRange({ from: from.toISOString().slice(0, 10), to: to });
        }
        if (btn) box.querySelectorAll(".lwrange button").forEach(function (b) {
          var act = b === btn; b.classList.toggle("active", act); b.setAttribute("aria-pressed", act ? "true" : "false");
        });
      }
      box.querySelectorAll(".lwrange button").forEach(function (b) { b.addEventListener("click", function () { range(+b.getAttribute("data-m"), b); }); });
      box.querySelectorAll(".lwlayers input").forEach(function (c) {
        c.addEventListener("change", function () { on[c.getAttribute("data-layer")] = c.checked; theme(); });
      });

      theme();
      show(rows.length - 1);
      var def = box.querySelector('.lwrange button[data-m="' + (box.getAttribute("data-range") || "24") + '"]');
      range(def ? +def.getAttribute("data-m") : 24, def);
      box._mo = new MutationObserver(theme);
      box._mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

      // ---- live price: /api/quotes (live.js) redraws the last candle once a minute ----
      if (d.quote && d.quote.key) {
        var hovering = false;
        chart.subscribeCrosshairMove(function (p) { hovering = !!(p && p.time != null); });
        var onQuotes = function (ev) {
          if (!box.isConnected) { window.removeEventListener("kw:quotes", onQuotes); return; }
          var q = ev.detail && ev.detail.quotes ? ev.detail.quotes[d.quote.key] : null;
          if (!q || !q.day || !(q.price > 0)) return;
          var k = d.quote.scale || 1, dt = q.day[0], tail = rows[rows.length - 1];
          var px = +(q.price * k).toFixed(4), hi = q.day[2] * k, lo = q.day[3] * k;
          if (dt < tail.time) return;
          var bar;
          if (dt === tail.time) {
            bar = { time: dt, open: tail.open, high: Math.max(tail.high, hi, px), low: Math.min(tail.low, lo, px), close: px };
            rows[rows.length - 1] = bar;
          } else {
            bar = { time: dt, open: +(q.day[1] * k).toFixed(4), high: Math.max(hi, px), low: Math.min(lo, px), close: px };
            rows.push(bar);
          }
          try { candles.update(bar); } catch (e) { return; }
          if (!hovering) show(rows.length - 1);
        };
        window.addEventListener("kw:quotes", onQuotes);
        if (window.__kwQuotes) onQuotes({ detail: window.__kwQuotes });
      }

      // ---- live MT5 trades on the chart ----
      var liveUrl = box.getAttribute("data-live");
      if (liveUrl) {
        var pull = function () {
          getJson(liveUrl, true).then(function (live) {
            if (!live || live.status !== "ok") return;
            sets = sets.filter(function (s) { return s.key !== "live"; });
            sets.push({ key: "live", label: "MT5 chạy thật", tag: "MT5", unit: "%", trades: liveTrades(live) });
            setMarkers();
          }).catch(function () {});
        };
        pull();
        setInterval(pull, 60000);
      }
    }).catch(function () { /* keep the SVG fallback */ });
  }

  // ---- live MT5 card ----
  function liveBox(box) {
    var url = box.getAttribute("data-live"), st = box.querySelector(".livestate"), body = box.querySelector(".livebody");
    var eqChart = null, eqLine = null;
    function render(live) {
      if (!live || live.status !== "ok") {
        st.innerHTML = '<span class="pill">chưa có dữ liệu</span> EA trên MT5 chưa gửi lần nào. Làm theo các bước bên dưới để bật.';
        return;
      }
      var a = live.account || {}, ago = Math.max(0, Math.round((Date.now() / 1000 - (live.received_at || 0)) / 60));
      var mode = a.mode === "real" ? '<span class="pill warn">tài khoản thật</span>' : a.mode === "contest" ? '<span class="pill">tài khoản thi</span>' : '<span class="pill">tài khoản demo</span>';
      var fresh = ago <= 5 ? '<span class="tang">đang chạy</span>' : '<span class="giam">không nhận tin ' + ago + " phút</span>";
      st.innerHTML = mode + " " + fresh + " · " + esc(live.symbol || "") + " · EA " + esc(live.ea || "") + " · cập nhật " + new Date((live.received_at || 0) * 1000).toLocaleString("vi-VN");
      var trades = liveTrades(live), closed = trades.filter(function (t) { return !t.open; }), open = trades.filter(function (t) { return t.open; });
      var wins = closed.filter(function (t) { return t.pnl > 0; }).length;
      var kpi = function (l, v, s) { return '<div class="kpi"><div class="label">' + l + '</div><div class="value">' + v + "</div>" + (s ? '<div class="sub">' + s + "</div>" : "") + "</div>"; };
      var cls = function (v) { return v > 0 ? "tang" : v < 0 ? "giam" : "tc"; };
      var money = a.equity != null ? " · " + nf2.format(a.equity) + " " + esc(a.currency || "") : "";
      var rowsHtml = closed.slice().reverse().slice(0, 15).map(function (t) {
        return "<tr><td>" + (t.s > 0 ? "mua" : "bán") + "</td><td>" + esc(t.ti) + '</td><td class="n">' + nf2.format(t.pi) + "</td><td>" + esc(t.to) + '</td><td class="n">' + nf2.format(t.po) + '</td><td class="n ' + cls(t.pnl) + '">' + signed(t.pnl, "%") + "</td></tr>";
      }).join("") || '<tr><td colspan="6">Chưa có lệnh đóng.</td></tr>';
      var openHtml = open.map(function (t) {
        return "<li>" + (t.s > 0 ? "Mua" : "Bán") + " từ " + esc(t.ti) + " giá " + nf2.format(t.pi) + ', đang <span class="' + cls(t.pnl) + '">' + signed(t.pnl, "%") + "</span></li>";
      }).join("");
      body.innerHTML = '<div class="grid g4" style="gap:10px">' +
        kpi("Vốn so với lúc bắt đầu", '<span class="' + cls(a.equity_pct) + '">' + signed(a.equity_pct, "%") + "</span>", "từ " + esc(day(a.start_time)) + money) +
        kpi("Lệnh đã đóng", closed.length, closed.length ? "thắng " + nf1.format(wins / closed.length * 100) + "%" : "") +
        kpi("Đang mở", open.length, open.length ? "" : "không giữ lệnh nào") +
        kpi("Đòn bẩy", a.leverage ? "1:" + a.leverage : "–", esc(a.currency || "")) + "</div>" +
        (openHtml ? '<ul class="tight" style="margin-top:10px">' + openHtml + "</ul>" : "") +
        '<div class="liveeq" style="height:220px;margin-top:12px"></div>' +
        '<div class="scroll" style="margin-top:12px"><table class="tbl"><thead><tr><th>Chiều</th><th>Vào</th><th class="n">Giá</th><th>Ra</th><th class="n">Giá</th><th class="n">Lãi/lỗ vốn</th></tr></thead><tbody>' + rowsHtml + "</tbody></table></div>";
      var eqEl = body.querySelector(".liveeq");
      var curve = (live.equity_curve || []).map(function (p) { return { time: p[0], value: p[1] }; });
      if (LW && curve.length > 1) {
        eqChart = LW.createChart(eqEl, { autoSize: true, layout: { background: { type: "solid", color: css("--panel") }, textColor: css("--muted"), fontSize: 11, attributionLogo: true },
          grid: { vertLines: { visible: false }, horzLines: { color: css("--line") } }, timeScale: { timeVisible: true, borderColor: css("--line2") }, rightPriceScale: { borderColor: css("--line2") },
          localization: { locale: "vi-VN", priceFormatter: function (p) { return nf2.format(p) + "%"; } } });
        eqLine = eqChart.addSeries(LW.BaselineSeries, { baseValue: { type: "price", price: 0 }, topLineColor: css("--tang"), bottomLineColor: css("--giam"), topFillColor1: "rgba(0,0,0,0)", topFillColor2: "rgba(0,0,0,0)", bottomFillColor1: "rgba(0,0,0,0)", bottomFillColor2: "rgba(0,0,0,0)", lineWidth: 2 });
        eqLine.setData(curve);
        eqChart.timeScale().fitContent();
      } else {
        eqEl.style.height = "auto";
        eqEl.innerHTML = '<p class="meta">Đường vốn hiện sau vài lần EA gửi.</p>';
      }
    }
    function pull() {
      getJson(url, true).then(function (live) {
        if (eqChart) { eqChart.remove(); eqChart = null; }
        render(live);
      }).catch(function () { st.innerHTML = '<span class="pill">không đọc được</span> Máy chủ chưa trả dữ liệu chạy thật.'; });
    }
    pull();
    setInterval(pull, 60000);
  }

  // ---- one card, several symbols: each tab swaps in a fresh chart from its own JSON ----
  function tabsBox(wrap) {
    var tabs = [];
    try { tabs = JSON.parse(wrap.getAttribute("data-tabs") || "[]"); } catch (e) { return; }
    var tmpl = wrap.querySelector(".lwbox").cloneNode(true), open = wrap.querySelector(".tvopen");
    wrap.querySelectorAll(".fctabs .tvtab").forEach(function (b, i) {
      b.addEventListener("click", function () {
        var t = tabs[i], old = wrap.querySelector(".lwbox");
        if (!t || !old) return;
        wrap.querySelectorAll(".fctabs .tvtab").forEach(function (x, j) { x.classList.toggle("active", j === i); x.setAttribute("aria-pressed", j === i ? "true" : "false"); });
        if (old._mo) old._mo.disconnect();
        if (old._lw) old._lw.remove();
        var box = tmpl.cloneNode(true);
        box.setAttribute("data-src", t.src);
        box.querySelector(".lwchart").innerHTML = '<p class="meta">Đang tải ' + esc(t.label) + "…</p>";
        old.parentNode.replaceChild(box, old);
        chartBox(box);
        if (open) { open.href = t.tv; open.textContent = "Mở " + t.label + " trên TradingView"; }
      });
    });
  }
  document.querySelectorAll(".lwtabs").forEach(tabsBox);
  document.querySelectorAll(".lwbox").forEach(chartBox);
  document.querySelectorAll(".livebox").forEach(liveBox);
})();
