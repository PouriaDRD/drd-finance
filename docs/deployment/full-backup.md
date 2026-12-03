# Offline complete encrypted backups

Existing `.drdbak` online database-only snapshots remain compatible and unchanged.
The additional `.drdfull` format includes the SQLite snapshot and bounded Media tree
in an authenticated Fernet envelope. It uses the same protected, rotatable keyring;
keys are never embedded in the bundle. Paths, entry counts, file sizes, portable names,
case collisions, symlinks, junctions, hard links and digests are validated. Maximum
SQLite data 64 MiB, total media 32 MiB, single media file 16 MiB, 256 entries.

The full mode requires all writers (including external bots and uploads) to be stopped.
A full restore requires identical schema/migrations and an explicit backup UUID. The
pre-restore emergency bundle is verified before publication. If the swap is interrupted,
readiness fails while the journal is present. Recover only the recorded emergency UUID.
No restore or privileged operation is exposed to HTTP. No plaintext data is sent to bots.

Development commands (run from project venv, application and other writers stopped):

```powershell
& .\.venv\Scripts\python.exe manage.py finance_full_backup create --offline-confirmed
& .\.venv\Scripts\python.exe manage.py finance_full_backup verify --id UUID
& .\.venv\Scripts\python.exe manage.py finance_full_backup restore --id UUID --confirm UUID --offline-confirmed
& .\.venv\Scripts\python.exe manage.py finance_full_backup recover --id EMERGENCY_UUID --confirm EMERGENCY_UUID --offline-confirmed
```

Production commands require the stable release manager, not a Django web request:

```bash
drd-finance-manager full-backup --confirm FULL_BACKUP
drd-finance-manager full-verify --backup-id UUID
drd-finance-manager full-restore --backup-id UUID --confirm FULL_RESTORE
drd-finance-manager full-recover --backup-id EMERGENCY_UUID --confirm FULL_RECOVER
drd-finance-manager database-recover --backup-id EMERGENCY_UUID --confirm DATABASE_RECOVER
```

The manager stops its own services and checks DB users; external writers must also be
stopped by the operator. Full backups are not silently included in scheduled DB-only
retention. The full catalog is capped at 90; separately review retention and preserve
emergency bundles and keyring before removing any file. The online DB-only admin path
still refuses nonempty Media. A cross-filesystem or schema-changing restore is refused.

On failure preserve the private journal, all backup files and keys. Never delete a journal
merely to make readiness green. If activation fails after a verified swap, leave the
site in maintenance and review the printed emergency UUID before any new operation.
