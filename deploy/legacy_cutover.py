"""Explicit fresh-target production cutover; never merge account identities implicitly."""

from __future__ import annotations

import json
import os
import secrets
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from apps.finance.legacy_release import offline_digest, snapshot_legacy
from apps.operations.backups import BackupStore, inspect_db, MAX_DB, sha, snapshot
from apps.operations.storage import (
    fence,
    private_dir,
    regular,
    require,
    safe,
    sync_directory,
    write_json,
)

EMPTY_QUERIES = (
    "SELECT 1 FROM accounts_usermodel LIMIT 1",
    "SELECT 1 FROM finance_categorymodel LIMIT 1",
    "SELECT 1 FROM finance_transactionmodel LIMIT 1",
    "SELECT 1 FROM login_histories LIMIT 1",
    "SELECT 1 FROM django_admin_log LIMIT 1",
    "SELECT 1 FROM auth_group LIMIT 1",
    "SELECT 1 FROM django_session LIMIT 1",
)


def require_empty(db):
    """Fixed identifiers only. No overwrite of a locally bootstrapped admin."""
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=5)) as conn:
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.execute("PRAGMA query_only=ON")
        for query in EMPTY_QUERIES:
            require(
                not conn.execute(query).fetchone(),
                "Destination is not fresh; identity collision must be resolved separately.",
            )


def cutover(manager, args):
    manager.approve(args.confirm, "LEGACY_CUTOVER")
    source = args.legacy_source
    require(
        source
        and source.is_absolute()
        and args.legacy_sha256
        and offline_digest(source) == args.legacy_sha256.lower(),
        "Explicit offline legacy source and verified SHA256 required.",
    )
    state = manager.get_state()
    release = manager.verify_release(state["active"])
    root = manager.ROOT
    with fence(root):
        manager.ensure_idle()
        require_empty(safe(root, "db.sqlite3"))
        with tempfile.TemporaryDirectory(prefix="legacy-cutover-", dir=root) as tmp:
            work = Path(tmp).resolve()
            original = work / "legacy.sqlite3"
            source_hash = snapshot_legacy(source, original)
            require(source_hash == args.legacy_sha256.lower(), "Legacy source hash mismatch.")
            target = private_dir(work / "target")
            isolated = {
                "DRD_DATA_ROOT": str(target),
                "DRD_SECRET_KEY": secrets.token_urlsafe(64),
                "DRD_STATIC_ROOT": str(target / "staticfiles"),
            }

            def manage(*command, isolated_root=True):
                result = manager.manage(
                    release,
                    state["domain"],
                    *map(str, command),
                    capture=True,
                    extra_env=isolated if isolated_root else None,
                    timeout=300,
                )
                return result.stdout

            manage("migrate", "--noinput")
            manage("audit_legacy", "--source", original)
            if args.legacy_xlsx:
                params = ["reconcile_legacy_excel", "--source", original]
                for path in args.legacy_xlsx:
                    params.extend(("--xlsx", path))
                print(manage(*params).decode().strip())
            manage("migrate_legacy", "--source", original, "--dry-run")
            require_empty(target / "db.sqlite3")
            manage("migrate_legacy", "--source", original, "--apply", "--offline-confirmed")
            manage("verify_legacy", "--source", original)
            repeat = json.loads(
                manage("migrate_legacy", "--source", original, "--apply", "--offline-confirmed")
            )
            require(repeat["domain_and_log_inserts"] == 0, "Legacy idempotency failed.")
            candidate = work / "candidate.sqlite3"
            schema = snapshot(target / "db.sqlite3", candidate)
            manager.nginx_config(state, maintenance=True)
            manager.stop_writers()
            db = safe(root, "db.sqlite3")
            with closing(sqlite3.connect(db.as_uri() + "?mode=rw", uri=True, timeout=5)) as conn:
                conn.execute("PRAGMA trusted_schema=OFF")
                require(
                    conn.execute("PRAGMA journal_mode=DELETE").fetchone()[0] == "delete",
                    "Cannot checkpoint stopped database.",
                )
            require_empty(db)
            require(inspect_db(db) == schema, "Destination schema mismatch.")
            store = BackupStore(root)
            recovery = store.create()
            store.verify(recovery["backup_id"])
            journal = safe(store.ops, "restore.json")
            write_json(
                journal,
                {
                    "scope": "legacy-cutover",
                    "status": "PREPARED",
                    "recovery_id": recovery["backup_id"],
                    "schema": schema,
                },
                replace=False,
            )
            print(
                json.dumps({"status": "CUTOVER_PREPARED", "recovery_id": recovery["backup_id"]}),
                flush=True,
            )
            candidate_hash = sha(regular(candidate, MAX_DB))
            for suffix in ("-wal", "-shm", "-journal"):
                require(
                    not safe(root, "db.sqlite3" + suffix).exists(),
                    "SQLite sidecar appeared; cutover blocked.",
                )
            # Same-filesystem, fully verified snapshot. On interruption the
            # authenticated pre-cutover backup and journal are retained.
            os.replace(candidate, db)
            sync_directory(root)
            require(sha(regular(db, MAX_DB)) == candidate_hash, "Cutover digest mismatch.")
            result = json.loads(manage("verify_legacy", "--source", original, isolated_root=False))
            require(
                result["status"] == "PASS" and result["financial_reconciliation"] == "exact",
                "Cutover reconciliation failed.",
            )
            require(source_hash == offline_digest(source), "Legacy source changed.")
            migrated = store.create()
            store.verify(migrated["backup_id"])
            journal.unlink()
            sync_directory(store.ops)
            print(
                json.dumps(
                    {
                        "status": "CUTOVER_VERIFIED",
                        "counts": result["counts"],
                        "backup_id": migrated["backup_id"],
                        "recovery_id": recovery["backup_id"],
                    }
                ),
                flush=True,
            )
            manager.finish_activation(state)
