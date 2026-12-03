# Production deployment contract (I03 planned)

Target: `white-raven`, `pouria`, `/home/pouria/drd-finance/`. Verify hostname and actual home directory on-server. No deployment occurs in I01.

```text
/home/pouria/drd-finance/
  source/             # git checkout
  releases/           # immutable staged versions
  current             # active release symlink
  db.sqlite3          # persistent DB for Assistant Bot
  media/              # persistent media
  staticfiles/        # collected static (rebuildable)
  backups/ logs/ secrets/ .operations/
  .env .deploy-state
```

Set `DRD_DATA_ROOT` externally to the root and `DJANGO_SETTINGS_MODULE=config.settings.production`. Nginx/Systemd/TLS files necessarily live in system directories. Only SQLite and media are supported by the current Assistant Bot backup interface. Store separate protected configuration backups; don't send secrets over Telegram. Stage collected static assets and publish consistently with releases in I03. Take verified SQLite backups before migrations and support rollback of both schema and code. I03 must verify filesystem permissions, bot access, TLS, Nginx isolation, backup/restore and real readiness. No production service is installed by I01.

## I03-B candidate implementation

The manager uses a per-release collected-static directory and a stable `staticfiles` symlink. A root-owned, public-only static mirror under `/var/www/drd-finance/<commit>/staticfiles/` keeps Nginx outside private home data. The official domain is still unspecified. See [manager guide](manager.md) for restrictions and release gates.
