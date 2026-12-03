"""Authenticated import preview and explicit application."""

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from apps.finance.services.importing import import_transactions


class ImportForm(forms.Form):
    """Limit accepted input to one upload and an explicit requested operation."""

    file = forms.FileField(label="فایل مالی CSV یا Excel")
    action = forms.ChoiceField(
        choices=[("preview", "پیش‌نمایش"), ("apply", "ثبت نهایی")],
        widget=forms.RadioSelect,
        initial="preview",
        label="عملیات",
    )


@login_required
@require_http_methods(["GET", "POST"])
def import_file(request):
    """Never retain uploaded files or show raw parse errors."""
    form = ImportForm(request.POST or None, request.FILES or None)
    result = None
    if request.method == "POST" and form.is_valid():
        try:
            result = import_transactions(
                request.user,
                form.cleaned_data["file"],
                apply=form.cleaned_data["action"] == "apply",
            )
        except (ValidationError, IntegrityError):
            form.add_error(
                None, "ورود فایل موفق نبود. فرمت، مالکیت، تاریخ و شناسه‌ها را بررسی کنید."
            )
    return render(request, "finance/import.html", {"form": form, "result": result})
