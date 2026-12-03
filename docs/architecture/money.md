# Integer toman contract

All money editing uses `data-money` and the shared `money.js` enhancer, including
modal content. Input is formatted as ASCII digits with comma grouping without
floating-point conversion. Persian and Arabic-Indic digits are normalized. Bad
paste, decimals, signs, exponential notation and out-of-range edits are rejected
rather than silently altered. The positive form amount is signed by the category.

`apps.core.money` owns parsing, integer validation, maximum magnitude and grouping.
`formatting` re-exports the existing helpers and preserves Persian display on the
public UI. The admin remains English/LTR. Forms and CSV/XLSX imports validate before
writing; model saves reject non-integer values before Django can coerce them.
CSV uses ungrouped signed integer values for interoperability; XLSX uses numeric
cells with thousands formatting, and amounts of 16 or more digits are exported as
exact text. Large numeric XLSX cells are rejected on import (use exact text instead).

SQLite may overflow integer SUM even when every individual amount is valid. Reports
fall back to exact Python integer accumulation only for that SQLite error. Legacy
migration verifies integer storage and exact totals. `manage.py audit_money` is a
read-only, count-only SQLite audit; it never prints individual financial values.
No database schema or existing financial record is changed by this correction.
Raw SQL and bulk operations bypass model save validation; use domain services for
writes. Database-level strengthening remains part of production hardening.
