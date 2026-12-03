"""Preserve I01 inspection-only admin permissions."""

from django.contrib import admin


class ReadOnlyAdmin(admin.ModelAdmin):
    """Allow normal Django view permissions but never write through admin."""

    actions = None
    list_per_page = 50
    show_full_result_count = False

    def has_add_permission(self, request):
        """Block creation even for a superuser in the I01 candidate."""
        return False

    def has_change_permission(self, request, obj=None):
        """Block edits; explicit view permission is handled by Django."""
        return False

    def has_delete_permission(self, request, obj=None):
        """Block destructive operations."""
        return False
