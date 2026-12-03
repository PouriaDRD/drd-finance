"""Parse bounded, inert financial data before an atomic, owner-scoped import."""

import csv
import io
from datetime import date
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from xml.etree.ElementTree import ParseError

from apps.core.formatting import parse_persian_date
from apps.core.logging.events import Event, audit_on_commit
from apps.core.money import parse_amount
from apps.core.security.spreadsheet import (
    MAX_COLUMNS,
    MAX_ROWS,
    SpreadsheetRejected,
    csv_rows,
    read_upload,
    unescape_text,
    validate_xlsx,
)
from apps.finance.models import CategoryModel, TransactionModel
from apps.finance.services.category import save_category

HEADERS = ("id", "date", "persian_date", "type", "category", "amount_toman", "description")
LEGACY_HEADERS = (
    "شناسه",
    "ایمیل کاربر",
    "دسته‌بندی",
    "نوع دسته‌بندی",
    "نوع تراکنش",
    "مبلغ",
    "مبلغ مطلق",
    "توضیحات",
    "تاریخ شمسی",
    "ماه شمسی",
    "سال شمسی",
    "شماره ماه",
    "تاریخ میلادی",
    "تاریخ ایجاد",
)


def _raw_rows(upload):
    """Only invoke openpyxl after a complete archive and XML inspection."""
    source = read_upload(upload)
    if source.kind == "csv":
        yield from csv_rows(source.data)
        return
    validate_xlsx(source.data)
    book = load_workbook(io.BytesIO(source.data), read_only=True, data_only=False, keep_links=False)
    try:
        sheet = book.active
        # Actual cell addresses were validated; dimension metadata is untrusted.
        sheet.reset_dimensions()
        for cells in sheet.iter_rows(max_col=MAX_COLUMNS):
            if any(cell.data_type == "f" for cell in cells):
                raise SpreadsheetRejected("Formula cells are forbidden.")
            values = [cell.value for cell in cells]
            while values and values[-1] is None:
                values.pop()
            yield values
    finally:
        book.close()


def _record(values, legacy, user, *, excel=False):
    """Validate fields without trusting the owner, period, sign or numeric precision."""
    width = len(LEGACY_HEADERS if legacy else HEADERS)
    if len(values) > width:
        raise ValidationError("ساختار ستون‌ها نامعتبر است.")
    values = list(values) + [None] * (width - len(values))
    if legacy:
        if str(values[1]).strip().lower() != user.email.lower():
            raise ValidationError("مالک فایل با حساب جاری مطابقت ندارد.")
        pk, gregorian, solar, kind, category, amount, description = (
            values[0],
            values[12],
            values[8],
            values[4],
            values[2],
            values[5],
            values[7],
        )
        kind = {"درآمد": "income", "هزینه": "expense"}.get(kind, kind)
    else:
        pk, gregorian, solar, kind, category, amount, description = values
    pk = UUID(str(pk))
    if hasattr(gregorian, "date"):
        gregorian = gregorian.date()
    day = date.fromisoformat(str(gregorian))
    if parse_persian_date(solar) != day or kind not in {"income", "expense"}:
        raise ValidationError("نوع یا تاریخ تراکنش نامعتبر است.")
    if day > timezone.localdate() or day < date(2021, 3, 21):
        raise ValidationError("تاریخ خارج از محدوده مجاز است.")
    if excel and type(amount) is int and abs(amount) >= 10**15:
        raise ValidationError("مبالغ بزرگ در Excel باید به صورت متن دقیق باشند.")
    value = parse_amount(amount, signed=True)
    if (value > 0) != (kind == "income"):
        raise ValidationError("علامت مبلغ با نوع تراکنش سازگار نیست.")
    # Text is never used as SQL, HTML, a filename, or a command. Preserve literal text.
    if category is not None and not isinstance(category, str):
        raise ValidationError("نام دسته‌بندی باید متن باشد.")
    if description is not None and not isinstance(description, str):
        raise ValidationError("توضیحات باید متن باشد.")
    raw_category = unescape_text(category)
    category, description = raw_category.strip(), unescape_text(description)
    if raw_category and not category:
        raise ValidationError("نام دسته‌بندی نامعتبر است.")
    if len(category) > 256 or len(description) > 2000:
        raise ValidationError("طول متن بیش از حد مجاز است.")
    return pk, day, kind, category, value, description


def _parse(user, upload):
    """Complete validation outside the write transaction, including duplicate input rows."""
    try:
        rows = iter(_raw_rows(upload))
        headers = tuple(next(rows))
        legacy = headers == LEGACY_HEADERS
        if not legacy and headers != HEADERS:
            raise ValidationError("ستون‌های فایل با فرمت خروجی سازگار نیستند.")
        parsed = []
        for index, values in enumerate(rows, 1):
            if index > MAX_ROWS:
                raise ValidationError("تعداد ردیف‌ها بیش از حد مجاز است.")
            if not any(value is not None and value != "" for value in values):
                continue
            parsed.append(
                _record(values, legacy, user, excel=upload.name.lower().endswith(".xlsx"))
            )
        return parsed
    except (
        ValueError,
        TypeError,
        UnicodeError,
        StopIteration,
        csv.Error,
        OSError,
        InvalidFileException,
        ParseError,
        KeyError,
        IndexError,
        AttributeError,
        OverflowError,
        RecursionError,
        RuntimeError,
    ) as exc:
        raise ValidationError("فایل یا مقادیر آن نامعتبر هستند.") from exc


def _reconcile(user, records, *, apply):
    """Read existing rows in batches; preview never inserts rows or acquires a write lock."""
    existing = TransactionModel.objects.select_related("category").in_bulk({r[0] for r in records})
    seen = {}
    preview = []
    created = skipped = 0
    categories = {}
    for pk, day, kind, name, amount, description in records:
        data = (day, kind, name, amount, description)
        old = existing.get(pk)
        duplicate = old is not None or pk in seen
        if old is not None and (
            old.user_id != user.pk
            or (
                old.date,
                old.type,
                old.category.name if old.category else "",
                old.amount,
                old.description or "",
            )
            != data
        ):
            raise ValidationError("شناسه تکراری با اطلاعات متفاوت؛ ورود متوقف شد.")
        if pk in seen and seen[pk] != data:
            raise ValidationError("شناسه تکراری با اطلاعات متفاوت؛ ورود متوقف شد.")
        if not apply and len(preview) < 20:
            preview.append(
                {
                    "date": day,
                    "category": name,
                    "amount": amount,
                    "type": kind,
                    "duplicate": duplicate,
                }
            )
        if duplicate:
            skipped += 1
            continue
        seen[pk] = data
        if apply:
            category = None
            if name:
                key = (name, kind)
                if key not in categories:
                    category = CategoryModel.objects.filter(user=user, name=name, type=kind).first()
                    categories[key] = category or save_category(user=user, name=name, kind=kind)
                category = categories[key]
            TransactionModel.objects.create(
                pk=pk,
                user=user,
                category=category,
                type=kind,
                amount=amount,
                date=day,
                description=description,
            )
        created += 1
    if apply and created:
        audit_on_commit(Event.TRANSACTIONS_IMPORTED)
    return {"created": created, "skipped": skipped, "applied": apply, "preview": preview}


def import_transactions(user, upload, *, apply: bool) -> dict:
    """Authenticate, parse, reconcile, then write only on explicit confirmed apply."""
    if not user.is_authenticated or not user.is_active:
        raise ValidationError("Authentication required.")
    records = _parse(user, upload)
    if not apply:
        return _reconcile(user, records, apply=False)
    with transaction.atomic():
        return _reconcile(user, records, apply=True)
