"""Styled finance inspection without bypassing domain write services."""

from django.contrib import admin

from apps.core.formatting import jalali, jalali_datetime
from django.db.models import Count

from apps.core.admin_ui.base import ReadOnlyAdmin
from apps.core.admin_ui.filters import DirectionFilter, TransactionDateFilter
from apps.core.admin_ui.display import amount_value, badge, code_value, persian_date
from apps.finance.models import CategoryModel, TransactionModel
from apps.finance.admin_bulk import (
    activate_categories,
    delete_categories,
    delete_transactions,
    hide_categories,
)


class ReadOnlyFinanceAdmin(ReadOnlyAdmin):
    """Read-only details; narrowly scoped actions for active superusers."""

    def get_actions(self, request):
        if not (request.user.is_active and request.user.is_staff and request.user.is_superuser):
            return {}
        actions = super().get_actions(request)
        return {
            name: action
            for name, action in actions.items()
            if name
            in {
                "hide_categories",
                "activate_categories",
                "delete_categories",
                "delete_transactions",
            }
        }

    def response_action(self, request, queryset):
        from uuid import UUID

        ids = request.POST.getlist("_selected_action")
        try:
            if not 1 <= len(ids) <= 100 or request.POST.get("select_across", "0") != "0":
                raise ValueError("Invalid selection size.")
            for value in ids:
                UUID(value)
        except (ValueError, TypeError, AttributeError):
            self.message_user(request, "Select valid explicit rows (maximum 100).", level="error")
            return None
        return super().response_action(request, queryset)

    def get_fields(self, request, obj=None):
        return list(
            dict.fromkeys(
                {
                    "type": "direction",
                    "created_at": "record_created_at",
                    "updated_at": "record_updated_at",
                    "date": "solar_date",
                    "amount": "formatted_amount",
                }.get(name, name)
                for name in super().get_fields(request, obj)
            )
        )

    def get_readonly_fields(self, request, obj=None):
        return (
            *super().get_readonly_fields(request, obj),
            "direction",
            "record_created_at",
            "record_updated_at",
        )

    @admin.display(description="Created date")
    def record_created_at(self, obj):
        return jalali_datetime(obj.created_at)

    @admin.display(description="Updated date")
    def record_updated_at(self, obj):
        return jalali_datetime(obj.updated_at)

    @admin.display(description="Type", ordering="type")
    def direction(self, obj):
        """Display direction from persisted classification."""
        return badge(obj.type.title(), "positive" if obj.type == "income" else "negative")

    @admin.display(description="User", ordering="user__email")
    def owner(self, obj):
        """Display the joined owner identity."""
        return code_value(obj.user.email)


@admin.register(CategoryModel)
class CategoryAdmin(ReadOnlyFinanceAdmin):
    """Summarize category status and linked transaction count."""

    actions = (hide_categories, activate_categories, delete_categories)

    list_display = (
        "name",
        "direction",
        "archive_state",
        "owner",
        "transaction_count",
        "solar_created_at",
    )
    list_filter = (DirectionFilter, "is_archived")
    list_select_related = ("user",)
    search_fields = ("name", "user__email")

    def get_queryset(self, request):
        """Compute counts in the main query, not one query per row."""
        return super().get_queryset(request).annotate(_transaction_count=Count("transactions"))

    @admin.display(description="Transactions", ordering="_transaction_count")
    def transaction_count(self, obj):
        """Return the annotated count."""
        return obj._transaction_count

    @admin.display(description="Status", ordering="is_archived")
    def archive_state(self, obj):
        """Display category availability."""
        return badge("Hidden") if obj.is_archived else badge("Active", "positive")

    @admin.display(description="Created date", ordering="created_at")
    def solar_created_at(self, obj):
        """Present the category creation date."""
        return jalali(obj.created_at)


@admin.register(TransactionModel)
class TransactionAdmin(ReadOnlyFinanceAdmin):
    """Show signed amounts, canonical dates and related data efficiently."""

    actions = (delete_transactions,)
    empty_value_display = "Uncategorized"

    list_display = ("solar_date", "formatted_amount", "direction", "category", "owner")
    list_filter = (TransactionDateFilter, "year", "month", DirectionFilter)
    list_select_related = ("category", "user")
    search_fields = ("description", "category__name", "user__email")
    ordering = ("-date", "-created_at")

    @admin.display(description="Amount (toman)", ordering="amount")
    def formatted_amount(self, obj):
        """Format the signed amount without changing its value."""
        return amount_value(obj.amount)

    def get_readonly_fields(self, request, obj=None):
        return (*super().get_readonly_fields(request, obj), "solar_date", "formatted_amount")

    @admin.display(description="Date", ordering="date")
    def solar_date(self, obj):
        """Display the Solar Hijri equivalent of the Gregorian date."""
        return persian_date(obj.date)
