"""Integration gates for proxy-aware authentication and default-on registration."""

import io
import json
import os
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.core.management import call_command, CommandError
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import UserModel
from apps.authentication.models import LoginHistoryModel
from apps.core.security.rate_limit import client_address
from apps.operations.storage import OperationBusy, OperationError
from config.settings.app_config import AppConfig

PASSWORD = "Synthetic-auth-i01-932!"
UA = "Mozilla Windows NT 10.0 Chrome/123.0 Safari/1 Edg/124.2"


class AuthMetadataIntegrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.member = UserModel.objects.create_user("i01-owner@example.invalid", PASSWORD)

    def test_login_and_rate_limit_share_canonical_address(self):
        with override_settings(APP_CONFIG=replace(settings.APP_CONFIG, trust_proxy=True)):
            request = RequestFactory().get(
                "/", REMOTE_ADDR="::ffff:127.0.0.1", HTTP_X_REAL_IP="2001:0db8::2"
            )
            self.assertEqual(client_address(request), "2001:db8::2")
            response = self.client.post(
                reverse("login"),
                {"username": self.member.email, "password": PASSWORD},
                REMOTE_ADDR="::ffff:127.0.0.1",
                HTTP_X_REAL_IP="2001:0db8::2",
                HTTP_USER_AGENT=UA,
            )
        self.assertRedirects(response, reverse("dashboard"), fetch_redirect_response=False)
        row = LoginHistoryModel.objects.get(user=self.member)
        self.assertEqual(row.ip_address, "2001:db8::2")
        self.assertEqual(row.device, "Desktop")
        self.assertEqual(row.browser, "Microsoft Edge 124.2")
        self.assertEqual(row.operating_system, "Windows NT 10.0")
        self.assertIsNone(row.country)
        self.assertIsNone(row.city)

    def test_untrusted_forwarded_headers_do_not_change_history(self):
        with override_settings(APP_CONFIG=replace(settings.APP_CONFIG, trust_proxy=True)):
            response = self.client.post(
                reverse("login"),
                {"username": self.member.email, "password": PASSWORD},
                REMOTE_ADDR="198.51.100.8",
                HTTP_X_REAL_IP="203.0.113.9",
                HTTP_X_FORWARDED_FOR="203.0.113.7",
                HTTP_FORWARDED="for=203.0.113.6",
            )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(LoginHistoryModel.objects.get(user=self.member).ip_address, "198.51.100.8")

    def test_invalid_proxy_value_records_unknown_without_crashing(self):
        with override_settings(APP_CONFIG=replace(settings.APP_CONFIG, trust_proxy=True)):
            response = self.client.post(
                reverse("login"),
                {"username": self.member.email, "password": PASSWORD},
                REMOTE_ADDR="127.0.0.1",
                HTTP_X_REAL_IP="192.0.2.1, 192.0.2.2",
            )
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(LoginHistoryModel.objects.get(user=self.member).ip_address)

    def test_signup_records_metadata_and_does_not_elevate(self):
        with override_settings(
            APP_CONFIG=replace(settings.APP_CONFIG, registration=True, trust_proxy=True)
        ):
            response = self.client.post(
                reverse("register"),
                {
                    "email": "i01-new@example.invalid",
                    "name": "Synthetic",
                    "password1": PASSWORD,
                    "password2": PASSWORD,
                    "role": "superuser",
                    "is_superuser": "1",
                },
                REMOTE_ADDR="127.0.0.1",
                HTTP_X_REAL_IP="203.0.113.20",
                HTTP_USER_AGENT=UA,
            )
        self.assertEqual(response.status_code, 302)
        user = UserModel.objects.get(email="i01-new@example.invalid")
        self.assertFalse(user.is_superuser)
        row = LoginHistoryModel.objects.get(user=user)
        self.assertEqual(row.ip_address, "203.0.113.20")
        self.assertEqual(row.browser, "Microsoft Edge 124.2")
        self.assertTrue(row.is_successful)

    def test_failed_unknown_and_known_attempts_keep_generic_audit(self):
        for name in (self.member.email, "unknown-i01@example.invalid"):
            with self.subTest(name=name), self.assertLogs("drd.security", level="WARNING") as logs:
                response = self.client.post(
                    reverse("login"), {"username": name, "password": "wrong-password"}
                )
                self.assertEqual(response.status_code, 200)
                self.assertTrue(
                    any(record.getMessage() == "auth.login.failed" for record in logs.records)
                )
                self.assertNotIn(name, " ".join(logs.output))
        self.assertFalse(LoginHistoryModel.objects.exists())

    def test_standard_browser_icon_aliases_and_private_unknown_path(self):
        for route, asset in (
            ("favicon", "favicon.ico"),
            ("apple_icon", "icon-180.png"),
            ("apple_icon_precomposed", "icon-180.png"),
        ):
            response = self.client.get(reverse(route))
            self.assertEqual(response.status_code, 302)
            self.assertEqual(response["Location"], "/static/brand/" + asset)
        self.assertEqual(self.client.get("/unmatched-private-fixture/").status_code, 404)


class ConfigAndWorkerTests(SimpleTestCase):
    def test_registration_default_and_explicit_override(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            base = Path(tmp).resolve()
            root = base / "data"
            root.mkdir()
            os.environ["DRD_DATA_ROOT"] = str(root)
            self.assertTrue(AppConfig.load(base).registration)
            (root / ".env").write_text(
                "DRD_ALLOW_REGISTRATION=0\nDRD_ADMIN_PATH=custom-finance\n", encoding="utf-8"
            )
            cfg = AppConfig.load(base)
            self.assertFalse(cfg.registration)
            self.assertEqual(cfg.admin_path, "custom-finance/")
            # Process environment retains precedence, even when explicitly enabled.
            os.environ["DRD_ALLOW_REGISTRATION"] = "1"
            self.assertTrue(AppConfig.load(base).registration)

    def test_only_unaddressed_worker_defers_on_busy(self):
        with (
            TemporaryDirectory() as tmp,
            patch(
                "apps.operations.management.commands.finance_ops.data_root",
                return_value=Path(tmp).resolve(),
            ),
        ):
            with patch("apps.operations.engine.Engine.work", side_effect=OperationBusy("busy")):
                stdout = io.StringIO()
                call_command("finance_ops", "worker", stdout=stdout)
                self.assertEqual(
                    json.loads(stdout.getvalue()), {"state": "deferred", "code": "operation_busy"}
                )
                with self.assertRaises(CommandError):
                    call_command("finance_ops", "worker", id="explicit-job", stdout=io.StringIO())
            with patch(
                "apps.operations.engine.Engine.work", side_effect=OperationError("journal pending")
            ):
                with self.assertRaises(CommandError):
                    call_command("finance_ops", "worker", stdout=io.StringIO())
