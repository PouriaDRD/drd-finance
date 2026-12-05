"""Public downloads, manifest identity and consistent unitless table values."""

import re
from datetime import date
from dataclasses import replace
from uuid import uuid4

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import UserModel
from apps.core.formatting import toman, toman_number
from apps.finance.services.category import save_category
from apps.finance.services.transaction import create_transaction


class PresentationP00Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = UserModel.objects.create_user("p00@example.invalid", "Synthetic-p00-932!")
        category = save_category(user=cls.owner, name="P00 fixture", kind="expense")
        create_transaction(
            user=cls.owner, category_id=category.pk, amount=210000, date=date(2023, 3, 21)
        )

    def test_exact_money_format_preserves_sign_and_unit_outside_table(self):
        self.assertEqual(toman_number(-210000), "-۲۱۰٬۰۰۰")
        self.assertEqual(toman_number(0), "۰")
        self.assertEqual(toman_number(2**63 - 1), "۹٬۲۲۳٬۳۷۲٬۰۳۶٬۸۵۴٬۷۷۵٬۸۰۷")
        self.assertEqual(toman(-210000), "-۲۱۰٬۰۰۰ تومان")

    def test_financial_tables_do_not_repeat_unit(self):
        self.client.force_login(self.owner)
        for route in ("transactions", "dashboard", "reports"):
            with self.subTest(route=route):
                response = self.client.get(reverse(route), {"year": 1402, "month": 1})
                self.assertEqual(response.status_code, 200)
                tables = re.findall(r"<table\b.*?</table>", response.content.decode(), re.S)
                cells = [
                    cell
                    for table in tables
                    for cell in re.findall(r"<td\b[^>]*>.*?</td>", table, re.S)
                ]
                money = [cell for cell in cells if "money-column" in cell or "amount-cell" in cell]
                self.assertTrue(money)
                self.assertTrue(all("تومان" not in cell for cell in money))
                self.assertContains(response, "مبلغ (تومان)")
                self.assertContains(response, "-۲۱۰٬۰۰۰")
                self.assertNotContains(response, "direction-label")

    def test_import_preview_uses_numeric_amount_and_unit_in_header(self):
        self.client.force_login(self.owner)
        raw = (
            "id,date,persian_date,type,category,amount_toman,description\n"
            f"{uuid4()},2023-03-21,1402/01/01,expense,P00 fixture,-210000,synthetic\n"
        ).encode()
        response = self.client.post(
            reverse("import_file"),
            {"action": "preview", "file": SimpleUploadedFile("p00.csv", raw)},
        )
        self.assertContains(response, "مبلغ (تومان)")
        self.assertContains(response, "-۲۱۰٬۰۰۰</bdi>")
        self.assertNotContains(response, "-۲۱۰٬۰۰۰ تومان</bdi>")

    @override_settings(DEBUG=False)
    def test_downloads_public_seo_and_manifest_start(self):
        response = self.client.get(reverse("downloads"))
        self.assertContains(response, "Android")
        self.assertContains(response, "iPhone")
        self.assertContains(response, "Windows")
        self.assertContains(response, "macOS")
        self.assertContains(response, 'href="/downloads/" aria-current="page"')
        self.assertContains(response, settings.APP_CONFIG.public_origin + reverse("downloads"))
        self.assertNotIn("noindex", response.get("X-Robots-Tag", ""))
        self.assertContains(self.client.get(reverse("sitemap")), "/downloads/")
        self.assertContains(self.client.get(reverse("robots")), "Allow: /downloads/$")
        manifest = self.client.get(reverse("manifest"))
        self.assertEqual(manifest.json()["id"], "/")
        self.assertEqual(manifest.json()["start_url"], reverse("dashboard"))
        self.assertEqual(manifest.json()["scope"], "/")
        self.assertIn("no-cache", manifest["Cache-Control"])
        self.assertRedirects(
            self.client.get(reverse("dashboard")),
            reverse("login") + "?next=/panel/dashboard/",
            fetch_redirect_response=False,
        )
        self.client.force_login(self.owner)
        self.assertIn("noindex", self.client.get(reverse("downloads"))["X-Robots-Tag"])

    def test_footer_obeys_registration_policy(self):
        for enabled in (True, False):
            with override_settings(APP_CONFIG=replace(settings.APP_CONFIG, registration=enabled)):
                response = self.client.get(reverse("downloads"))
                footer = response.content.decode().split("data-site-footer>", 1)[1]
                self.assertEqual(reverse("register") in footer, enabled)
