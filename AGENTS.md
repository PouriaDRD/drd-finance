# DRD Finance — engineering contract

## Scope and baseline
- One Django repository. No React, Next.js, npm runtime or frontend build pipeline.
- Work on `dev`; never push `main`, tag or deploy without explicit acceptance.
- Read current HEAD, diff, existing tests and relevant documentation before edits.
- v1.0.1 is a candidate until exact-source QA, explicit release approval and target acceptance. Do not claim a test passed unless executed.

## Architecture
- Keep views thin; use Django Forms for input, services for writes, selectors/repositories for reads.
- Preserve user scoping at every query and mutation. Do not trust an ID from a request as authorization.
- Maintain clear app boundaries, explicit imports, typed public service contracts and useful docstrings.
- Use comments to explain invariants, tradeoffs and security decisions, not obvious syntax.
- Prefer simple functions over unnecessary abstractions. Avoid duplicated business logic.
- Keep user-visible strings Persian and code identifiers English. Local CSS tokens and SVG icons; no external runtime asset dependencies.

## Financial invariants
- Integer toman only; never use float or silently convert rial/toman.
- Income positive, expense negative; zero invalid. Reports return positive expense and signed net balance.
- Gregorian date is authoritative; derive Solar Hijri year/month dynamically in Asia/Tehran.
- Category and transaction owners must match; never silently reclassify historical transactions.
- Use atomic writes. Do not bypass validation through bulk update, raw SQL or admin actions except the audited migration path.
- Preserve UUIDs, timestamps, password hashes, historical descriptions and permissions when migrating.
- A source DB must remain read-only; dry run first, then verified backup, then offline apply and verification.

## Security and privacy
- Never commit actual DBs, Excel/CSV statements, `.env`, secrets, logs or backups.
- No private user details in fixtures, screenshots, logs, SEO, error messages or telemetry.
- Session auth and CSRF required; validate redirects. Registration is enabled by default; an explicit operator override is preserved.
- No caching of authenticated content; future PWA may cache only explicitly allowlisted public static assets and offline shell.
- Protect production configuration, credentials, data directory and backups; rotate legacy secrets.
- Static source assets are tracked; runtime collected static, media and database are not.

## Deployment contract
- Target `white-raven`, user `pouria`, root `/home/pouria/drd-finance` (verify at runtime).
- Stable SQLite DB `db.sqlite3` and `media/` for Django Assistant Bot; `.env`, backups and collected static stay under the root.
- Nginx/Systemd operations must be scoped to DRD Finance. Use immutable staged releases, locks, backup and rollback. Never stop unrelated services.

## Repository conventions
- No GitHub Actions workflows or `.github/workflows/` directory; execute quality gates locally and in installers.
- Keep `README.md` and `AGENTS.md` at root; keep `CHANGELOG.md`, `SECURITY.md` and `CONTRIBUTING.md` inside `docs/`.
- Use UTF-8, consistent indentation and readable source; Python uses four spaces and Ruff. Django templates, CSS, JS and SVG use two-space indentation and no compressed authoring styles.
- Keep installer ZIP files on the developer's Windows Desktop. Artifacts and sensitive runtime files remain outside Git.
- Generate local `.env` with a unique secret; never copy legacy secrets or expose environment values in logs. Keep `.env.example` documented and non-sensitive.

## Definition of done
- Add or update tests, migrations, docs and changelog for behavioral changes.
- Run system checks, migration drift check, unit/integration tests, Ruff and relevant browser tests.
- Do not skip required gates or report synthetic tests as production validation.
- Exclude private information from reports. Report remaining blockers explicitly.

## Admin and operational logging

- Preserve Django admin permissions and use shared escaped status helpers. Do not bypass finance services through admin writes.
- Log only allowlisted operational events. Never include request payloads, private URLs, financial values, passwords, user identifiers or arbitrary exception messages.
- Generate correlation IDs on the server. Financial success events must be emitted after commit.
- Local rotation is single-process; production must use watched files with installer-managed logrotate.

## I02 security and presentation contract

- Configuration comes from the typed AppConfig; no direct environment reads in domain code. Admin URL defaults to admin; credentials are never defaulted.
- Preserve role/status and UUID semantics. Authorization remains user-scoped and Django permissions apply to admin roles.
- Centralize Persian dates, digit normalization and exact integer toman formatting; no floats or duplicate conversion logic.
- Do not cache private content in the PWA or publish private metadata. Rate limits and CSRF remain mandatory.
- Never enable debug toolbar in production. Keep imports atomic and reject UUID conflicts.
- No workflow, no Node runtime, no private artifacts in Git; run Ruff after the final Python edit.

## Presentation and CSRF contract

- Use self-hosted Vazir FD and the shared SVG sprite; preserve readable RTL layout and native admin controls.
- Keep same-origin referrer policy with CSRF enabled. Never allow null origins or disable CSRF to fix login.
- Do not expose raw CSRF reasons or credentials. Verify browser form submission and private PWA boundaries.

## UI parity contract

- Keep admin and debug tooling English/LTR, user surfaces Persian/RTL. Use native accessible dialogs with full-page fallback. Use the existing owner-scoped transaction services; direction comes only from category. Bind import approval to previewed bytes and user. Display the package metadata version.

## Workspace polish contract

- Keep public pages independent of the private sidebar. Authorize admin paths before rendering; use public login for staff. Keep one transfer UI and accessible compact native controls.

## Operations contract

- Admin and CLI share the allowlisted engine, with a persistent job journal outside financial SQLite.
- Backups are authenticated encrypted snapshots, no key material inside archives. Restore is offline and explicit; no privileged process calls in HTTP views.
- Preserve the exact I03-A financial triggers. Any incompatible schema change requires an explicit data-recovery plan.
- OS manager runs as the approved SSH user. Only fixed Finance-owned units/site are changed through explicit sudo. Do not deploy development candidates.

## v1.0.1 I02 operator contract

- Interactive actions delegate to the existing guarded CLI. Never execute arbitrary shell input or print private environment values.
- Configuration mutations must be allowlisted, validated, fenced and recorded in a private recovery journal. Preserve operator overrides and stop on ambiguity.
- A new domain must not replace the current production site without a separately reviewed, verified cutover.

## v1.0.1 I03 acceptance

- Keep private snapshots bounded and allowlisted; no privileged subprocesses from HTTP.
- Require independent approval and an already issued certificate for a domain switch; preserve the prior certificate, configuration journal and all data.
- Prepare the approved manager from a separate verified stable-tag checkout before update. Never execute a stale in-memory manager across release changes.
- Report coverage and benchmark evidence honestly. Do not treat local fixture tests as real systemd or TLS acceptance.

## Account session security contract

- The database session registry is authoritative for authenticated requests. Reject missing or revoked bindings; never expose or accept raw session keys or authentication fingerprints in user-facing routes.
- Terminate another session only through an owner-scoped, CSRF-protected POST and a transactional server-side age check. An older session can terminate a newer one immediately; otherwise the actor must have existed for at least 24 hours. Self logout and Django password invalidation remain independent.
- Existing signed sessions have no reliable creation date; migration assigns a conservative age anchor without rewriting cookies or inventing historic metadata.
- Require fresh schema-change backup and exact-source QA before publication. One additional indexed registry read per authenticated request is an explicit performance budget.
