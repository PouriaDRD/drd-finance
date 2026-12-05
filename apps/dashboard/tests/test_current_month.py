"""Independent current-month metrics, date and owner isolation."""

from datetime import date
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import UserModel
from apps.finance.services.category import save_category
from apps.finance.services.transaction import create_transaction


class CurrentMonthTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = UserModel.objects.create_user(
            "month-owner@example.invalid", "Synthetic-month-932!"
        )
        other = UserModel.objects.create_user("month-other@example.invalid", "Synthetic-month-932!")
        income = save_category(user=cls.owner, name="Own income", kind="income")
        expense = save_category(user=cls.owner, name="Own expense", kind="expense")
        foreign = save_category(user=other, name="Foreign month", kind="income")
        for user, category, amount, day in (
            (cls.owner, income, 200, date(2023, 3, 21)),
            (cls.owner, income, 400, date(2023, 4, 21)),
            (cls.owner, expense, 100, date(2023, 4, 22)),
            (other, foreign, 999999, date(2023, 4, 21)),
        ):
            create_transaction(user=user, category_id=category.pk, amount=amount, date=day)

    def setUp(self):
        self.client.force_login(self.owner)

    def test_current_month_separate_from_lifetime(self):
        with patch("django.utils.timezone.localdate", return_value=date(2023, 4, 22)):
            page = self.client.get(reverse("dashboard"))
        self.assertEqual(
            page.context["summary"], {"income": 600, "expense": 100, "balance": 500, "count": 3}
        )
        self.assertEqual(
            page.context["month_summary"],
            {"income": 400, "expense": 100, "balance": 300, "count": 2},
        )
        self.assertContains(page, 'data-summary-scope="current-month"')
        self.assertContains(page, "ماه جاری:")
        self.assertNotContains(page, "Foreign month")

    def test_historical_chart_does_not_change_current_month(self):
        with patch("django.utils.timezone.localdate", return_value=date(2023, 4, 22)):
            page = self.client.get(reverse("dashboard"), {"year": 1401, "month": 12})
        self.assertEqual(page.context["trend_year"], 1401)
        self.assertEqual(page.context["month_summary"]["balance"], 300)
        self.assertEqual(page.context["current_month"], 2)

    def test_date_and_current_month_link(self):
        with patch("django.utils.timezone.localdate", return_value=date(2023, 4, 22)):
            page = self.client.get(reverse("dashboard"))
        self.assertEqual(page.context["today"], date(2023, 4, 22))
        self.assertContains(page, 'datetime="2023-04-22"')
        self.assertContains(page, "year=1402&amp;month=2")
        self.assertContains(page, "data-dashboard-today")

    def test_empty_current_month_does_not_hide_lifetime(self):
        with patch("django.utils.timezone.localdate", return_value=date(2023, 5, 23)):
            page = self.client.get(reverse("dashboard"))
        self.assertEqual(
            page.context["month_summary"], {"income": 0, "expense": 0, "balance": 0, "count": 0}
        )
        self.assertEqual(page.context["summary"]["count"], 3)
