// trading · TradingView charts for real index and price series (not for charts this site computes).
// Each .tvbox carries its symbol tabs in data-tabs. The chart loads in the viewer's browser from
// TradingView; if it does not load (blocked script, symbol not allowed in widgets), the card shows
// the site's own chart, kept in .tvfallback, and a link to the symbol on TradingView.
(function () {
  var SRC = "https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js";
  var boxes = document.querySelectorAll(".tvbox");
  if (!boxes.length) return;
  function theme() { return document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark"; }
  function mount(box, i) {
    var tabs; try { tabs = JSON.parse(box.getAttribute("data-tabs")); } catch (e) { return; }
    var t = tabs[i] || tabs[0], host = box.querySelector(".tvchart"), fb = box.querySelector(".tvfallback");
    var open = box.querySelector(".tvopen");
    box.setAttribute("data-i", String(i));
    box.querySelectorAll(".tvtab").forEach(function (b, j) { b.classList.toggle("active", j === i); b.setAttribute("aria-pressed", j === i ? "true" : "false"); });
    if (open) { open.href = t.url; open.textContent = "Mở " + t.label + " trên TradingView"; }
    host.hidden = false; if (fb) fb.hidden = true;
    host.textContent = "";
    var wrap = document.createElement("div"); wrap.className = "tradingview-widget-container"; wrap.style.height = "100%";
    var w = document.createElement("div"); w.className = "tradingview-widget-container__widget"; w.style.height = "100%";
    wrap.appendChild(w);
    var s = document.createElement("script"); s.type = "text/javascript"; s.async = true; s.src = SRC;
    var cfg = { autosize: true, symbol: t.symbol, interval: "D", timezone: "Asia/Ho_Chi_Minh", theme: theme(), style: "1",
      locale: "vi_VN", allow_symbol_change: false, hide_side_toolbar: true, save_image: false, calendar: false,
      backgroundColor: theme() === "light" ? "rgba(255,255,255,1)" : "rgba(17,17,20,1)", support_host: "https://www.tradingview.com" };
    if (t.studies) cfg.studies = t.studies;
    s.text = JSON.stringify(cfg);
    var token = (box._tv = (box._tv || 0) + 1);
    var failed = function () { if (box._tv === token && !host.querySelector("iframe")) { host.hidden = true; if (fb) fb.hidden = false; } };
    s.onerror = failed;
    wrap.appendChild(s);
    host.appendChild(wrap);
    setTimeout(failed, 9000);
  }
  boxes.forEach(function (box) {
    box.querySelectorAll(".tvtab").forEach(function (b, j) { b.addEventListener("click", function () { mount(box, j); }); });
    mount(box, 0);
  });
  // Redraw in the new colours when the theme button is pressed.
  new MutationObserver(function () {
    boxes.forEach(function (box) { if (!box.querySelector(".tvchart").hidden) mount(box, Number(box.getAttribute("data-i") || 0)); });
  }).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
})();
