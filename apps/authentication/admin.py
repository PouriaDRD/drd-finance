"""Read-only login-history inspection for authorized administrators."""

from django.contrib import admin

from apps.authentication.models import LoginHistoryModel


@admin.register(LoginHistoryModel)
class LoginHistoryAdmin(admin.ModelAdmin):
    list_display = ("user", "created_at", "is_successful")
    list_select_related = ("user",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
