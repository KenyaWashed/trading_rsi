// trading · Dự báo vĩ mô 4 tháng: dải dự báo và đường thực tế chạy dần. No external libraries.
// Data: <script type="application/json" id="fc-data"> written by build.js from web/data/macro_forecast.json.
(function () {
  var el = document.getElementById("fc-data");
  if (!el) return;
  var D = JSON.parse(el.textContent);
  var NS = "http://www.w3.org/2000/svg";
  var W = 760, H = 300, P = { l: 62, r: 16, t: 14, b: 28 };
  var CTX = 126; // phiên lịch sử hiển thị trước ngày phát hành (khoảng 6 tháng)

  var chips = document.getElementById("fc-chips");
  var nowSvg = document.getElementById("fc-now");
  var nowInfo = document.getElementById("fc-now-info");
  var sel = document.getElementById("fc-vintage");
  var runSvg = document.getElementById("fc-run");
  var readout = document.getElementById("fc-readout");
  var playBtn = document.getElementById("fc-play");
  var slider = document.getElementById("fc-step");
  var speedSel = document.getElementById("fc-speed");

  // Giải mã dải: hàng [null, q10, q25, q50, q75, q90] theo giá trị thật, và tính lệch, vùng cho từng phiên thực tế.
  D.series.forEach(function (s) {
    function dec(fc) {
      var f = function (q) { return s.kind === "rate" ? fc.last + q / 100 : fc.last * (1 + q / 10000); };
      fc.path = fc.path.map(function (r) { return [null].concat(r.map(f)); });
      if (fc.best) fc.best.path = fc.best.path.map(f);
      if (fc.factor) fc.factor = fc.factor.map(f);
    }
    dec(s.latest);
    s.vint.forEach(function (v) {
      dec(v);
      v.act = v.act.map(function (a, i) {
        var q = v.path[i], dev = s.kind === "rate" ? a[1] - q[3] : (a[1] / q[3] - 1) * 100;
        return [a[0], a[1], dev, a[1] >= q[2] && a[1] <= q[4] ? 1 : 0, a[1] >= q[1] && a[1] <= q[5] ? 1 : 0];
      });
    });
  });

  var cur = D.series[0], vin = null, step = 0, timer = null;

  function nf(x, d) {
    if (x == null || !isFinite(x)) return "–";
    return Number(x).toLocaleString("vi-VN", { minimumFractionDigits: d, maximumFractionDigits: d });
  }
  function digits(s) {
    var v = s.latest.last;
    return Math.abs(v) >= 1000 ? 0 : Math.abs(v) >= 100 ? 1 : 2;
  }
  function devTxt(s, d) {
    if (d == null) return "–";
    var t = (d > 0 ? "+" : "") + nf(d, 2);
    return s.kind === "rate" ? t + " điểm %" : t + "%";
  }
  function dmy(t) { var p = String(t).split("-"); return p.length === 3 ? p[2] + "/" + p[1] + "/" + p[0] : t; }
  function issuedLabel(v) { return "Phát hành " + dmy(v.issued) + " · " + v.origin; }
  // Bitcoin giao dịch cả cuối tuần nên bản dự báo tính theo 122 ngày, các chuỗi khác 84 phiên.
  function word(fc) { return fc.path.length === D.h ? "phiên" : "ngày"; }
  function node(tag, attrs, text) {
    var n = document.createElementNS(NS, tag);
    for (var k in attrs) n.setAttribute(k, attrs[k]);
    if (text != null) n.textContent = text;
    return n;
  }

  // Khung vẽ chung: lịch sử trước ngày phát hành + 84 phiên (Bitcoin 122 ngày) của bản dự báo.
  function frame(svg, s, fc, actual) {
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    var hist = s.hist.filter(function (p) { return p[0] <= fc.issued; }).slice(-CTX);
    var n0 = hist.length, n = n0 + fc.path.length;
    var vals = hist.map(function (p) { return p[1]; });
    fc.path.forEach(function (r) { vals.push(r[1], r[5]); });
    if (fc.best) fc.best.path.forEach(function (v) { vals.push(v); });
    if (fc.factor) fc.factor.forEach(function (v) { vals.push(v); });
    (actual || []).forEach(function (a) { vals.push(a[1]); });
    var lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals);
    if (hi === lo) { hi += 1; lo -= 1; }
    var pad = (hi - lo) * 0.06; lo -= pad; hi += pad;
    var x = function (i) { return P.l + (i / Math.max(n - 1, 1)) * (W - P.l - P.r); };
    var y = function (v) { return P.t + (1 - (v - lo) / (hi - lo)) * (H - P.t - P.b); };
    var d = digits(s);
    var g = node("g", { "class": "grid" });
    for (var k = 0; k <= 4; k++) {
      var v = lo + ((hi - lo) * k) / 4, yy = y(v).toFixed(1);
      g.appendChild(node("line", { x1: P.l, x2: W - P.r, y1: yy, y2: yy }));
      g.appendChild(node("text", { x: P.l - 8, y: yy, "text-anchor": "end", "dominant-baseline": "middle" }, nf(v, d)));
    }
    svg.appendChild(g);
    function poly(idx0, lowKey, highKey, cls) {
      var top = [], bot = [];
      fc.path.forEach(function (r, i) {
        top.push(x(idx0 + i).toFixed(1) + "," + y(r[highKey]).toFixed(1));
        bot.unshift(x(idx0 + i).toFixed(1) + "," + y(r[lowKey]).toFixed(1));
      });
      var start = x(idx0 - 1).toFixed(1) + "," + y(fc.last).toFixed(1);
      svg.appendChild(node("polygon", { "class": cls, points: start + " " + top.join(" ") + " " + bot.join(" ") }));
    }
    poly(n0, 1, 5, "fan80");
    poly(n0, 2, 4, "fan50");
    var med = [x(n0 - 1).toFixed(1) + "," + y(fc.last).toFixed(1)].concat(fc.path.map(function (r, i) { return x(n0 + i).toFixed(1) + "," + y(r[3]).toFixed(1); }));
    svg.appendChild(node("polyline", { "class": "median", points: med.join(" ") }));
    if (fc.best) {
      var red = [x(n0 - 1).toFixed(1) + "," + y(fc.last).toFixed(1)].concat(fc.best.path.map(function (v, i) { return x(n0 + i).toFixed(1) + "," + y(v).toFixed(1); }));
      svg.appendChild(node("polyline", { "class": "best", points: red.join(" ") }));
    }
    if (fc.factor) {
      var fac = [x(n0 - 1).toFixed(1) + "," + y(fc.last).toFixed(1)].concat(fc.factor.map(function (v, i) { return x(n0 + i).toFixed(1) + "," + y(v).toFixed(1); }));
      svg.appendChild(node("polyline", { "class": "factor", points: fac.join(" ") }));
    }
    if (hist.length) svg.appendChild(node("polyline", { "class": "hist", points: hist.map(function (p, i) { return x(i).toFixed(1) + "," + y(p[1]).toFixed(1); }).join(" ") }));
    var xi = x(n0 - 1).toFixed(1);
    svg.appendChild(node("line", { "class": "issue", x1: xi, x2: xi, y1: P.t, y2: H - P.b }));
    svg.appendChild(node("text", { x: (+xi + 4).toFixed(1), y: P.t + 10 }, "phát hành"));
    var labels = [[0, hist.length ? hist[0][0] : fc.issued], [n0 - 1, fc.issued], [n - 1, fc.end]];
    labels.forEach(function (l, j) {
      svg.appendChild(node("text", { x: x(l[0]).toFixed(1), y: H - 8, "text-anchor": j === 0 ? "start" : j === 2 ? "end" : "middle" }, l[1]));
    });
    return { x: x, y: y, n0: n0 };
  }

  function pickSeries(key) {
    D.series.forEach(function (s) { if (s.key === key) cur = s; });
    Array.prototype.forEach.call(chips.querySelectorAll(".chip"), function (c) { c.classList.toggle("active", c.getAttribute("data-key") === key); });
    drawNow();
    sel.innerHTML = "";
    var pick = -1;
    cur.vint.forEach(function (v, i) {
      var o = document.createElement("option");
      o.value = i;
      o.textContent = issuedLabel(v) + (v.act.length ? " · " + v.act.length + "/" + v.path.length + " " + word(v) : " · chưa có dữ liệu thực tế");
      sel.appendChild(o);
      if (v.done) pick = i;
    });
    if (pick < 0) pick = cur.vint.length - 1;
    sel.value = pick;
    pickVintage(pick);
  }

  function drawNow() {
    var s = cur, fc = s.latest, end = fc.path[fc.path.length - 1], d = digits(s);
    frame(nowSvg, s, fc, null);
    var red = fc.best ? fc.best.path[fc.best.path.length - 1] : end[3];
    var ch = function (v) { return s.kind === "rate" ? nf(v - fc.last, 2) + " điểm %" : (v >= fc.last ? "+" : "") + nf((v / fc.last - 1) * 100, 1) + "%"; };
    var unit = s.kind === "rate" ? " điểm %" : "%";
    nowInfo.innerHTML = "<b>" + s.name + "</b>: hiện " + nf(fc.last, d) + " " + s.unit + " (" + dmy(fc.issued) + "). Sau " + fc.path.length + " " + word(fc) + " (tới " + dmy(fc.end) + "), " +
      "<b class=\"giam\">đường đỏ " + nf(red, d) + " (" + ch(red) + ")</b>" +
      (fc.best ? ", theo mô hình " + fc.best.name.toLowerCase() + (fc.best.n ? ", sai số bình quân " + nf(fc.best.err, 1) + unit + " trên " + fc.best.n + " bản trước" : ", chưa đủ bản cũ để chọn nên dùng trung vị") : "") +
      (fc.factor ? '. <b class="fcfac">Đường yếu tố ' + nf(fc.factor[fc.factor.length - 1], d) + " (" + ch(fc.factor[fc.factor.length - 1]) + ")</b>" : "") +
      ". Trung vị " + nf(end[3], d) + " (" + ch(end[3]) + "), 80% khả năng trong " + nf(end[1], d) + " đến " + nf(end[5], d) + "." +
      (fc.prob_up == null ? "" : " Xác suất cao hơn hiện tại: " + Math.round(fc.prob_up * 100) + "%.") + " Cách tính dải: " + fc.note + ".";
  }

  function pickVintage(i) {
    stop();
    vin = cur.vint[i];
    slider.max = vin.act.length;
    step = vin.act.length ? 0 : 0;
    slider.value = step;
    drawRun();
    if (vin.act.length) play();
  }

  var geo = null;
  function drawRun() {
    geo = frame(runSvg, cur, vin, vin.act);
    var line = node("polyline", { "class": "actual", points: "" });
    runSvg.appendChild(line);
    var dot = node("circle", { "class": "dot", r: 4, cx: -10, cy: -10 });
    runSvg.appendChild(dot);
    geo.line = line; geo.dot = dot;
    render();
  }

  function render() {
    var a = vin.act, d = digits(cur);
    if (!a.length) {
      readout.innerHTML = "Bản này phát hành ngày " + dmy(vin.issued) + ", chưa có dữ liệu thực tế sau ngày đó. Mỗi ngày giao dịch mới, đường thực tế sẽ chạy thêm một bước.";
      return;
    }
    var pts = [geo.x(geo.n0 - 1).toFixed(1) + "," + geo.y(vin.last).toFixed(1)];
    for (var i = 0; i < step; i++) pts.push(geo.x(geo.n0 + i).toFixed(1) + "," + geo.y(a[i][1]).toFixed(1));
    geo.line.setAttribute("points", pts.join(" "));
    if (!step) {
      geo.dot.setAttribute("cx", -10);
      readout.innerHTML = "Ngày phát hành " + dmy(vin.issued) + ": giá " + nf(vin.last, d) + " " + cur.unit + ". Bấm Chạy để xem thực tế đi theo từng phiên.";
      return;
    }
    var r = a[step - 1], q = vin.path[step - 1];
    var zone = r[3] ? "trong vùng 50%" : r[4] ? "trong vùng 80%" : "ngoài vùng 80%";
    var cls = r[3] ? "tang" : r[4] ? "tc" : "giam";
    geo.dot.setAttribute("cx", geo.x(geo.n0 + step - 1).toFixed(1));
    geo.dot.setAttribute("cy", geo.y(r[1]).toFixed(1));
    geo.dot.setAttribute("class", "dot " + cls);
    var inside = 0;
    for (var j = 0; j < step; j++) if (a[j][4]) inside++;
    var wd = word(vin);
    readout.innerHTML = wd.charAt(0).toUpperCase() + wd.slice(1) + " " + step + "/" + vin.path.length + " (" + dmy(r[0]) + "): thực tế <b>" + nf(r[1], d) + "</b>, trung vị dự báo " + nf(q[3], d) +
      ", lệch <b class=\"" + (r[2] > 0 ? "up" : r[2] < 0 ? "down" : "flat") + "\">" + devTxt(cur, r[2]) + "</b>, <span class=\"" + cls + "\">" + zone + "</span>. " +
      (vin.best ? "Đường đỏ (" + vin.best.name.toLowerCase() + ") " + nf(vin.best.path[step - 1], d) + ", lệch " + devTxt(cur, cur.kind === "rate" ? r[1] - vin.best.path[step - 1] : (r[1] / vin.best.path[step - 1] - 1) * 100) + ". " : "") +
      "Tới đây " + inside + "/" + step + " " + wd + " nằm trong vùng 80%." + (step === vin.path.length ? " Bản này đã đủ 4 tháng." : step === a.length ? " Dữ liệu thực tế mới tới đây." : "");
  }

  function tick() {
    if (step >= vin.act.length) { stop(); return; }
    step++;
    slider.value = step;
    render();
  }
  function play() {
    if (!vin.act.length) return;
    if (step >= vin.act.length) step = 0;
    stop();
    timer = setInterval(tick, +speedSel.value);
    playBtn.textContent = "Dừng";
  }
  function stop() {
    if (timer) clearInterval(timer);
    timer = null;
    playBtn.textContent = step && vin && step >= vin.act.length ? "Chạy lại" : "Chạy";
  }

  chips.addEventListener("click", function (e) {
    var c = e.target.closest(".chip");
    if (c) pickSeries(c.getAttribute("data-key"));
  });
  sel.addEventListener("change", function () { pickVintage(+sel.value); });
  playBtn.addEventListener("click", function () { timer ? stop() : play(); });
  slider.addEventListener("input", function () { stop(); step = +slider.value; render(); });
  speedSel.addEventListener("change", function () { if (timer) play(); });

  pickSeries(D.series[0].key);
})();
