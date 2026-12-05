"""Direct dashboard access, aggregation and owner-scope regressions."""

from datetime import date

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import UserModel
from apps.authentication.models import LoginHistoryModel
from apps.finance.services.category import save_category
from apps.finance.services.transaction import create_transaction


class DashboardTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = UserModel.objects.create_user(
            "dashboard-owner@example.invalid", "Synthetic-dashboard-932!"
        )
        cls.other = UserModel.objects.create_user(
            "dashboard-other@example.invalid", "Synthetic-dashboard-932!"
        )
        cls.income = save_category(user=cls.owner, name="Dashboard income", kind="income")
        cls.expense = save_category(user=cls.owner, name="Dashboard expense", kind="expense")
        foreign = save_category(user=cls.other, name="Foreign dashboard private", kind="income")
        create_transaction(
            user=cls.owner, category_id=cls.income.pk, amount=1500, date=date(2023, 3, 21)
        )
        create_transaction(
            user=cls.owner, category_id=cls.expense.pk, amount=400, date=date(2023, 4, 21)
        )
        create_transaction(
            user=cls.other, category_id=foreign.pk, amount=987654321, date=date(2023, 3, 21)
        )

    def setUp(self):
        self.client.force_login(self.owner)

    def test_guest_redirect(self):
        self.client.logout()
        self.assertRedirects(
            self.client.get(reverse("dashboard")),
            reverse("login") + "?next=" + reverse("dashboard"),
            fetch_redirect_response=False,
        )

    def test_dashboard_only_all_time_owner_totals(self):
        response = self.client.get(reverse("dashboard"), {"year": 1402})
        self.assertEqual(
            response.context["summary"],
            {"income": 1500, "expense": 400, "balance": 1100, "count": 2},
        )
        self.assertNotContains(response, "Foreign dashboard private")
        self.assertContains(response, "خلاصه کل حساب")

    def test_annual_series_order_and_zero_months(self):
        response = self.client.get(reverse("dashboard"), {"year": 1402})
        trend = response.context["trend"]
        self.assertEqual(len(trend), 12)
        self.assertEqual(
            (trend[0]["income"], trend[1]["expense"], trend[2]["income"]), (1500, 400, 0)
        )
        self.assertContains(response, "data-financial-chart")
        self.assertNotContains(response, "<meter")
        self.assertContains(response, 'class="chart-income"')
        self.assertContains(response, 'class="chart-expense"')

    def test_changing_trend_year_does_not_change_all_time_summary(self):
        before = self.client.get(reverse("dashboard"), {"year": 1402})
        after = self.client.get(reverse("dashboard"), {"year": 1401})
        self.assertEqual(before.context["summary"], after.context["summary"])
        self.assertTrue(
            all(not row["income"] and not row["expense"] for row in after.context["trend"])
        )
        self.assertContains(after, "تراکنشی در این دوره ثبت نشده است")

    def test_recent_transactions_limited_and_owned(self):
        for i in range(8):
            create_transaction(
                user=self.owner, category_id=self.income.pk, amount=i + 1, date=date(2023, 5, 1)
            )
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(len(response.context["recent"]), 6)
        self.assertTrue(all(row.user_id == self.owner.pk for row in response.context["recent"]))

    def test_recent_history_limited_and_owned(self):
        for i in range(7):
            LoginHistoryModel.objects.create(
                user=self.owner, browser=f"Owned {i}", is_successful=i % 2 == 0
            )
        LoginHistoryModel.objects.create(
            user=self.other, browser="Foreign login marker", is_successful=True
        )
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(len(response.context["history"]), 5)
        self.assertNotContains(response, "Foreign login marker")
        self.assertContains(response, "آخرین فعالیت‌های ورود")
        self.assertContains(response, 'class="activity-result success"')
        self.assertContains(response, 'class="activity-result failure"')

    def test_login_browser_fallback_escapes_recorded_text(self):
        LoginHistoryModel.objects.create(
            user=self.owner, browser="<script>dashboard-fixture</script>", is_successful=True
        )
        LoginHistoryModel.objects.create(
            user=self.owner, user_agent="Chrome/123.0 Safari/537.36", is_successful=True
        )
        response = self.client.get(reverse("dashboard"))
        self.assertContains(response, "&lt;script&gt;dashboard-fixture&lt;/script&gt;")
        self.assertNotContains(response, "<script>dashboard-fixture</script>")
        self.assertContains(response, "Chrome 123.0")
        self.assertNotContains(response, "تقریبی")
        self.assertNotContains(response, "Chrome/123.0")
        self.assertContains(response, "<time datetime=")

    def test_dashboard_is_private_and_read_only(self):
        response = self.client.get(reverse("dashboard"))
        self.assertIn("no-store", response["Cache-Control"])
        self.assertIn("noindex", response["X-Robots-Tag"])
        self.assertEqual(self.client.post(reverse("dashboard"), {}).status_code, 405)
