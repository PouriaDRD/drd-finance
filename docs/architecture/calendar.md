# Shared calendar

The date picker uses server-generated month geometry from `jdatetime`, not browser Gregorian month arithmetic. Saturday is the first day of the week. The server date is calculated in the configured local timezone. The transaction domain still accepts dates from 1400/01/01 through today, rejects invalid and future dates, and stores the original Gregorian `DateField` with derived reporting periods.

The shared client component provides a compact day grid, month navigation, year selection, today and dismissal controls. It supports light/dark themes, keyboard focus, dynamically loaded transaction dialogs, and native top-layer popovers with an in-flow fallback. Day input remains editable and works without JavaScript. Reporting and transfer controls select months or years rather than requiring arbitrary days; existing `year` and `month` query parameters are unchanged. Admin uses English labels and LTR while presenting the same calendar. Admin date filters select a single date. Financial models remain read-only in admin.

UI labels use Date / تاریخ. Legacy import headers, exported machine-readable columns (`date`, `persian_date`), storage schema and technical documentation retain explicit calendar terminology where needed for compatibility. No external CDN, frontend dependency, database migration or live data write is required.
