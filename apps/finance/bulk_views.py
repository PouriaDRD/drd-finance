"""POST-only, explicit confirmation for the signed-in owner's selections."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import DatabaseError
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.finance.services.bulk import confirmation, execute
from apps.finance.views import selected_period

LABELS = {"hide": "پنهان کردن", "activate": "فعال کردن", "delete": "حذف"}


@login_required
@require_POST
def bulk(request, resource):
    ids = request.POST.getlist("ids")
    action = request.POST.get("action", "")
    proof = request.POST.get("proof", "")
    if resource == "transactions":
        year, month = selected_period(request)
        back = f"{reverse('transactions')}?year={year}&month={month}"
    else:
        back = reverse("categories")
    try:
        if proof:
            count = execute(request.user, resource, action, ids, proof)
            messages.success(request, f"عملیات روی {count} مورد انجام شد.")
            return redirect(back)
        token = confirmation(request.user, resource, action, ids)
    except (ValidationError, DatabaseError):
        messages.error(request, "عملیات انجام نشد؛ انتخاب یا تأیید را بررسی کنید.")
        return redirect(back)
    return render(
        request,
        "finance/bulk_confirm.html",
        {
            "ids": ids,
            "action": action,
            "label": LABELS[action],
            "proof": token,
            "resource": resource,
            "back": back,
            "count": len(ids),
        },
    )
