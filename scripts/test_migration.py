"""Exercise the migration against a real Django-generated schema in isolation."""

from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def run(root: Path, *args: str) -> None:
    """Use isolated settings and data roots, not the user's runtime database."""
    env = dict(
        os.environ,
        DRD_DATA_ROOT=str(root),
        DJANGO_SETTINGS_MODULE="config.settings.development",
        DRD_SECRET_KEY="django-insecure-isolated-migration-qa",
        PYTHONDONTWRITEBYTECODE="1",
    )
    subprocess.run([sys.executable, "manage.py", *args], cwd=ROOT, env=env, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legacy-source", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="drd-migration-qa-") as temp:
        root = Path(temp)
        source_root, target_root = root / "source", root / "target"
        source = args.legacy_source.resolve() if args.legacy_source else source_root / "db.sqlite3"
        if not args.legacy_source:
            run(source_root, "migrate", "--noinput")
            run(source_root, "migrate", "finance", "0001", "--noinput")
            run(
                source_root,
                "shell",
                "-c",
                "from datetime import date; from apps.accounts.models import UserModel; from apps.finance.services.category import save_category; from apps.finance.services.transaction import create_transaction; u=UserModel.objects.create_user('synthetic@example.invalid','synthetic-test-password'); c=save_category(user=u,name='Synthetic',kind='expense'); create_transaction(user=u,category_id=c.pk,amount=1234,date=date(2023,3,21))",
            )
        if not source.is_file():
            raise RuntimeError("Legacy source does not exist.")
        before = hashlib.sha256(source.read_bytes()).hexdigest()
        run(target_root, "migrate", "--noinput")
        run(target_root, "audit_legacy", "--source", str(source))
        run(target_root, "migrate_legacy", "--source", str(source), "--dry-run")
        target = target_root / "db.sqlite3"
        with closing(sqlite3.connect(target)) as db:
            if db.execute("SELECT count(*) FROM finance_transactionmodel").fetchone()[0]:
                raise RuntimeError("Dry run persisted transactions.")
        run(
            target_root, "migrate_legacy", "--source", str(source), "--apply", "--offline-confirmed"
        )
        run(target_root, "verify_legacy", "--source", str(source))
        run(
            target_root, "migrate_legacy", "--source", str(source), "--apply", "--offline-confirmed"
        )
        run(target_root, "verify_legacy", "--source", str(source))
        if hashlib.sha256(source.read_bytes()).hexdigest() != before:
            raise RuntimeError("Source database changed during rehearsal.")
        print("MIGRATION_REHEARSAL_PASS")


if __name__ == "__main__":
    main()
