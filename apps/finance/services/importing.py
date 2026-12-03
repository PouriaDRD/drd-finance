"""Bounded, atomic, user-scoped financial imports with exact UUID conflict checks."""

import csv
import io
import zipfile
from datetime import date
from uuid import UUID
from xml.etree.ElementTree import ParseError

from django.core.exceptions import ValidationError
from django.db import transaction
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from apps.core.formatting import parse_persian_date
from apps.core.money import parse_amount
from apps.core.logging.events import Event, audit_on_commit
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
MAX_ROWS = 1000


def _raw_rows(upload):
    """Read only small CSV/XLSX files, rejecting compressed bombs and formulas."""
    if upload.size > 2 * 1024 * 1024:
        raise ValidationError("حجم فایل بیش از حد مجاز است.")
    raw = upload.read()
    if upload.name.lower().endswith(".csv"):
        yield from csv.reader(io.StringIO(raw.decode("utf-8-sig")))
    elif upload.name.lower().endswith(".xlsx"):
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            entries = archive.infolist()
            if len(entries) > 200 or sum(x.file_size for x in entries) > 24 * 1024 * 1024:
                raise ValidationError("ساختار فایل اکسل بیش از حد مجاز است.")
        book = load_workbook(io.BytesIO(raw), read_only=True, data_only=False, keep_links=False)
        try:
            sheet = book.active
            if sheet.max_column and sheet.max_column > 14:
                raise ValidationError("تعداد ستون‌ها نامعتبر است.")
            for cells in sheet.iter_rows(max_col=14, max_row=MAX_ROWS + 2):
                if any(cell.data_type == "f" for cell in cells):
                    raise ValidationError("فرمول در فایل ورودی مجاز نیست.")
                values = [cell.value for cell in cells]
                while values and values[-1] is None:
                    values.pop()
                yield values
            if sheet.max_row and sheet.max_row > MAX_ROWS + 1:
                raise ValidationError("تعداد ردیف‌ها بیش از حد مجاز است.")
        finally:
            book.close()
    else:
        raise ValidationError("فقط CSV و XLSX مجاز هستند.")


def _text(value):
    """Reverse the application's explicit spreadsheet text escaping."""
    text = str(value or "")
    if text.startswith("'") and (
        text[1:2] in {"'", "=", "+", "-", "@", "\t", "\r", "\n"}
        or text[1:].lstrip().startswith(("=", "+", "-", "@"))
    ):
        return text[1:]
    return text


def _record(values, legacy, user, *, excel=False):
    """Normalize a row without trusting owner, derived period or numeric precision."""
    if legacy:
        values = list(values) + [None] * (14 - len(values))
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
        values = list(values) + [None] * (7 - len(values))
        if len(values) != 7:
            raise ValidationError("ساختار ستون‌ها نامعتبر است.")
        pk, gregorian, solar, kind, category, amount, description = values
    pk = UUID(str(pk))
    if hasattr(gregorian, "date"):
        gregorian = gregorian.date()
    day = date.fromisoformat(str(gregorian))
    if parse_persian_date(solar) != day or kind not in {"income", "expense"}:
        raise ValidationError("نوع یا تاریخ تراکنش نامعتبر است.")
    if excel and type(amount) is int and abs(amount) >= 10**15:
        raise ValidationError("مبالغ بزرگ در Excel باید به صورت متن دقیق باشند.")
    value = parse_amount(amount, signed=True)
    if (value > 0) != (kind == "income"):
        raise ValidationError("علامت مبلغ با نوع تراکنش سازگار نیست.")
    category, description = _text(category), _text(description)
    if len(category) > 256 or len(description) > 2000:
        raise ValidationError("طول متن بیش از حد مجاز است.")
    return pk, day, kind, category, value, description


@transaction.atomic
def import_transactions(user, upload, *, apply: bool) -> dict:
    """Preview by rollback or apply atomically; identical UUIDs are idempotent."""
    if not user.is_authenticated:
        raise ValidationError("Authentication required.")
    try:
        rows = iter(_raw_rows(upload))
        headers = tuple(next(rows))
        legacy = headers == LEGACY_HEADERS
        if not legacy and headers != HEADERS:
            raise ValidationError("ستون‌های فایل با فرمت خروجی سازگار نیستند.")
        created = skipped = 0
        preview = []
        for index, values in enumerate(rows, 1):
            if not any(value is not None and value != "" for value in values):
                continue
            if index > MAX_ROWS:
                raise ValidationError("تعداد ردیف‌ها بیش از حد مجاز است.")
            pk, day, kind, name, amount, description = _record(
                values, legacy, user, excel=upload.name.lower().endswith(".xlsx")
            )
            existing = TransactionModel.objects.filter(pk=pk).select_related("category").first()
            if not apply and len(preview) < 20:
                preview.append(
                    {
                        "date": day,
                        "category": name,
                        "amount": amount,
                        "type": kind,
                        "duplicate": existing is not None,
                    }
                )
            if existing:
                if (
                    existing.user_id != user.pk
                    or existing.date != day
                    or existing.type != kind
                    or existing.amount != amount
                    or (existing.category.name if existing.category else "") != name
                    or (existing.description or "") != description
                ):
                    raise ValidationError("شناسه تکراری با اطلاعات متفاوت؛ ورود متوقف شد.")
                skipped += 1
                continue
            category = None
            if name:
                category = CategoryModel.objects.filter(user=user, name=name, type=kind).first()
                if category is None:
                    category = save_category(user=user, name=name, kind=kind)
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
        if not apply:
            transaction.set_rollback(True)
        elif created:
            audit_on_commit(Event.TRANSACTIONS_IMPORTED)
        return {"created": created, "skipped": skipped, "applied": apply, "preview": preview}
    except (
        ValueError,
        TypeError,
        UnicodeError,
        StopIteration,
        zipfile.BadZipFile,
        csv.Error,
        OSError,
        InvalidFileException,
        ParseError,
        KeyError,
        OverflowError,
    ) as exc:
        raise ValidationError("فایل یا مقادیر آن نامعتبر هستند.") from exc
