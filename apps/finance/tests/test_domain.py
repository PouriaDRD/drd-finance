"""Canonical reporting, ownership and date regression tests."""

from datetime import date

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from apps.accounts.models import UserModel
from apps.finance.models import CategoryModel, TransactionModel
from apps.finance.selectors.reporting import period_summary
from apps.finance.services.category import save_category
from apps.finance.services.transaction import create_transaction, update_transaction


class FinanceDomainTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = UserModel.objects.create_user("a@example.invalid", "test-password-123")
        cls.other = UserModel.objects.create_user("b@example.invalid", "test-password-123")
        cls.income = save_category(user=cls.user, name="Income", kind="income")
        cls.expense = save_category(user=cls.user, name="Expense", kind="expense")
        cls.foreign = save_category(user=cls.other, name="Foreign", kind="income")

    def test_signed_totals_and_owner_scope(self):
        for category, amount in [(self.income, 1200), (self.expense, 300)]:
            create_transaction(
                user=self.user, category_id=category.pk, amount=amount, date=date(2023, 3, 21)
            )
        create_transaction(
            user=self.other, category_id=self.foreign.pk, amount=9000, date=date(2023, 3, 21)
        )
        self.assertEqual(
            period_summary(self.user, year=1402, month=1),
            {"income": 1200, "expense": 300, "balance": 900, "count": 2},
        )

    def test_cross_owner_rejected(self):
        with self.assertRaises(CategoryModel.DoesNotExist):
            create_transaction(
                user=self.user, category_id=self.foreign.pk, amount=100, date=date(2023, 3, 21)
            )

    def test_category_direction_locked(self):
        create_transaction(
            user=self.user, category_id=self.income.pk, amount=100, date=date(2023, 3, 21)
        )
        with self.assertRaises(ValidationError):
            save_category(user=self.user, category_id=self.income.pk, name="Income", kind="expense")

    def test_previous_year_late_month_and_date_update(self):
        row = create_transaction(
            user=self.user, category_id=self.income.pk, amount=100, date=date(2024, 3, 1)
        )
        self.assertEqual((row.year, row.month), (1402, 12))
        row = update_transaction(
            user=self.user,
            transaction_id=row.pk,
            category_id=self.expense.pk,
            amount=200,
            date=date(2024, 3, 20),
        )
        self.assertEqual((row.year, row.month, row.amount), (1403, 1, -200))

    def test_database_sign_constraint(self):
        row = create_transaction(
            user=self.user, category_id=self.income.pk, amount=100, date=date(2023, 3, 21)
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            TransactionModel.objects.filter(pk=row.pk).update(amount=-100)
