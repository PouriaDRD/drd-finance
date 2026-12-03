"""Atomic SQLite/PostgreSQL-compatible fixed-window request limiting."""

import hashlib
import hmac
import ipaddress
import logging
import time

from django.conf import settings
from django.db import connection, DatabaseError

from apps.core.logging.events import Event, emit
from apps.core.models import RateBucket


def client_address(request) -> str:
    """Never trust forwarded addresses unless the managed proxy is local and enabled."""
    address = request.META.get("REMOTE_ADDR", "")
    if settings.APP_CONFIG.trust_proxy and address in {"127.0.0.1", "::1"}:
        address = request.META.get("HTTP_X_REAL_IP", address)
    try:
        return str(ipaddress.ip_address(address))
    except ValueError:
        return "unknown"


def consume(scope: str, identity: str, limit: int, *, seconds: int = 60) -> bool:
    """Reserve one request atomically; deny on database failure rather than bypassing."""
    window = int(time.time()) // seconds * seconds
    key = hmac.new(
        settings.SECRET_KEY.encode(), f"{scope}:{identity}".encode(), hashlib.sha256
    ).hexdigest()
    table = connection.ops.quote_name(RateBucket._meta.db_table)
    # One UPSERT makes concurrent increments atomic, including the first request.
    sql = f"""INSERT INTO {table} ("key", "window", "count") VALUES (%s, %s, 1)
        ON CONFLICT ("key") DO UPDATE SET
        "count" = CASE WHEN {table}."window" = excluded."window" THEN {table}."count" + 1 ELSE 1 END,
        "window" = excluded."window"
        WHERE {table}."window" <> excluded."window" OR {table}."count" < %s"""
    with connection.cursor() as cursor:
        cursor.execute(sql, [key, window, limit])
        return cursor.rowcount == 1


class RateLimitMiddleware:
    """Protect dynamic requests, authentication and authenticated mutations."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from apps.core.views.errors import error_response

        if request.path.startswith((settings.STATIC_URL, "/healthz/", "/livez/", "/readyz/")):
            return self.get_response(request)
        cfg = settings.APP_CONFIG
        identity = client_address(request)
        try:
            allowed = consume("http", identity, cfg.rate_limit)
            if allowed and request.user.is_authenticated:
                path = request.path_info
                if request.method == "POST" and path == "/panel/finance/import/":
                    allowed = consume("file-import", str(request.user.pk), min(cfg.write_limit, 6))
                elif request.method in {"GET", "HEAD"} and path.startswith(
                    "/panel/finance/export/"
                ):
                    allowed = consume("file-export", str(request.user.pk), min(cfg.rate_limit, 20))
            if allowed and request.method == "POST":
                if request.path in {"/auth/login/", "/" + cfg.admin_path + "login/"}:
                    allowed = consume("login", identity, cfg.login_limit)
                    login_name = request.POST.get("username", "").strip().lower()[:254]
                    if allowed and login_name:
                        allowed = consume("login-account", login_name, cfg.login_limit * 2)
                elif request.path == "/auth/register/":
                    allowed = consume("register", identity, cfg.registration_limit)
                elif request.user.is_authenticated:
                    allowed = consume("write", str(request.user.pk), cfg.write_limit)
        except DatabaseError:
            return error_response(request, 503)
        if not allowed:
            emit(logging.getLogger("drd.security"), Event.RATE_LIMITED, logging.WARNING, status=429)
            response = error_response(request, 429)
            response["Retry-After"] = "60"
            return response
        return self.get_response(request)
