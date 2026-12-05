"""Measure request processing without logging URL parameters or bodies."""

import logging
from time import perf_counter

from .events import Event, emit

logger = logging.getLogger("drd.http")


def resolve_http_log_level(status: int) -> int:
    """Map server failures to error, client failures to warning, others to info."""
    if status >= 500:
        return logging.ERROR
    if status >= 400:
        return logging.WARNING
    return logging.INFO


def route_name(request) -> str:
    """Return a static resolver name, never a concrete path or query string."""
    match = getattr(request, "resolver_match", None)
    if match and match.url_name:
        return match.view_name
    if getattr(request, "path_info", "").startswith("/static/"):
        return "unmatched_static"
    return "unmatched"


class HttpRequestLoggingMiddleware:
    """Emit a single completion event for a synchronous Django request."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        started = perf_counter()
        try:
            response = self.get_response(request)
        except Exception:
            emit(
                logger,
                Event.HTTP_FAILED,
                logging.ERROR,
                method=request.method,
                route=route_name(request),
                duration_ms=(perf_counter() - started) * 1000,
            )
            raise
        emit(
            logger,
            Event.HTTP_COMPLETED,
            resolve_http_log_level(response.status_code),
            method=request.method,
            route=route_name(request),
            status=response.status_code,
            duration_ms=(perf_counter() - started) * 1000,
        )
        return response
