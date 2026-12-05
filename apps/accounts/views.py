"""Private account profile, login history and authenticated session control."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import DatabaseError
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST, require_safe

from apps.authentication.models import LoginHistoryModel
from apps.authentication.session_policy import PROTECTION_PERIOD, may_revoke
from apps.authentication.sessions import active_sessions, revoke_session
from apps.core.logging.events import Event, audit_on_commit
from apps.core.views.errors import error_response


def session_card(row, current, now):
    """Explicit projection: never pass session keys or fingerprints to the template."""
    return {
        "id": row.id,
        "created_at": row.created_at,
        "last_seen_at": row.last_seen_at,
        "ip_address": row.ip_address,
        "browser": row.browser,
        "operating_system": row.operating_system,
        "device": row.device,
        "legacy": row.legacy,
        "current": row.id == current.id,
        "can_revoke": may_revoke(current, row, now),
    }


@login_required
@require_safe
def profile(request):
    """Expose only the current account and its own history and sessions."""
    rows = LoginHistoryModel.objects.filter(user=request.user)
    now = timezone.now()
    current = request.account_session
    if current is None:
        return error_response(request, 403)
    others = active_sessions(request.user, now).exclude(pk=current.pk)
    session_page = Paginator(others, 8).get_page(request.GET.get("sessions_page"))
    session_cards = [session_card(row, current, now) for row in session_page]
    # Pass only pagination scalars; Page.object_list would retain private keys.
    return render(
        request,
        "accounts/profile.html",
        {
            "rows": Paginator(rows, 20).get_page(request.GET.get("page")),
            "current_session": session_card(current, current, now),
            "session_cards": session_cards,
            "session_count": session_page.paginator.count + 1,
            "session_number": session_page.number,
            "session_pages": session_page.paginator.num_pages,
            "session_previous": session_page.previous_page_number()
            if session_page.has_previous()
            else None,
            "session_next": session_page.next_page_number() if session_page.has_next() else None,
            "session_unlock_at": current.created_at + PROTECTION_PERIOD,
            "session_protected": now < current.created_at + PROTECTION_PERIOD,
        },
    )


@login_required
@require_POST
def session_revoke(request, session_id):
    """Require explicit confirmation, owner scope and server-side age checks."""
    if request.POST.get("confirm") != "1" or request.account_session is None:
        return error_response(request, 403)
    try:
        revoke_session(
            request.user, request.account_session.pk, request.session.session_key, session_id
        )
    except DatabaseError:
        return error_response(request, 503)
    audit_on_commit(Event.SESSION_REVOKED)
    messages.success(request, "نشست انتخاب‌شده پایان یافت.")
    return redirect(reverse("profile") + "#active-sessions")
