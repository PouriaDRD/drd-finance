/* Apply theme before styles load; persist only a non-sensitive preference. */
(() => {
  const allowed = new Set(["system", "light", "dark"]);
  let theme = "system";

  try {
    const saved = localStorage.getItem("drd-theme");
    if (allowed.has(saved)) {
      theme = saved;
    }
  } catch {
    /* Storage may be disabled. */
  }

  document.documentElement.dataset.theme = theme;

  document.addEventListener("DOMContentLoaded", () => {
    const select = document.getElementById("theme");
    if (!select) return;

    select.value = theme;
    select.addEventListener("change", () => {
      if (!allowed.has(select.value)) return;

      document.documentElement.dataset.theme = select.value;
      try {
        localStorage.setItem("drd-theme", select.value);
      } catch {
        /* Optional persistence. */
      }
    });
  });
})();
