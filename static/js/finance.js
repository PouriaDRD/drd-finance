"use strict";

const normalizeDigits = (text) => text.replace(/[۰-۹٠-٩]/g, (digit) => {
  const point = digit.charCodeAt(0);
  return String(point >= 0x06f0 ? point - 0x06f0 : point - 0x0660);
});

function enhanceFinance(root = document) {
root.querySelectorAll("[data-money]:not([data-enhanced])").forEach((input) => {
  input.dataset.enhanced = "true";
  const format = () => {
    const text = normalizeDigits(input.value).replace(/٬/g, ",");
    const normalized = text.replace(/,/g, "");
    if (/^(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)$/.test(text)) {
      input.value = normalized.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
    }
  };
  input.addEventListener("blur", format);
  format();
});

// Progressive enhancement: three keyboard-accessible Persian date selectors.
// The Django parser remains authoritative for leap years and valid dates.
const months = ["فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور", "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند"];
root.querySelectorAll("[data-jalali]:not([data-enhanced])").forEach((input) => {
  input.dataset.enhanced = "true";
  const current = new Intl.DateTimeFormat("en-US-u-ca-persian", {
    year: "numeric", month: "numeric", day: "numeric", timeZone: "Asia/Tehran"
  }).formatToParts(new Date());
  const now = Object.fromEntries(current.map((part) => [part.type, part.value]));
  const maxYear = Number(now.year);
  const wrapper = document.createElement("div");
  wrapper.className = "date-picker";
  const selects = ["سال شمسی", "ماه شمسی", "روز شمسی"].map((label) => {
    const select = document.createElement("select");
    select.setAttribute("aria-label", label);
    wrapper.append(select);
    return select;
  });
  const [year, month, day] = selects;
  const option = (select, value, label = value) => select.add(new Option(label, value));
  for (let y = maxYear; y >= 1400; y -= 1) option(year, y);
  months.forEach((name, index) => option(month, index + 1, name));
  const updateDays = (selected = day.value) => {
    day.replaceChildren();
    const leapYears = (input.dataset.leapYears || "").split(",");
    const count = Number(month.value) <= 6 ? 31 : (Number(month.value) === 12 && !leapYears.includes(year.value) ? 29 : 30);
    for (let d = 1; d <= count; d += 1) option(day, d);
    day.value = String(Math.min(Number(selected) || 1, count));
  };
  const sync = () => {
    const [y, m, d] = normalizeDigits(input.value).split("/").map(Number);
    year.value = String(y || maxYear);
    month.value = String(m || Number(now.month));
    updateDays(d || Number(now.day));
  };
  const update = () => {
    updateDays();
    input.value = `${year.value}/${month.value.padStart(2, "0")}/${day.value.padStart(2, "0")}`;
  };
  selects.forEach((select) => select.addEventListener("change", update));
  input.addEventListener("change", sync);
  input.after(wrapper);
  sync();
});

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
