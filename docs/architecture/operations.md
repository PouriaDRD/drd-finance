# Operations architecture — I03-B RC2

The accepted finance domain is unchanged. The new app uses the same service engine from a superuser-only Admin center and `manage.py finance_ops`. No database migration or new finance tables. The operational store is intentionally outside financial SQLite so a restore cannot rewind job state.

## Jobs and authorization

- Fixed operations: backup, verify, restore request. Canonical UUIDs; at most 32 nonterminal jobs and 1000 retained records. Job IDs are idempotency keys. A separate local worker revalidates the requesting account's active superuser status. Requests cannot supply paths or commands.
- Admin uses native permissions, CSRF, POST, reauthentication and repeated backup ID for restore. Restore is never executed by the HTTP request or the scheduled worker. Local operator approval and a stopped-writer maintenance window are required. The CLI and Admin use the same engine.
- Cross-process `flock`/`msvcrt` fence is shared by queue, backup, restore, retention and deployment. An interrupted `running` record becomes `needs_review`; never replay destructive work. A durable restore/deployment journal blocks subsequent operations. Do not delete these files to bypass recovery.
- Jobs contain the requesting account UUID in mode-restricted private state; it is not shown in public response or operational logs. Logs use fixed events only.

## Encrypted snapshots

The `*.drdbak` file is a bounded authenticated Fernet envelope, not a ZIP: magic, key ID, authenticated manifest and exact SQLite snapshot. There is no archive path extraction. SQLite's backup API captures committed WAL data. After closing SQLite connections, flush the newly generated snapshot through a writable, non-truncating `r+b` descriptor before verification. A sync failure aborts backup publication; never suppress it or open the live source for writing. Verify actual database integrity, foreign keys, financial invariants, the I03-A trigger/index inventory, schema and migration hashes. Maximum SQLite snapshot 64 MiB, encrypted envelope 96 MiB. This size profile is intentional for the current personal-finance application; production memory/concurrency validation is mandatory.

The snapshot is **database-only**. Nonempty media is rejected rather than silently omitted. Neither `.env` nor keys are inside the archive; protect them independently. `finance_ops init-keys` creates a key only if no prior keys/backup catalog exist. `rotate-key --confirm ROTATE` keeps old keys. Store an independently encrypted, access-controlled off-host recovery copy of the keyring and configuration; losing keys makes archives unrecoverable. Do not send plaintext DB or key material to Telegram. Existing Assistant Bot raw DB/media backups are not automatically safe under this policy; integration must be changed to encrypted artifacts before enabling it.

`finance_ops backup`, `verify --id UUID`, `list`, `jobs`, `restore-request --id UUID`, `restore --id JOB_UUID --confirm BACKUP_UUID --offline-confirmed`, `cancel --id JOB_UUID`, `retain --keep 14 --confirm RETAIN`, `prune-jobs --confirm PRUNE`, `health`, `logs --source audit` are explicit operations. Production restore must use the operator manager, not direct HTTP or raw management command. Restore requires matching schema and migration digests, no active WAL/SHM/journal sidecars, a verified pre-restore safety snapshot, then atomic replacement and byte verification. A failure retains the journal and recovery artifact. Retention protects recent verified backups, pending job targets and restore recovery artifacts while retained job metadata exists. Windows ACL and crash-durability tests remain required; POSIX permissions are not a claim about NTFS ACLs.

## Logs and health

Admin and CLI share a bounded 512 KiB current-file tail, max 5000 lines, literal search, exact request ID, severity/time filters, pagination, and JSON sanitized export (500 rows). Only known event codes and timestamp/severity/correlation are retained; raw logger names, exception text and upstream messages are discarded. External log snapshots require an explicit operator `sync-logs`; systemd includes Gunicorn events. No raw Nginx/Gunicorn logs are exposed. The `healthz` and `livez` endpoints expose only liveness; `readyz` checks the local DB and finance guards and reports generic status. Full diagnostics include disk, memory, CPU, uptime, backup age, and last operator-collected service/TLS status.

## Acceptance boundaries

No real financial data import, schema-changing rollback, media backup, automated off-host Bot integration, or Production deployment in this candidate. The same-schema restore and synthetic drill must pass before any real restore. Full source QA, current advisory checks, Windows NTFS and Linux service/cert/load/reboot tests, and manual recovery rehearsal remain required. Do not infer safety from a Bandit pass alone.
