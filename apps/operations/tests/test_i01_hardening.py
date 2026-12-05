"""Pure regression gates for v1.0.1 I01; no live host, network or real data."""

import errno
import os
import subprocess
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

from apps.core.security.client_info import (
    login_metadata,
    resolve_client_address,
    user_agent_metadata,
)
from apps.operations.engine import Engine, Operation
from apps.operations.storage import OperationBusy, OperationError, fence, read_json, write_json
from deploy import manager
from deploy.reliability import ManagedCommandError, https_probe, validate_fresh_journal
from deploy.render import SERVICE, units


class ClientMetadataTests(unittest.TestCase):
    def test_proxy_and_direct_ip_contract(self):
        cases = (
            ("127.0.0.1", "203.0.113.9", True, "203.0.113.9"),
            ("::1", "2001:0db8::a", True, "2001:db8::a"),
            ("::ffff:127.0.0.1", "::ffff:192.0.2.8", True, "192.0.2.8"),
            ("198.51.100.4", "203.0.113.9", True, "198.51.100.4"),
            ("127.0.0.2", "203.0.113.9", True, "127.0.0.2"),
            ("127.0.0.1", "203.0.113.9", False, "127.0.0.1"),
            ("127.0.0.1", "192.0.2.1, 192.0.2.2", True, None),
            ("127.0.0.1", "fe80::a%eth0", True, None),
            ("127.0.0.1", "", True, None),
            ("bad", "203.0.113.9", True, None),
            (None, "203.0.113.9", True, None),
        )
        for peer, header, trust, expected in cases:
            with self.subTest(peer=peer, header=header, trust=trust):
                self.assertEqual(
                    resolve_client_address(
                        {
                            "REMOTE_ADDR": peer,
                            "HTTP_X_REAL_IP": header,
                            "HTTP_X_FORWARDED_FOR": "192.0.2.99",
                            "HTTP_FORWARDED": "for=192.0.2.99",
                        },
                        trust_proxy=trust,
                    ),
                    expected,
                )

    def test_user_agent_precedence_and_unknowns(self):
        cases = (
            (
                "Mozilla Windows NT 10.0 Chrome/123.0 Safari/1 Edg/124.2",
                "Desktop",
                "Microsoft Edge 124.2",
                "Windows NT 10.0",
            ),
            (
                "Linux Android 14 Mobile Chrome/120.0 SamsungBrowser/22.1",
                "Mobile",
                "Samsung Internet 22.1",
                "Android 14",
            ),
            ("Linux Android 13 Chrome/120.0", "Tablet", "Chrome 120.0", "Android 13"),
            (
                "iPad; CPU OS 17_2 like Mac OS X Version/17.2 Safari/1",
                "Tablet",
                "Safari 17.2",
                "iOS / iPadOS 17.2",
            ),
            (
                "iPhone OS 16_1 Mobile CriOS/118.0 Safari/1",
                "Mobile",
                "Chrome 118.0",
                "iOS / iPadOS 16.1",
            ),
            ("Mac OS X 14_1 Firefox/124.0", "Desktop", "Firefox 124.0", "macOS 14.1"),
            ("unknown <script>", None, None, None),
        )
        for agent, device, browser, system in cases:
            with self.subTest(agent=agent):
                result = user_agent_metadata(agent)
                self.assertEqual(
                    (result["device"], result["browser"], result["operating_system"]),
                    (device, browser, system),
                )
        self.assertEqual(len(user_agent_metadata("a" * 3000)["user_agent"]), 2048)
        self.assertEqual(user_agent_metadata("a\n\x00b")["user_agent"], "ab")
        self.assertIsNone(login_metadata({}, trust_proxy=True)["ip_address"])


class TLSAndDiagnosticsTests(unittest.TestCase):
    def probe(self, responses, *, maintenance=False):
        run = mock.Mock(side_effect=responses)
        sleeps = mock.Mock()
        https_probe(
            "finance.example.invalid", run, maintenance=maintenance, clock=lambda: 0, sleep=sleeps
        )
        return run, sleeps

    @staticmethod
    def response(code=0, status=b"200"):
        return subprocess.CompletedProcess(["curl"], code, status, b"private synthetic stderr")

    def test_reload_then_success_and_secure_flags(self):
        run, sleeps = self.probe([self.response(7), self.response(status=b"503"), self.response()])
        self.assertEqual(run.call_count, 3)
        self.assertEqual(sleeps.call_count, 2)
        args = run.call_args.args
        self.assertEqual(args[:2], ("curl", "--disable"))
        self.assertIn("=https", args)
        self.assertIn("finance.example.invalid:443:127.0.0.1", args)
        for unsafe in ("--insecure", "-k", "--location", "-L"):
            self.assertNotIn(unsafe, args)

    def test_maintenance_reload_transition(self):
        run, _ = self.probe([self.response(), self.response(status=b"503")], maintenance=True)
        self.assertEqual(run.call_count, 2)

    def test_certificate_and_unexpected_status_never_retry(self):
        for response in (
            self.response(60),
            self.response(51),
            self.response(status=b"302"),
            self.response(status=b"401"),
        ):
            with self.subTest(response=response):
                run = mock.Mock(return_value=response)
                with self.assertRaises(OperationError):
                    https_probe("finance.example.invalid", run, sleep=mock.Mock())
                run.assert_called_once()

    def test_retry_is_bounded(self):
        run = mock.Mock(return_value=self.response(7))
        with self.assertRaisesRegex(OperationError, "exhausted"):
            https_probe("finance.example.invalid", run, clock=lambda: 0, sleep=mock.Mock())
        self.assertEqual(run.call_count, 6)
        run = mock.Mock()
        with self.assertRaises(OperationError):
            https_probe(
                "finance.example.invalid",
                run,
                clock=mock.Mock(side_effect=[0, 30]),
                sleep=mock.Mock(),
            )
        run.assert_not_called()

    def test_safe_diagnostics_do_not_leak(self):
        error = ManagedCommandError(
            ("sudo", "-n", "certbot", "renew", "SECRET"),
            exit_code=3,
            stderr=b"Permission denied SECRET /private/secret",
        )
        self.assertEqual(error.command, "certbot:renew")
        self.assertIn("exit=3", str(error))
        self.assertIn("category=permission", str(error))
        self.assertNotIn("SECRET", str(error))
        self.assertNotIn("/private", str(error))
        with mock.patch.object(
            manager.subprocess,
            "run",
            side_effect=subprocess.CalledProcessError(2, ["secret"], stderr=b"secret"),
        ):
            with self.assertRaises(ManagedCommandError) as caught:
                manager.command("git", "fetch", "private-secret", capture=True)
        self.assertNotIn("secret", str(caught.exception))

    def test_registration_has_no_systemd_or_manager_override(self):
        rendered = units("finance.example.invalid", 18641, "a" * 40)
        self.assertNotIn("DRD_ALLOW_REGISTRATION", rendered[SERVICE])
        with mock.patch.dict(os.environ, {"DRD_ALLOW_REGISTRATION": "0"}):
            self.assertNotIn(
                "DRD_ALLOW_REGISTRATION", manager.django_env("finance.example.invalid")
            )


class FenceAndQueueTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def test_real_contention_is_busy_and_inode_is_preserved(self):
        with fence(self.root):
            lock = self.root / ".operations/operation.lock"
            before = lock.stat().st_ino
            with self.assertRaises(OperationBusy):
                with fence(self.root):
                    self.fail("Unexpected second lock")
        with fence(self.root):
            self.assertEqual(lock.stat().st_ino, before)

    def test_io_error_is_not_busy(self):
        target = "msvcrt.locking" if os.name == "nt" else "fcntl.flock"
        with mock.patch(target, side_effect=OSError(errno.EIO, "synthetic disk error")):
            with self.assertRaises(OSError) as caught:
                with fence(self.root):
                    self.fail("Unexpected lock")
        self.assertNotIsInstance(caught.exception, OperationBusy)
        self.assertEqual(caught.exception.errno, errno.EIO)

    def test_idle_worker_reads_queue_once(self):
        engine = Engine(self.root)
        with mock.patch.object(engine, "_rows", wraps=engine._rows) as rows:
            self.assertIsNone(engine.work(lambda _: False))
        rows.assert_called_once()

    def test_sync_job_holds_one_lock_and_scans_once(self):
        engine = Engine(self.root)

        def requested():
            with self.assertRaises(OperationBusy):
                with fence(self.root):
                    self.fail("Synchronous CLI lock released too early")

        with (
            mock.patch.object(engine, "_rows", wraps=engine._rows) as rows,
            mock.patch("apps.operations.engine.BackupStore") as store,
        ):
            store.return_value.create.return_value = {"synthetic": True}
            result = engine.run_local(
                Operation.BACKUP, requested=requested, authorized=lambda _: False
            )
        rows.assert_called_once()
        self.assertEqual(result["state"], "succeeded")
        store.return_value.create.assert_called_once_with(result["id"])

    def test_unresolved_journal_does_not_recover_or_defer(self):
        engine = Engine(self.root)
        write_json(engine.ops / "deployment.json", {"phase": "prepared"})
        with mock.patch.object(engine, "_rows", wraps=engine._rows) as rows:
            with self.assertRaisesRegex(OperationError, "Deployment recovery pending"):
                engine.work(lambda _: False)
        rows.assert_not_called()


class FreshJournalTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.journal_path = self.root / "deployment.json"
        self.state = {
            "domain": "finance.example.invalid",
            "port": 18641,
            "active": "a" * 40,
            "previous": None,
            "previous_schema": None,
        }
        self.journal = {
            "action": "install",
            "old": None,
            "new": self.state,
            "phase": "prepared",
            "backup_id": None,
            "fresh_protocol": 1,
            "release_manifest_sha256": "b" * 64,
            "env_sha256": None,
        }

    def test_legacy_ambiguous_or_conflicting_evidence_refused(self):
        self.assertEqual(validate_fresh_journal(self.journal, None), self.state)
        for value, existing in (
            ({**self.journal, "fresh_protocol": None}, None),
            ({**self.journal, "phase": "migration"}, None),
            ({**self.journal, "phase": "unknown"}, None),
            ({**self.journal, "backup_id": "unknown"}, None),
            (self.journal, self.state),
        ):
            with self.subTest(value=value), self.assertRaises(OperationError):
                validate_fresh_journal(value, existing)

    def mocked_resume(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(mock.patch.object(manager, "ROOT", self.root))
        stack.enter_context(mock.patch.object(manager, "JOURNAL", self.journal_path))
        results = {}
        for name, result in (
            ("get_state", None),
            ("verify_fresh_release", self.root / "release"),
            ("verify_fresh_paths", ([], False)),
            ("domain_available", None),
            ("verify_no_db_users", None),
            ("port_free", True),
            ("ensure_certificate", None),
            ("manage", None),
            ("command", None),
            ("publish_units", None),
            ("nginx_config", None),
            ("finish_activation", None),
        ):
            results[name] = stack.enter_context(
                mock.patch.object(manager, name, return_value=result)
            )
        return results

    def test_prepared_resume_preserves_written_env_on_interruption(self):
        calls = self.mocked_resume()
        calls["ensure_certificate"].side_effect = OperationError("synthetic ACME interruption")
        with self.assertRaises(OperationError):
            manager.resume_fresh(self.journal, "qa@example.invalid")
        env = (self.root / ".env").read_bytes()
        self.assertIn(b"DRD_ALLOW_REGISTRATION=1", env)
        self.assertEqual(read_json(self.journal_path)["env_sha256"], manager.sha(env))
        self.assertEqual(read_json(self.journal_path)["phase"], "prepared")
        calls["manage"].assert_not_called()
        calls["ensure_certificate"].side_effect = None
        manager.resume_fresh(read_json(self.journal_path), "qa@example.invalid")
        self.assertEqual((self.root / ".env").read_bytes(), env)
        self.assertEqual(read_json(self.journal_path)["phase"], "activation")
        calls["finish_activation"].assert_called_once()

    def test_activation_resume_never_migrates_or_rotates_key(self):
        calls = self.mocked_resume()
        self.journal.update(phase="activation", env_sha256="c" * 64)
        manager.resume_fresh(self.journal, None)
        self.assertTrue(
            all("--noinput" not in call.args for call in calls["manage"].call_args_list)
        )
        self.assertIn("active_key()", str(calls["command"].call_args.args))
        self.assertNotIn("rotate", str(calls["command"].call_args.args))
        calls["finish_activation"].assert_called_once()

    def test_provenance_failure_prevents_mutation(self):
        calls = self.mocked_resume()
        calls["verify_fresh_release"].side_effect = OperationError("manifest mismatch")
        with self.assertRaises(OperationError):
            manager.resume_fresh(self.journal, None)
        self.assertFalse((self.root / ".env").exists())
        calls["manage"].assert_not_called()
        calls["ensure_certificate"].assert_not_called()
        calls["finish_activation"].assert_not_called()
