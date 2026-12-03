# Finance web workflows

Django Forms validate inputs. Domain services own mutations. The repository and period selector enforce owner scoping. The account model retains the original UUID, email, roles, status, referral and password hash fields; new constraints mirror the relevant DRD Shop invariants. Admin financial inspection remains read-only in this candidate.

Transaction dates are Gregorian in storage and Solar Hijri at the interface. Persian/Arabic digits normalize to ASCII; amounts are signed integer tomans, never floats. The date selector uses server-derived leap years and the server validates every submitted date.

The import workflow accepts the canonical CSV/XLSX export and the recognized historical Persian header format. The preview rolls back all writes. Apply requires a new upload and explicit operation; UUID conflicts reject the entire batch. Legacy workbook import is a recovery convenience, not a byte-identical migration: timestamps and account/category metadata are preserved only by the offline SQLite migration. Prefer that migration for actual cutover. Export cells are protected against spreadsheet formulas; large Excel integers become text to preserve precision.

Core UI is server-rendered, RTL and uses local theme tokens. PWA caches only its static offline message. Browser and accessibility acceptance remain required before release.
