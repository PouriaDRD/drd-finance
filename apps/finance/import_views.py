"""Owner-bound, short-lived preview proof for atomic financial imports."""

import hashlib
import logging

from django import forms
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from apps.core.logging.events import Event, emit
from apps.core.security.spreadsheet import SpreadsheetRejected, read_upload
from apps.finance.services.importing import import_transactions
from apps.finance.views import MONTHS, selected_period

SALT = "drd.finance.import-preview.v1"


class ImportForm(forms.Form):
    """Accept one bounded file and an explicit operation."""

    file = forms.FileField(
        label="فایل مالی CSV یا Excel",
        widget=forms.ClearableFileInput(attrs={"accept": ".csv,.xlsx"}),
    )
    action = forms.ChoiceField(
        choices=[("preview", "پیش‌نمایش"), ("apply", "ثبت نهایی")],
        widget=forms.HiddenInput,
        initial="preview",
    )
    proof = forms.CharField(required=False, max_length=1024, widget=forms.HiddenInput)


def fingerprint(upload):
    """Hash the actual bytes, bounded before processing, then rewind."""
    return hashlib.sha256(read_upload(upload).data).hexdigest()


@login_required
@require_http_methods(["GET", "POST"])
def import_file(request):
    """Require a successful preview of exactly the same bytes before applying."""
    form = ImportForm(
        request.POST if request.method == "POST" else None,
        request.FILES if request.method == "POST" else None,
    )
    result = proof = None
    if request.method == "POST" and form.is_valid():
        try:
            if (
                getattr(request, "drd_upload_rejected", False)
                or set(request.FILES) != {"file"}
                or len(request.FILES.getlist("file")) != 1
            ):
                raise ValidationError("Exactly one valid file is required.")
            upload = form.cleaned_data["file"]
            apply = form.cleaned_data["action"] == "apply"
            binding = {
                "owner": str(request.user.pk),
                "sha256": fingerprint(upload),
                "kind": upload.name.rsplit(".", 1)[-1].lower(),
            }
            if (
                apply
                and signing.loads(form.cleaned_data["proof"], salt=SALT, max_age=900) != binding
            ):
                raise ValidationError("Preview mismatch.")
            result = import_transactions(request.user, upload, apply=apply)
            if not apply:
                proof = signing.dumps(binding, salt=SALT)
        except (ValidationError, IntegrityError, signing.BadSignature, SpreadsheetRejected):
            emit(logging.getLogger("drd.security"), Event.FILE_REJECTED, logging.WARNING)
            form.add_error(
                None, "ورود فایل موفق نبود. فایل، مالکیت، تاریخ و پیش‌نمایش معتبر را بررسی کنید."
            )
    year, month = selected_period(request)
    mode = "export" if request.method == "GET" and request.GET.get("mode") == "export" else "import"
    scope = request.GET.get("scope", "month")
    if scope not in {"month", "year", "all"}:
        scope = "month"
    return render(
        request,
        "finance/import.html",
        {
            "form": form,
            "result": result,
            "proof": proof,
            "transfer_mode": mode,
            "export_scope": scope,
            "year": year,
            "month": month,
            "months": enumerate(MONTHS, 1),
        },
    )
