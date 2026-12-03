"""Canonical signed integer toman transactions."""

import uuid
from datetime import date

import jdatetime
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from apps.core.formatting import jalali
from apps.core.money import format_amount, validate_stored_amount
from apps.finance.enums import FinanceType
from apps.core.security.spreadsheet import SpreadsheetRejected, validate_text


class TransactionModel(models.Model):
    """Store Gregorian dates and derived Solar Hijri reporting periods."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="transactions"
    )
    category = models.ForeignKey(
        "finance.CategoryModel",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="transactions",
    )
    description = models.TextField(null=True, blank=True)
    amount = models.BigIntegerField()
    type = models.CharField(max_length=20, choices=FinanceType.choices, default=FinanceType.INCOME)
    date = models.DateField(default=timezone.localdate)
    month = models.PositiveIntegerField(editable=False)
    year = models.PositiveIntegerField(editable=False)
    updated_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-date", "-created_at")
        indexes = [
            models.Index(fields=["user", "date"], name="fin_tx_user_date"),
            models.Index(fields=["user", "category"], name="fin_tx_user_category"),
            models.Index(fields=["user", "type"], name="fin_tx_user_type"),
            models.Index(fields=["user", "year", "month"], name="fin_tx_user_period"),
            models.Index(
                fields=["user", "year", "month", "-date", "-created_at"], name="fin_tx_period_order"
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(type="income", amount__gt=0)
                | models.Q(type="expense", amount__lt=0),
                name="fin_tx_signed_amount",
            ),
            models.CheckConstraint(
                condition=models.Q(month__gte=1, month__lte=12, year__gte=1400),
                name="fin_tx_valid_period",
            ),
        ]

    def clean(self):
        """Reject invalid ownership, direction, amount and future dates."""
        if self.description is not None:
            try:
                validate_text(self.description)
            except SpreadsheetRejected as exc:
                raise ValidationError({"description": "Invalid text."}) from exc
            if len(self.description) > 2000:
                raise ValidationError({"description": "Description is too long."})
        if not isinstance(self.date, date):
            raise ValidationError({"date": "Invalid date."})
        period = jdatetime.date.fromgregorian(date=self.date)
        self.year, self.month = period.year, period.month
        if self.date > timezone.localdate() or self.year < 1400:
            raise ValidationError({"date": "Date is outside the supported period."})
        if self.category_id and (
            self.category.user_id != self.user_id or self.category.type != self.type
        ):
            raise ValidationError({"category": "Category ownership or direction mismatch."})
        if self.amount == 0 or (self.amount > 0) != (self.type == FinanceType.INCOME):
            raise ValidationError({"amount": "Amount sign must match the transaction direction."})

    def save(self, *args, **kwargs):
        """Keep derived reporting fields synchronized with the source date."""
        validate_stored_amount(self.amount)
        if isinstance(self.date, date):
            period = jdatetime.date.fromgregorian(date=self.date)
            self.year, self.month = period.year, period.month
        self.full_clean()
        if kwargs.get("update_fields") is not None:
            raise ValueError(
                "Partial transaction saves are not supported; use the transaction service."
            )
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{format_amount(self.amount)} | {jalali(self.date)}"
