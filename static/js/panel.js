/* Shared accessible dialog, sidebar and file selection behavior. */
(() => {
  const body = document.body;
  body.classList.add("js-panel");
  const toggle = document.querySelector("[data-sidebar-toggle]");
  const overlay = document.querySelector("[data-sidebar-close]");
  const mobile = window.matchMedia("(max-width: 760px)");
  const setSidebar = (open) => {
    if (mobile.matches) {
      body.classList.toggle("sidebar-open", open);
      if (overlay) overlay.hidden = !open;
    } else {
      body.classList.toggle("sidebar-collapsed", !open);
      try { localStorage.setItem("drd-sidebar-collapsed", String(!open)); } catch { /* Optional. */ }
    }
    toggle?.setAttribute("aria-expanded", String(open));
  };
  const reset = () => {
    body.classList.remove("sidebar-open");
    if (overlay) overlay.hidden = true;
    let expanded = true;
    try { expanded = localStorage.getItem("drd-sidebar-collapsed") !== "true"; } catch { /* Optional. */ }
    setSidebar(mobile.matches ? false : expanded);
  };
  if (toggle) {
    reset(); mobile.addEventListener("change", reset);
    toggle.addEventListener("click", () => setSidebar(toggle.getAttribute("aria-expanded") !== "true"));
    overlay?.addEventListener("click", () => setSidebar(false));
    document.addEventListener("keydown", (event) => { if (event.key === "Escape" && mobile.matches) setSidebar(false); });
  }
  const dialog = document.getElementById("action-dialog");
  const target = dialog?.querySelector("[data-dialog-body]");
  let opener = null;
  let generation = 0;
  const loadContent = (html, url) => {
    const parsed = new DOMParser().parseFromString(html, "text/html");
    const section = parsed.querySelector("[data-modal-content]");
    if (!section) return false;
    const heading = section.querySelector("h1, h2");
    dialog.querySelector("#dialog-title").textContent = heading?.textContent.trim() || "عملیات";
    heading?.remove();
    const form = section.querySelector("form[data-modal-form]");
    if (!form) return false;
    form.action = url;
    target.replaceChildren(section);
    window.drdEnhanceFinance?.(target);
    return true;
  };
  if (dialog && typeof dialog.showModal === "function") {
    const pending = () => !!dialog.querySelector('form[data-busy="true"]');
    dialog.querySelector("[data-dialog-close]").addEventListener("click", () => { if (!pending()) dialog.close(); });
    dialog.addEventListener("cancel", (event) => { if (pending()) event.preventDefault(); });
    dialog.addEventListener("close", () => { generation++; target.replaceChildren(); opener?.focus(); opener = null; });
    document.addEventListener("click", async (event) => {
      const link = event.target.closest("a[data-modal]");
      if (!link || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || link.origin !== location.origin) return;
      event.preventDefault();
      const current = ++generation;
      opener = link;
      try {
        const response = await fetch(link.href, {credentials: "same-origin", cache: "no-store"});
        if (current !== generation) return;
        if (!response.ok || response.redirected || !loadContent(await response.text(), link.href)) { location.assign(link.href); return; }
        if (!dialog.open) dialog.showModal();
        target.querySelector("[data-dialog-cancel]")?.focus();
      } catch { if (current === generation) location.assign(link.href); }
    });
    dialog.addEventListener("click", (event) => {
      const cancel = event.target.closest("[data-dialog-cancel]");
      if (!cancel) return;
      event.preventDefault();
      if (!pending()) dialog.close();
    });
    dialog.addEventListener("submit", async (event) => {
      const form = event.target;
      if (!form.matches("[data-modal-form]") || form.dataset.busy || form.dataset.unknownOutcome) { event.preventDefault(); return; }
      event.preventDefault();
      const current = generation;
      const submit = form.querySelector("button[type=submit]");
      const data = new FormData(form);
      form.dataset.busy = "true"; if (submit) submit.disabled = true;
      try {
        const response = await fetch(form.action, {method: "POST", body: data, credentials: "same-origin", cache: "no-store"});
        if (current !== generation) return;
        if (response.redirected) { location.assign(response.url); return; }
        if (!response.ok || !loadContent(await response.text(), form.action)) {
          throw new Error("Request not confirmed");
        }
      } catch {
        if (current !== generation) return;
        const notice = document.createElement("p"); notice.className = "errorlist"; notice.setAttribute("role", "alert");
        notice.textContent = "نتیجه عملیات تأیید نشد. قبل از تلاش دوباره، صفحه را تازه‌سازی کنید.";
        form.prepend(notice);
        delete form.dataset.busy;
        form.dataset.unknownOutcome = "true";
        // Do not automatically replay a mutation with an unknown outcome.
      }
    });
  }
  const logout = document.getElementById("logout-dialog");
  document.querySelectorAll("[data-logout-open]").forEach((button) => button.addEventListener("click", (event) => {
    if (logout && typeof logout.showModal === "function") { event.preventDefault(); logout.showModal(); }
  }));
  logout?.querySelector("[data-logout-close]")?.addEventListener("click", () => logout.close());
  // Only an actual backdrop gesture dismisses a modal, never a click in its padding.
  document.querySelectorAll("dialog").forEach((modal) => {
    let beganOutside = false;
    const outside = (event) => {
      const rect = modal.getBoundingClientRect();
      return event.target === modal && (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom);
    };
    modal.addEventListener("pointerdown", (event) => { beganOutside = outside(event); });
    modal.addEventListener("pointercancel", () => { beganOutside = false; });
    modal.addEventListener("click", (event) => {
      const dismiss = beganOutside && outside(event);
      beganOutside = false;
      if (dismiss && modal.open && !modal.querySelector('form[data-busy="true"]')) modal.close();
    });
    modal.addEventListener("close", () => { beganOutside = false; });
  });
  const zone = document.querySelector("[data-drop-zone]");
  if (zone) {
    const input = zone.querySelector("input[type=file]");
    const form = input?.form;
    const name = zone.querySelector("[data-file-name]");
    if (!input || !form || !name) return;
    const clear = form.querySelector("[data-file-clear]");
    const error = form.querySelector("[data-file-error]");
    const buttons = [...form.querySelectorAll('button[name="action"]')];
    const validate = (files) => {
      if (files.length !== 1) return "فقط یک فایل انتخاب کنید.";
      const file = files[0];
      if (!/\.(csv|xlsx)$/i.test(file.name)) return "فقط فایل CSV یا XLSX مجاز است.";
      if (file.size === 0 || file.size > 2 * 1024 * 1024) return "حجم فایل باید بیشتر از صفر و حداکثر ۲ MiB باشد.";
      return "";
    };
    const refresh = (message = "") => {
      const file = input.files[0];
      const invalid = message || (file ? validate(input.files) : "");
      if (invalid) input.value = "";
      const selected = input.files[0];
      name.textContent = selected ? `${selected.name} · ${(selected.size / 1024).toFixed(1)} KiB` : "فایلی انتخاب نشده است";
      if (error) error.textContent = invalid;
      if (clear) clear.hidden = !selected;
      buttons.forEach((button) => { button.disabled = !selected; });
    };
    input.addEventListener("change", () => refresh());
    clear?.addEventListener("click", () => { input.value = ""; refresh(); input.focus(); });
    ["dragenter", "dragover"].forEach((type) => zone.addEventListener(type, (event) => { event.preventDefault(); zone.classList.add("drag-active"); }));
    ["dragleave", "drop"].forEach((type) => zone.addEventListener(type, (event) => { event.preventDefault(); zone.classList.remove("drag-active"); }));
    zone.addEventListener("drop", (event) => {
      const files = event.dataTransfer?.files;
      const invalid = files ? validate(files) : "فایلی انتخاب نشده است.";
      if (invalid) { refresh(invalid); return; }
      try { input.files = files; refresh(); } catch { refresh("از دکمه انتخاب فایل استفاده کنید."); }
    });
    form.addEventListener("submit", (event) => {
      const invalid = validate(input.files);
      if (invalid) { event.preventDefault(); refresh(invalid); input.focus(); }
    });
    window.addEventListener("pageshow", () => refresh());
    refresh();
  }
})();
