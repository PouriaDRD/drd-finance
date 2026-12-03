"""Role, privilege, registration and explicit administrator provisioning gates."""

from dataclasses import replace

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import UserModel


class AccountWorkflowTests(TestCase):
    def test_role_contract(self):
        ordinary = UserModel.objects.create_user(
            "ordinary@example.invalid", "synthetic-password-long"
        )
        staff = UserModel.objects.create_user(
            "staff@example.invalid", "synthetic-password-long", role="admin"
        )
        admin = UserModel.objects.create_superuser(
            "super@example.invalid", "synthetic-password-long"
        )
        self.assertFalse(ordinary.is_staff)
        self.assertTrue(staff.is_staff)
        self.assertFalse(staff.is_superuser)
        self.assertTrue(admin.is_superuser)

    def test_registration_never_accepts_role(self):
        with override_settings(APP_CONFIG=replace(settings.APP_CONFIG, registration=True)):
            response = self.client.post(
                reverse("register"),
                {
                    "email": "new@example.invalid",
                    "name": "Synthetic",
                    "password1": "Synthetic-strong-password-789",
                    "password2": "Synthetic-strong-password-789",
                    "role": "superuser",
                    "is_superuser": "1",
                },
            )
            self.assertEqual(response.status_code, 302)
            user = UserModel.objects.get(email="new@example.invalid")
            self.assertEqual(user.role, "user")
            self.assertFalse(user.is_staff)

    def test_configure_admin_refuses_elevation(self):
        UserModel.objects.create_user("ordinary@example.invalid", "synthetic-password-long")
        cfg = replace(
            settings.APP_CONFIG,
            admin_email="ordinary@example.invalid",
            admin_password="Synthetic-admin-strong-789",
        )
        with override_settings(APP_CONFIG=cfg), self.assertRaises(CommandError):
            call_command("configure_admin", "--apply")
        self.assertFalse(UserModel.objects.get(email=cfg.admin_email).is_superuser)

    def test_explicit_admin_provisioning(self):
        cfg = replace(
            settings.APP_CONFIG,
            admin_email="new-admin@example.invalid",
            admin_password="Synthetic-admin-strong-789",
        )
        with override_settings(APP_CONFIG=cfg):
            call_command("configure_admin", "--apply")
        user = UserModel.objects.get(email=cfg.admin_email)
        self.assertTrue(user.is_superuser)
        self.assertTrue(user.check_password(cfg.admin_password))
