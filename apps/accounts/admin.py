"""Read-only account administration inspired by DRD Shop."""

from django.contrib import admin

from apps.core.formatting import jalali

from apps.accounts.models import UserModel
from apps.core.admin_ui.base import ReadOnlyAdmin
from apps.core.admin_ui.display import badge, code_value


@admin.register(UserModel)
class AccountAdmin(ReadOnlyAdmin):
    """Present account state without exposing password hashes."""

    list_display = (
        "user_display",
        "verified_display",
        "referrer_display",
        "role_display",
        "status_display",
        "solar_last_login",
        "solar_created_at",
    )
    list_select_related = ("referred_by",)
    list_filter = ("email_verified", "role", "status")
    search_fields = ("email", "name", "referred_by__email")
    ordering = ("-created_at",)
    fields = (
        "id",
        "email",
        "name",
        "email_verified",
        "referred_by",
        "role",
        "status",
        "last_login",
        "created_at",
        "updated_at",
    )
    readonly_fields = fields

    @admin.display(description="User", ordering="email")
    def user_display(self, obj):
        """Render an escaped email as the row link."""
        return code_value(obj.email)

    @admin.display(description="Email verified", ordering="email_verified")
    def verified_display(self, obj):
        """Distinguish verified and unverified email addresses."""
        return badge("Verified", "positive") if obj.email_verified else badge("Unverified")

    @admin.display(description="Referred by", ordering="referred_by__email")
    def referrer_display(self, obj):
        """Render the joined referrer without an extra database query."""
        return code_value(obj.referred_by.email if obj.referred_by else None)

    @admin.display(description="Role", ordering="role")
    def role_display(self, obj):
        """Highlight privileged roles without changing permissions."""
        return badge(obj.get_role_display(), "accent" if obj.role != "user" else "neutral")

    @admin.display(description="Status", ordering="status")
    def status_display(self, obj):
        """Show actual account status."""
        return badge(obj.get_status_display(), "positive" if obj.is_active else "negative")

    @admin.display(description="Last login (Solar Hijri)", ordering="last_login")
    def solar_last_login(self, obj):
        """Present the local Solar Hijri login date."""
        return jalali(obj.last_login)

    @admin.display(description="Created (Solar Hijri)", ordering="created_at")
    def solar_created_at(self, obj):
        """Present the local Solar Hijri creation date."""
        return jalali(obj.created_at)
