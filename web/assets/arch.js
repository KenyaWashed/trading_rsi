// trading · sơ đồ kiến trúc: bấm khối để xem chi tiết, làm sáng các đường nối; nút dừng/chạy dòng chảy.
document.querySelectorAll(".arch[data-nodes]").forEach(function (root) {
  var info = JSON.parse(root.getAttribute("data-nodes") || "{}");
  var svg = root.querySelector(".arch-svg"), box = root.querySelector(".arch-info");
  var ST = { "dùng": "đang dùng", "thử, bỏ": "đã thử, không qua cổng", "tắt": "đang tắt", "chờ": "chờ chạy", "ghi": "đang ghi nhật ký, chưa vào lệnh" };
  function select(id) {
    var d = info[id]; if (!d) return;
    svg.querySelectorAll(".node").forEach(function (n) { n.classList.toggle("sel", n.getAttribute("data-id") === id); });
    var lit = {}; lit[id] = 1;
    svg.querySelectorAll(".edge").forEach(function (e) { var a = e.getAttribute("data-a"), b = e.getAttribute("data-b"), hit = a === id || b === id; e.classList.toggle("lit", hit); if (hit) { lit[a] = 1; lit[b] = 1; } });
    svg.querySelectorAll(".node").forEach(function (n) { n.classList.toggle("dim", !lit[n.getAttribute("data-id")]); });
    box.querySelector(".ai-k").textContent = "// " + id + " · " + (ST[d.s] || d.s);
    box.querySelector(".ai-t").textContent = d.t + " · " + d.sub;
    box.querySelector(".ai-d").textContent = d.d;
  }
  svg.querySelectorAll(".node").forEach(function (n) {
    n.addEventListener("click", function () { select(n.getAttribute("data-id")); });
    n.addEventListener("keydown", function (e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); select(n.getAttribute("data-id")); } });
  });
  svg.addEventListener("click", function (e) { if (e.target === svg || e.target.tagName === "rect" && !e.target.closest(".node")) { svg.querySelectorAll(".dim,.lit,.sel").forEach(function (x) { x.classList.remove("dim", "lit", "sel"); }); } });
  var play = root.querySelector(".arch-play");
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) { root.classList.add("still"); play.setAttribute("aria-pressed", "false"); play.textContent = "Chạy dòng chảy"; }
  play.addEventListener("click", function () { var still = root.classList.toggle("still"); play.setAttribute("aria-pressed", still ? "false" : "true"); play.textContent = still ? "Chạy dòng chảy" : "Dừng dòng chảy"; });
  select(root.getAttribute("data-first") || "s_rule");
});
