"""User-owned financial classification."""

import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from apps.core.security.spreadsheet import SpreadsheetRejected, validate_text
from django.db import models

from apps.finance.enums import FinanceType


class CategoryModel(models.Model):
    """A category has one fixed direction while transactions reference it."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="categories"
    )
    name = models.CharField(max_length=256)
    description = models.TextField(null=True, blank=True)
    type = models.CharField(max_length=10, choices=FinanceType.choices, default=FinanceType.INCOME)
    icon = models.CharField(max_length=50, null=True, blank=True)
    color = models.CharField(max_length=7, default="#6C757D")
    is_archived = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("type", "name")
        constraints = [
            models.UniqueConstraint(
                fields=["user", "name", "type"], name="finance_category_identity"
            ),
            models.CheckConstraint(
                condition=models.Q(type__in=["income", "expense"]),
                name="finance_category_valid_type",
            ),
        ]

    def clean(self):
        """Reject unsafe control characters without filtering legitimate Persian text."""
        for field in ("name", "description"):
            value = getattr(self, field)
            if value is not None:
                try:
                    validate_text(value)
                except SpreadsheetRejected as exc:
                    raise ValidationError({field: "Invalid text."}) from exc
        if self.description and len(self.description) > 2000:
            raise ValidationError({"description": "Description is too long."})

    def __str__(self) -> str:
        return self.name
