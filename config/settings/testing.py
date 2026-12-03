"""Isolated settings for automated tests."""

from .base import *  # noqa: F403

SECRET_KEY = "django-insecure-isolated-tests-only"
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
