"""Read-only user inspection; never expose password hashes in the admin."""

from django.contrib import admin

from apps.accounts.models import UserModel


@admin.register(UserModel)
class AccountAdmin(admin.ModelAdmin):
    list_display = ("email", "name", "role", "status")
    fields = ("id", "email", "name", "role", "status", "created_at", "updated_at")
    readonly_fields = fields

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
