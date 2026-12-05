"""Synthetic local I03 contracts; no real service, DNS, sudo or production access."""

import io
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from apps.operations import service_snapshot as snapshot
from apps.operations.engine import Engine
from apps.operations.presentation import backup_rows
from apps.operations.storage import OperationBusy, OperationError, read_json, write_json
from deploy import advanced, domain, manager_handoff, menu
from deploy.render import BACKUP, SERVICE, TIMERS, WORKER


class SnapshotTests(unittest.TestCase):
    def test_idle_oneshot_not_failure(self):
        row = {"active": "inactive", "sub": "dead", "result": "success"}
        self.assertEqual(snapshot.display_state(WORKER, row, recent=True), "Idle")
        self.assertEqual(snapshot.display_state(SERVICE, row, recent=True), "Inactive")
        self.assertEqual(snapshot.display_state(BACKUP, row, recent=False), "Unknown (stale)")

    def test_failure_and_missing_result_distinct(self):
        self.assertEqual(
            snapshot.display_state(
                WORKER, {"active": "inactive", "result": "exit-code"}, recent=True
            ),
            "Failed",
        )
        self.assertEqual(
            snapshot.display_state(WORKER, {"active": "inactive"}, recent=True),
            "Inactive (result unknown)",
        )

    def test_query_is_bounded_and_allowlisted(self):
        raw = b"Id=drd-finance.service\nActiveState=active\nSubState=running\nResult=success\n\nId=foreign.service\nActiveState=active\n\nId=drd-finance-backup.service\nActiveState=inactive\nSubState=dead\nResult=success\n"
        run = mock.Mock(return_value=subprocess.CompletedProcess([], 0, stdout=raw))
        rows = snapshot.query_units(run)
        self.assertEqual(set(rows), set(snapshot.UNITS))
        self.assertEqual(rows[SERVICE]["active"], "active")
        self.assertEqual(rows[BACKUP]["result"], "success")
        self.assertEqual(run.call_args.kwargs["timeout"], 5)
        self.assertEqual(run.call_count, 1)

    def test_refresh_throttle_and_failed_collection_preserves_previous(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / ".operations").mkdir(mode=0o700)
            write_json(
                root / ".deploy-state",
                {"domain": "old.example.com", "active": "a" * 40, "port": 18641},
            )
            at = datetime(2026, 12, 5, tzinfo=timezone.utc)
            query = mock.Mock(return_value={SERVICE: {"active": "active", "result": "success"}})
            with (
                mock.patch.object(snapshot, "ROOT", root),
                mock.patch.object(snapshot.sys, "platform", "linux"),
            ):
                value = snapshot.refresh(root, now=at, query=query, tls=lambda _: "unavailable")
                self.assertEqual(value["active"], "a" * 40)
                self.assertIsNone(
                    snapshot.refresh(root, now=at + timedelta(seconds=119), query=query)
                )
                self.assertEqual(query.call_count, 1)
                with self.assertRaises(RuntimeError):
                    snapshot.refresh(root, now=at + timedelta(seconds=120), query=lambda: {})
                self.assertEqual(read_json(root / ".operations/system-health.json"), value)

    def test_collector_failure_is_not_job_failure(self):
        with mock.patch.object(
            snapshot, "refresh", side_effect=subprocess.TimeoutExpired("systemctl", 5)
        ):
            self.assertFalse(snapshot.scheduled_refresh(Path(".")))

    def test_unknown_root_no_subprocess(self):
        query = mock.Mock()
        self.assertIsNone(snapshot.refresh(Path("."), query=query))
        query.assert_not_called()

    def test_private_configuration_journal_blocks_queue(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = Engine(Path(tmp).resolve())
            write_json(engine.ops / "manager-config.json", {"kind": "domain"})
            with self.assertRaises(OperationBusy):
                engine._ready()

    def test_verification_history_not_current_integrity(self):
        rows = backup_rows(
            [{"backup_id": "a", "modified": 0}, {"backup_id": "b", "modified": 0}],
            [
                {"operation": "verify", "state": "failed", "backup_id": "a"},
                {"operation": "verify", "state": "succeeded", "backup_id": "a"},
            ],
        )
        self.assertEqual(rows[0]["verification"], "Verification: failed")
        self.assertEqual(rows[1]["verification"], "Not in recent history")
        self.assertEqual(rows[0]["modified_at"].tzinfo, timezone.utc)


class DomainTests(unittest.TestCase):
    def setUp(self):
        self.old = {
            "domain": "old.example.com",
            "active": "a" * 40,
            "port": 18641,
            "previous": "b" * 40,
            "previous_schema": None,
        }
        self.new = {**self.old, "domain": "new.example.com"}
        self.journal = {"kind": "domain", "old": self.old, "new": self.new, "timers": [TIMERS[0]]}

    def test_journal_preserves_identity(self):
        self.assertEqual(domain.states(self.journal), (self.old, self.new))
        for new in (
            {**self.new, "port": 18642},
            {**self.new, "active": "c" * 40},
            {**self.new, "domain": "bad;command"},
        ):
            with self.subTest(new=new), self.assertRaises((ValueError, OperationError)):
                domain.states({**self.journal, "new": new})

    def test_wrong_timer_refused(self):
        with self.assertRaises(OperationError):
            domain.states({**self.journal, "timers": ["nginx.service"]})

    def test_dns_resolution_is_bounded_and_public(self):
        manager = mock.Mock()
        manager.output.return_value = "8.8.8.8 STREAM example.com"
        domain.dns_preflight(manager, self.new["domain"])
        manager.output.assert_called_once_with("getent", "ahosts", self.new["domain"], timeout=10)
        manager.output.return_value = "127.0.0.1 STREAM example.com"
        with self.assertRaises(OperationError):
            domain.dns_preflight(manager, self.new["domain"])

    def test_certificate_preflight_no_issuance(self):
        manager = mock.Mock()
        domain.certificate_preflight(manager, self.new["domain"])
        self.assertEqual(manager.sudo.call_count, 3)
        self.assertEqual(manager.sudo.call_args_list[0].args[:2], ("openssl", "verify"))
        with self.assertRaises(OperationError):
            domain.certificate_preflight(manager, "../../bad")

    def test_effective_domain_rejects_override(self):
        manager = SimpleNamespace(SYSTEMD=Path("/etc/systemd/system"))

        def props(_, unit, *names):
            return {
                "FragmentPath": str(manager.SYSTEMD / unit),
                "NeedDaemonReload": "no",
                "DropInPaths": "",
                "Environment": "DRD_PUBLIC_ORIGIN=https://old.example.com DRD_ALLOWED_HOSTS=old.example.com",
                "EnvironmentFiles": "",
                "PassEnvironment": "",
                "UnsetEnvironment": "",
            }

        with mock.patch.object(advanced, "systemd_properties", side_effect=props):
            domain.effective_domain(manager, self.old["domain"])
            with self.assertRaises(OperationError):
                domain.effective_domain(manager, self.new["domain"])

    def test_cutover_and_failed_activation(self):
        for fail in (False, True):
            with self.subTest(fail=fail), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                manager = mock.Mock()
                manager.SYSTEMD = root
                manager.STATE = root / ".deploy-state"
                manager.get_state.return_value = self.old
                manager.unit_state.return_value = "active"
                manager.release_path.return_value = root
                with (
                    mock.patch.object(advanced, "verify_active_links"),
                    mock.patch.object(domain, "known_configuration"),
                    mock.patch.object(domain, "verify_dropins"),
                    mock.patch.object(domain, "effective_domain"),
                    mock.patch.object(
                        advanced, "systemd_properties", return_value={"DropInPaths": ""}
                    ),
                    mock.patch.object(advanced, "finish_journal") as finish,
                ):
                    if fail:
                        manager.direct_probe.side_effect = OperationError(
                            "synthetic readiness failure"
                        )
                        with self.assertRaises(OperationError):
                            domain.activate(manager, self.journal, self.new)
                        self.assertFalse(manager.STATE.exists())
                        finish.assert_not_called()
                        self.assertEqual(
                            manager.nginx_config.call_args, mock.call(self.new, maintenance=True)
                        )
                    else:
                        domain.activate(manager, self.journal, self.new)
                        self.assertEqual(read_json(manager.STATE), self.new)
                        finish.assert_called_once_with(manager)
                        manager.sudo.assert_any_call("systemctl", "start", TIMERS[0])
                        self.assertNotIn(
                            mock.call("systemctl", "start", TIMERS[1]), manager.sudo.call_args_list
                        )

    def test_recover_targets_previous_domain_only(self):
        manager = mock.Mock()
        with (
            mock.patch.object(domain, "certificate_preflight") as cert,
            mock.patch.object(domain, "activate") as activate,
            redirect_stdout(io.StringIO()),
        ):
            domain.recover(manager, self.journal)
        cert.assert_called_once_with(manager, self.old["domain"])
        activate.assert_called_once_with(manager, self.journal, self.old)

    def test_domain_switch_not_read_only_and_menu_confirms(self):
        self.assertIn("domain-switch", advanced.ACTIONS)
        self.assertNotIn("domain-switch", advanced.READ_ONLY)
        item = next(
            item for _, items in menu.GROUPS for item in items if item.action == "domain-switch"
        )
        self.assertIsNone(
            menu.arguments(item, mock.Mock(side_effect=["new.example.com", "NO"]), mock.Mock())
        )
        args = menu.arguments(
            item, mock.Mock(side_effect=["new.example.com", "SWITCH_DOMAIN"]), mock.Mock()
        )
        self.assertEqual(
            args, ["domain-switch", "--domain", "new.example.com", "--confirm", "SWITCH_DOMAIN"]
        )


class HandoffTests(unittest.TestCase):
    def test_known_launcher_and_refusal(self):
        path = mock.Mock()
        path.lstat.return_value.st_mode = 0o100700
        with mock.patch.object(manager_handoff, "regular", return_value=manager_handoff.LAUNCHER):
            manager_handoff.verify_launcher(path)
        with mock.patch.object(manager_handoff, "regular", return_value=b"unexpected"):
            with self.assertRaises(OperationError):
                manager_handoff.verify_launcher(path)

    def test_confirmation_required_before_any_host_operation(self):
        with mock.patch.object(manager_handoff.manager, "host_guard") as guard:
            with self.assertRaises(OperationError):
                manager_handoff.handoff("a" * 40, "NO", Path("."))
            guard.assert_not_called()
