"""Regression gates for central configuration, errors, request limits and privacy."""

import os
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from config.settings.app_config import AppConfig
from apps.core.formatting import english_digits, parse_amount, parse_persian_date
from apps.core.security.rate_limit import consume
from apps.core.views.errors import error_response


class FormattingTests(SimpleTestCase):
    def test_digits_and_toman(self):
        self.assertEqual(english_digits("۱۲٣"), "123")
        self.assertEqual(parse_amount("۱٬۲۳۴٬۵۶۷"), 1234567)
        for amount in ("1,23", "1.5", "-1", "0", "1e5", "99999999999999999999"):
            with self.assertRaises(ValidationError):
                parse_amount(amount)

    def test_jalali_date(self):
        self.assertEqual(parse_persian_date("۱۴۰۲/۰۱/۰۱").isoformat(), "2023-03-21")
        with self.assertRaises(ValidationError):
            parse_persian_date("1402/12/30")

    def test_env_admin_path_and_invalid_flags(self):
        with (
            TemporaryDirectory() as temp,
            patch.dict(
                os.environ,
                {"DRD_ADMIN_PATH": "finance-admin", "DRD_PUBLIC_ORIGIN": "https://example.invalid"},
            ),
        ):
            cfg = AppConfig.load(Path(temp))
            self.assertEqual(cfg.admin_path, "finance-admin/")
            if cfg.secret_key:
                self.assertNotIn(cfg.secret_key, repr(cfg))
            with patch.dict(os.environ, {"DRD_ADMIN_PATH": "auth"}):
                with self.assertRaises(ImproperlyConfigured):
                    AppConfig.load(Path(temp))

    def test_error_statuses(self):
        for code in (400, 401, 403, 404, 429, 500, 503):
            response = error_response(None, code)
            self.assertEqual(response.status_code, code)
            self.assertIn("noindex", response["X-Robots-Tag"])
            self.assertIn("no-store", response["Cache-Control"])


class SecurityTests(TestCase):
    def test_atomic_rate_counter(self):
        with patch("apps.core.security.rate_limit.time.time", return_value=120):
            self.assertTrue(consume("test", "demo", 2))
            self.assertTrue(consume("test", "demo", 2))
            self.assertFalse(consume("test", "demo", 2))
        with patch("apps.core.security.rate_limit.time.time", return_value=180):
            self.assertTrue(consume("test", "demo", 2))

    def test_http_rate_limit(self):
        with override_settings(APP_CONFIG=replace(settings.APP_CONFIG, rate_limit=2)):
            self.assertEqual(self.client.get(reverse("home")).status_code, 200)
            self.assertEqual(self.client.get(reverse("home")).status_code, 200)
            response = self.client.get(reverse("home"))
            self.assertEqual(response.status_code, 429)
            self.assertEqual(response["Retry-After"], "60")

    def test_csrf_and_404(self):
        client = Client(enforce_csrf_checks=True)
        response = client.post(
            reverse("login"), {"username": "demo@example.invalid", "password": "synthetic"}
        )
        self.assertEqual(response.status_code, 403)
        self.assertIn("noindex", response["X-Robots-Tag"])
        self.assertEqual(client.get("/missing-private-url/").status_code, 404)

    def test_metadata_and_robots(self):
        response = self.client.get(reverse("home"))
        self.assertContains(response, 'property="og:image"')
        self.assertContains(response, 'rel="manifest"')
        login = self.client.get(reverse("login"))
        self.assertIn("noindex", login["X-Robots-Tag"])
        self.assertContains(login, "noindex")
        sitemap = self.client.get(reverse("sitemap"))
        self.assertNotContains(sitemap, "/panel/")
        self.assertNotContains(sitemap, "/auth/")
        manifest = self.client.get(reverse("manifest")).json()
        self.assertEqual(manifest["display"], "standalone")
        worker = self.client.get(reverse("service_worker"))
        self.assertEqual(worker["Service-Worker-Allowed"], "/")
