"""Bounded authenticated SQLite snapshots; no archive extraction or shell input."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import struct
import tempfile
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from cryptography.fernet import Fernet, InvalidToken

from .storage import (
    OperationError,
    atomic_replace,
    atomic_write,
    identifier,
    private_dir,
    read_json,
    regular,
    require,
    retry_windows_file_operation,
    safe,
    sync_directory,
    write_json,
)

MAX_DB = 64 * 1024 * 1024
MAX_TOKEN = 96 * 1024 * 1024
MAGIC = b"DRDFINANCE-BACKUP-1\n"
KEY_ID = re.compile(r"[0-9a-f]{24}\Z")
REQUIRED_GUARDS = {
    ("trigger", "drd_fin_tx_insert"),
    ("trigger", "drd_fin_tx_update"),
    ("trigger", "drd_fin_category_update"),
    ("index", "fin_tx_period_order"),
}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def check_sidecars(path: Path):
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = safe(path.parent, path.name + suffix)
        if sidecar.exists():
            info = sidecar.stat()
            require(sidecar.is_file() and info.st_nlink == 1, "Unsafe SQLite sidecar.")


def inspect_db(path: Path) -> dict:
    """Check integrity, schema and financial storage without returning records."""
    require(
        path.is_file()
        and not path.is_symlink()
        and not path.is_junction()
        and path.stat().st_nlink == 1,
        "Unsafe SQLite file.",
    )
    require(path.stat().st_size <= MAX_DB, "Database exceeds backup limit.")
    check_sidecars(path)
    deadline = time.monotonic() + 15
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as conn:
        conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 10000)
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.execute("PRAGMA query_only=ON")
        require(
            conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)],
            "SQLite integrity failure.",
        )
        require(conn.execute("PRAGMA foreign_key_check").fetchone() is None, "Foreign key failure.")
        schema = conn.execute(
            "SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name"
        ).fetchall()
        require(
            REQUIRED_GUARDS <= {(r[0], r[1]) for r in schema}, "Missing finance integrity guards."
        )
        require(
            conn.execute(
                "SELECT 1 FROM finance_transactionmodel t LEFT JOIN finance_categorymodel c ON t.category_id=c.id WHERE typeof(t.amount)<>'integer' OR t.amount < -9223372036854775807 OR t.amount=0 OR t.type NOT IN ('income','expense') OR (t.type='income' AND t.amount<0) OR (t.type='expense' AND t.amount>0) OR typeof(t.year)<>'integer' OR typeof(t.month)<>'integer' OR t.year<1400 OR t.month NOT BETWEEN 1 AND 12 OR (c.id IS NOT NULL AND (t.user_id<>c.user_id OR t.type<>c.type)) LIMIT 1"
            ).fetchone()
            is None,
            "Financial invariant violation.",
        )
        migrations = conn.execute(
            "SELECT app,name FROM django_migrations ORDER BY app,name"
        ).fetchall()
        return {
            "schema_sha256": sha(json.dumps(schema, separators=(",", ":")).encode()),
            "migration_sha256": sha(json.dumps(migrations, separators=(",", ":")).encode()),
        }


def snapshot(source: Path, destination: Path) -> dict:
    """Use SQLite backup API, with bounded duration/size, including committed WAL data."""
    require(
        source.is_file()
        and not source.is_symlink()
        and not source.is_junction()
        and source.stat().st_nlink == 1,
        "Unsafe source database.",
    )
    check_sidecars(source)
    deadline = time.monotonic() + 60

    def progress(status, remaining, total):
        del status, remaining
        require(
            time.monotonic() < deadline and total * page_size <= MAX_DB, "Snapshot resource limit."
        )

    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=5)) as src:
        src.execute("PRAGMA trusted_schema=OFF")
        src.execute("PRAGMA query_only=ON")
        page_size = src.execute("PRAGMA page_size").fetchone()[0]
        require(
            src.execute("PRAGMA page_count").fetchone()[0] * page_size <= MAX_DB,
            "Database exceeds backup limit.",
        )
        fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        with closing(sqlite3.connect(destination, timeout=5)) as dest:
            src.backup(dest, pages=128, progress=progress, sleep=0.05)
            dest.execute("PRAGMA journal_mode=DELETE")
            dest.commit()
    # Windows requires a writable descriptor for fsync/_commit. The snapshot
    # is our private, newly generated file; r+b neither truncates nor rewrites it.
    with destination.open("r+b") as handle:
        handle.flush()
        os.fsync(handle.fileno())
    return inspect_db(destination)


class BackupStore:
    """Authenticated format: header + key ID + Fernet token with embedded manifest.

    Call under the shared operation fence. Database only; fail if media is not empty.
    Keys are not included in backup files or logs. Old key files remain for recovery.
    """

    def __init__(self, root: Path):
        self.root = root.absolute()
        self.catalog = private_dir(safe(self.root, "backups"))
        self.keys = private_dir(safe(private_dir(safe(self.root, "secrets")), "backup-keys"))
        self.ops = private_dir(safe(self.root, ".operations"))
        self.db = safe(self.root, "db.sqlite3")

    def _no_media(self):
        media = safe(self.root, "media")
        require(
            not media.exists() or (media.is_dir() and next(media.iterdir(), None) is None),
            "Media is not empty; DB-only backup/restore refused.",
        )

    def rotate(self, *, initial=False) -> str:
        active = safe(self.keys, "active.json")
        if initial and active.exists():
            return self.active_key()[0]
        if initial:
            require(
                not any(self.keys.iterdir()), "Existing key material requires explicit recovery."
            )
            require(
                not any(self.catalog.glob("*.drdbak")), "Existing backups require recovery keys."
            )
        else:
            self.active_key()  # Never silently replace a lost keyring.
        key = Fernet.generate_key()
        kid = sha(key)[:24]
        atomic_write(safe(self.keys, kid + ".key"), key, replace=False)
        write_json(active, {"key_id": kid})
        return kid

    def _key(self, kid: str) -> Fernet:
        require(isinstance(kid, str) and KEY_ID.fullmatch(kid), "Invalid backup key identifier.")
        key = regular(safe(self.keys, kid + ".key"), 128)
        require(sha(key)[:24] == kid, "Backup key identity mismatch.")
        return Fernet(key)

    def active_key(self):
        kid = read_json(safe(self.keys, "active.json"))["key_id"]
        return kid, self._key(kid)

    def path(self, backup_id: str) -> Path:
        return safe(self.catalog, identifier(backup_id) + ".drdbak")

    def create(self, backup_id: str | None = None) -> dict:
        self._no_media()
        backup_id = identifier(backup_id) if backup_id else str(uuid4())
        dest = self.path(backup_id)
        require(not dest.exists(), "Backup ID already exists.")
        kid, cipher = self.active_key()
        with tempfile.TemporaryDirectory(prefix="snapshot-", dir=self.ops) as temporary:
            db = Path(temporary) / "snapshot.sqlite3"
            schema = snapshot(self.db, db)
            data = regular(db, MAX_DB)
            manifest = {
                "format": 1,
                "backup_id": backup_id,
                "created_at": utc_now(),
                "scope": "database",
                "db_bytes": len(data),
                "db_sha256": sha(data),
                "key_id": kid,
                **schema,
            }
            header = json.dumps(manifest, separators=(",", ":"), sort_keys=True).encode()
            token = cipher.encrypt(struct.pack(">I", len(header)) + header + data)
            require(len(token) <= MAX_TOKEN, "Encrypted backup exceeds size limit.")
            # Validate the authenticated payload before publication.
            self._decode(MAGIC + kid.encode() + b"\n" + token, backup_id)
            atomic_write(dest, MAGIC + kid.encode() + b"\n" + token, replace=False)
        return self.verify(backup_id)

    def _decode(self, blob: bytes, backup_id: str):
        require(blob.startswith(MAGIC), "Unsupported backup format.")
        kid, sep, token = blob[len(MAGIC) :].partition(b"\n")
        require(sep and len(kid) == 24 and len(token) <= MAX_TOKEN, "Invalid backup envelope.")
        try:
            key_id = kid.decode("ascii")
            clear = self._key(key_id).decrypt(token)
        except (InvalidToken, UnicodeError) as exc:
            raise OperationError("Backup authentication failed.") from exc
        require(len(clear) >= 4, "Invalid encrypted manifest.")
        size = struct.unpack(">I", clear[:4])[0]
        require(0 < size <= 4096 and 4 + size < len(clear), "Invalid encrypted manifest length.")
        manifest = json.loads(clear[4 : 4 + size])
        data = clear[4 + size :]
        require(
            isinstance(manifest, dict)
            and manifest.get("format") == 1
            and manifest.get("scope") == "database"
            and manifest.get("backup_id") == backup_id
            and manifest.get("key_id") == key_id,
            "Backup manifest mismatch.",
        )
        require(
            len(data) <= MAX_DB
            and len(data) == manifest.get("db_bytes")
            and sha(data) == manifest.get("db_sha256"),
            "Backup payload mismatch.",
        )
        return manifest, data

    def _validated(self, backup_id: str, dest: Path) -> dict:
        blob = regular(self.path(backup_id), MAX_TOKEN + 128)
        manifest, data = self._decode(blob, backup_id)
        atomic_write(dest, data, replace=False)
        actual = inspect_db(dest)
        require(
            all(manifest.get(key) == value for key, value in actual.items()),
            "Backup schema manifest mismatch.",
        )
        return {**manifest, "encrypted_sha256": sha(blob), "encrypted_bytes": len(blob)}

    def verify(self, backup_id: str) -> dict:
        with tempfile.TemporaryDirectory(prefix="verify-", dir=self.ops) as tmp:
            return self._validated(backup_id, Path(tmp) / "verified.sqlite3")

    def list(self) -> list[dict]:
        """Show metadata only; catalog entries are unverified until explicitly checked."""
        paths = list(self.catalog.glob("*.drdbak"))
        require(len(paths) <= 1000, "Backup catalog limit reached.")
        result = []
        for path in paths:
            try:
                bid = identifier(path.stem)
                require(
                    path.is_file() and not path.is_symlink() and not path.is_junction(),
                    "Unsafe backup file.",
                )
                info = path.stat()
                require(info.st_nlink == 1, "Unsafe backup file.")
                result.append(
                    {
                        "backup_id": bid,
                        "encrypted_bytes": info.st_size,
                        "modified": int(info.st_mtime),
                    }
                )
            except (OperationError, OSError):
                continue
        return sorted(result, key=lambda row: row["modified"], reverse=True)

    def retain(self, keep: int = 14, *, protected=()) -> int:
        require(2 <= keep <= 90, "Invalid retention count.")
        catalog = self.list()
        if len(catalog) <= keep:
            return 0
        # Verify the retained newest two before deleting anything. Never remove backups
        # when restore recovery is pending; verify every deletion target as well.
        require(not safe(self.ops, "restore.json").exists(), "Restore recovery pending.")
        for row in catalog[:2]:
            self.verify(row["backup_id"])
        deleted = 0
        for row in catalog[keep:]:
            if row["backup_id"] in protected:
                continue
            self.verify(row["backup_id"])
            self.path(row["backup_id"]).unlink()
            deleted += 1
        sync_directory(self.catalog)
        return deleted

    def restore(self, backup_id: str, *, offline_confirmed: bool, confirmation: str) -> dict:
        """Offline same-schema restore; leave journal on ambiguous failure.

        Caller must stop all writers. Refuse WAL/SHM/journal files rather than
        deleting them. Production manager performs writer shutdown separately.
        """
        require(
            offline_confirmed and confirmation == backup_id,
            "Explicit offline confirmation required.",
        )
        self._no_media()
        journal = safe(self.ops, "restore.json")
        require(not journal.exists(), "Interrupted restore requires manual recovery.")
        for suffix in ("-wal", "-shm", "-journal"):
            require(
                not safe(self.root, "db.sqlite3" + suffix).exists(),
                "SQLite sidecar present; stop/checkpoint writers first.",
            )
        with tempfile.TemporaryDirectory(prefix="restore-", dir=self.root) as tmp:
            candidate = Path(tmp) / "candidate.sqlite3"
            # Authentication and payload integrity precede any live-file change.
            meta = self._validated(backup_id, candidate)
            current = inspect_db(self.db)
            require(
                all(meta.get(key) == value for key, value in current.items()),
                "Restore requires identical schema and migrations.",
            )
            # SQLite itself verifies the exclusive transition from WAL to DELETE.
            with closing(
                sqlite3.connect(self.db.as_uri() + "?mode=rw", uri=True, timeout=5)
            ) as conn:
                conn.execute("PRAGMA trusted_schema=OFF")
                require(
                    conn.execute("PRAGMA journal_mode=DELETE").fetchone()[0] == "delete",
                    "Cannot switch offline SQLite journal mode.",
                )
            recovery = self.create()
            # The snapshot connection can recreate sidecars in WAL mode; do not remove them.
            for suffix in ("-wal", "-shm", "-journal"):
                require(
                    not safe(self.root, "db.sqlite3" + suffix).exists(),
                    "SQLite sidecar appeared; restore blocked.",
                )
            write_json(
                journal,
                {
                    "status": "PREPARED",
                    "backup_id": backup_id,
                    "recovery_id": recovery["backup_id"],
                    "created_at": utc_now(),
                },
                replace=False,
            )
            try:
                atomic_replace(candidate, self.db)
                sync_directory(self.root)
                require(inspect_db(self.db) == current, "Restored database verification failed.")
                require(
                    sha(regular(self.db, MAX_DB)) == meta["db_sha256"],
                    "Restored database byte mismatch.",
                )
            except Exception:
                # Recover from the verified pre-restore encrypted snapshot; retain the
                # journal even if this succeeds so operator can inspect interruption.
                rollback = Path(tmp) / "rollback.sqlite3"
                self._validated(recovery["backup_id"], rollback)
                for suffix in ("-wal", "-shm", "-journal"):
                    require(
                        not safe(self.root, "db.sqlite3" + suffix).exists(),
                        "Recovery blocked by active SQLite sidecar.",
                    )
                atomic_replace(rollback, self.db)
                sync_directory(self.root)
                inspect_db(self.db)
                write_json(
                    journal,
                    {
                        "status": "ROLLED_BACK_REVIEW",
                        "backup_id": backup_id,
                        "recovery_id": recovery["backup_id"],
                    },
                )
                raise
            retry_windows_file_operation(journal.unlink)
            sync_directory(self.ops)
        return {"backup_id": backup_id, "recovery_id": recovery["backup_id"], "status": "RESTORED"}
