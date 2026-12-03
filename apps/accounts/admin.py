"""Account administration with explicit superuser-only write operations."""

from django.contrib import admin, messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.forms import SetPasswordForm
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.html import format_html
from django.utils.decorators import method_decorator
from django.views.decorators.debug import sensitive_post_parameters

from apps.accounts.admin_forms import AccountChangeForm, AccountCreateForm
from apps.accounts.enums import UserRole
from apps.accounts.models import UserModel
from apps.authentication.models import LoginHistoryModel
from apps.finance.models import CategoryModel, TransactionModel
from apps.core.admin_ui.display import badge, code_value
from apps.core.formatting import jalali
from apps.core.logging.events import Event, audit_on_commit


@admin.register(UserModel)
class AccountAdmin(admin.ModelAdmin):
    """Manage accounts without exposing password hashes or arbitrary permission flags."""

    form = AccountChangeForm
    actions = None
    list_per_page = 50
    show_full_result_count = False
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
    raw_id_fields = ("referred_by",)
    readonly_fields = (
        "id",
        "solar_last_login",
        "solar_created_at",
        "solar_updated_at",
        "password_management",
    )

    class Media:
        css = {"all": ("css/admin/accounts.css",)}

    @staticmethod
    def _operator(request):
        """Account writes require an authenticated active superuser."""
        user = request.user
        return bool(user.is_authenticated and user.is_active and user.is_superuser)

    def has_add_permission(self, request):
        return self._operator(request)

    def has_change_permission(self, request, obj=None):
        return self._operator(request)

    def has_delete_permission(self, request, obj=None):
        # Demote another superuser explicitly before deletion; never delete yourself.
        return self._operator(request) and (
            obj is None
            or (
                obj.pk != request.user.pk
                and not obj.is_superuser
                and obj.role != UserRole.SUPERUSER
            )
        )

    def get_readonly_fields(self, request, obj=None):
        if obj is None:
            return ()
        if obj.pk == request.user.pk:
            return (*self.readonly_fields, "role", "status")
        return self.readonly_fields

    def get_fieldsets(self, request, obj=None):
        """Group identity, lifecycle and credentials independently."""
        fields = [
            ("Account", {"fields": ("email", "name", "email_verified", "referred_by")}),
            ("Access and status", {"fields": ("role", "status")}),
        ]
        if obj is None:
            fields.append(("Password", {"fields": ("password1", "password2")}))
        else:
            if self.has_change_permission(request, obj):
                fields.append(("Credentials", {"fields": ("password_management",)}))
            fields.append(
                (
                    "Record information",
                    {"fields": ("id", "solar_last_login", "solar_created_at", "solar_updated_at")},
                )
            )
        return fields

    def get_form(self, request, obj=None, **kwargs):
        if obj is None:
            kwargs["form"] = AccountCreateForm
        return super().get_form(request, obj, **kwargs)

    def save_model(self, request, obj, form, change):
        """Synchronize privilege flags with the selected role; protect current operator."""
        if not self._operator(request):
            raise PermissionDenied
        if change and obj.pk == request.user.pk:
            obj.role, obj.status = request.user.role, request.user.status
            obj.is_superuser = request.user.is_superuser
        else:
            obj.is_superuser = obj.role == UserRole.SUPERUSER
        super().save_model(request, obj, form, change)
        audit_on_commit(Event.ACCOUNT_UPDATED if change else Event.ACCOUNT_CREATED)

    def get_deleted_objects(self, objs, request):
        """Permit explicitly confirmed account cascades, not direct finance edits."""
        deleted, counts, permissions, protected = super().get_deleted_objects(objs, request)
        if self._operator(request):
            related = {
                str(model._meta.verbose_name)
                for model in (CategoryModel, TransactionModel, LoginHistoryModel)
            }
            permissions = {name for name in permissions if str(name) not in related}
        return deleted, counts, permissions, protected

    @method_decorator(sensitive_post_parameters("password1", "password2"))
    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        return super().changeform_view(request, object_id, form_url, extra_context)

    def delete_model(self, request, obj):
        """Native Django confirmation enumerates all cascaded financial records."""
        if not self.has_delete_permission(request, obj):
            raise PermissionDenied
        super().delete_model(request, obj)
        audit_on_commit(Event.ACCOUNT_DELETED)

    def get_urls(self):
        return [
            path(
                "<path:object_id>/password/",
                self.admin_site.admin_view(self.change_password),
                name="accounts_usermodel_password",
            ),
            *super().get_urls(),
        ]

    @method_decorator(sensitive_post_parameters("new_password1", "new_password2"))
    @transaction.atomic
    def change_password(self, request, object_id):
        """Validate and hash the new password; invalidate other sessions naturally."""
        if not self._operator(request):
            raise PermissionDenied
        obj = self.get_object(request, object_id)
        if obj is None:
            raise Http404
        form = SetPasswordForm(obj, request.POST if request.method == "POST" else None)
        if request.method == "POST" and form.is_valid():
            form.save()
            self.log_change(request, obj, "Password changed by administrator.")
            audit_on_commit(Event.ACCOUNT_PASSWORD_CHANGED)
            if obj.pk == request.user.pk:
                update_session_auth_hash(request, obj)
            self.message_user(request, "Password changed successfully.", messages.SUCCESS)
            return redirect("admin:accounts_usermodel_change", obj.pk)
        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "title": "Change account password",
            "original": obj,
            "form": form,
        }
        return TemplateResponse(request, "admin/accounts/usermodel/password.html", context)

    @admin.display(description="Password")
    def password_management(self, obj):
        return format_html(
            '<a class="button" href="{}">Change password</a>',
            reverse("admin:accounts_usermodel_password", args=[obj.pk]),
        )

    @admin.display(description="User", ordering="email")
    def user_display(self, obj):
        return code_value(obj.email)

    @admin.display(description="Email verified", ordering="email_verified")
    def verified_display(self, obj):
        return badge("Verified", "positive") if obj.email_verified else badge("Unverified")

    @admin.display(description="Referred by", ordering="referred_by__email")
    def referrer_display(self, obj):
        return code_value(obj.referred_by.email if obj.referred_by else None)

    @admin.display(description="Role", ordering="role")
    def role_display(self, obj):
        return badge(obj.get_role_display(), "accent" if obj.role != "user" else "neutral")

    @admin.display(description="Status", ordering="status")
    def status_display(self, obj):
        return badge(obj.get_status_display(), "positive" if obj.is_active else "negative")

    @admin.display(description="Last login (Solar Hijri)", ordering="last_login")
    def solar_last_login(self, obj):
        return jalali(obj.last_login)

    @admin.display(description="Created (Solar Hijri)", ordering="created_at")
    def solar_created_at(self, obj):
        return jalali(obj.created_at)

    @admin.display(description="Updated (Solar Hijri)", ordering="updated_at")
    def solar_updated_at(self, obj):
        return jalali(obj.updated_at)
