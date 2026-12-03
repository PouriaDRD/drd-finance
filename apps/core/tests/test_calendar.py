"""Calendar geometry, date validation, forms and admin presentation regressions."""

from datetime import date
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from apps.accounts.models import UserModel
from apps.core.calendar import calendar_payload
from apps.core.formatting import parse_persian_date
from apps.finance.models import TransactionModel
from apps.finance.services.category import save_category


class CalendarGeometryTests(SimpleTestCase):
    """Use known calendar boundaries and the authoritative server parser."""

    def test_saturday_first_geometry_and_leap_year(self):
        data = calendar_payload(date(2026, 12, 3))
        self.assertEqual(data["today"], [1405, 9, 12])
        self.assertEqual(data["years"]["1405"][8], [1, 30])
        self.assertEqual(data["years"]["1403"][11][1], 30)
        self.assertEqual(data["years"]["1404"][11][1], 29)
        self.assertEqual([entry[1] for entry in data["years"]["1405"][:6]], [31] * 6)

    def test_normalization_and_invalid_or_future_dates(self):
        with patch("apps.core.formatting.timezone.localdate", return_value=date(2026, 12, 3)):
            self.assertEqual(parse_persian_date("۱۴۰۵/۰۹/۱۲"), date(2026, 12, 3))
            self.assertEqual(parse_persian_date("١٤٠٢/٠١/٠١"), date(2023, 3, 21))
            for value in ("1404/12/30", "1405/09/13", "1399/12/30", "1405/07/31"):
                with self.subTest(value=value), self.assertRaises(ValidationError):
                    parse_persian_date(value)


class CalendarIntegrationTests(TestCase):
    """Keep the existing transaction and export contracts intact."""

    @classmethod
    def setUpTestData(cls):
        cls.user = UserModel.objects.create_superuser(
            "calendar@example.invalid", "calendar-test-password"
        )
        cls.category = save_category(user=cls.user, name="Calendar test", kind="expense")

    def setUp(self):
        self.client.force_login(self.user)

    def test_transaction_picker_and_period_picker(self):
        response = self.client.get(reverse("transaction_new"))
        self.assertContains(response, "data-jalali")
        self.assertContains(response, 'name="drd-calendar"')
        self.assertEqual(response.context["form"].fields["date"].label, "تاریخ")
        self.assertNotContains(response, "data-leap-years")
        for route in ("transactions", "reports", "import_file"):
            response = self.client.get(reverse(route), {"year": 1402, "month": 1})
            self.assertContains(response, "data-calendar-period")
            self.assertContains(response, 'name="year"')
            self.assertContains(response, 'name="month"')
        self.assertContains(
            self.client.get(reverse("reports"), {"period": "year"}), 'data-mode="year"'
        )

    def test_create_and_edit_keep_canonical_dates(self):
        data = {"category": self.category.pk, "amount": "1234", "date": "1402/01/01"}
        self.assertEqual(self.client.post(reverse("transaction_new"), data).status_code, 302)
        row = TransactionModel.objects.get(user=self.user)
        self.assertEqual(
            (row.date, row.year, row.month, row.amount), (date(2023, 3, 21), 1402, 1, -1234)
        )
        data["date"] = "۱۴۰۳/۱۲/۳۰"
        self.assertEqual(
            self.client.post(reverse("transaction_edit", args=[row.pk]), data).status_code, 302
        )
        row.refresh_from_db()
        self.assertEqual((row.date, row.year, row.month), (date(2025, 3, 20), 1403, 12))
        data["date"] = "1404/12/30"
        self.assertEqual(
            self.client.post(reverse("transaction_edit", args=[row.pk]), data).status_code, 200
        )
        row.refresh_from_db()
        self.assertEqual(row.date, date(2025, 3, 20))

    def test_admin_calendar_labels_and_date_filter(self):
        self.client.post(
            reverse("transaction_new"),
            {"category": self.category.pk, "amount": "1234", "date": "1402/01/01"},
        )
        url = reverse("admin:finance_transactionmodel_changelist")
        response = self.client.get(url, {"transaction_date": "1402/01/01"})
        self.assertContains(response, "1402/01/01")
        self.assertNotContains(response, "Solar Hijri")
        self.assertContains(response, 'name="transaction_date"')
        self.assertEqual(response.context["cl"].result_count, 1)
        self.assertEqual(
            self.client.get(url, {"transaction_date": "1402/01/02"}).context["cl"].result_count, 0
        )
        filtered = self.client.get(url, {"transaction_date": "1402/01/01", "q": "Calendar test"})
        self.assertContains(filtered, 'type="hidden" name="q" value="Calendar test"')
        row = TransactionModel.objects.get(user=self.user)
        detail = self.client.get(reverse("admin:finance_transactionmodel_change", args=[row.pk]))
        self.assertContains(detail, "1402/01/01")
        self.assertNotContains(detail, "2023-03-21")
        history = self.client.get(reverse("admin:authentication_loginhistorymodel_changelist"))
        self.assertContains(history, 'name="created_date"')
        self.assertNotContains(history, "Solar Hijri")
