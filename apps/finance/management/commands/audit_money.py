"""Read-only validation of stored SQLite monetary values (aggregate counts only)."""

from django.core.management.base import BaseCommand, CommandError
from django.db import connection


class Command(BaseCommand):
    help = "Audit integer storage and sign invariants without printing financial records."

    def handle(self, *args, **options):
        if connection.vendor != "sqlite":
            raise CommandError("This storage audit supports SQLite only.")
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*), COALESCE(SUM(CASE WHEN typeof(amount) <> 'integer' "
                "OR amount = 0 OR amount < -9223372036854775807 "
                "OR type NOT IN ('income', 'expense') "
                "OR (type = 'income' AND amount < 0) "
                "OR (type = 'expense' AND amount > 0) THEN 1 ELSE 0 END), 0) "
                "FROM finance_transactionmodel"
            )
            total, invalid = cursor.fetchone()
        self.stdout.write(f"Rows checked: {total}; invalid amounts: {invalid}")
        if invalid:
            raise CommandError("Monetary storage audit failed. No records changed.")
        self.stdout.write(self.style.SUCCESS("MONETARY_STORAGE_OK"))
