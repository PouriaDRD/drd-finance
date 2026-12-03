"""Full-bundle security and interrupted recovery on synthetic data only."""

import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from apps.operations.full_backup import FullBackupStore, components, validate_media
from apps.operations.health import readiness
from apps.operations.storage import OperationError, fence, read_json


class FullBackupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.db = self.root / "db.sqlite3"
        with closing(sqlite3.connect(self.db)) as conn:
            conn.executescript("""
                CREATE TABLE django_migrations(app TEXT, name TEXT);
                INSERT INTO django_migrations VALUES('finance','0002_sqlite_integrity');
                CREATE TABLE finance_categorymodel(id TEXT PRIMARY KEY, user_id TEXT, type TEXT);
                CREATE TABLE finance_transactionmodel(id TEXT PRIMARY KEY, category_id TEXT REFERENCES finance_categorymodel(id), user_id TEXT, type TEXT, amount INTEGER, year INTEGER, month INTEGER);
                CREATE INDEX fin_tx_period_order ON finance_transactionmodel(user_id,year,month);
                CREATE TRIGGER drd_fin_tx_insert BEFORE INSERT ON finance_transactionmodel WHEN typeof(NEW.amount)!='integer' OR NEW.amount=0 BEGIN SELECT RAISE(ABORT,'invalid amount'); END;
                CREATE TRIGGER drd_fin_tx_update BEFORE UPDATE ON finance_transactionmodel WHEN typeof(NEW.amount)!='integer' OR NEW.amount=0 BEGIN SELECT RAISE(ABORT,'invalid amount'); END;
                CREATE TRIGGER drd_fin_category_update BEFORE UPDATE ON finance_categorymodel WHEN NEW.type!=OLD.type BEGIN SELECT RAISE(ABORT,'invalid category'); END;
                INSERT INTO finance_categorymodel VALUES('cat','synthetic','income');
                INSERT INTO finance_transactionmodel VALUES('row','cat','synthetic','income',100,1405,9);
            """)
            conn.commit()
        self.media = self.root / "media"
        (self.media / "nested" / "empty").mkdir(parents=True)
        self.file = self.media / "nested" / "fixture.txt"
        self.file.write_bytes(b"synthetic-private-media")
        self.store = FullBackupStore(self.root)
        self.store.rotate(initial=True)

    def create(self):
        with fence(self.root):
            return self.store.create_full(offline_confirmed=True)

    def amount(self):
        with closing(sqlite3.connect(self.db)) as conn:
            return conn.execute("SELECT amount FROM finance_transactionmodel").fetchone()[0]

    def change(self):
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("UPDATE finance_transactionmodel SET amount=777")
            conn.commit()
        self.file.write_bytes(b"changed")

    def test_create_and_verify_encrypted_bundle(self):
        meta = self.create()
        self.assertEqual(meta["media_entries"], 3)
        self.assertNotIn("media", meta)
        raw = self.store.full_path(meta["backup_id"]).read_bytes()
        self.assertNotIn(b"SQLite format 3", raw)
        self.assertNotIn(b"synthetic-private-media", raw)
        self.assertEqual(self.store.verify_full(meta["backup_id"]), meta)

    def test_full_restore_and_emergency(self):
        bid = self.create()["backup_id"]
        self.change()
        with fence(self.root):
            result = self.store.restore_full(bid, offline_confirmed=True, confirmation=bid)
        self.assertEqual(self.amount(), 100)
        self.assertEqual(self.file.read_bytes(), b"synthetic-private-media")
        self.assertTrue((self.media / "nested" / "empty").is_dir())
        recovery = result["recovery_id"]
        with fence(self.root):
            self.store.restore_full(recovery, offline_confirmed=True, confirmation=recovery)
        self.assertEqual(self.amount(), 777)
        self.assertEqual(self.file.read_bytes(), b"changed")

    def test_interrupted_swap_recover_emergency(self):
        bid = self.create()["backup_id"]
        self.change()
        real_replace = os.replace

        def fail_db(src, dst):
            if Path(dst) == self.db and Path(src).name == "db.sqlite3":
                raise OSError("synthetic interruption")
            return real_replace(src, dst)

        with (
            fence(self.root),
            mock.patch("apps.operations.full_backup.os.replace", side_effect=fail_db),
        ):
            with self.assertRaises(OSError):
                self.store.restore_full(bid, offline_confirmed=True, confirmation=bid)
        self.assertFalse(readiness(self.root))
        self.assertTrue(self.store.journal.exists())
        recovery = read_json(self.store.journal)["recovery_id"]
        with fence(self.root):
            self.store.recover_full(recovery, offline_confirmed=True, confirmation=recovery)
        self.assertEqual(self.amount(), 777)
        self.assertEqual(self.file.read_bytes(), b"changed")
        self.assertFalse(self.store.journal.exists())

    def test_offline_confirmation_required(self):
        with self.assertRaises(OperationError):
            self.store.create_full()
        bid = self.create()["backup_id"]
        with self.assertRaises(OperationError):
            self.store.restore_full(bid, offline_confirmed=True, confirmation="wrong")

    def test_tampering_refused(self):
        bid = self.create()["backup_id"]
        file = self.store.full_path(bid)
        data = bytearray(file.read_bytes())
        data[-10] ^= 1
        file.write_bytes(data)
        with self.assertRaises((ValueError, OperationError)):
            self.store.verify_full(bid)

    def test_path_traversal_and_windows_reserved_names(self):
        for name in (
            "../secret",
            "/abs",
            "a/../b",
            "a\\b",
            "C:secret",
            "nul.txt",
            "x.",
            "x ",
            "x//y",
        ):
            with self.subTest(name=name), self.assertRaises(OperationError):
                components(name)

    def test_case_collision_and_missing_parent(self):
        for rows in (
            [{"path": "A", "kind": "directory"}, {"path": "a", "kind": "directory"}],
            [{"path": "not/parent", "kind": "directory"}],
        ):
            with self.assertRaises(OperationError):
                validate_media(rows, b"")

    def test_hardlinked_media_refused(self):
        os.link(self.file, self.media / "linked.txt")
        with self.assertRaises(OperationError):
            self.create()

    def test_active_sidecar_refused(self):
        (self.root / "db.sqlite3-wal").write_bytes(b"synthetic")
        with self.assertRaises(OperationError):
            self.create()

    def test_old_db_only_backup_contract_preserved(self):
        with self.assertRaises(OperationError):
            self.store.create()

    def test_schema_mismatch_refused_without_mutation(self):
        bid = self.create()["backup_id"]
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("CREATE TABLE additional_table(id INTEGER)")
            conn.commit()
        with self.assertRaises(OperationError):
            self.store.restore_full(bid, offline_confirmed=True, confirmation=bid)
        self.assertFalse(self.store.journal.exists())
        self.assertEqual(self.amount(), 100)

    def test_existing_database_restore_journal_recovery(self):
        from apps.operations.full_backup import recover_database
        from apps.operations.storage import write_json

        self.file.unlink()
        (self.media / "nested" / "empty").rmdir()
        (self.media / "nested").rmdir()
        with fence(self.root):
            bid = self.store.create()["backup_id"]
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("UPDATE finance_transactionmodel SET amount=555")
            conn.commit()
        write_json(self.store.journal, {"status": "PREPARED", "recovery_id": bid})
        with fence(self.root):
            result = recover_database(self.store, bid, offline_confirmed=True, confirmation=bid)
        self.assertEqual(result["status"], "RECOVERED")
        self.assertEqual(self.amount(), 100)
        self.assertFalse(self.store.journal.exists())
