// Nhật ký LLM chấm tin: đọc /api/llm/news-scores, chỉ hiển thị.
(function () {
  var box = document.getElementById("llmnews");
  if (!box) return;
  var sum = box.querySelector(".llm-sum"), tb = box.querySelector(".llm-tbl tbody");
  function esc(t) { return String(t == null ? "" : t).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function sc(v) { v = +v || 0; return '<span class="' + (v > 0 ? "up" : v < 0 ? "down" : "dim") + '">' + (v > 0 ? "+" : "") + v + "</span>"; }
  fetch("/api/llm/news-scores?days=7", { cache: "no-store" }).then(function (r) { return r.json(); }).then(function (d) {
    var days = d.daily || [], last = days[days.length - 1], u = (d.usage || []).slice(-1)[0];
    if (!d.items || !d.items.length) {
      sum.textContent = "Chưa có điểm nào. Lần chấm đầu chạy ở mốc 3 giờ kế tiếp." + (u && u.last_error ? " Lỗi gần nhất: " + u.last_error : "");
      return;
    }
    var f = function (x) { return (x > 0 ? "+" : "") + x.toFixed(2).replace(".", ","); };
    sum.innerHTML = "Hôm nay (UTC): " + (last ? last.n + " tin, điểm vàng " + f(last.gold) + ", điểm CK VN " + f(last.vn) : "chưa có") +
      " · " + days.length + " ngày trong nhật ký" + (u ? " · đã dùng khoảng " + Math.round(u.neurons) + "/" + d.neuron_cap_per_day + " neuron hôm nay" : "");
    tb.innerHTML = d.items.slice(0, 15).map(function (x) {
      return "<tr><td>" + esc(x.title) + ' <span class="dim">' + esc(x.source) + "</span></td><td class=\"n\">" + sc(x.gold) + '</td><td class="n">' + sc(x.vn) + '</td><td class="n">' + esc(x.rel) + "</td></tr>";
    }).join("");
  }).catch(function () { sum.textContent = "Không tải được nhật ký LLM."; });
})();
