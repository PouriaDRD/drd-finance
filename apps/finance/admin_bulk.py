"""Explicit superuser-only changelist actions; detail pages remain read-only."""

from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError
from django.template.response import TemplateResponse

from apps.finance.services.bulk import confirmation, execute, selection


def _action(model_admin, request, queryset, resource, operation, action_name):
    if request.method != "POST" or not (
        request.user.is_active and request.user.is_staff and request.user.is_superuser
    ):
        raise PermissionDenied
    ids = request.POST.getlist("_selected_action")
    proof = request.POST.get("bulk_proof", "")
    try:
        if request.POST.get("select_across", "0") != "0":
            raise ValidationError("Select explicit rows only.")
        _, binding = selection(request.user, resource, operation, ids, administrator=True)
        if {str(pk) for pk in queryset.values_list("pk", flat=True)} != set(binding["ids"]):
            raise ValidationError("Selection changed.")
        if proof:
            count = execute(request.user, resource, operation, ids, proof, administrator=True)
            model_admin.message_user(
                request, f"Operation completed for {count} records.", messages.SUCCESS
            )
            return None
        token = confirmation(request.user, resource, operation, ids, administrator=True)
    except (ValidationError, DatabaseError):
        model_admin.message_user(request, "Operation rejected; no records changed.", messages.ERROR)
        return None
    context = {
        **model_admin.admin_site.each_context(request),
        "title": "Confirm bulk operation",
        "opts": model_admin.model._meta,
        "ids": ids,
        "operation": operation,
        "resource": resource,
        "action_name": action_name,
        "proof": token,
        "count": len(ids),
    }
    return TemplateResponse(request, "admin/finance_bulk_confirm.html", context)


@admin.action(description="Hide selected categories")
def hide_categories(modeladmin, request, queryset):
    return _action(modeladmin, request, queryset, "categories", "hide", "hide_categories")


@admin.action(description="Activate selected categories")
def activate_categories(modeladmin, request, queryset):
    return _action(modeladmin, request, queryset, "categories", "activate", "activate_categories")


@admin.action(description="Delete selected categories (preserve transactions)")
def delete_categories(modeladmin, request, queryset):
    return _action(modeladmin, request, queryset, "categories", "delete", "delete_categories")


@admin.action(description="Delete selected transactions")
def delete_transactions(modeladmin, request, queryset):
    return _action(modeladmin, request, queryset, "transactions", "delete", "delete_transactions")
