/* Store only the presentation preference; respect the initial system theme. */
(() => {
  const media = window.matchMedia("(prefers-color-scheme: dark)");
  let theme = "system";
  try { const saved = localStorage.getItem("drd-theme"); if (["system", "light", "dark"].includes(saved)) theme = saved; } catch { /* Optional storage. */ }
  const apply = () => {
    document.documentElement.dataset.theme = theme;
    const darkMode = theme === "dark" || (theme === "system" && media.matches);
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", darkMode ? "#0b1513" : "#f3f7f5");
    document.querySelectorAll("[data-theme-toggle]").forEach((button) => {
      const dark = theme === "dark" || (theme === "system" && media.matches);
      button.setAttribute("aria-pressed", String(dark));
      button.dataset.dark = String(dark);
    });
  };
  apply();
  document.addEventListener("DOMContentLoaded", () => {
    apply();
    document.querySelectorAll("[data-theme-toggle]").forEach((button) => button.addEventListener("click", () => {
      theme = button.dataset.dark === "true" ? "light" : "dark";
      try { localStorage.setItem("drd-theme", theme); } catch { /* Optional storage. */ }
      apply();
    }));
  });
  media.addEventListener("change", apply);
})();
