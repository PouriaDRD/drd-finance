"""Shared management-command helpers."""

from datetime import date
from pathlib import Path

import jdatetime
from django.conf import settings
from django.core.management.base import CommandError


def period_valid(value, year, month):
    period = jdatetime.date.fromgregorian(date=date.fromisoformat(value))
    return (period.year, period.month) == (year, month)


def destination_path():
    config = settings.DATABASES["default"]
    if config["ENGINE"] != "django.db.backends.sqlite3":
        raise CommandError("Legacy migration supports SQLite only.")
    return Path(config["NAME"])
