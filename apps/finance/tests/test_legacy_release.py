"""Private source snapshot and workbook reconciliation regressions."""

import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from django.test import SimpleTestCase
from openpyxl import Workbook

from apps.finance.legacy_release import crosscheck_excel, offline_digest, snapshot_legacy
from apps.finance.legacy import MigrationError
from apps.finance.services.importing import LEGACY_HEADERS
from apps.operations.storage import OperationError


class LegacyReleaseTests(SimpleTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.db = self.root / "old.sqlite3"
        self.pk = uuid4()
        with closing(sqlite3.connect(self.db)) as conn:
            conn.executescript(
                "CREATE TABLE accounts_usermodel(id TEXT PRIMARY KEY,email TEXT); CREATE TABLE finance_categorymodel(id TEXT PRIMARY KEY,name TEXT); CREATE TABLE finance_transactionmodel(id TEXT PRIMARY KEY,user_id TEXT,category_id TEXT,date TEXT,type TEXT,amount INTEGER,description TEXT,year INTEGER,month INTEGER);"
            )
            conn.execute(
                "INSERT INTO accounts_usermodel VALUES(?,?)", ("owner", "synthetic@example.invalid")
            )
            conn.execute("INSERT INTO finance_categorymodel VALUES(?,?)", ("category", "Fixture"))
            conn.execute(
                "INSERT INTO finance_transactionmodel VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    self.pk.hex,
                    "owner",
                    "category",
                    "2023-03-21",
                    "expense",
                    -123,
                    "sample",
                    1402,
                    1,
                ),
            )
            conn.commit()

    def workbook(self, *, amount=-123, owner="synthetic@example.invalid", name="fixture.xlsx"):
        book = Workbook()
        sheet = book.active
        sheet.append(LEGACY_HEADERS)
        sheet.append(
            [
                str(self.pk),
                owner,
                "Fixture",
                "هزینه",
                "هزینه",
                amount,
                abs(amount),
                "sample",
                "1402/01/01",
                "فروردین",
                1402,
                1,
                "2023-03-21",
                "2023-03-21",
            ]
        )
        path = self.root / name
        book.save(path)
        book.close()
        return path

    def test_offline_snapshot_keeps_source_bytes(self):
        target = self.root / "snapshot.sqlite3"
        before = offline_digest(self.db)
        self.assertEqual(snapshot_legacy(self.db, target), before)
        self.assertEqual(offline_digest(self.db), before)
        with closing(sqlite3.connect(target)) as conn:
            self.assertEqual(
                conn.execute("SELECT amount FROM finance_transactionmodel").fetchone(), (-123,)
            )

    def test_existing_destination_rejected(self):
        with self.assertRaises(MigrationError):
            snapshot_legacy(self.db, self.db)

    def test_sidecar_rejected(self):
        (self.root / "old.sqlite3-wal").write_bytes(b"synthetic")
        with self.assertRaises(MigrationError):
            offline_digest(self.db)

    def test_exact_workbook_crosscheck(self):
        before = offline_digest(self.db)
        result = crosscheck_excel(self.db, [self.workbook()])
        self.assertEqual(
            result, {"workbooks": 1, "matched": 1, "database_only": 0, "database_rows": 1}
        )
        self.assertEqual(offline_digest(self.db), before)

    def test_mismatched_amount_rejected(self):
        with self.assertRaises(MigrationError):
            crosscheck_excel(self.db, [self.workbook(amount=-124)])

    def test_duplicate_exports_rejected(self):
        with self.assertRaises(MigrationError):
            crosscheck_excel(self.db, [self.workbook(), self.workbook(name="another.xlsx")])

    def test_hardlink_rejected(self):
        path = self.root / "linked.sqlite3"
        path.hardlink_to(self.db)
        with self.assertRaises(OperationError):
            offline_digest(path)
