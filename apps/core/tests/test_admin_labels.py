"""Native admin naming, sidebar operations and permission boundaries."""

from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import UserModel
from apps.core.templatetags.admin_labels import admin_display_name


class AdminLabelsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = UserModel.objects.create_superuser(
            "labels-admin@example.invalid", "Synthetic-labels-932!"
        )
        cls.staff = UserModel.objects.create_user(
            "labels-staff@example.invalid", "Synthetic-labels-932!", role="admin"
        )
        cls.staff.user_permissions.add(
            Permission.objects.get(content_type__app_label="finance", codename="view_categorymodel")
        )

    def test_native_root_names_and_operations(self):
        self.client.force_login(self.owner)
        page = self.client.get(reverse("admin:index"))
        for name in ("Users", "Login Histories", "Categories", "Transactions"):
            self.assertContains(page, f">{name}</a>")
        self.assertContains(page, 'id="admin-operations"', count=1)
        self.assertNotContains(page, ">User models</a>")
        self.assertContains(page, "Recent actions")

    def test_sidebar_uses_same_names_and_operations(self):
        self.client.force_login(self.owner)
        page = self.client.get(reverse("admin:finance_categorymodel_changelist"))
        self.assertContains(page, 'id="nav-sidebar"')
        self.assertContains(page, ">Users</a>")
        self.assertContains(page, ">Transactions</a>")
        self.assertContains(page, 'id="admin-operations"', count=1)

    def test_staff_gets_only_allowed_labels_and_no_operations(self):
        self.client.force_login(self.staff)
        page = self.client.get(reverse("admin:finance_categorymodel_changelist"))
        self.assertContains(page, ">Categories</a>")
        self.assertNotContains(page, 'id="admin-operations"')
        self.assertNotContains(page, reverse("operations:center"))

    def test_unknown_model_keeps_native_name(self):
        self.assertEqual(admin_display_name({"object_name": "Group", "name": "Groups"}), "Groups")
