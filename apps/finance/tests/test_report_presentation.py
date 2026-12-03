"""Exact chart geometry, missing periods, report ownership and transfer mode contracts."""

from datetime import date
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from apps.accounts.models import UserModel
from apps.finance.charting import BASE, HEIGHT, chart_geometry
from apps.finance.models import TransactionModel
from apps.finance.services.category import save_category
from apps.finance.services.transaction import create_transaction


class ChartGeometryTests(SimpleTestCase):
    def test_year_has_all_months_in_order(self):
        chart = chart_geometry(
            [{"label": "مرداد", "income": 100, "expense": 50}], 1405, today=date(2026, 12, 3)
        )
        self.assertEqual(len(chart["points"]), 12)
        self.assertEqual(chart["points"][4]["label"], "مرداد")
        self.assertEqual(chart["points"][4]["balance"], 50)
        self.assertGreater(chart["points"][0]["x"], chart["points"][1]["x"])

    def test_common_scale_and_zero_origin(self):
        chart = chart_geometry([{"label": "فروردین", "income": 200, "expense": 100}], 1402)
        point = chart["points"][0]
        self.assertEqual(point["income_h"], 2 * point["expense_h"])
        self.assertEqual(point["income_y"] + point["income_h"], BASE)
        self.assertEqual(point["expense_y"] + point["expense_h"], BASE)
        self.assertEqual(len(chart["ticks"]), 5)

    def test_exact_large_values_never_float(self):
        amount = 2**64 - 2
        chart = chart_geometry([{"label": "فروردین", "income": amount, "expense": 1}], 1402)
        point = chart["points"][0]
        self.assertEqual(point["income"], amount)
        self.assertEqual(point["balance"], amount - 1)
        self.assertIsInstance(point["income_h"], int)
        self.assertLessEqual(point["income_h"], HEIGHT)
        self.assertEqual(point["expense_h"], 1)

    def test_empty_zero_values_have_no_bars(self):
        chart = chart_geometry([], 1402)
        self.assertFalse(chart["has_data"])
        self.assertTrue(all(p["income_h"] == p["expense_h"] == 0 for p in chart["points"]))

    def test_month_fills_missing_days_and_keeps_canonical_date(self):
        chart = chart_geometry([{"date": date(2023, 3, 22), "income": 5, "expense": 0}], 1402, 1)
        self.assertEqual(len(chart["points"]), 31)
        self.assertEqual(chart["points"][1]["label"], "1402/01/02")
        self.assertEqual(chart["points"][1]["income"], 5)
        self.assertEqual(chart["points"][0]["income"], 0)

    def test_esfand_leap_boundary(self):
        self.assertEqual(len(chart_geometry([], 1403, 12)["points"]), 30)
        self.assertEqual(len(chart_geometry([], 1404, 12)["points"]), 29)

    def test_future_days_and_months_are_distinct(self):
        today = date(2026, 12, 3)
        year = chart_geometry([], 1405, today=today)
        self.assertFalse(year["points"][8]["future"])
        self.assertTrue(year["points"][9]["future"])
        month = chart_geometry([], 1405, 9, today=today)
        self.assertFalse(month["points"][11]["future"])
        self.assertTrue(month["points"][12]["future"])

    def test_expense_only_does_not_create_income(self):
        point = chart_geometry([{"label": "فروردین", "income": 0, "expense": 1234}], 1402)[
            "points"
        ][0]
        self.assertEqual(point["income_h"], 0)
        self.assertGreater(point["expense_h"], 0)
        self.assertEqual(point["balance"], -1234)


class ReportAndTransferTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = UserModel.objects.create_user(
            "chart-owner@example.invalid", "Synthetic-chart-932!"
        )
        cls.other = UserModel.objects.create_user(
            "chart-other@example.invalid", "Synthetic-chart-932!"
        )
        cls.category = save_category(user=cls.owner, name="Chart own category", kind="expense")
        other = save_category(user=cls.other, name="Chart foreign category", kind="income")
        create_transaction(
            user=cls.owner, category_id=cls.category.pk, amount=123456, date=date(2023, 3, 21)
        )
        create_transaction(
            user=cls.other, category_id=other.pk, amount=789987, date=date(2023, 3, 21)
        )

    def setUp(self):
        self.client.force_login(self.owner)

    def test_monthly_chart_and_category_scope(self):
        response = self.client.get(reverse("reports"), {"year": 1402, "month": 1})
        self.assertContains(response, 'data-chart-period="1402/01/01"')
        self.assertContains(response, "Chart own category")
        self.assertNotContains(response, "Chart foreign category")
        self.assertNotContains(response, "<meter")
        self.assertEqual(response.context["summary"]["expense"], 123456)
        self.assertContains(response, "scope=month")

    def test_yearly_report_exports_year_not_month(self):
        response = self.client.get(reverse("reports"), {"year": 1402, "month": 1, "period": "year"})
        self.assertContains(response, "scope=year")
        self.assertContains(response, "مقایسه ماهانه درآمد و هزینه")
        self.assertContains(response, 'data-chart-period="فروردین"')
        self.assertNotContains(response, "Chart foreign category")

    def test_default_and_explicit_transfer_modes(self):
        for params, expected in (
            ({}, "import"),
            ({"mode": "export"}, "export"),
            ({"mode": "bad"}, "import"),
        ):
            response = self.client.get(reverse("import_file"), params)
            self.assertContains(response, f'data-transfer-mode="{expected}"')
            self.assertContains(response, 'data-transfer-tab="import"')
            self.assertContains(response, 'data-transfer-tab="export"')

    def test_export_scope_preselection_is_bounded(self):
        response = self.client.get(
            reverse("import_file"), {"mode": "export", "scope": "year", "year": 1402, "month": 1}
        )
        self.assertContains(response, '<option value="year" selected>')
        self.assertEqual(response.context["year"], 1402)
        bad = self.client.get(reverse("import_file"), {"mode": "export", "scope": "unsupported"})
        self.assertContains(bad, '<option value="month" selected>')

    def test_preview_post_always_uses_import_mode(self):
        pk = uuid4()
        raw = f"id,date,persian_date,type,category,amount_toman,description\n{pk},2023-03-21,1402/01/01,expense,Chart own category,-100,synthetic\n".encode()
        response = self.client.post(
            reverse("import_file") + "?mode=export",
            {"action": "preview", "file": SimpleUploadedFile("report.csv", raw)},
        )
        self.assertContains(response, 'data-transfer-mode="import"')
        self.assertTrue(response.context["proof"])
        self.assertFalse(TransactionModel.objects.filter(pk=pk).exists())

    def test_deleted_category_remains_visible_in_reports(self):
        self.category.delete()
        response = self.client.get(reverse("reports"), {"year": 1402, "month": 1})
        self.assertContains(response, "فاقد دسته‌بندی")
        self.assertEqual(response.context["summary"]["expense"], 123456)
