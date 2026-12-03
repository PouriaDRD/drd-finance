"""Fail-closed production settings for the guarded deployment manager."""

import os

from django.core.exceptions import ImproperlyConfigured

from apps.core.logging.configuration import build_logging

# Django consumes the complete shared settings namespace. Import the values
# used by production-specific validation explicitly for static analysis.
from .base import *  # noqa: F403
from .base import ALLOWED_HOSTS, APP_CONFIG, DATABASES, DATA_ROOT, SECRET_KEY

if not SECRET_KEY or len(SECRET_KEY) < 50 or SECRET_KEY.startswith("django-insecure"):
    raise ImproperlyConfigured("Set a strong DRD_SECRET_KEY.")
if not os.environ.get("DRD_DATA_ROOT") or not os.environ.get("DRD_ALLOWED_HOSTS"):
    raise ImproperlyConfigured("Explicit DRD_DATA_ROOT and DRD_ALLOWED_HOSTS required.")
if "*" in ALLOWED_HOSTS:
    raise ImproperlyConfigured("Wildcard hosts are forbidden.")
if not APP_CONFIG.public_origin.startswith("https://"):
    raise ImproperlyConfigured("Production DRD_PUBLIC_ORIGIN must use HTTPS.")
if any(
    not value.startswith("https://")
    for value in (*APP_CONFIG.cors_origins, *APP_CONFIG.csrf_origins)
):
    raise ImproperlyConfigured("Production cross-origin configuration requires HTTPS.")
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_SSL_REDIRECT = True
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False
if APP_CONFIG.trust_proxy:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
DATABASES = {
    "default": {
        **DATABASES["default"],
        "OPTIONS": {
            **DATABASES["default"]["OPTIONS"],
            "transaction_mode": "IMMEDIATE",
            "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL; PRAGMA trusted_schema=OFF;",
        },
    },
}
LOGGING = build_logging(DATA_ROOT / "logs", production=True)
