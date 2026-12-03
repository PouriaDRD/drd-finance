"""Ledger view preserves ownership, selection, signed values and escaped text."""

from datetime import date
from django.test import TestCase
from django.urls import reverse
from apps.accounts.models import UserModel
from apps.finance.services.category import save_category
from apps.finance.services.transaction import create_transaction


class TransactionLedgerTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = UserModel.objects.create_user("ledger@example.invalid", "Synthetic-ledger-932!")
        other = UserModel.objects.create_user(
            "ledger-other@example.invalid", "Synthetic-ledger-932!"
        )
        cls.cat = save_category(user=cls.owner, name="Ledger category", kind="expense")
        foreign = save_category(user=other, name="Foreign", kind="income")
        cls.row = create_transaction(
            user=cls.owner,
            category_id=cls.cat.pk,
            amount=12345,
            date=date(2023, 3, 21),
            description="<script>fixture</script>",
        )
        cls.foreign = create_transaction(
            user=other,
            category_id=foreign.pk,
            amount=9,
            date=date(2023, 3, 21),
            description="foreign-ledger",
        )

    def setUp(self):
        self.client.force_login(self.owner)

    def get(self, **params):
        return self.client.get(reverse("transactions"), {"year": 1402, "month": 1, **params})

    def test_compact_ledger_and_accessible_actions(self):
        page = self.get()
        self.assertContains(page, "transaction-ledger.css")
        self.assertContains(page, 'aria-label="دفتر گردش حساب"')
        self.assertContains(page, 'data-ledger-kind="expense"')
        self.assertContains(page, 'aria-label="ویرایش تراکنش 1"')
        self.assertContains(page, reverse("transaction_delete", args=[self.row.pk]))
        self.assertContains(page, 'name="ids"')
        self.assertNotContains(page, "foreign-ledger")
        self.assertNotContains(page, reverse("transaction_delete", args=[self.foreign.pk]))
        self.assertEqual(page.context["summary"]["balance"], -12345)

    def test_description_is_escaped(self):
        page = self.get()
        self.assertContains(page, "&lt;script&gt;fixture&lt;/script&gt;")
        self.assertNotContains(page, "<script>fixture</script>")

    def test_uncategorized_preserved(self):
        self.cat.delete()
        page = self.get()
        self.assertContains(page, "فاقد دسته‌بندی")
        self.assertEqual(page.context["summary"]["balance"], -12345)

    def test_no_search_result_distinct_from_empty_period(self):
        self.assertContains(self.get(q="no-result-fixture"), "نتیجه‌ای برای این جست‌وجو پیدا نشد.")
        self.assertContains(self.get(month=2), "تراکنشی در این دوره وجود ندارد.")
