"use strict";

function enhanceFinance(root = document) {
  window.drdEnhanceMoney?.(root);
  window.drdEnhanceCalendar?.(root);

  root.querySelectorAll("select[name=category]:not([data-kind-bound])").forEach((select) => {
    select.dataset.kindBound = "true";
    const hint = select.form?.querySelector("[data-transaction-kind]");
    if (!hint) return;
    const update = () => {
      const kind = select.selectedOptions[0]?.dataset.kind;
      hint.classList.toggle("income", kind === "income");
      hint.classList.toggle("expense", kind === "expense");
      hint.textContent = kind === "income" ? "درآمد · مبلغ مثبت ثبت می‌شود" : kind === "expense" ? "هزینه · مبلغ منفی ثبت می‌شود" : "نوع تراکنش از دسته‌بندی انتخاب‌شده تعیین می‌شود.";
    };
    select.addEventListener("change", update); update();
  });
}
window.drdEnhanceFinance = enhanceFinance;
enhanceFinance();
