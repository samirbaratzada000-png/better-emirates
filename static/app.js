// BETTER EMIRATES front-end helpers (no inline scripts: works with the strict CSP).
(function () {
  "use strict";

  // 1) Confirm dialogs for destructive actions: <form data-confirm="...">
  document.addEventListener("submit", function (e) {
    var form = e.target;
    var msg = form && form.getAttribute && form.getAttribute("data-confirm");
    if (msg && !window.confirm(msg)) e.preventDefault();
  });

  // 2) Service worker (offline shell + installability)
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("/sw.js").catch(function () {});
    });
  }

  // 3) "Add to home screen" prompt (Android / Chrome / Edge)
  var deferredPrompt = null;
  var banner = document.getElementById("install-banner");
  var installBtn = document.getElementById("install-btn");
  var closeBtn = document.getElementById("install-close");
  var dismissed = false;
  try { dismissed = localStorage.getItem("be-install-dismissed") === "1"; } catch (err) {}

  window.addEventListener("beforeinstallprompt", function (e) {
    e.preventDefault();
    deferredPrompt = e;
    if (banner && !dismissed) banner.hidden = false;
  });
  if (installBtn) {
    installBtn.addEventListener("click", function () {
      if (!deferredPrompt) return;
      deferredPrompt.prompt();
      deferredPrompt.userChoice.finally(function () { deferredPrompt = null; if (banner) banner.hidden = true; });
    });
  }
  if (closeBtn) {
    closeBtn.addEventListener("click", function () {
      if (banner) banner.hidden = true;
      try { localStorage.setItem("be-install-dismissed", "1"); } catch (err) {}
    });
  }
  window.addEventListener("appinstalled", function () { if (banner) banner.hidden = true; });
})();
