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
      hint.textContent = kind === "income" ? "درآمد؛ مبلغ مثبت ثبت می‌شود." : kind === "expense" ? "هزینه؛ مبلغ منفی ثبت می‌شود." : "نوع تراکنش را دسته‌بندی تعیین می‌کند.";
    };
    select.addEventListener("change", update); update();
  });
}
window.drdEnhanceFinance = enhanceFinance;
enhanceFinance();

// Share the transaction-specific feedback between native and modal submission.
function setTransactionSubmissionState(form, state) {
  if (!form.matches("form[data-transaction-create]")) return;
  const button = form.querySelector('button[type="submit"]');
  const label = button?.querySelector("[data-submit-label]");
  if (button) button.disabled = state !== "idle";
  if (label) label.textContent = state === "pending" ? "در حال ثبت تراکنش" : state === "unknown" ? "نتیجه ثبت نامشخص است" : "ثبت تراکنش";
  if (state === "pending") {
    form.dataset.busy = "true";
    form.setAttribute("aria-busy", "true");
  } else {
    delete form.dataset.busy;
    form.removeAttribute("aria-busy");
  }
}
window.drdSetTransactionSubmissionState = setTransactionSubmissionState;

// Native submit events occur only after browser validation. The dialog owns
// its fetch and prevents the event before it reaches this listener.
document.addEventListener("submit", (event) => {
  const form = event.target;
  if (!form.matches("form[data-transaction-create]") || event.defaultPrevented) return;
  if (form.dataset.busy || form.dataset.unknownOutcome) {
    event.preventDefault();
    return;
  }
  setTransactionSubmissionState(form, "pending");
});

// A restored full-page form must not retain a disabled control indefinitely.
// Do not reset an active dialog fetch or an unknown modal outcome.
window.addEventListener("pageshow", (event) => {
  document.querySelectorAll("form[data-transaction-create]").forEach((form) => {
    if (!form.closest("#action-dialog") && !form.dataset.unknownOutcome && (event.persisted || !form.dataset.busy)) {
      setTransactionSubmissionState(form, "idle");
    }
  });
});
