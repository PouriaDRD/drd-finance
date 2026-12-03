"""Migrate legacy without exposing financial records."""

import json
from pathlib import Path
import sqlite3

from django.core.management.base import BaseCommand, CommandError

from apps.finance.legacy import MigrationError, migrate
from ._legacy import period_valid, destination_path


class Command(BaseCommand):
    help = "Migrate or verify an offline legacy database"

    def add_arguments(self, parser):
        parser.add_argument("--source", required=True, type=Path)
        group = parser.add_mutually_exclusive_group(required=True)
        group.add_argument("--dry-run", action="store_const", const="dry-run", dest="mode")
        group.add_argument("--apply", action="store_const", const="apply", dest="mode")
        parser.add_argument("--offline-confirmed", action="store_true")

    def handle(self, *args, **options):
        if options["mode"] == "apply" and not options["offline_confirmed"]:
            raise CommandError("Stop the application and pass --offline-confirmed.")
        try:
            result = migrate(
                options["source"],
                destination_path(),
                mode=options["mode"],
                period_validator=period_valid,
            )
        except (MigrationError, sqlite3.Error, ValueError, OSError):
            raise CommandError(
                "Legacy operation failed; no financial rows logged. Inspect source/schema/permissions and retry in isolation."
            ) from None
        self.stdout.write(json.dumps(result, indent=2, ensure_ascii=False))
