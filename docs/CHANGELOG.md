# Changelog

## [1.0.3] — navigation and authentication candidate

- Explicit single-row RTL navigation grid; resilient to mixed-version cached CSS. Version shared assets and revalidate public HTML.
- Canonical login form target, validated navigation-only return URL, preserve private GET destination on invalid session, and safely restart a stale login token as a fresh GET. No CSRF or permission bypass.
- Preserve real service-worker navigation redirects. No migration or runtime dependency change.

## [1.0.2] — navigation and deployment compatibility hotfix

- Center public navigation with equal outer grid tracks, hide the header brand wordmark at mobile widths, preserve accessible branding, and use an independent sticky/fixed glass layer with a solid fallback.
- Keep native blur in Gecko with a stronger tint against compositor ghosting; calibrate screenshot capture independently and record any Firefox optical verification limitation explicitly.
- Version the changed stylesheet and fix Linux fuser invocation and stopped one-shot service handling for deployment. No schema or runtime dependency change.

## [1.0.1] — release candidate; publication pending

- P00: responsive money tables, unified presentation, PWA download guidance and dashboard launch, concise copy, transaction submit lock and bounded Windows filesystem retries.
- I01: trusted proxy IP and login metadata, registration default on, bounded TLS/bootstrap and installation recovery, operation contention handling and safer diagnostics.
- I02: unified interactive manager, guarded configuration and schedules, admin commands and release inventory.
- I03: bounded private service snapshots, one-shot status and stale presentation, backup catalog and restore selection, guarded pre-issued-domain switch/recovery, approved manager handoff and release evidence gates.
- I03 account-security follow-up: shared login activity table with recorded IP, device, operating system and browser; owner-scoped active session cards, guarded session termination and 24-hour protection for newer sessions. Existing signed sessions are registered conservatively by one additive authentication migration.
- No runtime dependency change. No external bot, offsite backup or separate Linux disaster recovery campaign.
- Source version is not a published release. Full candidate QA, review, explicit main/tag approval and target acceptance remain required.

## [1.0.0]

- Restore native Django admin light/dark/auto palette and isolate public typography and scrollbars. Preserve admin branding, permission boundaries and semantic financial states. Add a real-browser native palette comparison.

- Final presentation polish: neutral charcoal dark surfaces, expanded public landing with synthetic examples, animated native mobile More dismissal, and a tag-checked one-line bootstrap. No schema or runtime dependency change. Fresh QA is required for the modified tree.

- Unified Persian-first personal finance application, exact integer-toman transactions, Solar Hijri reporting, accessible responsive workspace and green brand identity.
- Secure authentication, owner-scoped financial workflows, bulk actions, CSV/XLSX transfer, private admin and diagnostics, encrypted backup and recovery tooling.
- Prior I03-C RC2.1 candidate: 271 Django tests, 18 real-browser tests and 52 installer gates passed. The stable-version source is subject to a fresh run of the same gates before publication.
- Real legacy-data reconciliation and standalone Linux rehearsal are not requested release prerequisites. Synthetic recovery and migration checks and actual deployment safety checks remain required.
- See [release acceptance](release/v1.0.0.md) for measured coverage, remaining limitations and production acceptance scope.

## Historical development milestones

The candidate entries below are retained for engineering history. Their historical pending gates are superseded by the current release acceptance record where applicable.

## [Unreleased] — I01 RC1 candidate

- Introduce modular Django architecture, email-based UUID accounts, session authentication and financial domain constraints.
- Add canonical reporting selector, owner-scoped services and offline SQLite migration commands.
- Add RTL foundation UI, SVG brand mark and Light/Dark/System theme tokens.
- Add repository documentation, private-file exclusions and baseline-aware development installer.

- Keep repository policy documents under `docs/`, remove the GitHub Actions workflow, configure local environment securely, and format foundation assets.

Full UI, import/export workflows, PWA/SEO and production deployment manager are planned, not complete.

## [Unreleased] — I01 admin and logging candidate

- Add DRD Shop-inspired native admin branding, status columns, signed amounts and efficient related queries. Preserve read-only domain permissions.
- Add safe request correlation, severity-separated logs, authentication events and post-commit finance events.
- Add admin and logging regression tests. Production logrotate and browser acceptance remain release gates.

## [Unreleased] — I02 RC2 security and web workflows

- Add typed central environment config, custom admin prefix, explicit admin provisioning, role constraints and multi-worker rate counters.
- Add development-only debug toolbar, CORS allowlist, secure headers, generic errors, private metadata and PWA offline policy.
- Add RTL transaction/category management, account profile, reporting, CSV/XLSX import/export and central formatting.
- Browser, actual migration and production stress acceptance remain mandatory.

## [Unreleased] — I02 UI and CSRF correction

- Restore same-origin referrer policy and add bounded CSRF diagnostics; retain strict token/origin checks.
- Redesign the public landing page and add a reusable SVG icon component and local Vazir FD typography.
- Restrict service worker navigation fallback to the public root; preserve native admin behavior.
- Add actual CSRF-enforced admin login and privacy regression tests.

## [Unreleased] — I02 UI parity

- Compact responsive sidebar, theme toggle, dashboard and shared dialogs.
- Independent English administration/diagnostics and central version display.
- Category-driven direction preview; secure import preview proof; month/year/all CSV and XLSX export.

## [Unreleased] — I02 UI polish

- Backdrop dismissal, private-only sidebar, admin access gate, compact controls, unified import/export and public/private guide.

### I02-D — Authentication and navigation polish

- Redesigned authentication and logout dialog; compact public header and shared theme scrollbars.

### I02-E — Account management and offline shell

- Superuser-only account creation, edits, password changes and confirmed account deletion; themed offline shell; Persian registration labels.

### I02-F — Shared calendar

- Central day/month/year picker, theme-aware calendar popovers, English admin date filters and concise date labels; storage and transfer contracts unchanged.

### I02-G — Exact monetary inputs

- Live grouped amounts, strict integer validation, shared formatting, exact spreadsheet transfer and read-only monetary audit.

### I03-A — Security and performance candidate

- Restricted spreadsheet validation, read-only preview, hardened exports, Argon2, Django security update, SQLite integrity triggers and reproducible security/query gates.

### I03-B — Operations and infrastructure candidate

- Add shared operations queue, encrypted database backup/verification, explicit offline same-schema restore, protected retention and key rotation.
- RC2: flush the private SQLite snapshot through a writable non-truncating descriptor on Windows/POSIX; keep durability errors fatal and add regression coverage.
- Add superuser-only Admin operations center, sanitized logs, readiness and system diagnostics.
- Add guarded Linux manager, scoped Nginx/systemd/logrotate and scheduled worker/backup. Full Linux deployment, browser, concurrent load, schema-changing rollback and actual data migration remain release gates.

### I03-B.1 — Admin and workspace UX / regression expansion

- Redesign the permission-aware admin index, Operations center, private account and data transfer views. Humanize disk and backup sizes without changing raw metrics.
- Keep native file selection, owner-bound preview and explicit final apply; add accessible Persian drag/drop validation.
- Add cross-domain regression tests, an explicit real-browser suite and measured branch coverage. No runtime dependency or migration change. See [UI acceptance](architecture/ui-acceptance.md).

### I03-B.1 RC2 — Bulk finance and native admin index

- Restore native admin index with a restricted Operations group. Separate account identity lines.
- Add confirmed bulk hide, activate and delete actions; preserve uncategorized transactions and exact financial amounts.
- Add selectable tables and progressive file preview without reselecting a file. Expand regression and browser coverage. No schema or runtime dependency change.

### I03-B.1 RC3 — Reporting clarity and per-app QA

- Replace financial meters with integer-scaled, accessible grouped columns and exact report tables.
- Separate transfer modes into exclusive, deep-linkable tabs; retain explicit preview and apply.
- Improve login activity presentation and add dedicated authentication/dashboard tests. No schema or runtime dependency change.

### I03-B.1 RC4 — Compact transfer and final presentation polish

- Keep native admin groups and permissions; display Users, Login Histories, Categories and Transactions in the index/sidebar. Operations is available in both native navigation surfaces for active superusers.
- Show Tehran's current Solar Hijri date and independent current-month totals; reuse the current-year aggregate on the default dashboard.
- Separate category income and expense rankings with exact amounts, transaction counts and rounded, direction-specific shares. Preserve overflow fallback and owner isolation.
- Redesign the transaction table and destructive confirmation; cancel closes the modal, successful deletion returns to the transaction's reporting month.
- Keep the selected file in memory during a successful preview, show replacement and explicit apply above a scrollable sample, omit redundant apply for an all-duplicate file. Keep native no-JavaScript fallback and existing server proof.
- Add 18 Django and 3 real-browser regressions. No schema or runtime dependency change.

### I03-C — Final release candidate

- Compact transaction ledger with horizontal accessible actions, explicit direction, mobile reflow and retained selection, pagination and confirmation contracts.
- Add bounded private legacy snapshot, UUID/owner/date/amount workbook crosscheck, isolated migration + encrypted restore rehearsal and explicit fresh-target cutover.
- Add encrypted offline full database/media bundles, emergency backup and journal-backed recovery; retain the existing DB-only backup format.
- Add reachable-history inventory/secret candidate scan and Linux two-worker HTTP workload; retain all prior security, test, coverage and performance gates.
- Stable version, real legacy reconciliation, external bot integration and production activation remain subject to explicit release acceptance.

### I03-C RC2

- Fix history scanner newline false positives without excluding files or weakening private-path checks.
- Align the green and navy brand palette, add mobile bottom navigation and accessible More dialog, animate the desktop sidebar, and keep sign-out POST/CSRF protected.
- Redesign the public landing and improve route-specific metadata, scrollable table regions, and shared pagination. Add ten Django and three browser regressions.

### I03-C RC2.1

- Fix sidebar browser QA under strict CSP without weakening CSP or skipping assertions.
- Make actual legacy-data reconciliation and standalone Linux rehearsal optional per operator decision; preserve synthetic migration, restore drills and existing production activation safety checks.

## v1.0.1 — P00 presentation candidate

- Display monetary table cells as exact grouped signed numbers; put toman units in column headings. Keep the units in non-table summaries and confirmation details.
- Preserve native table structure on mobile with independently scrollable ledger, report and recent-transaction regions. Remove redundant ledger direction labels.
- Add centered, active public navigation, translucent sticky headers, refreshed landing and footer, and a public device-specific PWA installation guide.
- Launch installed PWA from the protected dashboard, preserve manifest identity and the private-data-safe network-only navigation contract. No financial schema or production configuration changes.
- Prevent repeated transaction-create submissions in the modal and full-page form; display pending feedback, restore controls on validation errors and retain the unknown-outcome safety guard. No server-side idempotency or schema change.
- Fix mobile public navigation row height and sticky glass containment; increase header opacity and blur, simplify active navigation styling, and streamline public/workspace copy with a change report.
- P00 RC3: bound Windows access/sharing/lock retries for atomic operations storage and database/media swaps; retain verified emergency backups and recovery journals on permanent failure. Add targeted synthetic regression tests.

### v1.0.1 development — I02

- Numbered operator menus, managed service and timer status, resource summaries, release inventory and cleanup preview.
- Typed registration, administrator path, rate limits, scheduled local retention, and recovery-aware environment editing.
- Managed daily backup schedule override, administrator metadata and interactive password changes.
- Proposed-domain collision preflight only; live domain replacement remains separately gated.
