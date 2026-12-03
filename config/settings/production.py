"""Fail-closed production settings for the guarded deployment manager."""

import os

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403

if not SECRET_KEY or len(SECRET_KEY) < 50 or SECRET_KEY.startswith("django-insecure"):  # noqa: F405
    raise ImproperlyConfigured("Set a strong DRD_SECRET_KEY.")
if not os.environ.get("DRD_DATA_ROOT") or not os.environ.get("DRD_ALLOWED_HOSTS"):
    raise ImproperlyConfigured("Explicit DRD_DATA_ROOT and DRD_ALLOWED_HOSTS required.")
if "*" in ALLOWED_HOSTS:  # noqa: F405
    raise ImproperlyConfigured("Wildcard hosts are forbidden.")
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_SSL_REDIRECT = True
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False
# Enable only when the managed reverse proxy overwrites the incoming header.
if os.getenv("DRD_TRUST_PROXY") == "1":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
