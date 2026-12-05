"""Account writes and the offline shell must preserve existing security boundaries."""

from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import Permission
from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.enums import UserRole, UserStatus
from apps.accounts.models import UserModel
from apps.authentication.forms import RegisterForm
from apps.finance.services.category import save_category
from apps.finance.services.transaction import create_transaction
from apps.finance.models import TransactionModel
from datetime import date


class AccountManagementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = UserModel.objects.create_superuser(
            "owner@example.invalid", "Synthetic-owner-932!"
        )
        cls.user = UserModel.objects.create_user("member@example.invalid", "Synthetic-member-932!")
        cls.staff = UserModel.objects.create_user(
            "staff@example.invalid", "Synthetic-staff-932!", role=UserRole.ADMIN
        )
        cls.staff.user_permissions.set(
            Permission.objects.filter(
                content_type__app_label="accounts", content_type__model="usermodel"
            )
        )

    def setUp(self):
        self.client.force_login(self.owner)

    def test_create_and_update_role(self):
        data = {
            "email": "NEW@example.invalid",
            "name": "Synthetic",
            "role": "admin",
            "status": "active",
            "password1": "Temporary-Strong-942!",
            "password2": "Temporary-Strong-942!",
        }
        add = reverse("admin:accounts_usermodel_add")
        self.assertContains(self.client.get(add), "password1")
        response = self.client.post(add, data)
        self.assertEqual(response.status_code, 302)
        user = UserModel.objects.get(email="new@example.invalid")
        self.assertTrue(user.check_password(data["password1"]))
        self.assertTrue(user.is_staff)
        self.assertFalse(user.is_superuser)
        change = reverse("admin:accounts_usermodel_change", args=[user.pk])
        response = self.client.post(
            change,
            {"email": user.email, "name": "Updated", "role": "superuser", "status": "active"},
        )
        self.assertEqual(response.status_code, 302)
        user.refresh_from_db()
        self.assertTrue(user.is_superuser)
        self.assertEqual(user.name, "Updated")
        response = self.client.post(
            change, {"email": user.email, "name": user.name, "role": "user", "status": "banned"}
        )
        self.assertEqual(response.status_code, 302)
        user.refresh_from_db()
        self.assertFalse(user.is_superuser)
        self.assertFalse(user.is_active)

    def test_password_change_validated_and_not_disclosed(self):
        url = reverse("admin:accounts_usermodel_password", args=[self.user.pk])
        page = self.client.get(url)
        self.assertContains(page, 'name="csrfmiddlewaretoken"')
        self.assertNotContains(page, self.user.password)
        self.assertEqual(
            self.client.post(url, {"new_password1": "123", "new_password2": "123"}).status_code, 200
        )
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Synthetic-member-932!"))
        self.assertEqual(
            self.client.post(
                url,
                {
                    "new_password1": "Replacement-Strong-832!",
                    "new_password2": "Replacement-Strong-832!",
                },
            ).status_code,
            302,
        )
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Replacement-Strong-832!"))

    def test_account_delete_cascade_requires_confirmation(self):
        category = save_category(user=self.user, name="Synthetic", kind="expense")
        row = create_transaction(
            user=self.user, category_id=category.pk, amount=100, date=date(2023, 3, 21)
        )
        url = reverse("admin:accounts_usermodel_delete", args=[self.user.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertTrue(TransactionModel.objects.filter(pk=row.pk).exists())
        self.assertEqual(self.client.post(url, {"post": "yes"}).status_code, 302)
        self.assertFalse(UserModel.objects.filter(pk=self.user.pk).exists())
        self.assertFalse(TransactionModel.objects.filter(pk=row.pk).exists())

    def test_self_protection(self):
        change = reverse("admin:accounts_usermodel_change", args=[self.owner.pk])
        response = self.client.post(
            change, {"email": self.owner.email, "name": "Owner", "role": "user", "status": "banned"}
        )
        self.assertEqual(response.status_code, 302)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.is_superuser)
        self.assertEqual(self.owner.role, UserRole.SUPERUSER)
        self.assertEqual(self.owner.status, UserStatus.ACTIVE)
        delete = reverse("admin:accounts_usermodel_delete", args=[self.owner.pk])
        self.assertEqual(self.client.post(delete, {"post": "yes"}).status_code, 403)

    def test_staff_cannot_write_even_with_model_permissions(self):
        self.client.force_login(self.staff)
        for route, args in (
            ("admin:accounts_usermodel_add", []),
            ("admin:accounts_usermodel_change", [self.user.pk]),
            ("admin:accounts_usermodel_delete", [self.user.pk]),
            ("admin:accounts_usermodel_password", [self.user.pk]),
        ):
            self.assertEqual(self.client.post(reverse(route, args=args), {}).status_code, 403)
        self.assertContains(
            self.client.get(reverse("admin:accounts_usermodel_changelist")), self.user.email
        )

    def test_password_change_requires_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        url = reverse("admin:accounts_usermodel_password", args=[self.user.pk])
        self.assertEqual(
            client.post(
                url,
                {
                    "new_password1": "Replacement-Strong-832!",
                    "new_password2": "Replacement-Strong-832!",
                },
            ).status_code,
            403,
        )

    def test_registration_labels(self):
        form = RegisterForm()
        self.assertEqual(form.fields["email"].label, "ایمیل")
        self.assertEqual(form.fields["name"].label, "نام")

    def test_offline_shell_has_no_private_data(self):
        shell = (Path(settings.BASE_DIR) / "static/offline.html").read_text(encoding="utf-8")
        self.assertIn("data-retry", shell)
        self.assertIn('data-theme="system"', shell)
        self.assertIn("noindex", shell)
        self.assertNotIn("csrfmiddlewaretoken", shell)
        worker = self.client.get(reverse("service_worker"))
        self.assertContains(worker, 'const cacheName = "drd-finance-public-v6";')
        self.assertNotContains(worker, "drd-finance-public-v4")
        self.assertContains(worker, "skipWaiting")
