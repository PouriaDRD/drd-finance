"""Defense-in-depth response headers, independent of application templates."""

from django.conf import settings


class SecurityHeadersMiddleware:
    """Restrict browser capabilities; debug tooling is never exposed in production."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method in {"POST", "PUT", "PATCH"}:
            try:
                length = int(request.META.get("CONTENT_LENGTH") or 0)
            except (TypeError, ValueError):
                length = -1
            if not 0 <= length <= 3 * 1024 * 1024:
                from apps.core.views.errors import error_response

                # The shared error renderer already has a generic 400 response.
                return error_response(request, 400)
        response = self.get_response(request)
        response.setdefault("Referrer-Policy", settings.SECURE_REFERRER_POLICY)
        response.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if not settings.DEBUG:
            response.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'",
            )
        return response
