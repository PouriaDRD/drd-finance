# Changelog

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
