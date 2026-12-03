"""Audit legacy without exposing financial records."""

import json
from pathlib import Path
import sqlite3

from django.core.management.base import BaseCommand, CommandError

from apps.finance.legacy import MigrationError, audit
from ._legacy import period_valid


class Command(BaseCommand):
    help = "Inspect legacy database"

    def add_arguments(self, parser):
        parser.add_argument("--source", required=True, type=Path)

    def handle(self, *args, **options):
        try:
            result = audit(options["source"], period_valid)
        except (MigrationError, sqlite3.Error, ValueError, OSError):
            raise CommandError(
                "Legacy operation failed; no financial rows logged. Inspect source/schema/permissions and retry in isolation."
            ) from None
        self.stdout.write(json.dumps(result, indent=2, ensure_ascii=False))
