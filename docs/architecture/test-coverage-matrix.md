# QA map — I03-B.1 RC3

Tests live beside the app they exercise. No root-level `tests/` directory is required. Existing cross-app suites remain where previously accepted; new direct tests close missing Authentication and Dashboard directories.

| Area | Primary executable suites / gates |
| --- | --- |
| Accounts and privileges | `apps/accounts/tests/` — account management, role enforcement, authentication, admin protection |
| Authentication | `apps/authentication/tests/test_authentication_workflows.py` — normalization, credentials, blocked account, session rotation, redirect safety, CSRF, logout, registration, history and browser labels |
| Dashboard | `apps/dashboard/tests/test_dashboard.py` — owner-scoped aggregates, year selection, empty state, recent records and login activity, cache and access |
| Finance | `apps/finance/tests/` — exact money, domain, web workflows, secure transfers, bulk operations, reporting geometry and mode selection |
| Core/security | `apps/core/tests/` — calendar, config, logging, rate limits, spreadsheet validation, admin/UI, privacy, PWA, release contracts |
| Operations | `apps/operations/tests/` — permissions, backup/restore, key rotation, WAL, job engine, locking, path and log security |
| Browser | `apps/core/tests/browser_workspace.py` — explicit Chrome/Playwright suite, UI navigation, import/preview/apply, bulk, responsive, themes, tab history and native fallback |
| Recovery | `scripts/test_operations.py`, `scripts/test_migration.py` — synthetic restore and legacy migration |
| Runtime QA | Installer — isolated migration, production config/backup, static collection, Ruff, dependency audit, Bandit, before/after repeated benchmarks |

## Run

With the project environment and synthetic testing settings, `python manage.py test --settings=config.settings.testing --noinput -v 2` discovers all standard per-app tests. The installer uses a separate environment for Coverage and Playwright and runs the browser suite explicitly. Expected RC3 inventory: 218 Django and 11 browser test methods. Coverage includes line and branch metrics and per-file missing lines/branches; no tests are skipped to pass the count gate.

Coverage is evidence, not proof of correctness. A successful local candidate is not Production acceptance. Remaining I03-C gates include real Linux concurrency, bounded resource/load tests, interrupted operations/recovery, media restore, real legacy reconciliation, manual review of all untested lines/branches, browser/device cross-checks, and deployment/rollback drills. Never report 100% coverage without the actual report and never test destructive flows against the real finance database.

## RC4 additions

- Dashboard: independent current-month/lifetime scope, historical chart independence, local date, empty month.
- Finance: split same-name categories by direction, uncategorized groups, exact overflow fallback, empty data, safe deletion and return period, bounded preview, duplicate-only preview, owner-scoped table actions.
- Core: native admin names and sidebar links, staff permission boundary, unknown label fallback.
- Browser: delete cancel/final confirmation, compact preview with retained File and replacement invalidation, RTL profile alignment and current-month mobile layout.

Expected exact inventories: 236 normal Django tests and 14 explicit browser tests. Existing security, restore, migration, production and benchmark gates remain mandatory. Real coverage totals must be reviewed from `coverage_by_app.json`, `coverage.json` and `coverage_report.log`; no claim of complete coverage is implied by count alone.

### I03-C release candidate

Expected inventory: 271 Django tests and 18 explicit real-browser tests. New coverage: compact ledger, offline source snapshot, workbook reconciliation, full media encryption/restore, interruption recovery, reachable Git history. Linux two-worker HTTP load and actual legacy reconciliation are optional tools, not prerequisites for this release. Synthetic migration and recovery QA remain mandatory. RC2 additionally covers same-line history scanning, mobile navigation, green theme, pagination, logout and landing metadata. RC2.1 uses CSP-compatible locator assertions plus measured sidebar geometry. Coverage gaps remain visible; test count is not a guarantee of complete coverage.
