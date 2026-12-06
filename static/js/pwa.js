"use strict";

if ("serviceWorker" in navigator && window.isSecureContext) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/service-worker.js", { updateViaCache: "none" }).catch(() => {
      // PWA installation is optional; the normal web app remains usable.
    });
  });
}

// Chromium exposes this event only when installation is available. Manual
// instructions remain usable on every browser, including Safari and no-JS.
let installPrompt = null;
const installButton = document.querySelector("[data-pwa-install]");
const installStatus = document.querySelector("[data-pwa-status]");
if (installButton) {
  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    installPrompt = event;
    installButton.hidden = false;
  });
  installButton.addEventListener("click", async () => {
    if (!installPrompt) return;
    const prompt = installPrompt;
    installPrompt = null;
    installButton.hidden = true;
    try {
      await prompt.prompt();
      await prompt.userChoice;
    } catch {
      if (installStatus) {
        installStatus.textContent = "از راهنمای نصب مرورگر استفاده کنید.";
        installStatus.hidden = false;
      }
    }
  });
  window.addEventListener("appinstalled", () => {
    installPrompt = null;
    installButton.hidden = true;
    if (installStatus) {
      installStatus.textContent = "وب‌اپ نصب شد.";
      installStatus.hidden = false;
    }
  });
}
