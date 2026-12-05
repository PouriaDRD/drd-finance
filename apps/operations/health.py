"""Minimal public health and private read-only diagnostics."""

from __future__ import annotations

import os
import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import psutil

from .backups import BackupStore, REQUIRED_GUARDS, check_sidecars, inspect_db
from .storage import read_json, safe
from .service_snapshot import clean_unit, display_state


def readiness(root: Path, *, expected_migrations=()) -> bool:
    """No writes, no migration, no sensitive diagnostics in public responses."""
    try:
        if safe(root, ".operations", "restore.json").exists():
            return False
        path = safe(root, "db.sqlite3")
        if not path.is_file():
            return False
        if path.stat().st_nlink != 1:
            return False
        check_sidecars(path)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as conn:
            conn.execute("PRAGMA trusted_schema=OFF")
            conn.execute("PRAGMA query_only=ON")
            names = set(conn.execute("SELECT type,name FROM sqlite_master"))
            if not REQUIRED_GUARDS <= names:
                return False
            applied = set(conn.execute("SELECT app,name FROM django_migrations"))
            return set(expected_migrations) <= applied and conn.execute("SELECT 1").fetchone() == (
                1,
            )
    except (OSError, sqlite3.Error, RuntimeError):
        return False


def diagnostics(root: Path, *, thorough=False, expected_migrations=(), backup_catalog=None) -> dict:
    """Private resource/backup metrics. No arbitrary commands or network requests."""
    disk = shutil.disk_usage(root)
    memory = psutil.virtual_memory()
    result = {
        "ready": readiness(root, expected_migrations=expected_migrations),
        "cpu_percent": psutil.cpu_percent(interval=None),
        "memory_percent": memory.percent,
        "disk_free_bytes": disk.free,
        "disk_total_bytes": disk.total,
        "system_uptime_seconds": max(0, int(time.time() - psutil.boot_time())),
        "process_uptime_seconds": max(
            0, int(time.time() - psutil.Process(os.getpid()).create_time())
        ),
        "sqlite_version": sqlite3.sqlite_version,
        "backup_count": 0,
        "last_backup_age_seconds": None,
    }
    try:
        backups = (
            backup_catalog
            if backup_catalog is not None
            else (BackupStore(root).list() if safe(root, "backups").exists() else [])
        )
        result["backup_count"] = len(backups)
        if backups:
            result["last_backup_age_seconds"] = max(0, int(time.time()) - backups[0]["modified"])
    except (OSError, RuntimeError):
        result["backup_catalog"] = "unavailable"
    # The operator collects OS service state; the web process never invokes sudo.
    result["service_snapshot"] = "unavailable"
    try:
        from datetime import datetime, timezone

        raw = read_json(safe(root, ".operations", "system-health.json"))
        stamp = datetime.fromisoformat(raw["checked_at"])
        age = (datetime.now(timezone.utc) - stamp).total_seconds()
        allowed = {
            "drd-finance.service",
            "drd-finance-operations.service",
            "drd-finance-backup.service",
            "drd-finance-operations.timer",
            "drd-finance-backup.timer",
            "nginx.service",
            "certbot.timer",
        }
        states = {
            "active",
            "inactive",
            "failed",
            "activating",
            "deactivating",
            "reloading",
            "unknown",
            "unavailable",
        }
        result["services"] = {
            key: value
            for key, value in raw.get("services", {}).items()
            if key in allowed and isinstance(value, str) and value in states
        }
        result["service_snapshot"] = "recent" if 0 <= age <= 300 else "stale"
        result["service_checked_at"] = stamp.isoformat()
        details = raw.get("service_details", {})
        if not isinstance(details, dict):
            details = {}
        result["service_rows"] = [
            {
                "name": name,
                "status": display_state(
                    name,
                    details.get(name, {"active": value}),
                    recent=result["service_snapshot"] == "recent",
                ),
                **clean_unit(details.get(name, {"active": value})),
            }
            for name, value in result["services"].items()
        ]
        active = raw.get("active")
        if (
            isinstance(active, str)
            and len(active) == 40
            and all(c in "0123456789abcdef" for c in active)
        ):
            result["active_release"] = active
        port = raw.get("port")
        if type(port) is int and 1024 <= port <= 65535:
            result["port"] = port
        expiry = raw.get("tls_expires")
        if isinstance(expiry, str) and expiry != "unavailable":
            result["tls_expires"] = (
                datetime.strptime(expiry, "%b %d %H:%M:%S %Y GMT").isoformat() + "Z"
            )
    except (OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError):
        pass
    try:
        result["recovery_pending"] = any(
            safe(root, ".operations", name).exists()
            for name in ("deployment.json", "restore.json", "manager-config.json")
        )
    except (OSError, RuntimeError):
        result["recovery_pending"] = None
    if thorough:
        try:
            inspect_db(safe(root, "db.sqlite3"))
            result["integrity"] = "ok"
        except (OSError, RuntimeError, sqlite3.Error):
            result["integrity"] = "failed"
    return result
