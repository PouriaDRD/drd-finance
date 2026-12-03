"""Separate English diagnostics/administration from Persian public interfaces."""

from functools import lru_cache
import tomllib

from django.conf import settings
from django.utils import translation


@lru_cache(maxsize=1)
def application_version():
    """Use the package metadata as the single version source."""
    with (settings.BASE_DIR / "pyproject.toml").open("rb") as source:
        return tomllib.load(source)["project"]["version"]


def version_context(request):
    return {"app_version": application_version()}


class DiagnosticsLanguageMiddleware:
    """Keep the outer debug toolbar rendering in English."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        with translation.override("en"):
            return self.get_response(request)


class InterfaceLanguageMiddleware:
    """Render application views in Persian; admin and toolbar routes in English."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        admin = "/" + settings.APP_CONFIG.admin_path
        english = request.path_info.startswith((admin, "/__debug__/"))
        language = "en" if english else "fa"
        with translation.override(language):
            request.LANGUAGE_CODE = language
            response = self.get_response(request)
            response.setdefault("Content-Language", language)
            return response
