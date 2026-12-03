"""Canonical Persian calendar and integer-toman presentation/input helpers."""

import re
from datetime import date, datetime

import jdatetime
from django.core.exceptions import ValidationError
from django.utils import timezone

DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
PERSIAN = str.maketrans("0123456789,", "۰۱۲۳۴۵۶۷۸۹٬")


def english_digits(value: object) -> str:
    """Normalize Persian and Arabic-Indic digits to ASCII."""
    return str(value).translate(DIGITS)


def parse_amount(value: object) -> int:
    """Accept only positive whole tomans and well-formed thousands grouping."""
    text = english_digits(value).strip().replace("٬", ",")
    if not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)", text):
        raise ValidationError("مبلغ صحیح به تومان وارد کنید.")
    if len(text.replace(",", "")) > 19:
        raise ValidationError("مبلغ خارج از محدوده است.")
    amount = int(text.replace(",", ""))
    if not 0 < amount <= 2**63 - 1:
        raise ValidationError("مبلغ خارج از محدوده است.")
    return amount


def parse_persian_date(value: object) -> date:
    """Parse a Solar Hijri date without implicit Gregorian/timezone conversion."""
    text = english_digits(value).strip()
    if not re.fullmatch(r"[0-9]{4}/[0-9]{1,2}/[0-9]{1,2}", text):
        raise ValidationError("تاریخ شمسی مانند ۱۴۰۵/۰۹/۱۲ وارد کنید.")
    try:
        result = jdatetime.date(*map(int, text.split("/"))).togregorian()
    except (ValueError, OverflowError) as exc:
        raise ValidationError("تاریخ شمسی نامعتبر است.") from exc
    if result > timezone.localdate() or int(text[:4]) < 1400:
        raise ValidationError("تاریخ خارج از محدوده مجاز است.")
    return result


def jalali(value: date | datetime | None) -> str:
    """Display Gregorian dates as Solar Hijri; localize aware datetimes first."""
    if value is None:
        return "—"
    if isinstance(value, datetime):
        value = timezone.localtime(value).date() if timezone.is_aware(value) else value.date()
    return jdatetime.date.fromgregorian(date=value).strftime("%Y/%m/%d")


def toman(value: int) -> str:
    """Format exact integer toman amounts without float or implicit unit conversion."""
    return f"{value:,} تومان".translate(PERSIAN)
