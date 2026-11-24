// Admin page: approve, reject, delete, and add a review by hand.
(function () {
  "use strict";

  document.querySelectorAll("button[data-post]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var question = btn.getAttribute("data-confirm");
      if (question && !window.confirm(question)) return;
      btn.disabled = true;
      fetch(btn.getAttribute("data-post"), { method: "POST", headers: { "X-Admin-Action": "1" } })   // a form on another site cannot send this header
        .then(function (res) {
          if (res.ok) { var row = btn.closest("li"); if (row) row.remove(); }
          else { btn.disabled = false; window.alert("Could not update (error " + res.status + ")."); }
        });
    });
  });

  var form = document.getElementById("manual-review-form");
  if (form) {
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      var status = form.querySelector(".form-status");
      fetch("/admin/reviews", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Admin-Action": "1" },
        body: JSON.stringify({ name: form.elements.name.value.trim(), rating: Number(form.elements.rating.value), text: form.elements.text.value.trim() })
      })
        .then(function (res) { return res.json().then(function (data) { return { ok: res.ok, data: data }; }); })
        .then(function (r) {
          if (r.ok) { status.textContent = "Published."; status.className = "form-status good"; form.reset(); setTimeout(function () { window.location.reload(); }, 600); }
          else {
            var first = r.data.errors && Object.keys(r.data.errors).length ? r.data.errors[Object.keys(r.data.errors)[0]] : "";
            status.textContent = first || r.data.message || "Could not publish.";
            status.className = "form-status bad";
          }
        });
    });
  }
})();
