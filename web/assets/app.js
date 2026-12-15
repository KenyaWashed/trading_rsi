// trading · theme toggle and mobile menu. No external libraries.
(function () {
  var root = document.documentElement;
  var themeBtn = document.querySelector(".theme-btn");
  function apply(t, save) {
    root.setAttribute("data-theme", t);
    if (themeBtn) themeBtn.textContent = t === "light" ? "Tối" : "Sáng";
    if (save) { try { localStorage.setItem("tr-theme", t); } catch (e) {} }
  }
  apply(root.getAttribute("data-theme") || "dark", false);
  if (themeBtn) themeBtn.addEventListener("click", function () {
    apply(root.getAttribute("data-theme") === "light" ? "dark" : "light", true);
  });
  var menuBtn = document.querySelector(".menu-btn"), nav = document.querySelector(".topnav");
  if (menuBtn && nav) menuBtn.addEventListener("click", function () { nav.classList.toggle("open"); });
})();
