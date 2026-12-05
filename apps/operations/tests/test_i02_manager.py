"""I02 pure operator contract tests: synthetic files, no host/production commands."""

import hashlib
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from apps.operations.storage import OperationError, read_json, write_json
from deploy import advanced, manager, menu
from deploy.render import BACKUP, SERVICE, TIMERS, WORKER, units


class MenuTests(unittest.TestCase):
    def test_exit_and_eof_never_dispatch(self):
        for ask in (mock.Mock(return_value="0"), mock.Mock(side_effect=EOFError)):
            dispatch = mock.Mock()
            self.assertEqual(menu.run(dispatch, lambda: [], ask=ask, emit=mock.Mock()), 0)
            dispatch.assert_not_called()

    def test_invalid_selection_and_cancellation(self):
        dispatch = mock.Mock(return_value=0)
        ask = mock.Mock(side_effect=["x", "1", "2", "a" * 40, "NO", "0", "0"])
        self.assertEqual(menu.run(dispatch, lambda: [], ask=ask, emit=mock.Mock()), 0)
        dispatch.assert_not_called()

    def test_existing_update_arguments_and_exit_code(self):
        dispatch = mock.Mock(return_value=1)
        emit = mock.Mock()
        ask = mock.Mock(side_effect=["1", "2", "a" * 40, "UPDATE", "0", "0"])
        self.assertEqual(menu.run(dispatch, lambda: ["READY"], ask=ask, emit=emit), 0)
        dispatch.assert_called_once_with(["update", "--commit", "a" * 40, "--confirm", "UPDATE"])
        emit.assert_any_call("Action exit code: 1")

    def test_argument_injection_and_empty_value_refused(self):
        item = menu.GROUPS[0][1][1]
        for value in ("--confirm", "", "a\x00b"):
            self.assertIsNone(menu.arguments(item, mock.Mock(return_value=value), mock.Mock()))

    def test_menu_only_confirmation_not_forwarded(self):
        item = menu.GROUPS[3][1][0]
        self.assertEqual(
            menu.arguments(item, mock.Mock(return_value="BACKUP"), mock.Mock()), ["backup"]
        )

    def test_non_tty_menu_does_not_prompt(self):
        with (
            mock.patch.object(manager, "host_guard"),
            mock.patch.object(advanced, "journal_path", return_value=Path("missing-test-journal")),
            mock.patch.object(menu, "interactive", return_value=False),
            mock.patch.object(menu, "run") as run,
            redirect_stdout(io.StringIO()) as stdout,
        ):
            self.assertEqual(manager.main(["menu"]), 0)
        run.assert_not_called()
        self.assertIn("Additional I02 commands", stdout.getvalue())

    def test_pending_journal_refuses_mutation(self):
        with (
            mock.patch.object(manager, "host_guard"),
            mock.patch.object(
                advanced, "journal_path", return_value=mock.Mock(**{"exists.return_value": True})
            ),
            mock.patch.object(manager, "install_or_update") as update,
        ):
            self.assertEqual(
                manager.main(["update", "--commit", "a" * 40, "--confirm", "UPDATE"]), 1
            )
        update.assert_not_called()


class EnvironmentTests(unittest.TestCase):
    def test_preserve_unknown_and_comments(self):
        raw = b"# private config\nDRD_SECRET_KEY=synthetic\nDRD_ADMIN_PATH=old\nOTHER=keep\n"
        updated = advanced.edit_env(raw, "DRD_ADMIN_PATH", "finance-admin")
        self.assertEqual(
            updated, raw.replace(b"DRD_ADMIN_PATH=old", b"DRD_ADMIN_PATH=finance-admin")
        )
        self.assertEqual(
            advanced.parse_env(advanced.edit_env(updated, "DRD_BACKUP_KEEP", "20"))["OTHER"], "keep"
        )

    def test_invalid_or_unapproved_values(self):
        cases = (
            ("DRD_SECRET_KEY", "changed"),
            ("DRD_ADMIN_PATH", "panel"),
            ("DRD_ADMIN_PATH", "../a"),
            ("DRD_ALLOW_REGISTRATION", "true"),
            ("DRD_RATE_LIMIT", "10001"),
            ("DRD_BACKUP_KEEP", "1"),
            ("DRD_BACKUP_KEEP", "91"),
            ("DRD_WRITE_LIMIT", "0"),
        )
        for key, value in cases:
            with self.subTest(key=key, value=value), self.assertRaises(OperationError):
                advanced.validate_value(key, value)

    def test_ambiguous_dotenv_refused(self):
        for raw in (
            b"A=1\nA=2\n",
            b"export A=1\n",
            b"A='a'\n",
            b'A="a\nb"\n',
            b"A=${B}\n",
            b"A=1\r\n",
            b"A=a # note\n",
        ):
            with self.subTest(raw=raw), self.assertRaises(OperationError):
                advanced.parse_env(raw)

    def test_effective_settings_preserve_override_and_redact(self):
        fake = mock.Mock()
        raw = b"DRD_SECRET_KEY=synthetic-private\nDRD_ALLOW_REGISTRATION=1\n"
        with mock.patch.object(
            advanced, "unit_overrides", side_effect=[{"DRD_ALLOW_REGISTRATION": "0"}, {}, {}]
        ):
            result = advanced.settings_view(fake, raw)
        self.assertEqual(result["units"][SERVICE]["values"]["DRD_ALLOW_REGISTRATION"], "0")
        self.assertEqual(result["units"][WORKER]["values"]["DRD_ALLOW_REGISTRATION"], "1")
        self.assertNotIn("synthetic-private", json.dumps(result))

    def test_systemd_unknown_environment_file_refused(self):
        fake = mock.Mock(SYSTEMD=Path("/etc/systemd/system"))
        fake.UNIT_NAMES = (SERVICE,)
        values = {
            "LoadState": "loaded",
            "FragmentPath": str(fake.SYSTEMD / SERVICE),
            "NeedDaemonReload": "no",
            "Environment": "DRD_SECRET_KEY=synthetic DRD_ALLOW_REGISTRATION=0",
            "EnvironmentFiles": "/unknown",
            "PassEnvironment": "",
            "UnsetEnvironment": "",
        }
        with (
            mock.patch.object(advanced, "systemd_properties", return_value=values),
            self.assertRaises(OperationError),
        ):
            advanced.unit_overrides(fake, SERVICE)
        values["EnvironmentFiles"] = ""
        with mock.patch.object(advanced, "systemd_properties", return_value=values):
            self.assertEqual(
                advanced.unit_overrides(fake, SERVICE), {"DRD_ALLOW_REGISTRATION": "0"}
            )

    def test_schedule_validation_and_rendered_retention(self):
        text = advanced.schedule_text("03:30")
        self.assertEqual(advanced.validated_schedule(text), text)
        self.assertIn("OnCalendar=*-*-* 03:30:00", text)
        for bad in ("24:00", "3:30", "12:99", "12:30\nExecStart=x"):
            with self.assertRaises(OperationError):
                advanced.schedule_text(bad)
        with self.assertRaises(OperationError):
            advanced.validated_schedule(text + "X=bad\n")
        backup = units("finance.example.invalid", 18641, "a" * 40)[BACKUP]
        self.assertIn("finance_ops retain --confirm RETAIN", backup)
        self.assertNotIn("--keep 14", backup)


class TransactionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.ops = self.root / ".operations"
        self.ops.mkdir(mode=0o700)
        self.release = self.root / "release"
        (self.release / "deploy").mkdir(parents=True)
        (self.release / "deploy/advanced.py").write_bytes(b"fixture")
        self.env = self.root / ".env"
        self.env.write_bytes(b"DRD_SECRET_KEY=synthetic\nDRD_ALLOW_REGISTRATION=1\n")
        self.env.chmod(0o600)
        self.fake = mock.Mock(ROOT=self.root, OPS=self.ops, JOURNAL=self.ops / "deployment.json")
        self.fake.get_state.return_value = {
            "active": "a" * 40,
            "domain": "finance.example.invalid",
            "port": 18641,
        }
        self.fake.verify_release.return_value = self.release
        self.fake.sha.side_effect = lambda value: hashlib.sha256(value).hexdigest()
        self.fake.unit_state.side_effect = (
            lambda unit: "active" if unit in (SERVICE, *TIMERS) else "inactive"
        )
        self.args = SimpleNamespace(key="DRD_ALLOW_REGISTRATION", value="0", confirm="CONFIGURE")

    def test_env_activation_and_journal_cleanup(self):
        with (
            mock.patch.object(advanced, "unit_overrides", return_value={}),
            redirect_stdout(io.StringIO()),
        ):
            advanced.prepare_env_change(self.fake, self.args)
        self.assertIn(b"DRD_ALLOW_REGISTRATION=0", self.env.read_bytes())
        self.assertFalse(advanced.journal_path(self.fake).exists())
        self.fake.stop_writers.assert_called_once()
        self.fake.tls_probe.assert_called_once_with("finance.example.invalid")

    def test_conflicting_systemd_override_no_mutation(self):
        before = self.env.read_bytes()
        with (
            mock.patch.object(
                advanced, "unit_overrides", return_value={"DRD_ALLOW_REGISTRATION": "1"}
            ),
            self.assertRaises(OperationError),
        ):
            advanced.prepare_env_change(self.fake, self.args)
        self.assertEqual(self.env.read_bytes(), before)
        self.fake.stop_writers.assert_not_called()
        self.assertFalse(advanced.journal_path(self.fake).exists())

    def test_failed_activation_preserves_recovery_and_can_restore(self):
        before = self.env.read_bytes()
        self.fake.direct_probe.side_effect = [None, OperationError("fixture failure")]
        with (
            mock.patch.object(advanced, "unit_overrides", return_value={}),
            redirect_stdout(io.StringIO()),
            self.assertRaises(OperationError),
        ):
            advanced.prepare_env_change(self.fake, self.args)
        self.assertNotEqual(self.env.read_bytes(), before)
        journal = read_json(advanced.journal_path(self.fake))
        self.assertEqual(journal["old_sha"], hashlib.sha256(before).hexdigest())
        self.fake.direct_probe.side_effect = None
        with (
            mock.patch.object(advanced, "unit_overrides", return_value={}),
            redirect_stdout(io.StringIO()),
        ):
            advanced.recover_config(self.fake, SimpleNamespace(confirm="RECOVER_CONFIG"))
        self.assertEqual(self.env.read_bytes(), before)
        self.assertFalse(advanced.journal_path(self.fake).exists())

    def test_recovery_refuses_unknown_environment(self):
        with (
            mock.patch.object(advanced, "unit_overrides", return_value={}),
            mock.patch.object(
                advanced, "activate_env", side_effect=OperationError("fixture failure")
            ),
            redirect_stdout(io.StringIO()),
            self.assertRaises(OperationError),
        ):
            advanced.prepare_env_change(self.fake, self.args)
        self.env.write_bytes(b"DRD_SECRET_KEY=changed-outside-manager\n")
        with (
            mock.patch.object(advanced, "unit_overrides", return_value={}),
            self.assertRaises(OperationError),
        ):
            advanced.recover_config(self.fake, SimpleNamespace(confirm="RECOVER_CONFIG"))
        self.assertTrue(advanced.journal_path(self.fake).exists())
        self.fake.stop_writers.assert_not_called()

    def test_recovery_wrong_release_refused(self):
        write_json(
            advanced.journal_path(self.fake),
            {"kind": "environment", "active": "b" * 40, "domain": "finance.example.invalid"},
        )
        with self.assertRaises(OperationError):
            advanced.recover_config(self.fake, SimpleNamespace(confirm="RECOVER_CONFIG"))
        self.fake.stop_writers.assert_not_called()

    def test_domain_plan_does_not_change_domain(self):
        with redirect_stdout(io.StringIO()) as stream:
            advanced.execute(
                self.fake, SimpleNamespace(action="domain-plan", domain="new.example.invalid")
            )
        self.assertFalse(json.loads(stream.getvalue())["mutation"])
        self.fake.domain_available.assert_called_once_with("new.example.invalid")
        self.fake.sudo.assert_not_called()

    def test_schedule_journal_and_explicit_recovery(self):
        path = self.root / "timer.d" / "90-drd-finance-schedule.conf"
        self.fake.SYSTEMD = self.root
        old = advanced.schedule_text("02:00")
        self.fake.owned_file.return_value = old
        props = {
            "DropInPaths": str(path),
            "NeedDaemonReload": "no",
            "FragmentPath": str(self.root / TIMERS[1]),
        }
        args = SimpleNamespace(action="schedule-set", value="04:00", confirm="SCHEDULE")
        with (
            mock.patch.object(advanced, "schedule_path", return_value=path),
            mock.patch.object(advanced, "systemd_properties", return_value=props),
            mock.patch.object(
                advanced, "apply_schedule", side_effect=OperationError("fixture interruption")
            ),
            self.assertRaises(OperationError),
        ):
            advanced.prepare_schedule(self.fake, args)
        journal = read_json(advanced.journal_path(self.fake))
        self.assertEqual(journal["old"], old)
        self.assertEqual(journal["new"], advanced.schedule_text("04:00"))
        with (
            mock.patch.object(advanced, "schedule_path", return_value=path),
            mock.patch.object(advanced, "apply_schedule") as apply,
            redirect_stdout(io.StringIO()),
        ):
            advanced.recover_config(self.fake, SimpleNamespace(confirm="RECOVER_CONFIG"))
        apply.assert_called_once_with(self.fake, path, old, True)
        self.assertFalse(advanced.journal_path(self.fake).exists())

    def test_schedule_refuses_foreign_dropin(self):
        path = self.root / "timer.d" / "90-drd-finance-schedule.conf"
        self.fake.SYSTEMD = self.root
        props = {
            "DropInPaths": "/etc/systemd/system/other.conf",
            "NeedDaemonReload": "no",
            "FragmentPath": str(self.root / TIMERS[1]),
        }
        args = SimpleNamespace(action="schedule-set", value="04:00", confirm="SCHEDULE")
        with (
            mock.patch.object(advanced, "schedule_path", return_value=path),
            mock.patch.object(advanced, "systemd_properties", return_value=props),
            self.assertRaises(OperationError),
        ):
            advanced.prepare_schedule(self.fake, args)
        self.fake.publish_os.assert_not_called()
        self.assertFalse(advanced.journal_path(self.fake).exists())

    def test_schedule_apply_scopes_service_and_preserves_timer_state(self):
        self.fake.SYSTEMD = self.root
        path = self.root / "timer.d" / "90-drd-finance-schedule.conf"
        data = advanced.schedule_text("04:00")
        self.fake.owned_file.return_value = data
        props = {
            "DropInPaths": str(path),
            "NeedDaemonReload": "no",
            "FragmentPath": str(self.root / TIMERS[1]),
        }
        with mock.patch.object(advanced, "systemd_properties", return_value=props):
            advanced.apply_schedule(self.fake, path, data, True)
        self.fake.publish_os.assert_called_once_with(path, data)
        self.assertEqual(
            self.fake.sudo.call_args_list,
            [
                mock.call("systemctl", "stop", TIMERS[1]),
                mock.call("install", "-d", "-o", "root", "-g", "root", "-m", "0755", path.parent),
                mock.call("systemctl", "daemon-reload"),
                mock.call("systemctl", "start", TIMERS[1]),
            ],
        )

    def test_cleanup_preview_refuses_missing_live_links(self):
        self.fake.release_path.return_value = self.release
        with self.assertRaisesRegex(OperationError, "link mismatch"):
            advanced.verify_active_links(self.fake, self.fake.get_state.return_value)
