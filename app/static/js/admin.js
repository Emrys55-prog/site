// Admin page scripts: buttons, the manual review form, and the content editors.
(function () {
  "use strict";

  // Buttons that send a change to the server (approve, delete, move up...)
  document.querySelectorAll("button[data-post]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var question = btn.getAttribute("data-confirm");
      if (question && !window.confirm(question)) return;
      btn.disabled = true;
      fetch(btn.getAttribute("data-post"), { method: "POST", headers: { "X-Admin-Action": "1" } })   // a form on another site cannot send this header
        .then(function (res) {
          if (!res.ok) { btn.disabled = false; window.alert("Could not update (error " + res.status + ")."); return; }
          if (btn.hasAttribute("data-reload")) { window.location.reload(); return; }
          var row = btn.closest("li");
          if (row) row.remove();
        })
        .catch(function () { btn.disabled = false; window.alert("Network problem. Please try again."); });
    });
  });

  // Add a review by hand
  var manual = document.getElementById("manual-review-form");
  if (manual) {
    manual.addEventListener("submit", function (event) {
      event.preventDefault();
      var status = manual.querySelector(".form-status");
      fetch(manual.getAttribute("data-url"), {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Admin-Action": "1" },
        body: JSON.stringify({ name: manual.elements.name.value.trim(), rating: Number(manual.elements.rating.value), text: manual.elements.text.value.trim() })
      })
        .then(function (res) { return res.json().then(function (data) { return { ok: res.ok, data: data }; }); })
        .then(function (r) {
          if (r.ok) { status.textContent = "Published."; status.className = "form-status good"; manual.reset(); setTimeout(function () { window.location.reload(); }, 600); }
          else {
            var first = r.data.errors && Object.keys(r.data.errors).length ? r.data.errors[Object.keys(r.data.errors)[0]] : "";
            status.textContent = first || r.data.message || "Could not publish.";
            status.className = "form-status bad";
          }
        })
        .catch(function () { status.textContent = "Network problem. Please try again."; status.className = "form-status bad"; });
    });
  }

  // Article, project and FAQ editors
  function slugify(text) {
    return text.toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 70);
  }
  document.querySelectorAll("form[data-endpoint]").forEach(function (form) {
    var status = form.querySelector(".form-status");
    var slug = form.querySelector("[name=slug]");
    var title = form.querySelector("[name=title], [name=name]");
    if (slug && title && !slug.readOnly && !slug.value) {          // fill the address from the title until you type your own
      var touched = false;
      slug.addEventListener("input", function () { touched = true; });
      title.addEventListener("input", function () { if (!touched) slug.value = slugify(title.value); });
    }
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      form.querySelectorAll(".err").forEach(function (el) { el.textContent = ""; });
      form.querySelectorAll("[aria-invalid]").forEach(function (el) { el.removeAttribute("aria-invalid"); });
      status.textContent = ""; status.className = "form-status";
      var data = {};
      Array.prototype.forEach.call(form.elements, function (el) {
        if (!el.name) return;
        data[el.name] = el.type === "checkbox" ? el.checked : el.value;
      });
      fetch(form.getAttribute("data-endpoint"), {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Admin-Action": "1" },
        body: JSON.stringify(data)
      })
        .then(function (res) { return res.json().then(function (d) { return { ok: res.ok, d: d }; }); })
        .then(function (r) {
          if (r.ok) {
            status.textContent = r.d.message || "Saved."; status.className = "form-status good";
            if (slug && r.d.slug) slug.value = r.d.slug;
            if (r.d.redirect) window.location.href = r.d.redirect;
            else if (form.hasAttribute("data-reload")) window.location.reload();
          } else {
            status.textContent = r.d.message || "Could not save."; status.className = "form-status bad";
            Object.keys(r.d.errors || {}).forEach(function (field) {
              var slot = form.querySelector('.err[data-for="' + field + '"]');
              var input = form.querySelector('[name="' + field + '"]');
              if (slot) slot.textContent = r.d.errors[field];
              if (input) input.setAttribute("aria-invalid", "true");
            });
          }
        })
        .catch(function () { status.textContent = "Network problem. Please try again."; status.className = "form-status bad"; });
    });
  });
})();
