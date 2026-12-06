"""Privacy-safe error pages, independent of the database or logged-in account."""

import logging
from urllib.parse import urlencode

from django.conf import settings
from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.templatetags.static import static
from django.urls import reverse
from django.utils.cache import add_never_cache_headers

from apps.core.logging.events import Event, emit

MESSAGES = {
    400: "درخواست نامعتبر است.",
    401: "برای ادامه وارد حساب شوید.",
    403: "دسترسی به این بخش مجاز نیست.",
    404: "صفحه موردنظر پیدا نشد.",
    429: "تعداد درخواست‌ها بیش از حد مجاز است. کمی بعد تلاش کنید.",
    500: "خطایی در سامانه رخ داده است.",
    503: "سامانه موقتاً در دسترس نیست.",
}


def error_response(request, status: int, *, csrf_rejected: bool = False):
    """Use a generic template with no exception details or personal context."""
    english = bool(
        request
        and request.path_info.startswith(("/" + settings.APP_CONFIG.admin_path, "/__debug__/"))
    )
    english_messages = {
        400: "Invalid request.",
        401: "Authentication required.",
        403: "Access denied.",
        404: "Page not found.",
        429: "Too many requests. Try again later.",
        500: "Internal server error.",
        503: "Service temporarily unavailable.",
    }
    context = {
        "status": status,
        "csrf_rejected": csrf_rejected,
        "message": english_messages[status] if english else MESSAGES[status],
        "seo": {
            "public": False,
            "image": settings.APP_CONFIG.public_origin + static("brand/og.png"),
        },
    }
    response = render(
        None,
        "errors/admin_status.html" if english else "errors/status.html",
        context,
        status=status,
    )
    response["Content-Language"] = "en" if english else "fa"
    add_never_cache_headers(response)
    response["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    return response


def bad_request(request, exception):
    return error_response(request, 400)


def forbidden(request, exception=None):
    return error_response(request, 403)


def not_found(request, exception):
    return error_response(request, 404)


def server_error(request):
    return error_response(request, 500)


def csrf_failure(request, reason=""):
    """Expose only a fixed diagnostic category in logs, not the actual reason."""
    if reason.startswith("Origin checking failed"):
        code = "origin"
    elif reason.startswith("Referer checking failed"):
        code = "referer"
    elif "cookie" in reason.lower():
        code = "cookie"
    elif "token" in reason.lower():
        code = "token"
    else:
        code = "other"
    # Django has already rejected this POST. Only recover a syntactically valid
    # but mismatched login token by starting a NEW GET; never replay credentials,
    # authenticate here, or accept a missing/malformed/cross-origin token.
    retry = (
        request.method == "POST"
        and request.path_info == reverse("login")
        and reason == "CSRF token from POST incorrect."
    )
    emit(
        logging.getLogger("drd.security"),
        Event.CSRF_REJECTED,
        logging.WARNING,
        status=303 if retry else 403,
        reason_code=code,
    )
    if retry:
        from apps.authentication.login_redirects import safe_login_destination

        query = {"retry": "csrf"}
        target = safe_login_destination(request, request.POST.get("next", ""))
        if target:
            query["next"] = target
        response = HttpResponseRedirect(reverse("login") + "?" + urlencode(query), status=303)
        add_never_cache_headers(response)
        return response
    return error_response(request, 403, csrf_rejected=True)


class ErrorResponseMiddleware:
    """Provide a consistent 401 HTML response without changing redirects or API JSON."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if response.status_code == 401 and not request.path.startswith("/api/"):
            replacement = error_response(request, 401)
            if response.has_header("WWW-Authenticate"):
                replacement["WWW-Authenticate"] = response["WWW-Authenticate"]
            return replacement
        return response
