/* Exact integer-toman editing. Never convert a monetary string to Number. */
(() => {
  "use strict";
  const maximum = "9223372036854775807";
  const normalize = (text) => text.replace(/[۰-۹٠-٩]/g, (digit) => {
    const code = digit.charCodeAt(0);
    return String(code >= 0x06f0 ? code - 0x06f0 : code - 0x0660);
  }).replace(/٬/g, ",");
  const raw = (text) => {
    const normalized = normalize(text);
    if (!/^(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)$/.test(normalized)) return null;
    const digits = normalized.replace(/,/g, "");
    if (digits.length > 19 || (digits.length === 19 && digits > maximum)) return null;
    return digits;
  };
  const group = (digits) => digits.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  const digitCount = (value) => normalize(value).replace(/[^0-9]/g, "").length;
  const caret = (value, count) => {
    if (!count) return 0;
    let seen = 0;
    for (let i = 0; i < value.length; i++) {
      if (/[0-9]/.test(value[i]) && ++seen === count) return i + 1;
    }
    return value.length;
  };
  const bind = (input) => {
    if (input.dataset.moneyBound) return;
    input.dataset.moneyBound = "true";
    const message = "فقط عدد صحیح به تومان وارد کنید.";
    let last = input.value;
    let composing = false;
    const render = (digits, position) => {
      input.value = group(digits);
      last = input.value;
      input.setCustomValidity(digits && /^0+$/.test(digits) ? "مبلغ باید بیشتر از صفر باشد." : "");
      if (document.activeElement === input) {
        const at = caret(input.value, position);
        input.setSelectionRange(at, at);
      }
    };
    const replaceSelection = (insert, deletion) => {
      const current = raw(input.value) ?? (input.value === "" ? "" : null);
      if (current === null) return false;
      let start = digitCount(input.value.slice(0, input.selectionStart ?? 0));
      let end = digitCount(input.value.slice(0, input.selectionEnd ?? input.value.length));
      if (start === end && deletion === "backward") start = Math.max(0, start - 1);
      if (start === end && deletion === "forward") end = Math.min(current.length, end + 1);
      const next = current.slice(0, start) + insert + current.slice(end);
      if (next && raw(next) === null) return true; // reject the whole edit, never truncate
      render(next, start + insert.length);
      return true;
    };
    const sync = (event) => {
      if (composing) return;
      if (!input.value) { render("", 0); return; }
      let digits = raw(input.value);
      // Some mobile keyboards emit a non-cancelable input event. Regroup only
      // a known digit insertion or deletion, not an arbitrary pasted string.
      const normalized = normalize(input.value);
      const nativeEdit = event?.inputType?.startsWith("delete") ||
        (event?.inputType === "insertText" && /^[0-9]+$/.test(normalize(event.data || "")));
      if (digits === null && nativeEdit && /^[0-9,]+$/.test(normalized)) {
        digits = raw(normalized.replace(/,/g, ""));
      }
      if (digits === null) {
        input.value = last;
        input.setCustomValidity(last && raw(last) === null ? message : (last && /^0+$/.test(raw(last)) ? "مبلغ باید بیشتر از صفر باشد." : ""));
        return;
      }
      render(digits, digitCount(input.value.slice(0, input.selectionStart ?? input.value.length)));
    };
    input.addEventListener("beforeinput", (event) => {
      if (composing || event.isComposing || !event.cancelable) return;
      if (event.inputType === "insertText" && event.data !== null) {
        const digits = normalize(event.data);
        if (!/^[0-9]+$/.test(digits)) { event.preventDefault(); return; }
        if (replaceSelection(digits)) event.preventDefault();
      } else if (["deleteContentBackward", "deleteContentForward", "deleteByCut"].includes(event.inputType)) {
        const mode = event.inputType === "deleteContentBackward" ? "backward" : event.inputType === "deleteContentForward" ? "forward" : null;
        if (replaceSelection("", mode)) event.preventDefault();
      }
    });
    input.addEventListener("paste", (event) => {
      if (!event.clipboardData) return;
      event.preventDefault();
      const digits = raw(event.clipboardData.getData("text").trim());
      if (digits === null) return;
      if (!replaceSelection(digits) && input.selectionStart === 0 && input.selectionEnd === input.value.length) render(digits, digits.length);
    });
    // Dropped text can be ambiguous about the insertion position; reject it rather than guess.
    input.addEventListener("drop", (event) => event.preventDefault());
    input.addEventListener("compositionstart", () => { composing = true; });
    input.addEventListener("compositionend", () => { composing = false; sync(); });
    input.addEventListener("input", sync);
    input.addEventListener("change", sync);
    const initial = raw(input.value);
    if (initial !== null || !input.value) render(initial ?? "", (initial ?? "").length);
    else input.setCustomValidity(message); // preserve an invalid server-bound value for correction
  };
  window.drdEnhanceMoney = (root = document) => {
    root.querySelectorAll('input[data-money]').forEach(bind);
  };
  window.drdEnhanceMoney();
})();
