"""Keep debug toolbar restricted to explicitly enabled, local development sessions."""

from django.conf import settings


def show_toolbar(request) -> bool:
    """Only a local, authenticated superuser may see diagnostic SQL and settings."""
    user = getattr(request, "user", None)
    return bool(
        settings.DEBUG
        and settings.APP_CONFIG.debug_toolbar
        and request.META.get("REMOTE_ADDR") in {"127.0.0.1", "::1"}
        and user
        and user.is_authenticated
        and user.is_superuser
    )
