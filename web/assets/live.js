// trading · giá gần thời gian thực cho mọi trang.
// Lấy /api/quotes (Worker gom Yahoo, Binance, VNDirect, cache 60 giây) mỗi phút khi tab đang mở,
// rồi cập nhật mọi ô có data-q và báo cho biểu đồ (sự kiện "kw:quotes") để vẽ lại nến cuối.
(function () {
  var cells = document.querySelectorAll("[data-q]"), stamp = document.querySelector(".livestamp");
  var timer = null, last = null, PERIOD = 60000;
  function nf(x, d) { return x == null || !isFinite(x) ? "–" : Number(x).toLocaleString("vi-VN", { minimumFractionDigits: d, maximumFractionDigits: d }); }
  function dir(x) { return x == null || !isFinite(x) || Math.abs(x) < 1e-9 ? "flat" : x > 0 ? "up" : "down"; }
  function apply(d) {
    var Q = d.quotes || {};
    cells.forEach(function (el) {
      var q = Q[el.getAttribute("data-q")];
      if (!q || !(q.price > 0)) return;
      var f = el.getAttribute("data-f"), dg = +(el.getAttribute("data-d") || 2), html = null;
      if (f === "p") html = nf(q.price, dg);
      else if (f === "d1" && q.prev > 0) { var c = (q.price / q.prev - 1) * 100; html = '<span class="' + dir(c) + '">' + (c > 0 ? "+" : "") + nf(c, 2) + "%</span>"; }
      else if (f === "dr" && q.prev != null) { var dd = q.price - q.prev; html = '<span class="' + dir(dd) + '">' + nf(dd, 2) + "</span>"; }
      else if (f === "date" && q.day) html = q.day[0];
      if (html != null && el.innerHTML !== html) {
        el.innerHTML = html;
        el.classList.remove("blink"); void el.offsetWidth; el.classList.add("blink");
      }
      el.title = "Giá trực tiếp, nguồn " + q.src;
    });
    window.__kwQuotes = d;
    window.dispatchEvent(new CustomEvent("kw:quotes", { detail: d }));
    if (stamp) {
      var t = new Date((d.fetched_at || Date.now() / 1000) * 1000);
      stamp.hidden = false;
      stamp.innerHTML = '<i aria-hidden="true"></i>Giá lúc ' + t.toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Ho_Chi_Minh" });
      stamp.title = Object.keys(d.quotes || {}).length + " mã cập nhật mỗi phút (giờ Việt Nam). Số tính toán, dự báo và bảng phân tích vẫn cập nhật theo ngày.";
    }
  }
  function pull() {
    if (document.hidden) return;
    fetch("/api/quotes", { cache: "no-store" }).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (d) { if (d && d.status === "ok") { last = d; apply(d); } })
      .catch(function () { if (stamp && !last) stamp.hidden = true; });
  }
  pull();
  timer = setInterval(pull, PERIOD);
  document.addEventListener("visibilitychange", function () { if (!document.hidden) pull(); });
})();
