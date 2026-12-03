"""Regression tests for real token enforcement, local fonts and landing assets."""

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse


class AdminCsrfTests(TestCase):
    """Test login with a genuine CSRF cookie; force_login is not a substitute."""

    def setUp(self):
        self.email = "admin-ui-test@example.invalid"
        self.password = "Synthetic-only-Strong-342!"
        get_user_model().objects.create_superuser(email=self.email, password=self.password)

    def _submit(self, *, secure=False, origin=None, referer=None, include_token=True):
        client = Client(enforce_csrf_checks=True)
        url = reverse("login")
        page = client.get(url, secure=secure)
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page["Referrer-Policy"], "same-origin")
        token = client.cookies[settings.CSRF_COOKIE_NAME].value
        data = {"username": self.email, "password": self.password, "next": reverse("admin:index")}
        if include_token:
            data["csrfmiddlewaretoken"] = token
        headers = {}
        if origin is not None:
            headers["HTTP_ORIGIN"] = origin
        if referer is not None:
            headers["HTTP_REFERER"] = referer
        return client, client.post(url, data, secure=secure, **headers)

    def test_local_same_origin_login_then_admin_access(self):
        client, response = self._submit(origin="http://testserver")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(client.get(reverse("admin:index")).status_code, 200)

    def test_https_referer_fallback(self):
        client, response = self._submit(secure=True, referer="https://testserver/auth/login/")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(client.get(reverse("admin:index"), secure=True).status_code, 200)

    def test_null_or_external_origin_still_rejected(self):
        for origin in ("null", "https://external.example.invalid"):
            with self.subTest(origin=origin):
                _, response = self._submit(origin=origin)
                self.assertEqual(response.status_code, 403)
                if origin != "null":
                    self.assertNotContains(response, origin, status_code=403)

    def test_missing_token_still_rejected(self):
        _, response = self._submit(origin="http://testserver", include_token=False)
        self.assertEqual(response.status_code, 403)
        self.assertIn("no-store", response["Cache-Control"])

    def test_home_assets_and_privacy(self):
        response = self.client.get(reverse("home"))
        self.assertContains(response, "داده نمونه")
        self.assertContains(response, "icons/sprite.svg")
        self.assertContains(response, "css/typography.css")
        self.assertNotContains(response, self.email)
        self.assertIn("noindex", self.client.get(reverse("login"))["X-Robots-Tag"])
