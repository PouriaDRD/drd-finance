"""Run exact migration, repeat apply and encrypted restore on a fresh isolated target.

Never accept a runtime destination. No raw database is exported to Git or report.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from apps.finance.legacy_release import offline_digest, snapshot_legacy  # noqa: E402
from apps.operations.backups import BackupStore, inspect_db  # noqa: E402
from apps.operations.storage import fence, private_dir  # noqa: E402
from apps.operations.full_backup import FullBackupStore  # noqa: E402


def env_for(root):
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(("DRD_", "PYTHON", "PIP_", "GIT_"))
        and k.upper() not in {"DJANGO_SETTINGS_MODULE", "DJANGO_ALLOW_ASYNC_UNSAFE"}
    }
    env.update(
        DRD_DATA_ROOT=str(root),
        DRD_SECRET_KEY=secrets.token_urlsafe(64),
        DRD_ALLOWED_HOSTS="localhost,127.0.0.1,testserver",
        DRD_PUBLIC_ORIGIN="http://127.0.0.1:8000",
        DRD_DEBUG_TOOLBAR="0",
        DRD_TRUST_PROXY="0",
        DRD_ALLOW_REGISTRATION="0",
        DJANGO_SETTINGS_MODULE="config.settings.development",
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONUTF8="1",
    )
    return env


def run(root, *args, json_result=False):
    result = subprocess.run(
        [sys.executable, "manage.py", *map(str, args)],
        cwd=ROOT,
        env=env_for(root),
        capture_output=True,
        timeout=240,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(
            f"Isolated migration command failed: {args[0]} (exit {result.returncode})."
        )
    if json_result:
        return json.loads(result.stdout)


def rehearsal(source, spreadsheets):
    # The raw source and destination remain in a private temporary directory.
    with tempfile.TemporaryDirectory(prefix="drd-release-rehearsal-") as temp:
        work = Path(temp).resolve()
        target = private_dir(work / "target")
        legacy = work / "legacy.sqlite3"
        source_hash = snapshot_legacy(source, legacy)
        run(target, "migrate", "--noinput")
        audit = run(target, "audit_legacy", "--source", legacy, json_result=True)
        crosscheck = None
        if spreadsheets:
            args = ["reconcile_legacy_excel", "--source", legacy]
            for path in spreadsheets:
                args.extend(("--xlsx", path))
            crosscheck = run(target, *args, json_result=True)
        db = target / "db.sqlite3"
        with fence(target):
            store = BackupStore(target)
            store.rotate(initial=True)
            empty = store.create()
            store.verify(empty["backup_id"])
        run(target, "migrate_legacy", "--source", legacy, "--dry-run", json_result=True)
        with closing(sqlite3.connect(db)) as conn:
            if any(
                conn.execute(sql).fetchone()[0]
                for sql in (
                    "SELECT count(*) FROM accounts_usermodel",
                    "SELECT count(*) FROM finance_transactionmodel",
                )
            ):
                raise RuntimeError("Dry run wrote domain rows.")
        result = run(
            target,
            "migrate_legacy",
            "--source",
            legacy,
            "--apply",
            "--offline-confirmed",
            json_result=True,
        )
        verified = run(target, "verify_legacy", "--source", legacy, json_result=True)
        repeat = run(
            target,
            "migrate_legacy",
            "--source",
            legacy,
            "--apply",
            "--offline-confirmed",
            json_result=True,
        )
        if repeat["domain_and_log_inserts"] != 0:
            raise RuntimeError("Repeated migration was not idempotent.")
        with fence(target):
            migrated = store.create()
            store.verify(migrated["backup_id"])
            store.restore(
                empty["backup_id"], offline_confirmed=True, confirmation=empty["backup_id"]
            )
            store.restore(
                migrated["backup_id"], offline_confirmed=True, confirmation=migrated["backup_id"]
            )
            inspect_db(db)
        restored = run(target, "verify_legacy", "--source", legacy, json_result=True)
        media = private_dir(target / "media")
        fixture = media / "synthetic-media.txt"
        fixture.write_bytes(b"synthetic-release-media")
        with fence(target):
            full = FullBackupStore(target)
            complete = full.create_full(offline_confirmed=True)
            fixture.write_bytes(b"changed")
            full.restore_full(
                complete["backup_id"], offline_confirmed=True, confirmation=complete["backup_id"]
            )
            if fixture.read_bytes() != b"synthetic-release-media":
                raise RuntimeError("Full media restore mismatch.")
        run(target, "verify_legacy", "--source", legacy, json_result=True)
        if source_hash != offline_digest(source):
            raise RuntimeError("Original legacy source changed.")
        if not all(
            row["status"] == "PASS" and row["financial_reconciliation"] == "exact"
            for row in (result, verified, repeat, restored)
        ):
            raise RuntimeError("Reconciliation did not pass.")
        return {
            "status": "PASS",
            "source_sha256": source_hash,
            "counts": audit,
            "excel": crosscheck,
            "repeat_inserts": 0,
            "restore_verified": True,
            "full_restore_verified": True,
            "sessions_migrated": 0,
            "destination": "temporary_only",
            "source_unchanged": True,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--source", type=Path)
    group.add_argument("--synthetic", action="store_true")
    parser.add_argument("--xlsx", action="append", type=Path, default=[])
    parser.add_argument("--offline-confirmed", action="store_true", required=True)
    args = parser.parse_args()
    try:
        if args.synthetic:
            if args.xlsx:
                raise RuntimeError("Synthetic rehearsal does not accept private workbooks.")
            with tempfile.TemporaryDirectory(prefix="drd-legacy-seed-") as temp:
                root = Path(temp).resolve()
                run(root, "migrate", "--noinput")
                run(root, "migrate", "finance", "0001", "--noinput")
                run(
                    root,
                    "shell",
                    "-c",
                    "from datetime import date; from apps.accounts.models import UserModel; from apps.finance.services.category import save_category; from apps.finance.services.transaction import create_transaction; u=UserModel.objects.create_user('synthetic@example.invalid','synthetic-test-password'); c=save_category(user=u,name='Synthetic',kind='expense'); create_transaction(user=u,category_id=c.pk,amount=1234,date=date(2023,3,21))",
                )
                result = rehearsal(root / "db.sqlite3", [])
        else:
            result = rehearsal(args.source, args.xlsx)
        print(json.dumps(result, indent=2, sort_keys=True))
    except Exception as exc:
        print(
            f"[STOP] {type(exc).__name__}: private rehearsal failed; no data exported.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
