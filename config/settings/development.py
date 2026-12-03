"""Local-only development settings; diagnostics are opt-in."""

from apps.core.logging.configuration import build_logging

from .base import *  # noqa: F403

DEBUG = True
SECRET_KEY = SECRET_KEY or "django-insecure-local-development-only"  # noqa: F405
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
DATA_ROOT.mkdir(parents=True, exist_ok=True)  # noqa: F405
LOGGING = build_logging(DATA_ROOT / "logs")  # noqa: F405

if APP_CONFIG.debug_toolbar:  # noqa: F405
    INSTALLED_APPS = [*INSTALLED_APPS, "debug_toolbar"]  # noqa: F405
    MIDDLEWARE = list(MIDDLEWARE)  # noqa: F405
    MIDDLEWARE.insert(
        MIDDLEWARE.index("apps.core.security.rate_limit.RateLimitMiddleware") + 1,
        "debug_toolbar.middleware.DebugToolbarMiddleware",
    )
    INTERNAL_IPS = ["127.0.0.1", "::1"]
    DEBUG_TOOLBAR_CONFIG = {"SHOW_TOOLBAR_CALLBACK": "apps.core.security.debug.show_toolbar"}
