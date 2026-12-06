"""Validate the destination of a new, safe GET after authentication."""

from urllib.parse import unquote, urlsplit, urlunsplit

from django.urls import Resolver404, resolve
from django.utils.http import url_has_allowed_host_and_scheme

# These endpoints are not navigation destinations. They must receive a new,
# explicitly authorized POST, never be replayed as part of login.
NON_NAVIGATION = frozenset(
    {
        "login",
        "register",
        "logout",
        "session_revoke",
        "category_bulk",
        "transaction_bulk",
        "operations:submit",
        "operations:cancel",
        "admin:login",
        "admin:logout",
    }
)


def safe_login_destination(request, value):
    if not value or len(value) > 4096:
        return ""
    if not url_has_allowed_host_and_scheme(
        value, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return ""
    try:
        parts = urlsplit(value)
        decoded = unquote(parts.path)
        if (
            not decoded.startswith("/")
            or decoded.startswith("//")
            or "\\" in decoded
            or any(ord(char) < 32 or ord(char) == 127 for char in decoded)
            or any(segment in {".", ".."} for segment in decoded.split("/"))
        ):
            return ""
        match = resolve(decoded, urlconf=getattr(request, "urlconf", None))
    except (Resolver404, ValueError):
        return ""
    if match.view_name in NON_NAVIGATION:
        return ""
    # Normalize same-origin absolute targets to an origin-relative URL.
    # The destination view still performs its own authorization checks.
    return urlunsplit(("", "", parts.path, parts.query, parts.fragment))
