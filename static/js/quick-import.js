/* Preview retains the File, hides the picker, and keeps explicit server-bound apply. */
(() => {
  const form = document.querySelector("[data-quick-import]");
  if (!form || typeof fetch !== "function" || typeof DOMParser !== "function") return;
  const input = form.querySelector('input[type="file"]');
  const proof = form.querySelector('input[name="proof"]');
  const preview = form.querySelector('button[value="preview"]');
  const zone = form.querySelector("[data-drop-zone]");
  const tools = form.querySelector(".detail-file-tools");
  const replace = form.querySelector("[data-file-replace]");
  const approvedFile = form.querySelector("[data-approved-file]");
  const approvedName = approvedFile.querySelector("[data-approved-name]");
  const region = document.querySelector("[data-preview-region]");
  const table = document.querySelector("[data-preview-table]");
  const status = document.querySelector("[data-preview-network]");
  let busy = false;
  let approved = null;
  const showPicker = () => {
    zone.hidden = false;
    tools.hidden = false;
    preview.hidden = false;
    replace.hidden = true;
    approvedFile.hidden = true;
    form.removeAttribute("data-preview-ready");
  };
  const invalidate = () => {
    if (!approved && !proof.value) return;
    approved = null;
    proof.value = "";
    form.querySelector('button[value="apply"]')?.remove();
    region.querySelectorAll('[aria-current="step"]').forEach(el => el.removeAttribute("aria-current"));
    region.querySelector(".detail-steps li")?.setAttribute("aria-current", "step");
    region.querySelectorAll(".detail-result,[data-preview-help],.errorlist").forEach(el => el.remove());
    table.replaceChildren();
    preview.classList.remove("secondary");
    showPicker();
    status.textContent = "برای فایل جدید، دوباره پیش‌نمایش بگیرید.";
  };
  // Native fallback after a full POST preview must retain its proof while the user
  // selects the exact same file again. The server verifies owner, bytes, kind and TTL.
  const nativeProof = !!proof.value;
  const invalidateSelection = () => { if (approved || !nativeProof) invalidate(); };
  input.addEventListener("change", invalidateSelection);
  form.querySelector("[data-file-clear]")?.addEventListener("click", invalidateSelection);
  zone.addEventListener("drop", invalidateSelection);
  replace.addEventListener("click", () => {
    if (busy) return;
    invalidate();
    input.value = "";
    input.dispatchEvent(new Event("change", {bubbles:true}));
    input.focus();
    input.click();
  });
  form.addEventListener("submit", async event => {
    if (busy) { event.preventDefault(); return; }
    if (event.defaultPrevented || event.submitter?.value !== "preview" || !input.files.length) return;
    event.preventDefault();
    const file = input.files[0];
    invalidate();
    const data = new FormData(form);
    data.set("action", "preview");
    data.set("proof", "");
    busy = true;
    input.disabled = true;
    preview.disabled = true;
    replace.disabled = true;
    const clear = form.querySelector("[data-file-clear]");
    if (clear) clear.disabled = true;
    form.querySelector('button[value="apply"]')?.remove();
    proof.value = "";
    status.textContent = "در حال بررسی فایل…";
    try {
      const response = await fetch(form.getAttribute("action") || location.href, {method:"POST",body:data,credentials:"same-origin",cache:"no-store"});
      if (response.redirected) { location.assign(response.url); return; }
      if (!response.ok) throw new Error("Preview unavailable");
      const page = new DOMParser().parseFromString(await response.text(), "text/html");
      const next = page.querySelector("[data-preview-region]");
      const nextTable = page.querySelector("[data-preview-table]");
      const nextProof = page.querySelector('[data-quick-import] input[name="proof"]');
      if (!next || !nextTable || !nextProof || input.files[0] !== file) throw new Error("Preview mismatch");
      region.replaceChildren(...next.childNodes);
      table.replaceChildren(...nextTable.childNodes);
      proof.value = nextProof.value;
      if (proof.value) {
        const apply = page.querySelector('[data-quick-import] button[value="apply"]');
        if (apply) form.querySelector(".detail-submit").append(apply);
        approved = file;
        approvedName.textContent = file.name;
        zone.hidden = true;
        tools.hidden = true;
        preview.hidden = true;
        replace.hidden = false;
        approvedFile.hidden = false;
        form.setAttribute("data-preview-ready", "true");
        const help = region.querySelector("[data-preview-help]");
        if (help) help.textContent = apply ? "فایل آماده ثبت است؛ انتخاب مجدد لازم نیست. پیش‌نمایش تا ۱۵ دقیقه معتبر است." : "فایل بررسی شد؛ همه ردیف‌ها بدون تغییر هستند.";
        status.textContent = apply ? "پیش‌نمایش آماده است." : "بررسی کامل شد؛ مورد جدیدی برای ثبت وجود ندارد.";
        replace.disabled = false;
        (apply || replace).focus({preventScroll:true});
      } else {
        approved = null;
        showPicker();
        status.textContent = "فایل بررسی شد؛ پیام‌های بالا را بخوانید.";
      }
    } catch {
      approved = null;
      showPicker();
      proof.value = "";
      status.textContent = "پیش‌نمایش تأیید نشد. دوباره بررسی کنید یا صفحه را تازه‌سازی کنید.";
    } finally {
      busy = false;
      input.disabled = false;
      preview.disabled = !input.files.length;
      replace.disabled = false;
      if (clear) clear.disabled = false;
    }
  });
})();
