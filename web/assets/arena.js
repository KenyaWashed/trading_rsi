// trading · Bot Arena: đường tài sản bật tắt theo bot, theo dõi bot (lưu tài khoản hoặc trình duyệt).
(function () {
  var root = document.getElementById("arena");
  if (!root) return;
  var src = (location.protocol === "file:" ? "assets/" : "/assets/") + "arena.json";
  var COLORS = ["#8b93ff", "#22d3ee", "#e45cf5", "#22c55e", "#eab308", "#f97316", "#ef4444", "#a3e635", "#38bdf8", "#f0abfc", "#facc15", "#94a3b8"];
  var follows = [];
  try { follows = JSON.parse(localStorage.getItem("tr-follows") || "[]"); } catch (e) {}
  function paintFollows() {
    document.querySelectorAll(".follow").forEach(function (b) {
      var on = follows.indexOf(b.getAttribute("data-bot")) >= 0;
      b.textContent = on ? "★" : "☆"; b.setAttribute("aria-pressed", on ? "true" : "false");
      var tr = b.closest("tr"); if (tr) tr.classList.toggle("followed", on);
    });
    document.querySelectorAll(".heat tr[data-bot]").forEach(function (tr) { tr.classList.toggle("followed", follows.indexOf(tr.getAttribute("data-bot")) >= 0); });
  }
  function save() {
    try { localStorage.setItem("tr-follows", JSON.stringify(follows)); } catch (e) {}
    if (window.trAuth && window.trAuth.me) window.trAuth.api("/api/user/follows", { method: "PUT", body: { follows: follows } });
  }
  document.querySelectorAll(".follow").forEach(function (b) {
    b.addEventListener("click", function () {
      var k = b.getAttribute("data-bot"), i = follows.indexOf(k);
      if (i >= 0) follows.splice(i, 1); else follows.push(k);
      paintFollows(); save(); draw();
    });
  });
  if (window.trAuth) window.trAuth.ready.then(function (u) {
    var note = document.querySelector(".arena-acct");
    if (u) {
      if ((u.follows || []).length) follows = u.follows.slice(); else if (follows.length) save();
      if (note) note.textContent = "Đang lưu danh sách theo dõi vào tài khoản " + u.username + ".";
      paintFollows(); draw();
    }
  });
  paintFollows();

  var data = null, on = {};
  var box = document.querySelector(".arena-chart"), leg = document.querySelector(".arena-legend");
  function draw() {
    if (!data || !box) return;
    var order = data.order, eq = data.equity, n = eq.dates.length;
    var W = Math.max(box.clientWidth, 320), H = 360, L = 46, R = 12, T = 12, B = 26;
    var keys = order.filter(function (k) { return on[k]; });
    var lo = Infinity, hi = -Infinity;
    keys.forEach(function (k) { eq[k].forEach(function (v) { if (v > 0) { lo = Math.min(lo, v); hi = Math.max(hi, v); } }); });
    if (!keys.length) { lo = 0.5; hi = 2; }
    lo = Math.log(lo * 0.95); hi = Math.log(hi * 1.05);
    var x = function (i) { return L + (W - L - R) * i / (n - 1); }, y = function (v) { return T + (H - T - B) * (1 - (Math.log(v) - lo) / (hi - lo)); };
    var svg = '<svg viewBox="0 0 ' + W + " " + H + '" width="100%" height="' + H + '" role="img" aria-label="Đường tài sản">';
    [0.5, 0.75, 1, 1.5, 2, 3, 4].forEach(function (v) { var lv = Math.log(v); if (lv < lo || lv > hi) return; var yy = y(v).toFixed(1); svg += '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + yy + '" y2="' + yy + '" class="gl"/><text x="' + (L - 6) + '" y="' + yy + '" class="ax" text-anchor="end" dominant-baseline="middle">' + String(v).replace(".", ",") + "</text>"; });
    var yrs = {}; eq.dates.forEach(function (d, i) { var yv = d.slice(0, 4); if (!yrs[yv]) { yrs[yv] = 1; svg += '<text x="' + x(i).toFixed(1) + '" y="' + (H - 6) + '" class="ax">' + yv + "</text>"; } });
    keys.forEach(function (k) {
      var c = COLORS[order.indexOf(k) % COLORS.length], p = "";
      eq[k].forEach(function (v, i) { p += (i ? "L" : "M") + x(i).toFixed(1) + "," + y(v).toFixed(1); });
      var hl = follows.indexOf(k) >= 0 || k === "rsi_kw";
      svg += '<path d="' + p + '" fill="none" stroke="' + c + '" stroke-width="' + (hl ? 2.4 : 1.3) + '" opacity="' + (hl || keys.length < 4 ? 1 : 0.75) + '"><title>' + data.bots[k].name + "</title></path>";
    });
    box.innerHTML = svg + "</svg>";
  }
  fetch(src).then(function (r) { return r.json(); }).then(function (j) {
    data = j;
    j.order.forEach(function (k) { on[k] = ["giu_vang", "rsi_kw", "ma_cross", "rsi_meta_tb", "sharpe_net"].indexOf(k) >= 0 || follows.indexOf(k) >= 0; });
    leg.innerHTML = j.order.map(function (k, i) { return '<button type="button" class="lgb" data-k="' + k + '" aria-pressed="' + on[k] + '" style="--c:' + COLORS[i % COLORS.length] + '">' + j.bots[k].name + "</button>"; }).join("");
    leg.querySelectorAll(".lgb").forEach(function (b) { b.addEventListener("click", function () { var k = b.getAttribute("data-k"); on[k] = !on[k]; b.setAttribute("aria-pressed", on[k]); draw(); }); });
    draw();
  }).catch(function () { if (box) box.innerHTML = '<p class="note">Không tải được dữ liệu đường tài sản.</p>'; });
  var t; window.addEventListener("resize", function () { clearTimeout(t); t = setTimeout(draw, 150); });
})();
