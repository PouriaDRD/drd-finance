"""Back up the development SQLite database before candidate schema migrations."""

from __future__ import annotations

import argparse
import hashlib
import os
import secrets
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def verify_database(connection: sqlite3.Connection) -> None:
    """Reject corrupt snapshots and invalid foreign keys."""
    if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise RuntimeError("SQLite integrity check failed.")
    if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise RuntimeError("SQLite foreign key check failed.")


def backup(source: Path, destination: Path) -> None:
    """Use SQLite's snapshot API and verify the resulting database."""
    if source.is_symlink() or source.is_junction() or not source.is_file():
        raise RuntimeError("Expected an existing regular local SQLite database.")
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src:
        with closing(sqlite3.connect(destination)) as dst:
            src.backup(dst)
            verify_database(dst)
    destination.with_suffix(".sqlite3.sha256").write_text(
        hashlib.sha256(destination.read_bytes()).hexdigest() + "\n", encoding="ascii"
    )


def main() -> None:
    """Only migrate the designated local development database after an offline snapshot."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline-confirmed", action="store_true", required=True)
    parser.add_argument("--results-root", type=Path, required=True)
    args = parser.parse_args()
    root = args.results_root.resolve()
    if root.is_relative_to(ROOT):
        raise RuntimeError("Backup must stay outside the Git repository.")
    if (ROOT / "var").is_symlink() or (ROOT / "var").is_junction():
        raise RuntimeError("Unsafe local data directory.")
    db = ROOT / "var/db.sqlite3"
    result = root / (
        "DRD_Finance_Local_PreMigrate_"
        + datetime.now().strftime("%Y%m%d_%H%M%S")
        + "_"
        + secrets.token_hex(3)
    )
    result.mkdir(parents=True, mode=0o700, exist_ok=False)
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("DRD_")
        and k not in {"DJANGO_SETTINGS_MODULE", "PYTHONPATH", "PYTHONHOME"}
    }
    env.update(
        DRD_DATA_ROOT=str(ROOT / "var"),
        DJANGO_SETTINGS_MODULE="config.settings.development",
        PYTHONDONTWRITEBYTECODE="1",
    )
    snapshot = result / "db.sqlite3"
    backup(db, snapshot)
    print("[PASS] Verified private SQLite backup.", flush=True)
    print(f"Private backup: {result}", flush=True)
    for args_ in (("check",), ("migrate", "--noinput"), ("check",), ("collectstatic", "--noinput")):
        print("[RUN] " + " ".join(args_), flush=True)
        subprocess.run([sys.executable, "manage.py", *args_], cwd=ROOT, env=env, check=True)
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
        verify_database(conn)
    print("[PASS] Local schema ready.", flush=True)


if __name__ == "__main__":
    main()
