"""Local-only development settings."""

from .base import *  # noqa: F403

DEBUG = True
SECRET_KEY = SECRET_KEY or "django-insecure-local-development-only"  # noqa: F405
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
DATA_ROOT.mkdir(parents=True, exist_ok=True)  # noqa: F405
