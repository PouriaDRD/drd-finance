"""Private account profile and login history."""

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import render
from django.views.decorators.http import require_safe

from apps.authentication.models import LoginHistoryModel


@login_required
@require_safe
def profile(request):
    """Expose only the current account and its own login history."""
    rows = LoginHistoryModel.objects.filter(user=request.user)
    return render(
        request,
        "accounts/profile.html",
        {"rows": Paginator(rows, 20).get_page(request.GET.get("page"))},
    )
