"""Reproducible, synthetic query and timing measurements; never use live data."""

import csv
import io
import json
import os
import sys
import time
from datetime import date
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.testing"


def main():
    """Measure an identical workload on the original and candidate source."""
    import django

    django.setup()
    from django.conf import settings
    from django.core.files.uploadedfile import SimpleUploadedFile
    from django.core.management import call_command
    from django.db import connection
    from django.test import Client
    from django.test.utils import CaptureQueriesContext
    from django.urls import reverse
    from apps.accounts.models import UserModel
    from apps.finance.models import TransactionModel
    from apps.finance.selectors.reporting import grouped_summary, period_summary
    from apps.finance.services.importing import HEADERS, import_transactions
    from apps.finance.services.category import save_category

    if str(settings.DATABASES["default"]["NAME"]) != ":memory:":
        raise RuntimeError("Benchmark requires an in-memory database.")
    call_command("migrate", verbosity=0, interactive=False)
    owner = UserModel.objects.create_superuser("benchmark@example.invalid", None)
    category = save_category(user=owner, name="Synthetic", kind="expense")
    # Fixed workload; bulk fixture setup does not contribute to measured queries.
    TransactionModel.objects.bulk_create(
        [
            TransactionModel(
                id=UUID(int=i + 1),
                user=owner,
                category=category,
                amount=-100,
                type="expense",
                date=date(2023, 3, 21),
                year=1402,
                month=1,
            )
            for i in range(2000)
        ],
        batch_size=100,
    )
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(HEADERS)
    for i in range(100):
        writer.writerow(
            [
                str(UUID(int=10000 + i)),
                "2023-03-21",
                "1402/01/01",
                "expense",
                "Synthetic",
                -123,
                "test",
            ]
        )
    raw = buffer.getvalue().encode()
    operations = {
        "preview_100": lambda: import_transactions(
            owner, SimpleUploadedFile("bench.csv", raw), apply=False
        ),
        "monthly_summary_2000": lambda: period_summary(owner, year=1402, month=1),
        "yearly_groups_2000": lambda: grouped_summary(owner, year=1402),
    }
    client = Client()
    client.force_login(owner)
    pages = {
        "page_dashboard": ("dashboard", {}),
        "page_transactions": ("transactions", {"year": 1402, "month": 1}),
        "page_categories": ("categories", {}),
        "page_monthly_report": ("reports", {"year": 1402, "month": 1}),
        "page_yearly_report": ("reports", {"year": 1402, "period": "year"}),
        "page_transfer": ("import_file", {}),
        "admin_home": ("admin:index", {}),
        "admin_users": ("admin:accounts_usermodel_changelist", {}),
        "admin_transactions": ("admin:finance_transactionmodel_changelist", {}),
        "admin_categories": ("admin:finance_categorymodel_changelist", {}),
        "admin_login_history": ("admin:authentication_loginhistorymodel_changelist", {}),
    }

    def request_page(route, params):
        response = client.get(reverse(route), params)
        if response.status_code != 200:
            raise RuntimeError(f"Benchmark page failed: {route}")
        return response.status_code

    for name, (route, params) in pages.items():
        operations[name] = lambda route=route, params=params: request_page(route, params)
    result = {}
    for name, operation in operations.items():
        start = time.perf_counter()
        with CaptureQueriesContext(connection) as queries:
            value = operation()
        elapsed = (time.perf_counter() - start) * 1000
        result[name] = {
            "queries": len(queries),
            "elapsed_ms": round(elapsed, 3),
            "write_queries": sum(
                q["sql"].lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))
                for q in queries
            ),
        }
        if name == "preview_100" and value["created"] != 100:
            raise RuntimeError("Unexpected benchmark result.")
    if TransactionModel.objects.count() != 2000:
        raise RuntimeError("Benchmark preview persisted data.")
    result["monthly_listing_plan"] = (
        TransactionModel.objects.filter(user=owner, year=1402, month=1)
        .order_by("-date", "-created_at")
        .explain()
    )
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
