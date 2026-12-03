"""Session, login, private cache and redirect tests."""

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import UserModel
from apps.authentication.models import LoginHistoryModel


class AuthenticationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = UserModel.objects.create_user("demo@example.invalid", "long-test-pass-123")

    def test_private_redirect_and_login(self):
        self.assertRedirects(
            self.client.get(reverse("dashboard")),
            "/auth/login/?next=/panel/dashboard/",
            fetch_redirect_response=False,
        )
        response = self.client.post(
            reverse("login") + "?next=https://example.invalid/",
            {"username": "DEMO@example.invalid", "password": "long-test-pass-123"},
        )
        self.assertRedirects(response, reverse("dashboard"), fetch_redirect_response=False)
        self.assertEqual(
            LoginHistoryModel.objects.filter(user=self.user, is_successful=True).count(), 1
        )
        dashboard = self.client.get(reverse("dashboard"))
        self.assertContains(dashboard, "داشبورد مالی")
        self.assertIn("no-store", dashboard["Cache-Control"])
        self.assertIn("noindex", dashboard["X-Robots-Tag"])

    def test_post_only_logout(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)
        self.assertRedirects(self.client.post(reverse("logout")), reverse("home"))
