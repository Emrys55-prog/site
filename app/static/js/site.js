// Techyamacraw site scripts.
(function () {
  "use strict";
  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };

  // ---- Scroll reveal (content stays visible if this script does not run) ----
  var items = $$("[data-reveal]");
  if ("IntersectionObserver" in window) {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) { entry.target.classList.add("in"); io.unobserve(entry.target); }
      });
    }, { threshold: 0.12 });
    items.forEach(function (el) { io.observe(el); });
  } else {
    items.forEach(function (el) { el.classList.add("in"); });
  }

  // ---- Hide an image that fails to load (the CSP does not allow inline onerror) ----
  $$("img[data-hide-on-error]").forEach(function (img) {
    function hide() { img.hidden = true; }
    img.addEventListener("error", hide);
    if (img.complete && img.naturalWidth === 0) hide();
  });

  // ---- Light / dark switch (the saved choice is applied early, in the page head) ----
  var toggle = $("#theme-toggle");
  if (toggle) {
    var root = document.documentElement;
    var metaColor = $('meta[name="theme-color"]');
    var paint = function () {
      var light = root.getAttribute("data-theme") === "light";
      toggle.setAttribute("aria-label", light ? "Switch to dark mode" : "Switch to light mode");
      if (metaColor) metaColor.setAttribute("content", light ? "#f6f3ea" : "#0b1220");
    };
    toggle.addEventListener("click", function () {
      var next = root.getAttribute("data-theme") === "light" ? "dark" : "light";
      root.setAttribute("data-theme", next);
      try { localStorage.setItem("theme", next); } catch (e) {}
      paint();
    });
    paint();
  }

  // ---- Mobile menu ----
  var topbar = $("#topbar"), navBtn = $("#nav-toggle");
  if (topbar && navBtn) {
    var setOpen = function (open) {
      topbar.classList.toggle("open", open);
      navBtn.setAttribute("aria-expanded", open ? "true" : "false");
    };
    navBtn.addEventListener("click", function () { setOpen(!topbar.classList.contains("open")); });
    $$("#main-nav a").forEach(function (a) { a.addEventListener("click", function () { setOpen(false); }); });
  }

  // ---- CV variants: hover/focus on desktop, tap/click to toggle on touch devices ----
  var cvPicker = $("#cv-picker");
  if (cvPicker) {
    var cvToggle = $("#cv-picker-toggle", cvPicker);
    var cvMenu = $("#cv-picker-menu", cvPicker);
    var cvPointerPressed = false;
    var setCvOpen = function (open) {
      cvPicker.classList.toggle("open", open);
      cvMenu.hidden = !open;
      cvToggle.setAttribute("aria-expanded", open ? "true" : "false");
    };
    cvPicker.addEventListener("pointerdown", function () { cvPointerPressed = true; });
    document.addEventListener("pointerup", function () {
      window.setTimeout(function () { cvPointerPressed = false; }, 0);
    });
    document.addEventListener("pointercancel", function () { cvPointerPressed = false; });
    cvPicker.addEventListener("pointerenter", function (event) {
      if (event.pointerType === "mouse") setCvOpen(true);
    });
    cvPicker.addEventListener("pointerleave", function (event) {
      if (event.pointerType === "mouse" && !cvPicker.contains(document.activeElement)) setCvOpen(false);
    });
    cvPicker.addEventListener("focusin", function () {
      if (!cvPointerPressed) setCvOpen(true);
    });
    cvPicker.addEventListener("focusout", function (event) {
      if (!cvPicker.contains(event.relatedTarget)) setCvOpen(false);
    });
    cvToggle.addEventListener("click", function (event) {
      if (event.detail > 0 && window.matchMedia("(hover: hover)").matches) setCvOpen(true);
      else setCvOpen(cvMenu.hidden);
    });
    document.addEventListener("click", function (event) {
      if (!cvPicker.contains(event.target)) setCvOpen(false);
    });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && !cvMenu.hidden) {
        setCvOpen(false);
        cvToggle.focus();
      }
    });
  }

  // ---- Translate menu: opens Google's translated copy of this page ----
  window.tcTranslateUrl = function (lang, hostname, pathname, search) {
    if (!/\./.test(hostname) || /^\d+\.\d+\.\d+\.\d+$/.test(hostname)) return null;   // localhost or an IP address
    var host = hostname.replace(/-/g, "--").replace(/\./g, "-") + ".translate.goog";
    var params = new URLSearchParams(search || "");
    params.set("_x_tr_sl", "en"); params.set("_x_tr_tl", lang); params.set("_x_tr_hl", "en"); params.set("_x_tr_pto", "wapp");
    return "https://" + host + pathname + "?" + params.toString();
  };
  var langMenu = $("#lang-menu");
  if (langMenu) {
    var note = $("#lang-note");
    var canonical = $('link[rel="canonical"]');
    $$("a[data-lang]", langMenu).forEach(function (link) {
      link.addEventListener("click", function (event) {
        event.preventDefault();
        var onTranslated = /\.translate\.goog$/.test(location.hostname) && canonical;
        var src = onTranslated ? new URL(canonical.href) : location;
        if (link.getAttribute("data-lang") === "en") {
          window.location.href = onTranslated ? canonical.href : location.pathname;
          return;
        }
        var url = window.tcTranslateUrl(link.getAttribute("data-lang"), src.hostname, src.pathname, src.search);
        if (!url) {
          note.hidden = false;
          note.textContent = "Translation only works on the live website.";
          return;
        }
        window.location.href = url;
      });
    });
    document.addEventListener("click", function (event) { if (!langMenu.contains(event.target)) langMenu.removeAttribute("open"); });
    document.addEventListener("keydown", function (event) { if (event.key === "Escape") langMenu.removeAttribute("open"); });
  }

  // ---- Payment status and the optional review popup ----
  var PAY_KEY = "tc_payment";
  function storePayment(id) { try { localStorage.setItem(PAY_KEY, JSON.stringify({ id: id, t: Date.now() })); } catch (e) {} }
  function storedPayment() {
    try { var v = JSON.parse(localStorage.getItem(PAY_KEY) || "null"); if (v && Date.now() - v.t < 86400000) return v; } catch (e) {}
    return null;
  }
  function clearPayment() { try { localStorage.removeItem(PAY_KEY); } catch (e) {} }
  function isDismissed(id) { try { return localStorage.getItem("tc_dismissed_" + id) === "1"; } catch (e) { return false; } }
  function markDismissed(id) { try { localStorage.setItem("tc_dismissed_" + id, "1"); } catch (e) {} clearPayment(); }

  var dialog = $("#review-dialog");
  var reviewForm = $("#review-form");

  function openReview(id) {
    if (!dialog || isDismissed(id)) return;
    dialog.setAttribute("data-payment", id);
    var st = $(".form-status", reviewForm);
    st.textContent = ""; st.className = "form-status";
    if (typeof dialog.showModal === "function") { if (!dialog.open) dialog.showModal(); } else { dialog.setAttribute("open", ""); }
  }
  function closeReview(remember) {
    var id = dialog.getAttribute("data-payment");
    if (remember && id) markDismissed(id);
    if (typeof dialog.close === "function") { if (dialog.open) dialog.close(); } else { dialog.removeAttribute("open"); }
  }

  function fetchStatus(id) {
    return fetch("/api/pay/" + id + "/status").then(function (r) {
      if (r.status === 404) return { missing: true };
      return r.ok ? r.json() : null;
    }).catch(function () { return null; });
  }
  function pollPayment(id, statusEl, tries) {
    tries = tries || 0;
    fetchStatus(id).then(function (d) {
      if (!d) {
        if (tries < 68) setTimeout(function () { pollPayment(id, statusEl, tries + 1); }, tries < 20 ? 3000 : 5000);
        return;
      }
      if (d.missing) { clearPayment(); return; }
      if (d.status === "completed") {
        if (statusEl) { statusEl.textContent = "Payment received. Thank you!"; statusEl.className = "form-status good"; }
        if (d.can_review) openReview(id); else clearPayment();
        return;
      }
      if (d.status === "failed") {
        clearPayment();
        if (statusEl) { statusEl.textContent = "The payment was not completed. You can try again."; statusEl.className = "form-status bad"; }
        return;
      }
      if (tries < 68) setTimeout(function () { pollPayment(id, statusEl, tries + 1); }, tries < 20 ? 3000 : 5000);   // about five minutes
    });
  }

  if (dialog && reviewForm) {
    $$("[data-close]", dialog).forEach(function (btn) { btn.addEventListener("click", function () { closeReview(true); }); });
    dialog.addEventListener("cancel", function () { var id = dialog.getAttribute("data-payment"); if (id) markDismissed(id); });   // Esc key
    dialog.addEventListener("click", function (event) { if (event.target === dialog) closeReview(true); });                        // click outside

    reviewForm.addEventListener("submit", function (event) {
      event.preventDefault();
      var id = dialog.getAttribute("data-payment");
      var status = $(".form-status", reviewForm);
      var chosen = $("input[name=rating]:checked", reviewForm);
      if (!chosen) { status.textContent = "Pick a star rating, or tap Not now."; status.className = "form-status bad"; return; }
      var submit = $("button[type=submit]", reviewForm);
      submit.disabled = true;
      fetch("/api/reviews", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ payment_id: id, rating: Number(chosen.value), name: reviewForm.elements.name.value.trim(), text: reviewForm.elements.text.value.trim() })
      })
        .then(function (res) { return res.json().then(function (data) { return { ok: res.ok, data: data }; }); })
        .then(function (r) {
          status.textContent = r.data.message || "";
          status.className = "form-status " + (r.ok || r.data.message.indexOf("already") !== -1 ? "good" : "bad");
          if (r.ok || (r.data.message || "").indexOf("already") !== -1) { markDismissed(id); setTimeout(function () { closeReview(false); }, 2200); }
        })
        .catch(function () { status.textContent = "Network problem. Please try again."; status.className = "form-status bad"; })
        .then(function () { submit.disabled = false; });
    });

    // Coming back to this tab (for example after entering the M-Pesa PIN in another app): check at once,
    // because phones pause background tabs
    var recheck = function () {
      if (document.body.hasAttribute("data-no-review") || dialog.open) return;
      var pending = storedPayment();
      if (!pending) return;
      fetchStatus(pending.id).then(function (d) {
        if (!d) return;
        if (d.missing) { clearPayment(); return; }
        if (d.status === "completed") {
          var payStatus = $("#pay-form .form-status");
          if (payStatus) { payStatus.textContent = "Payment received. Thank you!"; payStatus.className = "form-status good"; }
          if (d.can_review) openReview(pending.id); else clearPayment();
        } else if (d.status === "failed") {
          clearPayment();
        }
      });
    };
    document.addEventListener("visibilitychange", function () { if (document.visibilityState === "visible") recheck(); });
    window.addEventListener("focus", recheck);

    // Back on the site later (same browser): check the last payment once
    var last = document.body.hasAttribute("data-no-review") ? null : storedPayment();   // never on the admin page
    if (last) {
      fetchStatus(last.id).then(function (d) {
        if (!d) { pollPayment(last.id, null, 30); return; }
        if (d.missing) { clearPayment(); return; }
        if (d.status === "completed" && d.can_review) setTimeout(function () { openReview(last.id); }, 800);
        else if (d.status === "pending") pollPayment(last.id, null, 30);
        else clearPayment();
      });
    }
  }

  // ---- Forms ----
  function wireForm(form, endpoint, buildBody, busyText, onSuccess) {
    if (!form) return;
    var status = $(".form-status", form);
    var button = $("button[type=submit]", form);

    function clearErrors() {
      $$(".err", form).forEach(function (el) { el.textContent = ""; });
      $$("[aria-invalid]", form).forEach(function (el) { el.removeAttribute("aria-invalid"); });
      status.textContent = ""; status.className = "form-status";
    }
    function showErrors(errors) {
      Object.keys(errors || {}).forEach(function (field) {
        var slot = $('.err[data-for="' + field + '"]', form);
        var input = $('[name="' + field + '"]', form);
        if (slot) slot.textContent = errors[field];
        if (input) input.setAttribute("aria-invalid", "true");
      });
    }

    form.addEventListener("submit", function (event) {
      event.preventDefault();
      clearErrors();
      button.disabled = true;
      button.classList.add("busy");
      var label = $(".btn-text", button);
      var idleLabel = label ? label.textContent : "";
      if (label) label.textContent = busyText;

      fetch(endpoint, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(buildBody(form)) })
        .then(function (res) { return res.json().then(function (data) { return { ok: res.ok, data: data }; }); })
        .then(function (result) {
          status.textContent = result.data.message || "";
          status.className = "form-status " + (result.ok ? "good" : "bad");
          if (result.ok) { form.reset(); if (onSuccess) onSuccess(result.data, status); } else { showErrors(result.data.errors); }
        })
        .catch(function () { status.textContent = "Network problem. Please try again, or use WhatsApp."; status.className = "form-status bad"; })
        .then(function () { button.disabled = false; button.classList.remove("busy"); if (label) label.textContent = idleLabel; });
    });
  }

  // ---- Quick amount buttons and the message counter ----
  $$(".amounts button").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var input = $("#pay-amount");
      input.value = btn.getAttribute("data-amount");
      input.focus();
    });
  });
  var msg = $("#c-message"), counter = $("#c-count");
  if (msg && counter) msg.addEventListener("input", function () { counter.textContent = msg.value.length; });

  wireForm($("#pay-form"), "/api/pay", function (f) {
    return { phone: f.elements.phone.value.trim(), amount: Number(f.elements.amount.value), reason: f.elements.reason.value.trim(), consent: f.elements.consent.checked };
  }, "Sending request...", function (data, statusEl) {
    if (data.payment_id) { storePayment(data.payment_id); pollPayment(data.payment_id, statusEl, 0); }
  });

  wireForm($("#contact-form"), "/api/contact", function (f) {
    return { name: f.elements.name.value.trim(), email: f.elements.email.value.trim(),
             message: f.elements.message.value.trim(), website: f.elements.website.value };
  }, "Sending...");
})();
