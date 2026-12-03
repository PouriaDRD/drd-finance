"""Regression coverage for exact amounts, storage, transfer and report presentation."""

import csv
from datetime import date
from io import BytesIO, StringIO
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from openpyxl import load_workbook

from apps.accounts.models import UserModel
from apps.core.formatting import toman
from apps.core.money import MAX_AMOUNT, format_amount, parse_amount
from apps.finance.models import TransactionModel
from apps.finance.selectors.reporting import grouped_summary, period_summary
from apps.finance.services.category import save_category
from apps.finance.services.importing import HEADERS, import_transactions
from apps.finance.services.transaction import create_transaction


class AmountContractTests(SimpleTestCase):
    def test_exact_parsing_and_grouping(self):
        for value in ("1,234,567", "۱٬۲۳۴٬۵۶۷", "١٢٣٤٥٦٧", 1234567):
            self.assertEqual(parse_amount(value), 1234567)
        self.assertEqual(parse_amount("−۱۲٬۳۴۵", signed=True), -12345)
        self.assertEqual(parse_amount(str(MAX_AMOUNT)), MAX_AMOUNT)
        self.assertEqual(format_amount(-1234567), "-1,234,567")
        self.assertEqual(toman(1234567), "۱٬۲۳۴٬۵۶۷ تومان")

    def test_reject_ambiguous_or_invalid_values(self):
        for value in (
            True,
            1.0,
            1.5,
            None,
            "1e3",
            "1.5",
            "1٬23",
            "12a",
            "1 2",
            "+1",
            "-1",
            "0",
            str(MAX_AMOUNT + 1),
            "９",
        ):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                parse_amount(value)


class MoneyWorkflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = UserModel.objects.create_superuser(
            "money@example.invalid", "synthetic-password-123"
        )
        cls.category = save_category(user=cls.user, name="Synthetic income", kind="income")
        cls.expense = save_category(user=cls.user, name="Synthetic expense", kind="expense")

    def setUp(self):
        self.client.force_login(self.user)

    def _create(self, amount, category=None):
        return create_transaction(
            user=self.user,
            category_id=(category or self.category).pk,
            amount=amount,
            date=date(2023, 3, 21),
        )

    def test_form_create_edit_and_integer_storage(self):
        payload = {"category": self.expense.pk, "amount": "۱٬۲۳۴٬۵۶۷", "date": "1402/01/01"}
        self.assertEqual(self.client.post(reverse("transaction_new"), payload).status_code, 302)
        row = TransactionModel.objects.get(user=self.user)
        self.assertEqual(row.amount, -1234567)
        url = reverse("transaction_edit", args=[row.pk])
        page = self.client.get(url)
        self.assertContains(page, 'value="1,234,567"')
        self.assertContains(page, "js/money.js")
        for bad in ("1.5", "3e4", "-123", "1,23", "abc", str(MAX_AMOUNT + 1)):
            self.assertEqual(self.client.post(url, {**payload, "amount": bad}).status_code, 200)
        row.refresh_from_db()
        self.assertEqual(row.amount, -1234567)
        self.assertEqual(self.client.post(url, {**payload, "amount": "٢٬٣٤٥"}).status_code, 302)
        row.refresh_from_db()
        self.assertEqual(row.amount, -2345)
        with connection.cursor() as cursor:
            cursor.execute("SELECT typeof(amount) FROM finance_transactionmodel")
            self.assertEqual(cursor.fetchone()[0], "integer")
        out = StringIO()
        call_command("audit_money", stdout=out)
        self.assertIn("MONETARY_STORAGE_OK", out.getvalue())

    def test_model_and_service_reject_coercion(self):
        for bad in (1.5, True, "123", MAX_AMOUNT + 1, -1):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                self._create(bad)
        row = self._create(100)
        for bad in (1.5, True, "123", MAX_AMOUNT + 1, 0):
            row.amount = bad
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                row.save()
        row.refresh_from_db()
        self.assertEqual(row.amount, 100)

    def test_admin_and_public_display(self):
        row = self._create(1234567, self.expense)
        response = self.client.get(reverse("admin:finance_transactionmodel_change", args=[row.pk]))
        self.assertContains(response, "-1,234,567")
        response = self.client.get(reverse("transactions"), {"year": 1402, "month": 1})
        self.assertContains(response, "۱٬۲۳۴٬۵۶۷")

    def test_exact_import_and_invalid_import(self):
        def upload(amount):
            buffer = StringIO()
            writer = csv.writer(buffer)
            writer.writerow(HEADERS)
            writer.writerow(
                [
                    str(uuid4()),
                    "2023-03-21",
                    "1402/01/01",
                    "expense",
                    self.expense.name,
                    amount,
                    "test",
                ]
            )
            return SimpleUploadedFile("report.csv", buffer.getvalue().encode())

        for bad in ("-1.2", "-1e3", "-12abc", "123", "-1,23"):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                import_transactions(self.user, upload(bad), apply=True)
        self.assertFalse(TransactionModel.objects.exists())
        import_transactions(self.user, upload("-۱٬۲۳۴٬۵۶۷"), apply=True)
        self.assertEqual(TransactionModel.objects.get().amount, -1234567)

    def test_xlsx_display_and_precision(self):
        self._create(1234567)
        self._create(MAX_AMOUNT, self.expense)
        response = self.client.get(reverse("export_month", args=["xlsx"]), {"scope": "all"})
        self.assertEqual(response.status_code, 200)
        workbook = load_workbook(BytesIO(response.content))
        try:
            amounts = {row[5].value: row[5].number_format for row in list(workbook.active.rows)[1:]}
            self.assertEqual(amounts[1234567], "#,##0")
            self.assertEqual(amounts[str(-MAX_AMOUNT)], "@")
        finally:
            workbook.close()

    def test_overflow_fallback_preserves_exact_totals(self):
        self._create(MAX_AMOUNT)
        self._create(MAX_AMOUNT)
        self._create(123, self.expense)
        expected = {
            "income": MAX_AMOUNT * 2,
            "expense": 123,
            "balance": MAX_AMOUNT * 2 - 123,
            "count": 3,
        }
        self.assertEqual(period_summary(self.user), expected)
        self.assertEqual(grouped_summary(self.user, year=1402), [{"month": 1, **expected}])
