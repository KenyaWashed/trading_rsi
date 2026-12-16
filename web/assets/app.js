// trading · theme toggle and mobile menu. No external libraries.
(function () {
  var root = document.documentElement;
  var themeBtn = document.querySelector(".theme-btn");
  function apply(t, save) {
    root.setAttribute("data-theme", t);
    if (save) { try { localStorage.setItem("tr-theme", t); } catch (e) {} }
  }
  apply(root.getAttribute("data-theme") || "dark", false);
  if (themeBtn) themeBtn.addEventListener("click", function () {
    apply(root.getAttribute("data-theme") === "light" ? "dark" : "light", true);
  });
  var menuBtn = document.querySelector(".menu-btn"), nav = document.querySelector(".topnav");
  if (menuBtn && nav) menuBtn.addEventListener("click", function () {
    var open = nav.classList.toggle("open");
    menuBtn.setAttribute("aria-expanded", open ? "true" : "false");
  });
})();

// Price board: filter rows by sector.
(function () {
  var chips = document.querySelectorAll(".chip[data-filter]"), rows = document.querySelectorAll("#board tbody tr");
  if (!chips.length || !rows.length) return;
  chips.forEach(function (c) {
    c.addEventListener("click", function () {
      var f = c.getAttribute("data-filter");
      chips.forEach(function (x) { x.classList.toggle("active", x === c); });
      rows.forEach(function (r) { r.style.display = !f || r.getAttribute("data-sector") === f ? "" : "none"; });
    });
  });
})();
