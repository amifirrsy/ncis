/* NCIS-KVE demo stand — tiny progressive enhancement layer */
(function () {
  "use strict";

  var toastEl = document.getElementById("toast");
  var toastTimer = null;

  function showToast(text) {
    if (!toastEl) return;
    toastEl.textContent = text;
    toastEl.classList.add("show");
    if (toastTimer) window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () {
      toastEl.classList.remove("show");
    }, 2400);
  }

  function fallbackCopy(text) {
    var ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.top = "-1000px";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    var ok = false;
    try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
    document.body.removeChild(ta);
    return ok;
  }

  function copyText(text, done) {
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(
        function () { done(true); },
        function () { done(fallbackCopy(text)); }
      );
    } else {
      done(fallbackCopy(text));
    }
  }

  // Copy-to-clipboard buttons (SHA-256, public numbers).
  document.addEventListener("click", function (ev) {
    var btn = ev.target && ev.target.closest ? ev.target.closest(".js-copy") : null;
    if (!btn) return;
    ev.preventDefault();
    var value = btn.getAttribute("data-copy") || "";
    if (!value) return;
    copyText(value, function (ok) {
      if (ok) {
        var short = value.length > 26 ? value.slice(0, 26) + "…" : value;
        showToast("Скопировано: " + short);
      } else {
        showToast("Не удалось скопировать — выделите значение вручную");
      }
    });
  });

  // Confirmation for destructive / important forms.
  document.addEventListener("submit", function (ev) {
    var form = ev.target;
    if (!form || !form.getAttribute) return;
    var text = form.getAttribute("data-confirm");
    if (text && !window.confirm(text)) {
      ev.preventDefault();
    }
  });

  // Keep chat feeds scrolled to the latest message.
  document.querySelectorAll(".chat-feed").forEach(function (feed) {
    feed.scrollTop = feed.scrollHeight;
  });

  // Gently fade out success flashes after a while (errors stay visible).
  document.querySelectorAll("main > .flash.flash-ok").forEach(function (el) {
    window.setTimeout(function () {
      el.classList.add("fade-out");
      window.setTimeout(function () {
        if (el.parentNode) el.parentNode.removeChild(el);
      }, 450);
    }, 9000);
  });

  // Press "/" to jump to quick search.
  document.addEventListener("keydown", function (ev) {
    if (ev.key !== "/" || ev.ctrlKey || ev.metaKey || ev.altKey) return;
    var tag = (ev.target && ev.target.tagName) || "";
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    var input = document.querySelector(".search input[name='q']");
    if (input) {
      ev.preventDefault();
      input.focus();
    }
  });
})();
