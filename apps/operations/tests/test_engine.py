"""Synthetic on-disk recovery and security tests; never use the live data root."""

from contextlib import closing
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4
from unittest import mock

from apps.operations.backups import BackupStore, inspect_db, snapshot
from apps.operations.engine import Engine, Operation
from apps.operations.health import diagnostics, readiness
from apps.operations.logs import query
from apps.operations.storage import OperationError, fence, write_json
from deploy.render import nginx, units, logrotate


class OperationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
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
        self.store = BackupStore(self.root)
        self.store.rotate(initial=True)
        self.engine = Engine(self.root)

    def amount(self):
        with closing(sqlite3.connect(self.db)) as conn:
            return conn.execute("SELECT amount FROM finance_transactionmodel").fetchone()[0]

    def change(self, value):
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("UPDATE finance_transactionmodel SET amount=?", (value,))
            conn.commit()

    def backup(self):
        with fence(self.root):
            return self.store.create()

    def test_snapshot_fsync_uses_writable_handle(self):
        """Emulate a flush API that rejects a read-only file descriptor."""
        original_fsync = os.fsync

        def strict_fsync(fd):
            # Zero bytes are written: this checks access without changing data.
            os.write(fd, b"")
            original_fsync(fd)

        destination = self.root / "probe.sqlite3"
        with mock.patch("apps.operations.backups.os.fsync", side_effect=strict_fsync) as sync:
            schema = snapshot(self.db, destination)
        sync.assert_called_once()
        self.assertEqual(schema, inspect_db(self.db))
        self.assertEqual(schema, inspect_db(destination))
        self.assertEqual(self.amount(), 100)

    def test_snapshot_fsync_failure_prevents_publication(self):
        """A genuine durability failure must not publish a backup or be ignored."""
        before = self.db.read_bytes()
        with mock.patch(
            "apps.operations.backups.os.fsync", side_effect=OSError(9, "synthetic flush failure")
        ):
            with self.assertRaises(OSError):
                self.backup()
        self.assertEqual(self.store.list(), [])
        self.assertEqual(self.db.read_bytes(), before)
        self.assertEqual(self.amount(), 100)
        self.assertFalse(any(self.store.ops.glob("snapshot-*")))

    def test_backup_encrypted_and_verified(self):
        result = self.backup()
        blob = self.store.path(result["backup_id"]).read_bytes()
        self.assertNotIn(b"SQLite format 3", blob)
        self.assertNotIn(b"synthetic", blob)
        self.assertEqual(self.store.verify(result["backup_id"]), result)
        self.assertEqual(self.amount(), 100)

    def test_tampering_refused(self):
        bid = self.backup()["backup_id"]
        path = self.store.path(bid)
        data = bytearray(path.read_bytes())
        data[-20] ^= 1
        path.write_bytes(data)
        with self.assertRaises((OperationError, ValueError)):
            self.store.verify(bid)
        self.assertEqual(self.amount(), 100)

    def test_key_rotation_keeps_old_backup(self):
        bid = self.backup()["backup_id"]
        old = self.store.active_key()[0]
        with fence(self.root):
            new = self.store.rotate()
        self.assertNotEqual(old, new)
        self.assertEqual(self.store.verify(bid)["key_id"], old)
        self.assertEqual(self.backup()["key_id"], new)

    def test_restore_safety_backup(self):
        bid = self.backup()["backup_id"]
        self.change(777)
        with fence(self.root):
            result = self.store.restore(bid, offline_confirmed=True, confirmation=bid)
        self.assertEqual(self.amount(), 100)
        self.assertFalse((self.root / ".operations/restore.json").exists())
        with fence(self.root):
            self.store.restore(
                result["recovery_id"], offline_confirmed=True, confirmation=result["recovery_id"]
            )
        self.assertEqual(self.amount(), 777)

    def test_refuse_wrong_confirmation_and_schema(self):
        bid = self.backup()["backup_id"]
        with self.assertRaises(OperationError):
            self.store.restore(bid, offline_confirmed=False, confirmation=bid)
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("CREATE TABLE additional_table(id INTEGER)")
            conn.commit()
        with self.assertRaises(OperationError):
            self.store.restore(bid, offline_confirmed=True, confirmation=bid)
        self.assertEqual(self.amount(), 100)

    def test_wal_snapshot_committed_data(self):
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("UPDATE finance_transactionmodel SET amount=456")
            conn.commit()
            self.assertTrue((self.root / "db.sqlite3-wal").exists())
            bid = self.backup()["backup_id"]
        self.change(789)
        with fence(self.root):
            self.store.restore(bid, offline_confirmed=True, confirmation=bid)
        self.assertEqual(self.amount(), 456)

    def test_invalid_money_guard(self):
        with closing(sqlite3.connect(self.db)) as conn:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("UPDATE finance_transactionmodel SET amount=0")
        self.assertTrue(inspect_db(self.db)["schema_sha256"])

    def test_nonempty_media_refused(self):
        media = self.root / "media"
        media.mkdir()
        (media / "synthetic.txt").write_text("synthetic", encoding="utf-8")
        with self.assertRaises(OperationError):
            self.backup()

    def test_uuid_traversal_refused(self):
        for value in ("../../test", "x", "", "00000000-0000-0000-0000-00000000000A"):
            with self.assertRaises(OperationError):
                self.store.path(value)

    def test_hardlinked_backup_rejected(self):
        bid = self.backup()["backup_id"]
        os.link(self.store.path(bid), self.root / "other")
        with self.assertRaises(OperationError):
            self.store.verify(bid)

    def test_idempotent_queue_and_revoked_permission(self):
        actor, rid = str(uuid4()), str(uuid4())
        first = self.engine.submit(Operation.BACKUP, actor=actor, request_id=rid)
        self.assertEqual(first, self.engine.submit(Operation.BACKUP, actor=actor, request_id=rid))
        with self.assertRaises(OperationError):
            self.engine.submit(Operation.BACKUP, actor="local", request_id=rid)
        result = self.engine.work(lambda _: False)
        self.assertEqual(result["state"], "failed")
        self.assertEqual(result["result"]["code"], "authorization_revoked")
        self.assertEqual(self.store.list(), [])

    def test_worker_backup_and_verify(self):
        row = self.engine.submit(Operation.BACKUP, actor="local")
        done = self.engine.work(lambda _: False, job_id=row["id"])
        self.assertEqual(done["state"], "succeeded")
        self.assertEqual(done["result"]["backup_id"], row["id"])
        job = self.engine.submit(Operation.VERIFY, actor="local", backup_id=row["id"])
        self.assertEqual(self.engine.work(lambda _: False, job_id=job["id"])["state"], "succeeded")

    def test_restore_is_not_worker_action(self):
        bid = self.backup()["backup_id"]
        row = self.engine.submit(Operation.RESTORE, actor="local", backup_id=bid)
        self.assertEqual(row["state"], "awaiting_operator")
        self.assertIsNone(self.engine.work(lambda _: True))
        self.assertIn(bid, self.engine.protected_backups())
        self.assertEqual(self.engine.cancel(row["id"], actor="local")["state"], "cancelled")

    def test_interrupted_job_not_replayed(self):
        row = self.engine.submit(Operation.BACKUP, actor="local")
        self.engine._update(row, "running")
        self.assertIsNone(self.engine.work(lambda _: True))
        self.assertEqual(self.engine._load(row["id"])["state"], "needs_review")

    def test_pending_journal_blocks_new_work(self):
        write_json(self.root / ".operations/restore.json", {"status": "PREPARED"})
        with self.assertRaises(OperationError):
            self.engine.submit(Operation.BACKUP, actor="local")
        self.assertFalse(readiness(self.root))

    def test_cross_process_fence_nonreentrant(self):
        with fence(self.root):
            with self.assertRaises(OperationError):
                with fence(self.root):
                    self.fail("second lock acquired")

    def test_readiness_and_metrics(self):
        self.assertTrue(
            readiness(self.root, expected_migrations={("finance", "0002_sqlite_integrity")})
        )
        self.assertFalse(readiness(self.root, expected_migrations={("finance", "missing")}))
        self.assertEqual(diagnostics(self.root, thorough=True)["integrity"], "ok")

    def test_log_query_redaction(self):
        logs = self.root / "logs"
        logs.mkdir()
        (logs / "audit.log").write_text(
            "[03/Dec/2026 10:00:00] [INFO] [private] [private:1] [request_id=-] operations.completed password=synthetic-secret\nmalformed raw private line\n",
            encoding="utf-8",
        )
        rows = query(self.root, "audit", allowed_events={"operations.completed"})["rows"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["event"], "operations.completed")
        self.assertNotIn("secret", str(rows))
        with self.assertRaises(OperationError):
            query(self.root, "../private", allowed_events=set())

    def test_rendered_configuration_has_fixed_scope(self):
        commit = "a" * 40
        config = nginx("finance.example.invalid", 18642, commit)
        self.assertIn("127.0.0.1:18642", config)
        self.assertIn("client_max_body_size 3m", config)
        self.assertIn("access_log off", config)
        self.assertEqual(len(units("finance.example.invalid", 18642, commit)), 5)
        self.assertIn("create 0600 pouria pouria", logrotate())
        with self.assertRaises(ValueError):
            nginx("example.invalid; include evil;", 18642, commit)
        with self.assertRaises(ValueError):
            nginx("finance.example.invalid", 8000, commit)
