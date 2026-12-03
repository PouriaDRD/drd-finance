"""Prevent browser and proxy caching of sensitive finance pages."""

from django.utils.cache import add_never_cache_headers


class PrivateCacheMiddleware:
    """Apply no-store and noindex to authenticated or account-facing routes."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if (
            request.path.startswith(("/panel/", "/auth/", "/admin/", "/api/"))
            or request.user.is_authenticated
        ):
            add_never_cache_headers(response)
            response["X-Robots-Tag"] = "noindex, nofollow"
        return response
