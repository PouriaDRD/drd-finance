"""Deployment fixes: mocked systemd/fuser, no host mutations."""

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from deploy import manager as m
from apps.operations.storage import OperationError


class NavigationHotfixTests(unittest.TestCase):
    def test_fuser_absolute_path_without_option_separator(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            db = root / "db.sqlite3"
            db.touch()
            with (
                mock.patch.object(m, "ROOT", root),
                mock.patch.object(m.os, "geteuid", create=True, return_value=db.stat().st_uid),
                mock.patch.object(
                    m, "sudo", return_value=subprocess.CompletedProcess([], 1, b"", b"")
                ) as sudo,
            ):
                m.verify_no_db_users()
                sudo.assert_called_once_with("fuser", db, capture=True, check=False)
                sudo.return_value = subprocess.CompletedProcess([], 0, b"123", b"")
                with self.assertRaises(OperationError):
                    m.verify_no_db_users()
                sudo.return_value = subprocess.CompletedProcess([], 1, b"", b"Usage")
                with self.assertRaises(OperationError):
                    m.verify_no_db_users()

    def test_stopped_oneshot_failed_state_resets_only_after_db_check(self):
        states = {name: "inactive" for name in m.UNIT_NAMES}
        states[m.WORKER] = "failed"
        events = []

        def sudo(*args, **kwargs):
            events.append(args)
            if args[:2] == ("systemctl", "reset-failed"):
                states[args[2]] = "inactive"

        with (
            mock.patch.object(m, "sudo", side_effect=sudo),
            mock.patch.object(m, "unit_state", side_effect=states.__getitem__),
            mock.patch.object(m, "output", return_value="0"),
            mock.patch.object(
                m, "verify_no_db_users", side_effect=lambda: events.append("db-clear")
            ),
        ):
            m.stop_writers()
        self.assertLess(
            events.index("db-clear"), events.index(("systemctl", "reset-failed", m.WORKER))
        )

    def test_failed_worker_with_live_process_refused(self):
        states = {name: "inactive" for name in m.UNIT_NAMES}
        states[m.WORKER] = "failed"
        with (
            mock.patch.object(m, "sudo") as sudo,
            mock.patch.object(m, "unit_state", side_effect=states.__getitem__),
            mock.patch.object(m, "output", return_value="123"),
            mock.patch.object(m, "verify_no_db_users") as check,
        ):
            with self.assertRaises(OperationError):
                m.stop_writers()
            check.assert_not_called()
            self.assertFalse(
                any(c.args[:2] == ("systemctl", "reset-failed") for c in sudo.call_args_list)
            )
