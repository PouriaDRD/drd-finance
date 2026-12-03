"""End-to-end import/export and storage regression tests with synthetic data."""

import csv
import io
from datetime import date
from uuid import uuid4

from django.contrib.auth.hashers import make_password
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from openpyxl import load_workbook

from apps.accounts.models import UserModel
from apps.core.security.spreadsheet import MAX_BYTES, validate_xlsx
from apps.finance.models import CategoryModel, TransactionModel
from apps.finance.services.importing import HEADERS, import_transactions
from apps.finance.services.category import save_category
from apps.finance.services.transaction import create_transaction


def upload(rows):
    """Produce canonical, quoted CSV fixtures."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(HEADERS)
    writer.writerows(rows)
    return SimpleUploadedFile("report.csv", buffer.getvalue().encode())


def record(pk=None, *, description="synthetic", amount=-100):
    return [
        str(pk or uuid4()),
        "2023-03-21",
        "1402/01/01",
        "expense",
        "Example",
        amount,
        description,
    ]


class SecureTransferTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = UserModel.objects.create_user(
            "transfer-owner@example.invalid", "synthetic-password-123"
        )
        cls.other = UserModel.objects.create_user(
            "transfer-other@example.invalid", "synthetic-password-123"
        )
        cls.category = save_category(user=cls.owner, name="Example", kind="expense")
        cls.foreign = save_category(user=cls.other, name="Foreign", kind="expense")

    def setUp(self):
        self.client.force_login(self.owner)

    def test_argon2_and_legacy_password_upgrade(self):
        self.assertTrue(self.owner.password.startswith("argon2$"))
        self.owner.password = make_password("synthetic-legacy-password", hasher="pbkdf2_sha256")
        self.owner.save(update_fields=["password"])
        self.assertTrue(self.owner.check_password("synthetic-legacy-password"))
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.password.startswith("argon2$"))

    def test_preview_has_no_writes_and_bounded_queries(self):
        rows = [record() for _ in range(100)]
        rows.append(rows[0])
        with CaptureQueriesContext(connection) as queries:
            result = import_transactions(self.owner, upload(rows), apply=False)
        self.assertEqual((result["created"], result["skipped"]), (100, 1))
        self.assertLessEqual(len(queries), 3)
        self.assertFalse(
            any(
                q["sql"].lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))
                for q in queries
            )
        )
        self.assertFalse(TransactionModel.objects.exists())

    def test_invalid_last_row_rolls_back_and_conflicting_duplicates(self):
        first = record()
        for rows in ([first, record(amount="-1.5")], [first, [*first[:-1], "different"]]):
            with self.assertRaises(ValidationError):
                import_transactions(self.owner, upload(rows), apply=True)
            self.assertFalse(TransactionModel.objects.exists())

    def test_cross_owner_uuid_is_rejected(self):
        row = create_transaction(
            user=self.other, category_id=self.foreign.pk, amount=100, date=date(2023, 3, 21)
        )
        with self.assertRaises(ValidationError):
            import_transactions(self.owner, upload([record(row.pk)]), apply=True)
        self.assertEqual(TransactionModel.objects.count(), 1)

    def test_untrusted_text_stays_literal_and_export_is_inert(self):
        texts = [
            "O'Reilly; SELECT synthetic",
            "<b>synthetic</b>",
            "\u200b=1+1",
            "＝1+1",
            "@synthetic",
            "\ttext",
        ]
        rows = [record(description=text) for text in texts]
        self.assertEqual(
            import_transactions(self.owner, upload(rows), apply=True)["created"], len(rows)
        )
        self.assertEqual(
            set(TransactionModel.objects.values_list("description", flat=True)), set(texts)
        )
        response = self.client.get(reverse("export_month", args=["xlsx"]), {"scope": "all"})
        self.assertEqual(response.status_code, 200)
        validate_xlsx(response.content)
        book = load_workbook(io.BytesIO(response.content), data_only=False)
        try:
            for row in list(book.active.rows)[1:]:
                self.assertEqual(row[5].data_type, "n")
                self.assertNotEqual(row[6].data_type, "f")
        finally:
            book.close()
        result = import_transactions(
            self.owner, SimpleUploadedFile("roundtrip.xlsx", response.content), apply=True
        )
        self.assertEqual(result["skipped"], len(rows))
        self.assertIn("no-store", response["Cache-Control"])

    def test_oversized_upload_never_changes_data(self):
        response = self.client.post(
            reverse("import_file"),
            {"action": "preview", "file": SimpleUploadedFile("big.csv", b"a" * (MAX_BYTES + 1))},
        )
        self.assertIn(response.status_code, (200, 400, 413))
        self.assertFalse(TransactionModel.objects.exists())

    def test_sqlite_guards_reject_raw_invalid_values(self):
        row = create_transaction(
            user=self.owner, category_id=self.category.pk, amount=100, date=date(2023, 3, 21)
        )
        for sql, args in (
            ("UPDATE finance_transactionmodel SET amount=%s WHERE id=%s", [-12.5, row.pk.hex]),
            ("UPDATE finance_transactionmodel SET amount=%s WHERE id=%s", [-(2**63), row.pk.hex]),
            (
                "UPDATE finance_transactionmodel SET category_id=%s WHERE id=%s",
                [self.foreign.pk.hex, row.pk.hex],
            ),
            (
                "UPDATE finance_categorymodel SET type=%s WHERE id=%s",
                ["income", self.category.pk.hex],
            ),
        ):
            with self.subTest(), self.assertRaises(IntegrityError), transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(sql, args)
        row.refresh_from_db()
        self.assertEqual(row.amount, -100)
        self.assertEqual(row.category_id, self.category.pk)
        self.assertEqual(CategoryModel.objects.get(pk=self.category.pk).type, "expense")
