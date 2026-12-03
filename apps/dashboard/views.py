"""Foundation dashboard backed by the canonical reporting selector."""

from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from apps.finance.selectors.reporting import period_summary


@login_required
def dashboard(request):
    """Show a minimal all-time financial summary for the current user."""
    return render(request, "dashboard/index.html", {"summary": period_summary(request.user)})
