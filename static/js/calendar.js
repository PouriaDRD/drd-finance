/* One date/period picker; geometry is supplied by the same server parser used for writes. */
(() => {
  "use strict";
  const normalize = (value) => String(value).replace(/[۰-۹٠-٩]/g, (digit) => {
    const code = digit.charCodeAt(0);
    return String(code >= 0x06f0 ? code - 0x06f0 : code - 0x0660);
  });
  const dateText = ([y, m, d]) => `${y}/${String(m).padStart(2, "0")}/${String(d).padStart(2, "0")}`;
  const compare = (a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2];
  const valid = (config, parts, future = false) => {
    const [y, m, d] = parts;
    const month = config.years[y]?.[m - 1];
    return !!month && Number.isInteger(d) && d >= 1 && d <= month[1] && (future || compare(parts, config.today) <= 0);
  };
  const parse = (config, value) => {
    const match = /^(\d{4})\/(\d{1,2})\/(\d{1,2})$/.exec(normalize(value).trim());
    const parts = match?.slice(1).map(Number);
    return parts && valid(config, parts) ? parts : null;
  };
  const cells = (config, y, m) => {
    const [offset, count] = config.years[y][m - 1];
    return Array.from({length: Math.ceil((offset + count) / 7) * 7}, (_, i) => {
      const day = i - offset + 1;
      return day >= 1 && day <= count ? day : null;
    });
  };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = {normalize, dateText, compare, valid, parse, cells};
  }
  if (typeof document === "undefined") return;
  const raw = document.querySelector('meta[name="drd-calendar"]');
  if (!raw) return;
  let config;
  try { config = JSON.parse(raw.content); } catch { return; }
  const years = Object.keys(config.years).map(Number).sort((a, b) => a - b);
  if (!years.length) return;
  const fa = document.documentElement.lang !== "en";
  const months = fa ? ["فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور", "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند"] : ["Farvardin", "Ordibehesht", "Khordad", "Tir", "Mordad", "Shahrivar", "Mehr", "Aban", "Azar", "Dey", "Bahman", "Esfand"];
  const weekdays = fa ? ["شن", "یک", "دو", "سه", "چهار", "پنج", "جم"] : ["Sa", "Su", "Mo", "Tu", "We", "Th", "Fr"];
  const fullWeekdays = fa ? ["شنبه", "یکشنبه", "دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه"] : ["Saturday", "Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday"];
  const labels = fa ? {open:"انتخاب تاریخ", period:"انتخاب دوره", prev:"ماه قبل", next:"ماه بعد", year:"سال", month:"ماه", today:"امروز", close:"بستن"} : {open:"Select date", period:"Select period", prev:"Previous month", next:"Next month", year:"Year", month:"Month", today:"Today", close:"Close"};
  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const button = (cls, text, label) => {
    const node = el("button", cls, text);
    node.type = "button";
    if (label) node.setAttribute("aria-label", label);
    return node;
  };
  const icon = () => {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(svg.namespaceURI, "path");
    path.setAttribute("d", "M7 3v4m10-4v4M3 10h18M5 5h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2Z");
    svg.append(path); return svg;
  };
  let active = null;
  let sequence = 0;
  function close(restore = false) {
    if (!active) return;
    const {popup, trigger, native} = active;
    active = null;
    if (native && popup.matches(":popover-open")) popup.hidePopover();
    popup.hidden = true;
    trigger.setAttribute("aria-expanded", "false");
    if (restore && trigger.isConnected) trigger.focus();
  }
  function position() {
    if (!active) return;
    const {popup, trigger, native} = active;
    if (!trigger.isConnected) { close(); return; }
    if (!native) return;
    const rect = trigger.getBoundingClientRect();
    const width = popup.offsetWidth;
    const height = popup.offsetHeight;
    const x = fa ? rect.right - width : rect.left;
    popup.style.left = `${Math.max(8, Math.min(x, innerWidth - width - 8))}px`;
    popup.style.top = `${Math.max(8, Math.min(rect.bottom + 5 + height > innerHeight && rect.top > height + 5 ? rect.top - height - 5 : rect.bottom + 5, innerHeight - height - 8))}px`;
  }
  function bind(wrapper, trigger, getState, commit, getMode) {
    const popup = el("div", "drd-calendar-popup");
    popup.id = `drd-calendar-${++sequence}`;
    popup.hidden = true;
    popup.dir = fa ? "rtl" : "ltr";
    popup.setAttribute("role", "dialog");
    popup.setAttribute("aria-label", labels.open);
    const native = typeof popup.showPopover === "function";
    if (native) popup.setAttribute("popover", "manual");
    wrapper.append(popup);
    trigger.setAttribute("aria-controls", popup.id);
    trigger.setAttribute("aria-haspopup", "dialog");
    trigger.setAttribute("aria-expanded", "false");
    let y, m, selected, mode;
    const isCurrent = (year, month) => year === config.today[0] && month === config.today[1];
    const canMonth = (year, month) => !!config.years[year]?.[month - 1] && (mode !== "day" || compare([year, month, 1], config.today) <= 0);
    const pick = (parts) => { commit(parts); close(true); };
    const shift = (delta) => {
      const index = y * 12 + m - 1 + delta;
      return [Math.floor(index / 12), index % 12 + 1];
    };
    const render = (focus = false) => {
      popup.replaceChildren();
      const head = el("div", "drd-calendar-head");
      const previous = button("drd-calendar-nav", fa ? "›" : "‹", labels.prev);
      const next = button("drd-calendar-nav", fa ? "‹" : "›", labels.next);
      const year = el("select", "drd-calendar-year");
      year.setAttribute("aria-label", labels.year);
      for (const value of [...years].reverse()) {
        const option = el("option", "", String(value)); option.value = value; year.append(option);
      }
      year.value = String(y);
      const month = el("span", "drd-calendar-month", months[m - 1]);
      const heading = el("div", "drd-calendar-heading");
      if (mode === "day") heading.append(month);
      heading.append(year);
      year.addEventListener("change", () => {
        y = Number(year.value);
        if (mode === "day" && !canMonth(y, m)) m = config.today[1];
        if (mode === "year") pick([y, selected[1], 1]); else render();
      });
      if (mode === "day") {
        previous.disabled = !canMonth(...shift(-1)); next.disabled = !canMonth(...shift(1));
        previous.addEventListener("click", () => { [y, m] = shift(-1); render(true); });
        next.addEventListener("click", () => { [y, m] = shift(1); render(true); });
        head.append(previous, heading, next);
      } else head.append(heading);
      popup.append(head);
      const grid = el("div", mode === "day" ? "drd-calendar-grid" : "drd-calendar-month-grid");
      if (mode === "day") {
        weekdays.forEach((name, i) => {
          const node = el("span", "drd-calendar-weekday", name); node.title = fullWeekdays[i]; grid.append(node);
        });
        cells(config, y, m).forEach((d) => {
          if (d === null) { const empty = el("span"); empty.setAttribute("aria-hidden", "true"); grid.append(empty); return; }
          const parts = [y, m, d];
          const day = button("drd-calendar-day", String(d), `${d} ${months[m - 1]} ${y}`);
          day.disabled = !valid(config, parts);
          day.dataset.day = String(d);
          day.setAttribute("aria-pressed", String(compare(parts, selected) === 0));
          if (isCurrent(y, m) && d === config.today[2]) day.setAttribute("aria-current", "date");
          day.addEventListener("click", () => pick(parts)); grid.append(day);
        });
      } else if (mode === "month") {
        months.forEach((name, i) => {
          const cell = button("drd-calendar-choice", name);
          cell.setAttribute("aria-pressed", String(y === selected[0] && i + 1 === selected[1]));
          cell.addEventListener("click", () => pick([y, i + 1, 1])); grid.append(cell);
        });
      } else {
        years.forEach((value) => {
          const cell = button("drd-calendar-choice", String(value));
          cell.setAttribute("aria-pressed", String(value === selected[0]));
          cell.addEventListener("click", () => pick([value, selected[1], 1])); grid.append(cell);
        });
      }
      popup.append(grid);
      const foot = el("div", "drd-calendar-footer");
      const today = button("drd-calendar-text", labels.today);
      today.addEventListener("click", () => pick(mode === "day" ? [...config.today] : [config.today[0], mode === "year" ? selected[1] : config.today[1], 1]));
      const dismiss = button("drd-calendar-text", labels.close); dismiss.addEventListener("click", () => close(true));
      foot.append(today, dismiss); popup.append(foot);
      position();
      if (focus) (popup.querySelector('[aria-pressed="true"]:not(:disabled)') || popup.querySelector(".drd-calendar-day:not(:disabled), .drd-calendar-choice") || year).focus();
    };
    const open = (focus = true) => {
      if (active?.trigger === trigger) return;
      close(); selected = getState(); [y, m] = selected; mode = getMode();
      active = {popup, trigger, native, wrapper}; popup.hidden = false;
      if (native) popup.showPopover();
      trigger.setAttribute("aria-expanded", "true"); render(focus);
    };
    trigger.addEventListener("click", () => {
      if (active?.trigger === trigger) close(true); else open();
    });
    popup.addEventListener("keydown", (event) => {
      if (!event.target.matches(".drd-calendar-day")) return;
      const delta = {ArrowLeft: fa ? 1 : -1, ArrowRight: fa ? -1 : 1, ArrowUp: -7, ArrowDown: 7}[event.key];
      if (delta === undefined) return;
      event.preventDefault();
      const day = Number(event.target.dataset.day) + delta;
      popup.querySelector(`[data-day="${day}"]:not(:disabled)`)?.focus();
    });
    return open;
  }
  function enhance(root = document) {
    root.querySelectorAll("[data-jalali]:not([data-calendar-bound])").forEach((input) => {
      input.dataset.calendarBound = "true";
      const wrapper = el("span", "drd-calendar-field");
      input.before(wrapper); wrapper.append(input);
      const trigger = button("drd-calendar-trigger", undefined, labels.open); trigger.append(icon()); wrapper.append(trigger);
      const open = bind(wrapper, trigger, () => parse(config, input.value) || [...config.today], (parts) => {
        input.value = dateText(parts); input.dispatchEvent(new Event("input", {bubbles:true})); input.dispatchEvent(new Event("change", {bubbles:true}));
      }, () => "day");
      input.addEventListener("click", () => open(false));
      input.addEventListener("keydown", (event) => {
        if (event.altKey && event.key === "ArrowDown") { event.preventDefault(); open(); }
      });
      input.addEventListener("input", (event) => { if (event.isTrusted && active?.trigger === trigger) close(); });
    });
    root.querySelectorAll("[data-calendar-period]:not([data-calendar-bound])").forEach((wrapper) => {
      const year = wrapper.querySelector('[name="year"]'); const month = wrapper.querySelector('[name="month"]');
      const fallback = wrapper.querySelector("[data-calendar-fallback]");
      if (!year || !month || !fallback) return;
      wrapper.dataset.calendarBound = "true";
      const scope = wrapper.closest("form")?.querySelector('[name="scope"]');
      const getMode = () => scope?.value === "year" || wrapper.dataset.mode === "year" ? "year" : "month";
      const getState = () => {
        const y = Number(normalize(year.value)); const m = Number(month.value);
        return valid(config, [y, m, 1], true) ? [y, m, 1] : [...config.today];
      };
      const trigger = button("drd-calendar-period-trigger", undefined, labels.period); const text = el("span"); trigger.append(icon(), text); wrapper.append(trigger);
      const refresh = () => {
        const [y, m] = getState(); text.textContent = getMode() === "year" ? String(y) : `${months[m - 1]} ${y}`;
        trigger.hidden = scope?.value === "all";
      };
      // Preserve the exact existing query parameter names; no new API or date conversion.
      const [y, m] = getState(); year.value = String(y); month.value = String(m);
      fallback.hidden = true; refresh();
      scope?.addEventListener("change", () => { close(); refresh(); });
      bind(wrapper, trigger, getState, (parts) => { year.value = String(parts[0]); month.value = String(parts[1]); refresh(); }, getMode);
    });
  }
  document.addEventListener("pointerdown", (event) => {
    if (active && !active.wrapper.contains(event.target)) close();
  }, true);
  document.addEventListener("keydown", (event) => {
    if (active && event.key === "Escape") { event.preventDefault(); event.stopImmediatePropagation(); close(true); }
  }, true);
  document.addEventListener("close", () => close(), true);
  // Reposition on scroll/resize; dialogs and popovers remain in the browser top layer.
  document.addEventListener("scroll", position, true); window.addEventListener("resize", position);
  window.drdEnhanceCalendar = enhance; enhance();
})();
