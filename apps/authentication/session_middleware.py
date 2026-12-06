"""Reject revoked or unregistered authenticated sessions before private views."""

from django.contrib.auth import HASH_SESSION_KEY
from django.contrib.auth.models import AnonymousUser
from django.contrib.auth.views import redirect_to_login
from django.db import DatabaseError
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone

from apps.core.views.errors import error_response

from .sessions import bound_session, fingerprint, record_activity, rotate_binding


class AccountSessionMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    @staticmethod
    def reject(request):
        request.session.flush()
        request.user = AnonymousUser()
        # Preserve a safe private navigation, never an interrupted mutation.
        if request.method in {"GET", "HEAD"} and request.path_info.startswith("/panel/"):
            return redirect_to_login(request.get_full_path(), reverse("login"))
        return redirect("login")

    def __call__(self, request):
        # Capture the original DB key before Django lazily authenticates. A
        # secret fallback may rotate that key while resolving request.user.
        original_key = request.session.session_key
        request.account_session = None
        try:
            if request.user.is_authenticated:
                row = bound_session(request.user, original_key)
                if row is None:
                    return self.reject(request)
                new_key = request.session.session_key
                if new_key != original_key:
                    if not rotate_binding(row, original_key, new_key, request.user):
                        return self.reject(request)
                    row.session_key = new_key
                    row.auth_fingerprint = fingerprint(request.user)
                if row.auth_fingerprint != fingerprint(request.user):
                    return self.reject(request)
                if not record_activity(row, request, timezone.now()):
                    return self.reject(request)
                request.account_session = row
        except DatabaseError:
            return error_response(request, 503)
        response = self.get_response(request)
        row = request.account_session
        # Password changes rotate the Django key; preserve the original age.
        # A concurrent revocation wins, even if Django created a fresh DB key.
        if (
            row is not None
            and request.user.is_authenticated
            and request.session.session_key != row.session_key
        ):
            try:
                if not rotate_binding(
                    row,
                    row.session_key,
                    request.session.session_key,
                    request.user,
                    auth_hash=request.session.get(HASH_SESSION_KEY, ""),
                ):
                    return self.reject(request)
            except DatabaseError:
                return error_response(request, 503)
        return response
