"""Category totals, safe confirmation and compact preview regressions."""

import csv
import io
from datetime import date
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import UserModel
from apps.finance.models import TransactionModel
from apps.finance.selectors.breakdown import category_sections
from apps.finance.selectors.reporting import grouped_summary, period_summary
from apps.finance.services.category import save_category
from apps.finance.services.transaction import create_transaction


class FinalPresentationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = UserModel.objects.create_user(
            "final-owner@example.invalid", "Synthetic-final-932!"
        )
        cls.other = UserModel.objects.create_user(
            "final-other@example.invalid", "Synthetic-final-932!"
        )
        cls.income = save_category(user=cls.owner, name="Shared label", kind="income")
        cls.expense = save_category(user=cls.owner, name="Shared label", kind="expense")
        cls.other_expense = save_category(user=cls.owner, name="Large expense", kind="expense")
        foreign = save_category(user=cls.other, name="Foreign category", kind="expense")
        cls.row = create_transaction(
            user=cls.owner,
            category_id=cls.expense.pk,
            amount=100,
            date=date(2023, 3, 21),
            description="<b>synthetic</b>",
        )
        create_transaction(
            user=cls.owner, category_id=cls.income.pk, amount=1000, date=date(2023, 3, 21)
        )
        create_transaction(
            user=cls.owner, category_id=cls.other_expense.pk, amount=300, date=date(2023, 3, 21)
        )
        cls.foreign = create_transaction(
            user=cls.other, category_id=foreign.pk, amount=999999, date=date(2023, 3, 21)
        )

    def setUp(self):
        self.client.force_login(self.owner)

    def report(self):
        return self.client.get(reverse("reports"), {"year": 1402, "month": 1})

    def upload(self, ids):
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(
            ["id", "date", "persian_date", "type", "category", "amount_toman", "description"]
        )
        for pk in ids:
            writer.writerow(
                [pk, "2023-03-21", "1402/01/01", "expense", "Shared label", -123, "fixture"]
            )
        return SimpleUploadedFile("preview.csv", output.getvalue().encode())

    def test_same_category_name_split_by_direction_and_owner(self):
        response = self.report()
        income, expense = response.context["category_sections"]
        self.assertEqual((income["total"], expense["total"]), (1000, 400))
        self.assertEqual(income["items"][0]["name"], "Shared label")
        self.assertEqual(expense["items"][1]["name"], "Shared label")
        self.assertEqual(expense["items"][1]["share_units"], 250)
        self.assertEqual(expense["items"][0]["share_units"], 750)
        self.assertEqual((income["count"], expense["count"]), (1, 2))
        self.assertContains(response, 'data-category-kind="income"')
        self.assertContains(response, 'data-category-kind="expense"')
        self.assertNotContains(response, "Foreign category")

    def test_uncategorized_group_keeps_direction(self):
        self.income.delete()
        self.expense.delete()
        income, expense = self.report().context["category_sections"]
        self.assertEqual(income["items"][0]["name"], "فاقد دسته‌بندی")
        self.assertEqual(expense["items"][1]["name"], "فاقد دسته‌بندی")
        self.assertEqual((income["total"], expense["total"]), (1000, 400))

    def test_grouped_split_preserves_large_exact_values(self):
        maximum = 2**63 - 1
        for _ in range(2):
            create_transaction(
                user=self.owner, category_id=self.income.pk, amount=maximum, date=date(2023, 3, 21)
            )
        summary = period_summary(self.owner, year=1402, month=1)
        groups = grouped_summary(
            self.owner, year=1402, month=1, by="category__name", split_direction=True
        )
        income, expense = category_sections(groups, summary)
        self.assertEqual(income["total"], maximum * 2 + 1000)
        self.assertEqual(income["items"][0]["amount"], maximum * 2 + 1000)
        self.assertEqual(income["items"][0]["share_units"], 1000)
        self.assertEqual(expense["total"], 400)

    def test_group_split_rejects_non_category_group(self):
        with self.assertRaises(ValueError):
            grouped_summary(self.owner, year=1402, by="month", split_direction=True)

    def test_empty_category_sections(self):
        response = self.client.get(reverse("reports"), {"year": 1402, "month": 2})
        self.assertEqual(
            [section["items"] for section in response.context["category_sections"]], [[], []]
        )

    def test_delete_summary_is_escaped_and_get_does_not_delete(self):
        page = self.client.get(reverse("transaction_delete", args=[self.row.pk]))
        self.assertContains(page, "حذف دائمی")
        self.assertContains(page, "Shared label")
        self.assertContains(page, "1402/01/01")
        self.assertContains(page, "&lt;b&gt;synthetic&lt;/b&gt;")
        self.assertNotContains(page, "<b>synthetic</b>")
        self.assertContains(page, "data-dialog-cancel")
        self.assertTrue(TransactionModel.objects.filter(pk=self.row.pk).exists())

    def test_delete_preserves_original_period_and_other_owner(self):
        response = self.client.post(reverse("transaction_delete", args=[self.row.pk]))
        self.assertRedirects(
            response, reverse("transactions") + "?year=1402&month=1", fetch_redirect_response=False
        )
        self.assertFalse(TransactionModel.objects.filter(pk=self.row.pk).exists())
        self.assertTrue(TransactionModel.objects.filter(pk=self.foreign.pk).exists())

    def test_preview_controls_above_scroll_region_and_bounded_rows(self):
        ids = [uuid4() for _ in range(25)]
        response = self.client.post(
            reverse("import_file"), {"action": "preview", "file": self.upload(ids)}
        )
        self.assertEqual(response.context["result"]["created"], 25)
        self.assertEqual(len(response.context["result"]["preview"]), 20)
        source = response.content.decode()
        self.assertLess(
            source.index('value="apply"'),
            source.index('class="table-wrap detail-table preview-scroll"'),
        )
        self.assertContains(response, "data-file-replace")
        self.assertFalse(TransactionModel.objects.filter(pk__in=ids).exists())

    def test_duplicate_only_preview_has_no_apply_button(self):
        pk = uuid4()
        url = reverse("import_file")
        first = self.client.post(url, {"action": "preview", "file": self.upload([pk])})
        self.client.post(
            url, {"action": "apply", "file": self.upload([pk]), "proof": first.context["proof"]}
        )
        response = self.client.post(url, {"action": "preview", "file": self.upload([pk])})
        self.assertEqual(response.context["result"]["created"], 0)
        self.assertEqual(response.context["result"]["skipped"], 1)
        self.assertNotContains(response, 'value="apply"')
        self.assertContains(response, "همه ردیف‌ها قبلاً ثبت شده‌اند.")
        self.assertEqual(TransactionModel.objects.filter(pk=pk).count(), 1)

    def test_transactions_table_preserves_actions_and_signed_amount(self):
        page = self.client.get(reverse("transactions"), {"year": 1402, "month": 1})
        self.assertContains(page, "transaction-table")
        self.assertNotContains(page, "direction-label")
        self.assertContains(page, "مبلغ (تومان)")
        self.assertContains(page, reverse("transaction_edit", args=[self.row.pk]))
        self.assertContains(page, reverse("transaction_delete", args=[self.row.pk]))
        self.assertNotContains(page, reverse("transaction_edit", args=[self.foreign.pk]))
        self.assertEqual(page.context["summary"]["balance"], 600)
