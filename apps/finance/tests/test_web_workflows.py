"""Multi-user web, export and import regression tests using synthetic records."""

from datetime import date
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import UserModel
from apps.finance.models import TransactionModel
from apps.finance.services.category import save_category
from apps.finance.services.transaction import create_transaction
from apps.finance.services.importing import import_transactions


class WebFinanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = UserModel.objects.create_user(
            "owner@example.invalid", "synthetic-strong-password"
        )
        cls.other = UserModel.objects.create_user(
            "other@example.invalid", "synthetic-strong-password"
        )
        cls.category = save_category(user=cls.owner, name="Mine", kind="expense")
        cls.foreign = save_category(user=cls.other, name="Foreign", kind="expense")
        cls.row = create_transaction(
            user=cls.other,
            category_id=cls.foreign.pk,
            amount=987654,
            date=date(2023, 3, 21),
            description="other-private-description",
        )

    def setUp(self):
        self.client.force_login(self.owner)

    def test_owned_transactions_and_cross_owner(self):
        payload = {
            "category": str(self.category.pk),
            "amount": "۱٬۲۳۴",
            "date": "۱۴۰۲/۰۱/۰۱",
            "description": "mine",
        }
        response = self.client.post(reverse("transaction_new"), payload)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(TransactionModel.objects.get(user=self.owner).amount, -1234)
        self.assertEqual(
            self.client.get(reverse("transaction_edit", args=[self.row.pk])).status_code, 404
        )
        self.assertEqual(
            self.client.post(reverse("transaction_delete", args=[self.row.pk])).status_code, 404
        )
        payload["category"] = str(self.foreign.pk)
        self.assertEqual(self.client.post(reverse("transaction_new"), payload).status_code, 200)
        self.assertEqual(TransactionModel.objects.filter(user=self.owner).count(), 1)
        response = self.client.get(reverse("transactions"), {"year": 1402, "month": 1})
        self.assertContains(response, "mine")
        self.assertNotContains(response, "other-private-description")
        self.assertIn("no-store", response["Cache-Control"])

    def test_csv_export_owner_scope(self):
        create_transaction(
            user=self.owner,
            category_id=self.category.pk,
            amount=1000,
            date=date(2023, 3, 21),
            description="=SYNTHETIC()",
        )
        response = self.client.get(
            reverse("export_month", args=["csv"]), {"year": 1402, "month": 1}
        )
        self.assertContains(response, "'=SYNTHETIC()")
        self.assertNotContains(response, "other-private-description")

    def test_import_preview_idempotency(self):
        pk = uuid4()
        content = f"id,date,persian_date,type,category,amount_toman,description\n{pk},2023-03-21,1402/01/01,expense,Mine,-1234,synthetic\n".encode()

        def upload():
            return SimpleUploadedFile("report.csv", content, content_type="text/csv")

        result = import_transactions(self.owner, upload(), apply=False)
        self.assertEqual(result["created"], 1)
        self.assertFalse(TransactionModel.objects.filter(pk=pk).exists())
        self.assertEqual(import_transactions(self.owner, upload(), apply=True)["created"], 1)
        self.assertEqual(import_transactions(self.owner, upload(), apply=True)["skipped"], 1)

    def test_transaction_create_feedback_is_scoped_and_validation_is_retryable(self):
        url = reverse("transaction_new")
        response = self.client.get(url)
        self.assertContains(response, "data-transaction-create")
        self.assertContains(response, "ثبت تراکنش")
        response = self.client.post(url, {"category": str(self.category.pk), "amount": "0"})
        self.assertContains(response, "data-transaction-create")
        self.assertContains(response, "ثبت تراکنش")
        self.assertEqual(TransactionModel.objects.filter(user=self.owner).count(), 0)
        self.assertNotContains(self.client.get(reverse("category_new")), "data-transaction-create")
