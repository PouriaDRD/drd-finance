# I03-B.1 — administration, workspace detail and regression expansion

This package is a source-only follow-up to the accepted I03-B RC2 commit. It does not change finance models, import validation, restore authorization, migrations, production services or runtime dependencies.

## UX contracts

- Administration index uses Django's permission-filtered `app_list`, retains add/view/change URLs and the current administrator's recent activity. Operations is a distinct section and only shown to an active superuser; the direct route keeps its existing authorization. Section navigation is ordinary links, not script-dependent tabs.
- Operations center uses native English/LTR admin theme variables. Disk free/total and encrypted archive sizes use decimal SI B/kB/MB/GB/TB/PB/EB (1 GB = 1,000,000,000 bytes); the exact raw byte count is available in the tooltip. Metrics/CLI JSON remain integers. A missing value is not a zero.
- Account and transfer remain Persian/RTL and use the same light/dark tokens and existing local font. Account history is owner-scoped and paginated; the password link still supports the existing modal and full-page fallback.
- Transfer keeps the original native file input and real multipart form. Client-side checks are advisory; the server remains the security boundary. Drag/drop rejects multiple, empty, unsupported and oversized files, clears stale selections, and renders names as text. No automatic upload or replay. Preview and final apply remain separate, owner/hash/type-bound, limited to 15 minutes. The calendar/export endpoints and server validation are unchanged.

## Automated acceptance

| Area | Evidence |
| --- | --- |
| Authentication / session / roles / admin permissions | Existing 118 tests + release contract and real-browser login |
| Private route access, method restrictions, no-store/noindex, CSRF | Cross-domain endpoint matrix, existing security tests |
| Profile history, escape, pagination, password change | Release contract + browser modal and JS-disabled fallback |
| Financial category/transaction ownership, delete, report totals, exact amount | Release contract + existing domain/money/calendar suite |
| CSV/XLSX import/export, proof, expiry, tamper, duplicate, injection, size | Existing spreadsheet/secure transfer tests + HTTP workflow tests and browser preview/apply |
| Operations, permissions, backup/restore, key rotation, WAL, crash safety | Existing engine/admin tests, synthetic real-schema restore drill, additional UI/permission tests |
| PWA, SEO, locale, accessibility | Existing tests, additional route matrix and browser responsive/theme checks |
| Infrastructure, migration, dependency security, performance | Existing source audit, migration and restore drills, production-settings checks, dependency audit, benchmark |

New Django tests are in `apps/core/tests/test_release_contract.py`. Real browser tests are in `apps/core/tests/browser_workspace.py`; the explicit label keeps Playwright out of normal Django test discovery and production. QA-only pins are in `requirements/ui-qa.txt`; no browser runtime dependency is introduced. Coverage runs with branch measurement and writes a JSON report, but measured coverage is not equivalent to exhaustive correctness. Do not label unexecuted scenarios PASS. All tests must use an isolated source export and synthetic data; never point them at production or an operator's database. Browser QA uses an installed Chrome/Chromium executable and an isolated browser context.

## Remaining final release gates

Full Linux service deployment, real Nginx/TLS/systemd checks, load/concurrency and crash/reboot recovery, real legacy reconciliation, media recovery, assistant-bot integration, and final stable release approval remain I03-C gates. This UI package does not resolve earlier I03-B operational limitations. No claim of 100% branch or end-to-end coverage is made. Existing synthetic QA warnings and performance timings remain subject to review.

## RC2 amendments

Restore the native Django dashboard index and add a single ordinary Operations module. Active superusers alone may perform explicit, confirmed, capped finance bulk actions; details remain read-only. User-panel actions are owner-scoped. Category deletion uses the existing SET_NULL relationship, preserving transaction identifiers, signed amounts, dates and reporting totals. Existing uncategorized transactions may be edited without reclassification. Preview uses progressive enhancement to preserve the same file in memory; explicit apply still sends the same bytes and existing 15-minute server proof. The previous native re-selection fallback remains available without JavaScript. No local schema change or automatic financial mutation is introduced by this installer. See [test coverage matrix](test-coverage-matrix.md) for the updated per-app inventory.
