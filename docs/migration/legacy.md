# Legacy SQLite migration

Keep the original file offline and backed up. Use a fresh target initialized using the new migrations. Do not copy the old database over the new schema, and do not import the four monthly spreadsheets separately when their rows already exist in SQLite.

```powershell
$Python = ".\.venv\Scripts\python.exe"
$Source = "D:\Private\dev_db.sqlite3"
& $Python manage.py migrate
& $Python manage.py audit_legacy --source $Source
& $Python manage.py migrate_legacy --source $Source --dry-run
& $Python manage.py migrate_legacy --source $Source --apply --offline-confirmed
& $Python manage.py verify_legacy --source $Source
```

Before apply, stop all application writers and snapshot the destination using SQLite's backup API. The command rejects source/destination identity, unexpected legacy tables, conflicts and inconsistent period totals. Repeat apply before signing in to verify idempotence; real logins modify `last_login` and history, which correctly makes strict exact comparison fail afterward. For later migrations, prepare a new fresh destination rather than merging live data. The source is read-only. Source sessions and migration records are deliberately not transferred. Admin log content types and permissions are mapped by semantic identity.

Test in an isolated target before using real data. Audit and migration output contains counts, not private records. Keep results and backups out of Git. The supplied snapshot has 677 transactions, 25 categories, 67 login history records, 35 admin log entries and one account. Counts must be recomputed at actual cutover.
