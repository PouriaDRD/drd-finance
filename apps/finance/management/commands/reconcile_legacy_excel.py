"""Read-only workbook comparison; no financial fields in output."""

import json
from pathlib import Path
from django.core.management.base import BaseCommand, CommandError
from apps.finance.legacy_release import crosscheck_excel


class Command(BaseCommand):
    help = "Compare legacy XLSX files against an offline legacy SQLite source."

    def add_arguments(self, parser):
        parser.add_argument("--source", required=True, type=Path)
        parser.add_argument("--xlsx", required=True, action="append", type=Path)

    def handle(self, *args, **options):
        try:
            result = crosscheck_excel(options["source"], options["xlsx"])
        except Exception as exc:
            raise CommandError(
                f"Legacy crosscheck failed ({type(exc).__name__}); no private rows displayed."
            ) from None
        self.stdout.write(json.dumps(result, sort_keys=True))
