// trading · tài khoản: hiện tên ở thanh trên, trang đăng nhập/đăng ký. Mật khẩu chỉ gửi qua HTTPS tới /api/auth, không lưu ở trình duyệt.
(function () {
  var api = function (path, opt) {
    opt = opt || {};
    return fetch(path, { method: opt.method || "GET", credentials: "same-origin", headers: opt.body ? { "content-type": "application/json" } : {}, body: opt.body ? JSON.stringify(opt.body) : undefined })
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (j) { j._status = r.status; return j; }); });
  };
  window.trAuth = { api: api, me: null, ready: null };
  var stat = location.protocol === "file:";
  window.trAuth.ready = stat ? Promise.resolve(null) : api("/api/auth/me").then(function (j) { window.trAuth.me = j.user || null; return window.trAuth.me; }).catch(function () { return null; });
  window.trAuth.ready.then(function (u) {
    var a = document.querySelector(".ico.acct"), n = a && a.querySelector(".acct-name");
    if (a && u) { a.title = "Tài khoản: " + u.username; a.classList.add("in"); if (n) n.textContent = u.username; }
    var page = document.getElementById("acct");
    if (!page) return;
    var out = page.querySelector(".acct-out"), inn = page.querySelector(".acct-in");
    function show(u) {
      out.hidden = !u; inn.hidden = !!u;
      if (u) { out.querySelector(".acct-u").textContent = u.username; out.querySelector(".acct-f").textContent = (u.follows && u.follows.length) ? u.follows.join(", ") : "chưa có"; }
    }
    show(u);
    page.querySelectorAll(".acct-form").forEach(function (f) {
      f.addEventListener("submit", function (e) {
        e.preventDefault();
        var msg = f.querySelector(".acct-msg"), btn = f.querySelector("button");
        msg.textContent = ""; btn.disabled = true;
        var body = { username: f.username.value.trim().toLowerCase(), password: f.password.value };
        var local = [];
        try { local = JSON.parse(localStorage.getItem("tr-follows") || "[]"); } catch (x) {}
        api("/api/auth/" + f.getAttribute("data-mode"), { method: "POST", body: body }).then(function (j) {
          btn.disabled = false;
          if (j._status !== 200) { msg.textContent = j.error || "Không được, thử lại."; return; }
          f.password.value = "";
          var u = j.user;
          if (local.length && !(u.follows || []).length) {
            return api("/api/user/follows", { method: "PUT", body: { follows: local } }).then(function (r) { u.follows = r.follows || local; window.trAuth.me = u; show(u); });
          }
          window.trAuth.me = u; show(u);
        }).catch(function () { btn.disabled = false; msg.textContent = "Mất kết nối, thử lại."; });
      });
    });
    page.querySelector(".acct-logout").addEventListener("click", function () {
      api("/api/auth/logout", { method: "POST", body: {} }).then(function () { window.trAuth.me = null; show(null); var n2 = document.querySelector(".acct-name"); if (n2) n2.textContent = ""; });
    });
  });
})();
