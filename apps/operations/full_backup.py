"""Explicit offline database + media bundles. Existing DRDFINANCE-BACKUP-1 remains unchanged.

All writers (including external bots and uploads) must be stopped before create/restore.
No HTTP entry point, archive extraction, arbitrary command, or plaintext export.
"""

from __future__ import annotations

import json
import re
import struct
import tempfile
from pathlib import Path, PurePosixPath
from uuid import uuid4

from cryptography.fernet import InvalidToken

from .backups import BackupStore, MAX_DB, inspect_db, sha, snapshot, utc_now
from .storage import (
    atomic_replace,
    atomic_write,
    identifier,
    read_json,
    regular,
    require,
    retry_windows_file_operation,
    safe,
    sync_directory,
    write_json,
)

MAGIC = b"DRDFINANCE-FULL-1\n"
MAX_MEDIA = 32 * 1024 * 1024
MAX_FILE = 16 * 1024 * 1024
MAX_ENTRIES = 256
MAX_HEADER = 256 * 1024
MAX_TOKEN = 132 * 1024 * 1024
RESERVED = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?\Z", re.I)


def components(name):
    require(isinstance(name, str) and 0 < len(name) <= 512, "Invalid media path.")
    path = PurePosixPath(name)
    require(
        not path.is_absolute() and path.as_posix() == name and 0 < len(path.parts) <= 12,
        "Invalid media path.",
    )
    for part in path.parts:
        require(
            part not in {".", ".."}
            and len(part) <= 128
            and not part.endswith((".", " "))
            and not RESERVED.fullmatch(part)
            and not any(ord(c) < 32 or c in '\\:<>"|?*' for c in part),
            "Invalid media component.",
        )
    return path.parts


def media_entries(root):
    """Return portable, bounded media data, including empty directories."""
    if not root.exists():
        return [], []
    require(
        root.is_dir() and not root.is_symlink() and not root.is_junction(), "Unsafe media root."
    )
    entries, data = [], []
    total = 0
    seen = set()
    pending = [root]
    while pending:
        parent = pending.pop()
        for path in sorted(parent.iterdir(), key=lambda p: p.name):
            name = path.relative_to(root).as_posix()
            components(name)
            require(
                name.casefold() not in seen and len(entries) < MAX_ENTRIES,
                "Media inventory limit or collision.",
            )
            seen.add(name.casefold())
            require(not path.is_symlink() and not path.is_junction(), "Linked media member.")
            if path.is_dir():
                entries.append({"path": name, "kind": "directory"})
                pending.append(path)
            else:
                value = regular(path, MAX_FILE, private=False)
                total += len(value)
                require(total <= MAX_MEDIA, "Media bundle exceeds size limit.")
                entries.append(
                    {"path": name, "kind": "file", "size": len(value), "sha256": sha(value)}
                )
                data.append(value)
    return entries, data


def validate_media(entries, payload):
    require(
        isinstance(entries, list) and len(entries) <= MAX_ENTRIES and len(payload) <= MAX_MEDIA,
        "Invalid media inventory.",
    )
    paths, offset, result = {}, 0, []
    for entry in entries:
        require(isinstance(entry, dict), "Invalid media entry.")
        name = entry.get("path")
        parts = components(name)
        key = name.casefold()
        require(key not in paths, "Duplicate media path.")
        parent = "/".join(parts[:-1])
        require(
            not parent or paths.get(parent.casefold()) == (parent, "directory"),
            "Invalid media parent.",
        )
        kind = entry.get("kind")
        if kind == "directory":
            require(set(entry) == {"path", "kind"}, "Invalid directory entry.")
            result.append((name, None))
        else:
            size = entry.get("size")
            require(
                kind == "file"
                and set(entry) == {"path", "kind", "size", "sha256"}
                and type(size) is int
                and 0 <= size <= MAX_FILE
                and offset + size <= len(payload),
                "Invalid media file entry.",
            )
            value = payload[offset : offset + size]
            require(sha(value) == entry["sha256"], "Media digest mismatch.")
            result.append((name, value))
            offset += size
        paths[key] = (name, kind)
    require(offset == len(payload), "Unexpected media payload bytes.")
    return result


class FullBackupStore(BackupStore):
    """Local-only complete snapshot, with a durable recovery journal.

    Call under the shared fence. File swaps are not a cross-filesystem transaction:
    the authenticated emergency bundle is required for explicit crash recovery.
    """

    def full_path(self, backup_id):
        return safe(self.catalog, identifier(backup_id) + ".drdfull")

    @property
    def journal(self):
        return safe(self.ops, "restore.json")

    def offline(self, confirmed, *, recovery=False):
        require(confirmed is True, "Stop every writer and explicitly confirm offline operation.")
        for suffix in ("-wal", "-shm", "-journal"):
            require(
                not safe(self.root, "db.sqlite3" + suffix).exists(),
                "SQLite sidecar present; stop/checkpoint writers first.",
            )
        if not recovery:
            require(not self.journal.exists(), "Unresolved restore journal.")
        require(not safe(self.ops, "deployment.json").exists(), "Deployment recovery pending.")

    def create_full(self, *, offline_confirmed=False):
        self.offline(offline_confirmed)
        require(
            len(list(self.catalog.glob("*.drdfull"))) < 90,
            "Full backup catalog limit; review retention.",
        )
        backup_id = str(uuid4())
        kid, cipher = self.active_key()
        with tempfile.TemporaryDirectory(prefix="full-snapshot-", dir=self.ops) as tmp:
            db = Path(tmp) / "snapshot.sqlite3"
            schema = snapshot(self.db, db)
            raw = regular(db, MAX_DB)
            entries, data = media_entries(safe(self.root, "media"))
            manifest = {
                "format": 1,
                "scope": "database+media",
                "backup_id": backup_id,
                "key_id": kid,
                "created_at": utc_now(),
                "db_bytes": len(raw),
                "db_sha256": sha(raw),
                "media": entries,
                **schema,
            }
            header = json.dumps(manifest, separators=(",", ":"), ensure_ascii=False).encode()
            require(len(header) <= MAX_HEADER, "Full manifest exceeds limit.")
            token = cipher.encrypt(struct.pack(">I", len(header)) + header + raw + b"".join(data))
            require(len(token) <= MAX_TOKEN, "Full backup exceeds encrypted limit.")
            blob = MAGIC + kid.encode("ascii") + b"\n" + token
            self.decode_full(blob, backup_id)
            atomic_write(self.full_path(backup_id), blob, replace=False)
        return self.verify_full(backup_id)

    def decode_full(self, blob, backup_id):
        require(blob.startswith(MAGIC), "Unsupported full backup.")
        kid, sep, token = blob[len(MAGIC) :].partition(b"\n")
        require(sep and len(kid) == 24 and len(token) <= MAX_TOKEN, "Invalid full envelope.")
        try:
            key_id = kid.decode("ascii")
            clear = self._key(key_id).decrypt(token)
        except (InvalidToken, UnicodeError) as exc:
            raise ValueError("Full backup authentication failed.") from exc
        require(len(clear) >= 4, "Invalid full manifest.")
        size = struct.unpack(">I", clear[:4])[0]
        require(0 < size <= MAX_HEADER and 4 + size < len(clear), "Invalid full manifest size.")
        manifest = json.loads(clear[4 : 4 + size])
        require(
            isinstance(manifest, dict)
            and manifest.get("format") == 1
            and manifest.get("scope") == "database+media"
            and manifest.get("key_id") == key_id
            and manifest.get("backup_id") == backup_id,
            "Full manifest identity mismatch.",
        )
        db_size = manifest.get("db_bytes")
        require(
            type(db_size) is int and 0 < db_size <= MAX_DB and 4 + size + db_size <= len(clear),
            "Invalid database size.",
        )
        db = clear[4 + size : 4 + size + db_size]
        require(sha(db) == manifest.get("db_sha256"), "Database digest mismatch.")
        entries = validate_media(manifest.get("media"), clear[4 + size + db_size :])
        return manifest, db, entries

    def materialize(self, backup_id, root):
        blob = regular(self.full_path(backup_id), MAX_TOKEN + 128)
        manifest, raw, entries = self.decode_full(blob, backup_id)
        db = root / "db.sqlite3"
        media = root / "media"
        atomic_write(db, raw, replace=False)
        actual = inspect_db(db)
        require(
            all(manifest.get(k) == v for k, v in actual.items()), "Full backup schema mismatch."
        )
        media.mkdir(mode=0o700)
        for name, value in entries:
            path = safe(media, *components(name))
            if value is None:
                path.mkdir(mode=0o700)
            else:
                atomic_write(path, value, replace=False)
        return {k: v for k, v in manifest.items() if k != "media"} | {
            "media_entries": len(entries),
            "encrypted_sha256": sha(blob),
            "encrypted_bytes": len(blob),
        }

    def verify_full(self, backup_id):
        with tempfile.TemporaryDirectory(prefix="full-verify-", dir=self.ops) as tmp:
            return self.materialize(backup_id, Path(tmp))

    def swap(self, candidate, meta):
        """Never touch unvalidated paths. Restore journal must already exist."""
        require(self.journal.is_file(), "Restore journal missing.")
        current_media = safe(self.root, "media")
        # Reject any unsafe current media before moving it; keep the prior tree
        # in the private candidate directory until the operation completes.
        media_entries(current_media)
        if current_media.exists():
            atomic_replace(current_media, candidate / "previous-media")
        atomic_replace(candidate / "media", current_media)
        sync_directory(self.root)
        atomic_replace(candidate / "db.sqlite3", self.db)
        sync_directory(self.root)
        require(
            sha(regular(self.db, MAX_DB)) == meta["db_sha256"], "Restored database digest mismatch."
        )
        inspect_db(self.db)
        # Check the restored tree against the authenticated bundle, not just file count.
        _, _, expected = self.decode_full(
            regular(self.full_path(meta["backup_id"]), MAX_TOKEN + 128), meta["backup_id"]
        )
        current, values = media_entries(current_media)
        require(validate_media(current, b"".join(values)) == expected, "Restored media mismatch.")

    def restore_full(self, backup_id, *, offline_confirmed=False, confirmation):
        self.offline(offline_confirmed)
        require(confirmation == backup_id, "Exact backup UUID confirmation required.")
        with tempfile.TemporaryDirectory(prefix="full-restore-", dir=self.root) as tmp:
            candidate = Path(tmp)
            meta = self.materialize(backup_id, candidate)
            schema = inspect_db(self.db)
            require(
                all(meta.get(k) == v for k, v in schema.items()),
                "Same-schema full restore required.",
            )
            emergency = self.create_full(offline_confirmed=True)
            self.offline(True)
            write_json(
                self.journal,
                {
                    "scope": "database+media",
                    "status": "PREPARED",
                    "backup_id": backup_id,
                    "recovery_id": emergency["backup_id"],
                    "schema": schema,
                },
                replace=False,
            )
            self.swap(candidate, meta)
            retry_windows_file_operation(self.journal.unlink)
            sync_directory(self.ops)
        return {"status": "RESTORED", "backup_id": backup_id, "recovery_id": emergency["backup_id"]}

    def recover_full(self, recovery_id, *, offline_confirmed=False, confirmation):
        self.offline(offline_confirmed, recovery=True)
        journal = read_json(self.journal)
        require(
            journal.get("scope") == "database+media"
            and journal.get("recovery_id") == recovery_id
            and confirmation == recovery_id,
            "Exact recorded emergency UUID required.",
        )
        with tempfile.TemporaryDirectory(prefix="full-recover-", dir=self.root) as tmp:
            candidate = Path(tmp)
            meta = self.materialize(recovery_id, candidate)
            require(
                journal.get("schema")
                == {key: meta[key] for key in ("schema_sha256", "migration_sha256")},
                "Recovery schema mismatch.",
            )
            if self.db.exists():
                require(
                    inspect_db(self.db) == journal["schema"],
                    "Current schema differs; manual recovery required.",
                )
            self.swap(candidate, meta)
            retry_windows_file_operation(self.journal.unlink)
            sync_directory(self.ops)
        return {"status": "RECOVERED", "backup_id": recovery_id}


def recover_database(store, recovery_id, *, offline_confirmed=False, confirmation):
    """Recover an interrupted v1 DB-only restore or fresh legacy cutover.

    Never accept arbitrary targets or resume a partially verified operation.
    Caller owns the same operation fence and must stop every writer.
    """
    require(
        offline_confirmed is True and confirmation == recovery_id,
        "Explicit offline confirmation required.",
    )
    store._no_media()
    journal_path = safe(store.ops, "restore.json")
    journal = read_json(journal_path)
    require(
        journal.get("scope") in {None, "legacy-cutover"}
        and journal.get("status") in {"PREPARED", "ROLLED_BACK_REVIEW"}
        and journal.get("recovery_id") == identifier(recovery_id),
        "Recovery journal does not authorize this backup.",
    )
    require(
        not safe(store.ops, "deployment.json").exists(),
        "Deployment recovery requires operator review first.",
    )
    for suffix in ("-wal", "-shm", "-journal"):
        require(not safe(store.root, "db.sqlite3" + suffix).exists(), "SQLite sidecar present.")
    with tempfile.TemporaryDirectory(prefix="db-recovery-", dir=store.root) as tmp:
        target = Path(tmp) / "db.sqlite3"
        meta = store._validated(recovery_id, target)
        schema = {key: meta[key] for key in ("schema_sha256", "migration_sha256")}
        require(journal.get("schema", schema) == schema, "Recovery schema mismatch.")
        if store.db.exists():
            require(
                inspect_db(store.db) == schema, "Current schema differs; manual recovery required."
            )
        atomic_replace(target, store.db)
        sync_directory(store.root)
        require(
            inspect_db(store.db) == schema and sha(regular(store.db, MAX_DB)) == meta["db_sha256"],
            "Database recovery verification failed.",
        )
        retry_windows_file_operation(journal_path.unlink)
        sync_directory(store.ops)
    return {"status": "RECOVERED", "backup_id": recovery_id}
