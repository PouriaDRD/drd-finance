"""Owner-scoped financial exports with spreadsheet formula injection protection."""

import csv
from io import BytesIO

from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.views.decorators.http import require_safe
from openpyxl import Workbook

from apps.core.formatting import jalali
from apps.finance.repositories.transaction import owned_transactions
from apps.finance.views import selected_period


def safe_cell(value):
    """Prevent spreadsheet programs from interpreting untrusted text as a formula."""
    text = str(value or "")
    return (
        "'" + text
        if text.lstrip().startswith(("=", "+", "-", "@", "'"))
        or text.startswith(("\t", "\r", "\n"))
        else text
    )


def export_rows(user, year, month):
    """Keep exact integer tomans, stable identifiers and authoritative dates."""
    for row in owned_transactions(user).filter(year=year, month=month).iterator(chunk_size=500):
        yield [
            str(row.pk),
            row.date.isoformat(),
            jalali(row.date),
            row.type,
            safe_cell(row.category.name if row.category else ""),
            row.amount,
            safe_cell(row.description),
        ]


@login_required
@require_safe
def export_month(request, kind):
    """Download only the selected account's selected monthly transactions."""
    year, month = selected_period(request)
    headers = ["id", "date", "persian_date", "type", "category", "amount_toman", "description"]
    if kind == "csv":
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response.write("\ufeff")
        writer = csv.writer(response)
        writer.writerow(headers)
        writer.writerows(export_rows(request.user, year, month))
    elif kind == "xlsx":
        book = Workbook(write_only=True)
        sheet = book.create_sheet("Transactions")
        sheet.append(headers)
        for row in export_rows(request.user, year, month):
            # Excel only guarantees 15 significant decimal digits; preserve larger integers as text.
            if abs(row[5]) >= 10**15:
                row[5] = str(row[5])
            sheet.append(row)
        output = BytesIO()
        book.save(output)
        response = HttpResponse(
            output.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    else:
        raise Http404
    response["Content-Disposition"] = f'attachment; filename="finance-{year}-{month:02d}.{kind}"'
    return response
