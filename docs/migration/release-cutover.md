# Private migration and cutover

The legacy SQLite database is authoritative. Excel is only a comparison source. Never
reimport it into an already populated account to simulate full migration; the UUID,
identity, hashes and history must be verified by the legacy reconciliation engine.

Stop all legacy writers and checkpoint any WAL before using an offline copy. A linked
file, nonempty WAL/SHM/journal sidecar, source larger than 64 MiB or changed source hash
is refused. Store actual inputs outside the Git repository; never share credentials,
raw database, backups, logs or workbook contents in the development package.

On Windows, with the candidate installed, execute a **temporary-target rehearsal**:

```powershell
& .\.venv\Scripts\python.exe scripts/rehearse_legacy_release.py --source 'D:\Private\dev_db.sqlite3' --offline-confirmed
```

Add one `--xlsx 'D:\Private\month.xlsx'` for each nonoverlapping legacy XLSX export.
The workbook parser uses the existing restricted XLSX decoder. The comparison checks
UUID, owner, dates, period, direction, exact amount, category and description; redundant
absolute amount and numeric period columns are checked when provided. Creation timestamps,
password hashes, UUIDs and mapped permissions are reconciled by the database migration,
not by the spreadsheet comparison. Missing Excel rows are reported as database-only.

The rehearsal creates a fresh temporary schema, verifies an encrypted empty backup,
performs a rollback-only dry run, applies and verifies all records, repeats apply to
prove zero additional inserts, restores the migrated snapshot, and exercises the full
bundle media path with synthetic media. The original source SHA is rechecked. The report
contains counts and hashes only; the temporary destination is removed. No actual cutover.

After stable release approval and initial production deployment to a fresh empty schema,
use the managed CLI with an explicitly approved source SHA and an offline source file:

```bash
drd-finance-manager legacy-cutover --legacy-source /home/pouria/private/dev_db.sqlite3 --legacy-sha256 APPROVED_SHA256 --confirm LEGACY_CUTOVER
```

Optional `--legacy-xlsx` may be repeated. The manager stages and verifies an isolated
migration first; then places the managed site in maintenance, stops the managed writers,
checks that the destination is still fresh, validates schema equality, creates and verifies
an encrypted emergency snapshot and replaces the DB with the migrated snapshot. The final
verification is exact. A pending journal blocks readiness and further operations; do not
retry blindly. To explicitly restore the emergency DB, use the recorded UUID and
`database-recover --backup-id UUID --confirm DATABASE_RECOVER` after operator review.

Existing accounts, transactions, categories or sessions cause refusal, even if an email
matches. No automated identity remapping, deletion, or merge is permitted. In particular,
this must not be used on the populated development database. The legacy file, actual
current data, domain and production host have not been accessed by the package author.
