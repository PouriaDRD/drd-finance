"""Read-only finance inspection until the full I02 workflow is installed."""

from django.contrib import admin

from apps.finance.models import CategoryModel, TransactionModel


class ReadOnlyFinanceAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(CategoryModel)
class CategoryAdmin(ReadOnlyFinanceAdmin):
    list_display = ("name", "type", "is_archived", "user")
    list_filter = ("type", "is_archived")
    list_select_related = ("user",)
    search_fields = ("name", "user__email")


@admin.register(TransactionModel)
class TransactionAdmin(ReadOnlyFinanceAdmin):
    list_display = ("date", "amount", "type", "category", "user")
    list_filter = ("year", "month", "type")
    list_select_related = ("category", "user")
    search_fields = ("description", "category__name")
