/* One native-dialog controller owns every More dismissal and focus handoff. */
(() => {
  const dialog = document.getElementById("mobile-more-dialog");
  const trigger = document.querySelector("[data-mobile-more-open]");
  const dismiss = dialog?.querySelector("[data-mobile-more-close]");
  if (!dialog || !trigger || !dismiss || typeof dialog.showModal !== "function") return;
  const mobile = window.matchMedia("(max-width: 760px)");
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
  const logout = document.getElementById("logout-dialog");
  let closing = false;
  let timer;
  let next = null;
  let beganOutside = false;
  document.body.classList.add("mobile-nav-ready");

  const finish = () => {
    clearTimeout(timer);
    const callback = next;
    next = null;
    closing = false;
    dialog.removeAttribute("data-closing");
    if (dialog.open) dialog.close();
    trigger.setAttribute("aria-expanded", "false");
    if (callback) callback();
  };
  const close = (callback = null, immediate = false) => {
    if (!dialog.open || closing) return;
    next = callback;
    closing = true;
    if (immediate || reduced.matches || !mobile.matches) {
      finish();
      return;
    }
    dialog.setAttribute("data-closing", "");
    // Keep the native top layer and focus trap until the exit motion completes.
    timer = setTimeout(finish, 340);
  };
  const outside = (event) => {
    const rect = dialog.getBoundingClientRect();
    return event.target === dialog && (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom);
  };
  trigger.addEventListener("click", () => {
    if (!mobile.matches || dialog.open || closing) return;
    dialog.showModal();
    trigger.setAttribute("aria-expanded", "true");
  });
  dismiss.addEventListener("click", () => close());
  dialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    close();
  });
  dialog.addEventListener("pointerdown", (event) => { beganOutside = outside(event); });
  dialog.addEventListener("pointercancel", () => { beganOutside = false; });
  dialog.addEventListener("click", (event) => {
    const backdrop = beganOutside && outside(event);
    beganOutside = false;
    if (closing) {
      event.preventDefault();
      event.stopImmediatePropagation();
      return;
    }
    if (backdrop) close();
    if (event.target.closest("[data-logout-open]") && typeof logout?.showModal === "function") {
      // Do not let the generic logout listener stack dialogs during the exit.
      event.preventDefault();
      event.stopImmediatePropagation();
      close(() => {
        if (mobile.matches) trigger.focus();
        if (!logout.open) logout.showModal();
      });
    }
  }, true);
  dialog.addEventListener("animationend", (event) => {
    if (event.target === dialog && event.animationName === "mobile-sheet-out" && !event.pseudoElement && closing) finish();
  });
  dialog.addEventListener("close", () => {
    if (dialog.open) return;
    clearTimeout(timer);
    closing = false;
    next = null;
    beganOutside = false;
    dialog.removeAttribute("data-closing");
    trigger.setAttribute("aria-expanded", "false");
    if (mobile.matches && !logout?.open) trigger.focus();
  });
  mobile.addEventListener("change", () => {
    if (!mobile.matches && dialog.open) {
      next = null;
      finish();
    }
  });
  reduced.addEventListener("change", () => { if (reduced.matches && closing) finish(); });
})();
