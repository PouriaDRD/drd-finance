"""Shared transaction and category classification."""

from django.db import models


class FinanceType(models.TextChoices):
    INCOME = "income", "درآمد"
    EXPENSE = "expense", "هزینه"
