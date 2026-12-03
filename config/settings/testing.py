"""Isolated settings for automated tests."""

from apps.core.logging.configuration import build_logging

from .base import *  # noqa: F403

SECRET_KEY = "django-insecure-isolated-tests-only"
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

LOGGING = build_logging(DATA_ROOT / "logs", files=False)  # noqa: F405
