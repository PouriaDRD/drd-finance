"""Standalone real Django schema backup/restore drill on a disposable disk DB."""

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


def main():
    # Never point the drill at the user's local or deployed database.
    with tempfile.TemporaryDirectory(prefix="drd-ops-drill-") as temporary:
        data = Path(temporary).resolve()
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.upper().startswith(("DRD_", "PYTHON")) and k != "DJANGO_SETTINGS_MODULE"
        }
        env.update(
            DRD_DATA_ROOT=str(data),
            DRD_SECRET_KEY=secrets.token_urlsafe(64),
            DRD_ALLOWED_HOSTS="localhost,127.0.0.1,testserver",
            DRD_PUBLIC_ORIGIN="http://127.0.0.1:8000",
            DRD_DEBUG_TOOLBAR="0",
            DRD_ALLOW_REGISTRATION="0",
            DJANGO_SETTINGS_MODULE="config.settings.development",
            PYTHONDONTWRITEBYTECODE="1",
            PYTHONUTF8="1",
        )

        def run(*args, capture=False):
            return subprocess.run(
                [sys.executable, "manage.py", *args],
                cwd=ROOT,
                env=env,
                check=True,
                stdout=subprocess.PIPE if capture else None,
                timeout=180,
            ).stdout

        def ops(*args):
            return json.loads(run("finance_ops", *args, capture=True))

        run("migrate", "--noinput")
        ops("init-keys")
        run(
            "shell",
            "-c",
            "from apps.accounts.models import UserModel; UserModel.objects.create_user('drill-before@example.invalid','Synthetic-drill-931!')",
        )
        backup = ops("backup")
        if backup["state"] != "succeeded":
            raise RuntimeError("Backup failed.")
        bid = backup["result"]["backup_id"]
        if ops("verify", "--id", bid)["state"] != "succeeded":
            raise RuntimeError("Verify failed.")
        run(
            "shell",
            "-c",
            "from apps.accounts.models import UserModel; UserModel.objects.create_user('drill-after@example.invalid','Synthetic-drill-932!')",
        )
        request = ops("restore-request", "--id", bid)
        result = ops("restore", "--id", request["id"], "--confirm", bid, "--offline-confirmed")
        if result["state"] != "succeeded":
            raise RuntimeError("Restore failed.")
        with closing(
            sqlite3.connect((data / "db.sqlite3").as_uri() + "?mode=ro", uri=True)
        ) as conn:
            if conn.execute("SELECT count(*) FROM accounts_usermodel").fetchone()[0] != 1:
                raise RuntimeError("Restore record count mismatch.")
            if (
                conn.execute(
                    "SELECT count(*) FROM accounts_usermodel WHERE email=?",
                    ("drill-before@example.invalid",),
                ).fetchone()[0]
                != 1
            ):
                raise RuntimeError("Restore record identity mismatch.")
        run("migrate", "--check")
        run("audit_money")
        if ops("health").get("integrity") != "ok":
            raise RuntimeError("Restored DB integrity failed.")
        if ops("verify", "--id", result["result"]["recovery_id"])["state"] != "succeeded":
            raise RuntimeError("Safety snapshot not recoverable.")
        print(
            "[PASS] Actual Django schema, encrypted snapshot, restore, emergency backup and reconciliation."
        )


if __name__ == "__main__":
    main()
