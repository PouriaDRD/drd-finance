"use strict";

// Reload the requested URL, not a financial mutation or another page.
document.querySelector("[data-retry]")?.addEventListener("click", () => window.location.reload());
