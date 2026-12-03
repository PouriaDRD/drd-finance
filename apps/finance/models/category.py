"""User-owned financial classification."""

import uuid

from django.conf import settings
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

    def __str__(self) -> str:
        return self.name
