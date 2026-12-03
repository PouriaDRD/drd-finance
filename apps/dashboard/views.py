"""Owner-scoped dashboard with separate lifetime and current-month metrics."""

import jdatetime
from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_safe

from apps.authentication.models import LoginHistoryModel
from apps.finance.models import CategoryModel
from apps.finance.repositories.transaction import owned_transactions
from apps.finance.selectors.reporting import grouped_summary, period_summary
from apps.finance.views import MONTHS, selected_period


@login_required
@require_safe
def dashboard(request):
    """Use the already grouped current year when possible; never mix periods."""
    user = request.user
    today = timezone.localdate()
    current = jdatetime.date.fromgregorian(date=today)
    year, _ = selected_period(request)
    grouped = {row["month"]: row for row in grouped_summary(user, year=year)}
    zero = {"income": 0, "expense": 0, "balance": 0, "count": 0}
    month_summary = (
        {key: grouped.get(current.month, zero)[key] for key in zero}
        if year == current.year
        else period_summary(user, year=current.year, month=current.month)
    )
    trend = [{"label": label, **grouped.get(i, zero)} for i, label in enumerate(MONTHS, 1)]
    scale = max([1, *(max(row["income"], row["expense"]) for row in trend)])
    return render(
        request,
        "dashboard/index.html",
        {
            "summary": period_summary(user),
            "month_summary": month_summary,
            "today": today,
            "current_year": current.year,
            "current_month": current.month,
            "trend": trend,
            "scale": scale,
            "trend_year": year,
            "recent": owned_transactions(user)[:6],
            "history": LoginHistoryModel.objects.filter(user=user).order_by("-created_at")[:5],
            "category_count": CategoryModel.objects.filter(user=user, is_archived=False).count(),
        },
    )
