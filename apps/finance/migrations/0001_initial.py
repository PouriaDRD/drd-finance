"""Initial financial domain with database-level integrity constraints."""

import uuid

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies = [migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.CreateModel(
            name="CategoryModel",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("name", models.CharField(max_length=256)),
                ("description", models.TextField(blank=True, null=True)),
                (
                    "type",
                    models.CharField(
                        choices=[("income", "درآمد"), ("expense", "هزینه")],
                        default="income",
                        max_length=10,
                    ),
                ),
                ("icon", models.CharField(blank=True, max_length=50, null=True)),
                ("color", models.CharField(default="#6C757D", max_length=7)),
                ("is_archived", models.BooleanField(default=False)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="categories",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ("type", "name"),
                "constraints": [
                    models.UniqueConstraint(
                        fields=("user", "name", "type"), name="finance_category_identity"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(type__in=["income", "expense"]),
                        name="finance_category_valid_type",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="TransactionModel",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("description", models.TextField(blank=True, null=True)),
                ("amount", models.BigIntegerField()),
                (
                    "type",
                    models.CharField(
                        choices=[("income", "درآمد"), ("expense", "هزینه")],
                        default="income",
                        max_length=20,
                    ),
                ),
                ("date", models.DateField(default=django.utils.timezone.localdate)),
                ("month", models.PositiveIntegerField(editable=False)),
                ("year", models.PositiveIntegerField(editable=False)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "category",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="transactions",
                        to="finance.categorymodel",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="transactions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ("-date", "-created_at"),
                "indexes": [
                    models.Index(fields=["user", "date"], name="fin_tx_user_date"),
                    models.Index(fields=["user", "category"], name="fin_tx_user_category"),
                    models.Index(fields=["user", "type"], name="fin_tx_user_type"),
                    models.Index(fields=["user", "year", "month"], name="fin_tx_user_period"),
                ],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(type="income", amount__gt=0)
                        | models.Q(type="expense", amount__lt=0),
                        name="fin_tx_signed_amount",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(month__gte=1, month__lte=12, year__gte=1400),
                        name="fin_tx_valid_period",
                    ),
                ],
            },
        ),
    ]
