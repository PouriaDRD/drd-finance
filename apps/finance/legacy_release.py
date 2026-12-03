"""Private, bounded legacy cutover evidence; never writes the supplied source."""

import hashlib
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

from apps.finance.legacy import MigrationError
from apps.operations.storage import regular, safe

MAX_SOURCE = 64 * 1024 * 1024
MAX_SPREADSHEET = 2 * 1024 * 1024


def require(condition, message):
    if not condition:
        raise MigrationError(message)


def offline_digest(source):
    source = Path(source).absolute()
    safe(source.parent, source.name)
    for suffix in ("-wal", "-shm", "-journal"):
        require(
            not safe(source.parent, source.name + suffix).exists(),
            "Source sidecar present; stop legacy writers first.",
        )
    return hashlib.sha256(regular(source, MAX_SOURCE, private=False)).hexdigest()


def snapshot_legacy(source, dest):
    """Use SQLite backup API into a new private file, then recheck source bytes."""
    source, dest = Path(source).absolute(), Path(dest).absolute()
    before = offline_digest(source)
    safe(dest.parent, dest.name)
    require(source != dest and not dest.exists(), "Snapshot destination must be new.")
    deadline = time.monotonic() + 60
    fd = os.open(dest, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    try:
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=5)) as old:
            old.execute("PRAGMA trusted_schema=OFF")
            old.execute("PRAGMA query_only=ON")
            size = old.execute("PRAGMA page_size").fetchone()[0]
            require(
                size * old.execute("PRAGMA page_count").fetchone()[0] <= MAX_SOURCE,
                "Legacy source exceeds size limit.",
            )

            def progress(status, remaining, total):
                del status, remaining
                require(
                    time.monotonic() < deadline and total * size <= MAX_SOURCE,
                    "Legacy snapshot limit.",
                )

            with closing(sqlite3.connect(dest, timeout=5)) as new:
                old.backup(new, pages=128, progress=progress, sleep=0.05)
                new.execute("PRAGMA journal_mode=DELETE")
                new.commit()
        require(before == offline_digest(source), "Legacy source changed during snapshot.")
        with dest.open("r+b") as stream:
            os.fsync(stream.fileno())
        return before
    except BaseException:
        dest.unlink(missing_ok=True)
        raise


def crosscheck_excel(source, spreadsheets):
    """Reconcile UUID, date, kind, category, amount, description and source owner.

    Return counts only. The DB remains authoritative; Excel is never applied.
    Reuse the production spreadsheet parser and resource limits.
    """
    from django.core.files.uploadedfile import SimpleUploadedFile
    from apps.core.formatting import english_digits
    from apps.core.money import parse_amount
    import jdatetime
    from apps.finance.services.importing import LEGACY_HEADERS, _raw_rows, _record

    require(0 < len(spreadsheets) <= 12, "Provide one to twelve legacy spreadsheets.")
    source = Path(source).absolute()
    before = offline_digest(source)
    seen = set()
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=5)) as conn:
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.execute("PRAGMA query_only=ON")
        total = conn.execute("SELECT count(*) FROM finance_transactionmodel").fetchone()[0]
        for path in spreadsheets:
            path = Path(path).absolute()
            safe(path.parent, path.name)
            require(path.suffix.lower() == ".xlsx", "Legacy spreadsheet must be XLSX.")
            upload = SimpleUploadedFile(
                "legacy.xlsx", regular(path, MAX_SPREADSHEET, private=False)
            )
            rows = iter(_raw_rows(upload))
            require(tuple(next(rows, ())) == LEGACY_HEADERS, "Unexpected legacy workbook columns.")
            count = 0
            for values in rows:
                if not any(value is not None and value != "" for value in values):
                    continue
                count += 1
                require(
                    count <= 1000 and len(values) <= len(LEGACY_HEADERS),
                    "Legacy workbook row limit.",
                )
                pk = UUID(str(values[0]))
                require(
                    pk not in seen, "Repeated workbook UUID; overlapping exports require review."
                )
                row = conn.execute(
                    "SELECT t.date,t.type,c.name,t.amount,t.description,u.email,t.year,t.month "
                    "FROM finance_transactionmodel t JOIN accounts_usermodel u ON u.id=t.user_id "
                    "LEFT JOIN finance_categorymodel c ON c.id=t.category_id WHERE t.id=?",
                    (pk.hex,),
                ).fetchone()
                require(row is not None, "Workbook UUID missing from legacy database.")
                record = _record(values, True, SimpleNamespace(email=row[5]), excel=True)
                require(
                    record == (pk, record[1], row[1], row[2] or "", row[3], row[4] or "")
                    and record[1].isoformat() == row[0],
                    "Workbook and legacy database disagree.",
                )
                solar = jdatetime.date.fromgregorian(date=record[1])
                require(
                    (solar.year, solar.month) == (row[6], row[7]),
                    "Legacy database period mismatch.",
                )
                if values[10] not in (None, ""):
                    require(
                        int(english_digits(values[10])) == solar.year, "Workbook year mismatch."
                    )
                if values[11] not in (None, ""):
                    require(
                        int(english_digits(values[11])) == solar.month, "Workbook month mismatch."
                    )
                if values[6] not in (None, ""):
                    require(
                        parse_amount(values[6]) == abs(record[4]),
                        "Workbook absolute amount mismatch.",
                    )
                seen.add(pk)
    require(before == offline_digest(source), "Legacy source changed during crosscheck.")
    return {
        "workbooks": len(spreadsheets),
        "matched": len(seen),
        "database_only": total - len(seen),
        "database_rows": total,
    }
