"""Owner-scoped financial exports with spreadsheet formula injection protection."""

import csv
from io import BytesIO

from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.views.decorators.http import require_safe
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell

from apps.core.formatting import jalali
from apps.core.security.spreadsheet import SpreadsheetRejected, escape_text
from apps.core.views.errors import error_response
from apps.finance.repositories.transaction import owned_transactions
from apps.finance.views import selected_period


def safe_cell(value):
    """Prevent spreadsheet programs from interpreting untrusted text as a formula."""
    return escape_text(value)


def export_rows(user, year, month, *, scope="month"):
    """Keep exact integer tomans, stable identifiers and authoritative dates."""
    rows = owned_transactions(user)
    if scope == "month":
        rows = rows.filter(year=year, month=month)
    elif scope == "year":
        rows = rows.filter(year=year)
    for row in rows.iterator(chunk_size=500):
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
    """Download only the selected account and requested period."""
    try:
        return _build_export(request, kind)
    except SpreadsheetRejected:
        return error_response(request, 400)


def _build_export(request, kind):
    """Generate a complete attachment or return a safe error before sending bytes."""
    year, month = selected_period(request)
    scope = request.GET.get("scope", "month")
    if scope not in {"month", "year", "all"}:
        raise Http404
    headers = ["id", "date", "persian_date", "type", "category", "amount_toman", "description"]
    if kind == "csv":
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response.write("\ufeff")
        writer = csv.writer(response, quoting=csv.QUOTE_ALL)
        writer.writerow(headers)
        writer.writerows(export_rows(request.user, year, month, scope=scope))
    elif kind == "xlsx":
        book = Workbook(write_only=True)
        sheet = book.create_sheet("Transactions")
        sheet.append(headers)
        for row in export_rows(request.user, year, month, scope=scope):
            # Excel only guarantees 15 significant decimal digits; preserve larger integers as text.
            cell = WriteOnlyCell(sheet, value=str(row[5]) if abs(row[5]) >= 10**15 else row[5])
            cell.number_format = "@" if isinstance(cell.value, str) else "#,##0"
            row[5] = cell
            for index in (0, 1, 2, 3, 4, 6):
                text_cell = WriteOnlyCell(sheet, value=row[index])
                text_cell.data_type = "s"
                row[index] = text_cell
            sheet.append(row)
        output = BytesIO()
        book.save(output)
        response = HttpResponse(
            output.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    else:
        raise Http404
    suffix = f"{year}-{month:02d}" if scope == "month" else str(year) if scope == "year" else "all"
    response["Content-Disposition"] = f'attachment; filename="finance-{suffix}.{kind}"'
    response["Cache-Control"] = "no-store, private"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@login_required
@require_safe
def export_center(request):
    """Keep the old export URL as an alias of the unified transfer page."""
    year, month = selected_period(request)
    return redirect(f"{reverse('import_file')}?year={year}&month={month}#export")


@login_required
@require_safe
def export_template(request):
    """Return a blank UTF-8 CSV using the same canonical import header."""
    from apps.finance.services.importing import HEADERS

    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response.write("\ufeff")
    csv.writer(response).writerow(HEADERS)
    response["Content-Disposition"] = 'attachment; filename="finance-template.csv"'
    return response
