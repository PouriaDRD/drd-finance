"""Local administrator command and typed backup-retention contract."""

import io
import json
import os
import tempfile
from pathlib import Path
from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase

from apps.accounts.enums import UserStatus
from apps.accounts.models import UserModel
from config.settings.app_config import AppConfig


class ManagerConfigTests(SimpleTestCase):
    def test_retention_range(self):
        with tempfile.TemporaryDirectory() as temp:
            for value, expected in (("2", 2), ("14", 14), ("90", 90)):
                with mock.patch.dict(os.environ, {"DRD_BACKUP_KEEP": value}):
                    self.assertEqual(AppConfig.load(Path(temp)).backup_keep, expected)
            for value in ("1", "91", "bad"):
                with (
                    mock.patch.dict(os.environ, {"DRD_BACKUP_KEEP": value}),
                    self.assertRaises(ImproperlyConfigured),
                ):
                    AppConfig.load(Path(temp))


class ManagerAdminTests(TestCase):
    def setUp(self):
        self.user = UserModel.objects.create_superuser(
            "admin@example.invalid", password="Synthetic-old-credential-573!"
        )
        self.other = UserModel.objects.create_user(
            "normal@example.invalid", password="Synthetic-other-credential-412!"
        )

    def test_metadata_only(self):
        out = io.StringIO()
        call_command("finance_manager_admin", "list", stdout=out)
        self.assertEqual(
            json.loads(out.getvalue()),
            [
                {
                    "email": self.user.email,
                    "role": "superuser",
                    "status": "active",
                    "is_superuser": True,
                }
            ],
        )
        self.assertNotIn(self.user.password, out.getvalue())

    def test_password_requires_interactive_terminal(self):
        before = self.user.password
        with mock.patch("sys.stdin.isatty", return_value=False), self.assertRaises(CommandError):
            call_command("finance_manager_admin", "password", email=self.user.email)
        self.user.refresh_from_db()
        self.assertEqual(before, self.user.password)

    def test_password_only_active_superuser(self):
        new = "Synthetic-unique-credential-934!"
        with (
            mock.patch("sys.stdin.isatty", return_value=True),
            mock.patch("sys.stderr.isatty", return_value=True),
            mock.patch("getpass.getpass", return_value=new),
        ):
            with self.assertRaises(CommandError):
                call_command("finance_manager_admin", "password", email=self.other.email)
            call_command(
                "finance_manager_admin", "password", email=self.user.email, stdout=io.StringIO()
            )
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(new))
        self.assertTrue(self.user.is_superuser)
        self.assertEqual(self.user.status, UserStatus.ACTIVE)
