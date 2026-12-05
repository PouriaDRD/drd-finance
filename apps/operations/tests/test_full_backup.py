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
from apps.operations.storage import (
    WINDOWS_FILE_RETRY_DELAYS,
    OperationError,
    atomic_write,
    fence,
    read_json,
    retry_windows_file_operation,
)


def windows_denial(code):
    error = PermissionError("synthetic Windows sharing violation")
    error.winerror = code
    return error


class FileOperationRetryTests(unittest.TestCase):
    def test_transient_windows_errors(self):
        action = mock.Mock(
            side_effect=[windows_denial(5), windows_denial(32), windows_denial(33), 42]
        )
        with mock.patch("apps.operations.storage.time.sleep") as sleep:
            self.assertEqual(retry_windows_file_operation(action, "source", "target"), 42)
        self.assertEqual(action.call_count, 4)
        self.assertEqual(sleep.call_count, 3)

    def test_persistent_and_unrelated_errors(self):
        for error, calls in (
            (windows_denial(5), len(WINDOWS_FILE_RETRY_DELAYS) + 1),
            (windows_denial(87), 1),
            (PermissionError("POSIX denial"), 1),
        ):
            with self.subTest(error=error):
                action = mock.Mock(side_effect=error)
                with mock.patch("apps.operations.storage.time.sleep") as sleep:
                    with self.assertRaises(PermissionError) as caught:
                        retry_windows_file_operation(action)
                self.assertIs(caught.exception, error)
                self.assertEqual(action.call_count, calls)
                self.assertEqual(sleep.call_count, calls - 1)

    def test_atomic_publication_preserves_no_clobber(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "record"
            atomic_write(path, b"old", replace=False)
            with self.assertRaises(FileExistsError):
                atomic_write(path, b"new", replace=False)
            self.assertEqual(path.read_bytes(), b"old")
            self.assertEqual(list(Path(tmp).iterdir()), [path])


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

    def test_restore_retries_each_atomic_swap_without_losing_data(self):
        bid = self.create()["backup_id"]
        self.change()
        real_replace = os.replace
        failed = set()

        def transient(src, dst):
            src, dst = Path(src), Path(dst)
            if dst.name == "previous-media" or dst in (self.media, self.db):
                if dst not in failed:
                    failed.add(dst)
                    raise windows_denial(5)
            return real_replace(src, dst)

        with (
            fence(self.root),
            mock.patch("apps.operations.storage.os.replace", side_effect=transient),
            mock.patch("apps.operations.storage.time.sleep"),
        ):
            result = self.store.restore_full(bid, offline_confirmed=True, confirmation=bid)
        self.assertEqual(len(failed), 3)
        self.assertEqual(self.amount(), 100)
        self.assertEqual(self.file.read_bytes(), b"synthetic-private-media")
        self.assertFalse(self.store.journal.exists())
        self.store.verify_full(result["recovery_id"])

    def test_persistent_media_lock_retains_verified_emergency_and_journal(self):
        bid = self.create()["backup_id"]
        self.change()
        real_replace = os.replace
        attempts = []

        def locked(src, dst):
            if Path(dst).name == "previous-media":
                attempts.append(1)
                raise windows_denial(5)
            return real_replace(src, dst)

        with (
            fence(self.root),
            mock.patch("apps.operations.storage.os.replace", side_effect=locked),
            mock.patch("apps.operations.storage.time.sleep"),
        ):
            with self.assertRaises(PermissionError):
                self.store.restore_full(bid, offline_confirmed=True, confirmation=bid)
        self.assertEqual(len(attempts), len(WINDOWS_FILE_RETRY_DELAYS) + 1)
        self.assertEqual(self.amount(), 777)
        self.assertEqual(self.file.read_bytes(), b"changed")
        self.assertFalse(readiness(self.root))
        recovery = read_json(self.store.journal)["recovery_id"]
        self.store.verify_full(recovery)
        with fence(self.root):
            self.store.recover_full(recovery, offline_confirmed=True, confirmation=recovery)
        self.assertEqual(self.amount(), 777)
        self.assertEqual(self.file.read_bytes(), b"changed")
        self.assertFalse(self.store.journal.exists())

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
            mock.patch("apps.operations.storage.os.replace", side_effect=fail_db),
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
