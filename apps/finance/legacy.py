"""Offline, SQLite-only legacy migration with exact field reconciliation.

No Django ORM saves are used: historical timestamps and password hashes must
remain byte-for-byte unchanged. Never run this operation on a live application.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path


class MigrationError(RuntimeError):
    """A precondition, collision or integrity check failed."""


DOMAIN = (
    "accounts_usermodel",
    "finance_categorymodel",
    "finance_transactionmodel",
    "login_histories",
)
LINKS = (
    ("auth_group_permissions", ("group_id", "permission_id")),
    ("accounts_usermodel_groups", ("usermodel_id", "group_id")),
    ("accounts_usermodel_user_permissions", ("usermodel_id", "permission_id")),
)
ALLOWED = (
    set(DOMAIN)
    | {name for name, _ in LINKS}
    | {
        "auth_group",
        "auth_permission",
        "django_content_type",
        "django_admin_log",
        "django_migrations",
        "django_session",
        "sqlite_sequence",
    }
)


def _connect(path: Path, read_only: bool):
    if not path.is_file() or path.is_symlink():
        raise MigrationError("Database must be an existing regular file.")
    mode = "ro" if read_only else "rw"
    conn = sqlite3.connect(path.absolute().as_uri() + "?mode=" + mode, uri=True, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA trusted_schema=OFF")
    if read_only:
        conn.execute("PRAGMA query_only=ON")
    return conn


def _rows(conn, table):
    if table not in ALLOWED:
        raise MigrationError("Unexpected table.")
    return [dict(row) for row in conn.execute(f'SELECT * FROM "{table}"')]


def _integrity(conn):
    if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise MigrationError("SQLite integrity check failed.")
    if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise MigrationError("Foreign key integrity check failed.")


def _audit(conn, period_validator=None):
    _integrity(conn)
    if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('view', 'trigger') LIMIT 1"
    ).fetchone():
        raise MigrationError("Unexpected executable legacy schema objects.")
    present = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not (ALLOWED - {"sqlite_sequence"}) <= present:
        raise MigrationError("Legacy schema is missing required tables.")
    if present - ALLOWED - {"core_ratebucket"}:
        raise MigrationError("Unexpected legacy tables; explicit mapping required.")
    if conn.execute(
        "SELECT 1 FROM finance_transactionmodel t LEFT JOIN finance_categorymodel c ON t.category_id=c.id WHERE typeof(t.amount)<>'integer' OR t.amount < -9223372036854775807 OR t.type NOT IN ('income','expense') OR t.amount=0 OR (t.type='income' AND t.amount<0) OR (t.type='expense' AND t.amount>0) OR t.year<1400 OR t.month NOT BETWEEN 1 AND 12 OR (c.id IS NOT NULL AND (t.user_id<>c.user_id OR t.type<>c.type)) LIMIT 1"
    ).fetchone():
        raise MigrationError("Financial sign, period or ownership violation.")
    if conn.execute(
        "SELECT 1 FROM finance_categorymodel WHERE type NOT IN ('income','expense') LIMIT 1"
    ).fetchone():
        raise MigrationError("Invalid category direction.")
    if period_validator:
        for row in conn.execute("SELECT date,year,month FROM finance_transactionmodel"):
            if not period_validator(*row):
                raise MigrationError("Gregorian and Solar Hijri dates do not agree.")
    return {
        table: len(_rows(conn, table))
        for table in (*DOMAIN, "django_admin_log", "auth_group", *[n for n, _ in LINKS])
    }


def _snapshot(source: Path):
    """Read a consistent source snapshot without opening it for writing."""
    snapshot = sqlite3.connect(":memory:")
    snapshot.row_factory = sqlite3.Row
    try:
        with closing(_connect(source, True)) as conn:
            conn.backup(snapshot)
        snapshot.execute("PRAGMA foreign_keys=ON")
        snapshot.execute("PRAGMA trusted_schema=OFF")
        snapshot.execute("PRAGMA query_only=ON")
        return snapshot
    except BaseException:
        snapshot.close()
        raise


def audit(source: Path, period_validator=None):
    """Return aggregate counts only; never output private rows."""
    with closing(_snapshot(source)) as conn:
        return _audit(conn, period_validator)


def _insert_exact(conn, table, row, keys, verify_only=False):
    # Column names are from a validated destination schema, not user input.
    columns = {r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')}
    if not set(row) <= columns:
        raise MigrationError(f"Schema mismatch: {table}")
    where = " AND ".join(f'"{k}"=?' for k in keys)
    existing = conn.execute(
        f'SELECT * FROM "{table}" WHERE {where}', tuple(row[k] for k in keys)
    ).fetchone()
    if existing is not None:
        if any(existing[k] != v for k, v in row.items()):
            raise MigrationError(f"Conflicting existing record: {table}")
        return 0
    if verify_only:
        raise MigrationError(f"Missing destination record: {table}")
    names = ",".join(f'"{k}"' for k in row)
    params = ",".join("?" for _ in row)
    conn.execute(f'INSERT INTO "{table}" ({names}) VALUES ({params})', tuple(row.values()))
    return 1


def _mapping(source, target, table, keys, *, create=False, verify_only=False):
    """Map generated IDs by stable semantic identity rather than row order."""
    lookup = {tuple(r[k] for k in keys): r["id"] for r in _rows(target, table)}
    mapping = {}
    for row in _rows(source, table):
        key = tuple(row[k] for k in keys)
        if key not in lookup:
            if not create or verify_only:
                raise MigrationError(f"Missing semantic identity: {table}")
            values = {k: row[k] for k in keys}
            _insert_exact(target, table, values, keys)
            lookup = {tuple(r[k] for k in keys): r["id"] for r in _rows(target, table)}
        mapping[row["id"]] = lookup[key]
    return mapping


def _period_totals(conn):
    """Reconcile exact totals even when SQLite integer SUM would overflow."""
    totals = {}
    for user, year, month, kind, amount in conn.execute(
        "SELECT user_id,year,month,type,amount FROM finance_transactionmodel"
    ):
        if type(amount) is not int:
            raise MigrationError("Non-integer monetary storage.")
        key = (user, year, month, kind)
        count, total = totals.get(key, (0, 0))
        totals[key] = (count + 1, total + amount)
    return [(*key, *totals[key]) for key in sorted(totals)]


def migrate(source: Path, destination: Path, *, mode: str, period_validator=None):
    """Dry-run, apply or verify a fresh destination; abort on any mismatch.

    Repeating apply with identical records makes zero writes. Existing unrelated
    domain rows are rejected rather than silently merged. A new backup is needed
    for a later cutover snapshot.
    """
    if mode not in {"dry-run", "apply", "verify"}:
        raise MigrationError("Invalid migration mode.")
    if source.resolve() == destination.resolve() or (
        destination.exists() and source.samefile(destination)
    ):
        raise MigrationError("Source and destination must be different files.")
    verify_only = mode == "verify"
    with closing(_snapshot(source)) as src, closing(_connect(destination, verify_only)) as dst:
        counts = _audit(src, period_validator)
        _integrity(dst)
        dst.execute("BEGIN" if verify_only else "BEGIN IMMEDIATE")
        try:
            if not verify_only:
                dst.execute("PRAGMA defer_foreign_keys=ON")
            ct = _mapping(
                src, dst, "django_content_type", ("app_label", "model"), verify_only=verify_only
            )
            perms = {
                (r["content_type_id"], r["codename"]): r["id"]
                for r in _rows(dst, "auth_permission")
            }
            permission_ids = {}
            for row in _rows(src, "auth_permission"):
                key = (ct[row["content_type_id"]], row["codename"])
                if key not in perms:
                    raise MigrationError("Missing legacy permission mapping.")
                permission_ids[row["id"]] = perms[key]
            groups = _mapping(
                src, dst, "auth_group", ("name",), create=True, verify_only=verify_only
            )
            inserted = 0
            for table in DOMAIN:
                source_rows = _rows(src, table)
                if {r["id"] for r in _rows(dst, table)} - {r["id"] for r in source_rows}:
                    raise MigrationError(f"Destination contains unrelated data: {table}")
                for row in source_rows:
                    inserted += _insert_exact(dst, table, row, ("id",), verify_only)
            for table, keys in LINKS:
                expected_links = set()
                for row in _rows(src, table):
                    row.pop("id", None)
                    if "group_id" in row:
                        row["group_id"] = groups[row["group_id"]]
                    if "permission_id" in row:
                        row["permission_id"] = permission_ids[row["permission_id"]]
                    expected_links.add(tuple(row[k] for k in keys))
                    inserted += _insert_exact(dst, table, row, keys, verify_only)
                if {tuple(row[k] for k in keys) for row in _rows(dst, table)} != expected_links:
                    raise MigrationError(
                        f"Destination contains unexpected permission links: {table}"
                    )
            if {r["id"] for r in _rows(dst, "django_admin_log")} - {
                r["id"] for r in _rows(src, "django_admin_log")
            }:
                raise MigrationError("Destination contains unrelated admin history.")
            for row in _rows(src, "django_admin_log"):
                if row["content_type_id"] is not None:
                    row["content_type_id"] = ct[row["content_type_id"]]
                inserted += _insert_exact(dst, "django_admin_log", row, ("id",), verify_only)
            if _period_totals(src) != _period_totals(dst):
                raise MigrationError("Financial reconciliation failed.")
            _integrity(dst)
            if mode == "apply":
                dst.commit()
            else:
                dst.rollback()
            return {
                "status": "PASS",
                "mode": mode,
                "counts": counts,
                "domain_and_log_inserts": inserted,
                "financial_reconciliation": "exact",
                "sessions_migrated": 0,
            }
        except BaseException:
            dst.rollback()
            raise
