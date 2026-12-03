"""Access and navigation regressions for the unified workspace."""

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import UserModel


class WorkspaceAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = UserModel.objects.create_user("polish@example.invalid", "synthetic-password-16")
        cls.admin = UserModel.objects.create_superuser(
            "polish-admin@example.invalid", "synthetic-password-16"
        )

    def assert_admin_denied(self):
        for route in (
            "admin:index",
            "admin:login",
            "admin:accounts_usermodel_changelist",
            "admin:jsi18n",
        ):
            url = reverse(route)
            self.assertRedirects(self.client.get(url), reverse("home"))
            self.assertEqual(self.client.post(url).url, reverse("home"))

    def test_guest_admin_redirect(self):
        self.assert_admin_denied()

    def test_regular_admin_redirect_and_hidden_link(self):
        self.client.force_login(self.user)
        self.assert_admin_denied()
        panel = self.client.get(reverse("dashboard"))
        self.assertNotContains(panel, reverse("admin:index"))
        self.assertNotContains(panel, "مدیریت سامانه")

    def test_staff_access_and_link(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 200)
        self.assertContains(self.client.get(reverse("dashboard")), reverse("admin:index"))

    def test_sidebar_is_only_in_private_workspace(self):
        self.client.force_login(self.user)
        for route in ("home", "guide"):
            self.assertNotContains(self.client.get(reverse(route)), 'id="panel-sidebar"')
        for route in ("dashboard", "panel_guide", "import_file"):
            self.assertContains(self.client.get(reverse(route)), 'id="panel-sidebar"')

    def test_guide_and_single_transfer_page(self):
        self.assertContains(self.client.get(reverse("home")), reverse("guide"))
        self.assertContains(self.client.get(reverse("guide")), "مدیریت مالی، قدم به قدم")
        self.client.force_login(self.user)
        transfer = self.client.get(reverse("import_file"))
        self.assertContains(transfer, 'id="import"')
        self.assertContains(transfer, 'id="export"')
        self.assertContains(transfer, reverse("export_month", args=["xlsx"]))
        self.assertContains(transfer, "data-drop-zone")
        self.assertRedirects(
            self.client.get(reverse("export_center"), {"year": 1402, "month": 1}),
            reverse("import_file") + "?year=1402&month=1#export",
            fetch_redirect_response=False,
        )
