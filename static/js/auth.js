/* Password visibility is local-only; normal form submission remains unchanged. */
(() => {
  document.querySelectorAll("[data-password-control]").forEach((control) => {
    const input = control.querySelector("input[type=password]");
    const toggle = control.querySelector("[data-password-toggle]");
    if (!input || !toggle) return;
    toggle.hidden = false;
    toggle.addEventListener("click", () => {
      const visible = input.type === "password";
      input.type = visible ? "text" : "password";
      toggle.setAttribute("aria-pressed", String(visible));
      toggle.setAttribute("aria-label", visible ? "پنهان کردن گذرواژه" : "نمایش گذرواژه");
      toggle.querySelector("[data-password-show]").hidden = visible;
      toggle.querySelector("[data-password-hide]").hidden = !visible;
    });
  });
  const logout = document.getElementById("logout-dialog");
  logout?.querySelector("[data-logout-dismiss]")?.addEventListener("click", () => logout.close());
})();
