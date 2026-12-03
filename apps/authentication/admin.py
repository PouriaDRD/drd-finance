"""Read-only authentication history for permitted administrators."""

from django.contrib import admin

from apps.core.formatting import jalali, jalali_datetime

from apps.authentication.models import LoginHistoryModel
from apps.core.admin_ui.base import ReadOnlyAdmin
from apps.core.admin_ui.display import badge, code_value
from apps.core.admin_ui.filters import CreatedDateFilter


@admin.register(LoginHistoryModel)
class LoginHistoryAdmin(ReadOnlyAdmin):
    """Show outcome and client metadata without adding write access."""

    list_display = (
        "user_display",
        "outcome",
        "ip_address",
        "device",
        "browser",
        "solar_created_at",
    )
    list_select_related = ("user",)
    list_filter = ("is_successful", CreatedDateFilter)
    search_fields = ("user__email", "ip_address")
    ordering = ("-created_at",)
    fields = (
        "id",
        "user",
        "is_successful",
        "ip_address",
        "device",
        "browser",
        "operating_system",
        "country",
        "city",
        "record_created_at",
        "record_updated_at",
    )
    readonly_fields = fields

    @admin.display(description="User", ordering="user__email")
    def user_display(self, obj):
        """Render escaped identity for authorized inspection."""
        return code_value(obj.user.email)

    @admin.display(description="Result", ordering="is_successful")
    def outcome(self, obj):
        """Show successful or rejected authentication."""
        return badge("Success", "positive") if obj.is_successful else badge("Failed", "negative")

    @admin.display(description="Created date", ordering="created_at")
    def solar_created_at(self, obj):
        """Present the local Solar Hijri event date."""
        return jalali(obj.created_at)

    @admin.display(description="Created date")
    def record_created_at(self, obj):
        """Preserve the time in the record detail."""
        return jalali_datetime(obj.created_at)

    @admin.display(description="Updated date")
    def record_updated_at(self, obj):
        """Preserve the time in the record detail."""
        return jalali_datetime(obj.updated_at)
