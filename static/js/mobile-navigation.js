/* Native dialog: keyboard, focus, Escape and backdrop; desktop keeps its sidebar. */
(() => {
  const dialog = document.getElementById("mobile-more-dialog");
  const trigger = document.querySelector("[data-mobile-more-open]");
  if (!dialog || !trigger || typeof dialog.showModal !== "function") return;
  const mobile = window.matchMedia("(max-width: 760px)");
  document.body.classList.add("mobile-nav-ready");
  trigger.addEventListener("click", () => {
    if (!mobile.matches || dialog.open) return;
    dialog.showModal();
    trigger.setAttribute("aria-expanded", "true");
  });
  dialog.querySelector("[data-mobile-more-close]").addEventListener("click", () => dialog.close());
  dialog.addEventListener("click", (event) => { if (event.target === dialog) dialog.close(); });
  // Close the sheet before the shared logout-confirmation handler opens its dialog.
  dialog.addEventListener("click", (event) => {
    if (event.target.closest("[data-logout-open]")) dialog.close();
  }, true);
  dialog.addEventListener("close", () => {
    trigger.setAttribute("aria-expanded", "false");
    if (mobile.matches && !document.getElementById("logout-dialog")?.open) trigger.focus();
  });
  mobile.addEventListener("change", () => { if (!mobile.matches && dialog.open) dialog.close(); });
})();
