"""Keep the public navigation minimal without changing authentication policy."""

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import UserModel


class AuthPresentationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = UserModel.objects.create_user("auth-ui@example.invalid", "synthetic-password-16")

    def test_guest_header_and_login_form(self):
        response = self.client.get(reverse("login"), {"next": reverse("transactions")})
        self.assertContains(response, 'data-auth-page="login"')
        self.assertContains(response, 'name="csrfmiddlewaretoken"')
        self.assertContains(response, 'name="next"')
        self.assertContains(response, "data-password-toggle")
        header = response.content.decode().split("data-site-header>", 1)[1].split("</header>", 1)[0]
        self.assertNotIn(reverse("login"), header)
        self.assertIn(reverse("guide"), header)
        self.assertIn(reverse("downloads"), header)
        self.assertLess(header.index("data-theme-toggle"), header.index("header-brand"))
        self.assertContains(self.client.get(reverse("home")), reverse("login"))

    def test_logout_keeps_post_and_csrf(self):
        self.client.force_login(self.user)
        panel = self.client.get(reverse("dashboard"))
        self.assertContains(panel, 'id="logout-dialog"')
        self.assertContains(panel, "data-logout-dismiss")
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)
        self.assertRedirects(self.client.post(reverse("logout")), reverse("home"))

    def test_public_layout_has_no_private_navigation(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("home"))
        self.assertNotContains(response, 'id="panel-sidebar"')
        self.assertNotContains(response, 'id="logout-dialog"')
        self.assertContains(response, reverse("guide"))
