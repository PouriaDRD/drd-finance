"use strict";
document.querySelectorAll("[data-bulk-form]").forEach((form) => {
  const boxes = [...form.querySelectorAll('input[name="ids"]')];
  const all = form.querySelector("[data-select-all]");
  const action = form.querySelector('select[name="action"]');
  const submit = form.querySelector("[data-bulk-submit]");
  const count = form.querySelector("[data-selection-count]");
  const refresh = () => {
    const n = boxes.filter((box) => box.checked).length;
    count.textContent = `${n.toLocaleString("fa-IR")} مورد انتخاب شده`;
    all.checked = n > 0 && n === boxes.length;
    all.indeterminate = n > 0 && n < boxes.length;
    all.disabled = boxes.length === 0;
    submit.disabled = n === 0 || !action.value;
    boxes.forEach((box) => box.closest("tr")?.classList.toggle("is-selected", box.checked));
  };
  all.addEventListener("change", () => { boxes.forEach((box) => { box.checked = all.checked; }); refresh(); });
  form.addEventListener("change", refresh);
  window.addEventListener("pageshow", refresh);
  refresh();
});
