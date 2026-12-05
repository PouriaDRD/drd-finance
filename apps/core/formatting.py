"""Canonical Persian calendar and integer-toman presentation/input helpers."""

import re
from datetime import date, datetime

import jdatetime
from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.core.money import english_digits as english_digits
from apps.core.money import format_amount
from apps.core.money import parse_amount as parse_amount

PERSIAN = str.maketrans("0123456789,", "۰۱۲۳۴۵۶۷۸۹٬")


def parse_persian_date(value: object) -> date:
    """Parse a Solar Hijri date without implicit Gregorian/timezone conversion."""
    text = english_digits(value).strip()
    if not re.fullmatch(r"[0-9]{4}/[0-9]{1,2}/[0-9]{1,2}", text):
        raise ValidationError("تاریخ مانند ۱۴۰۵/۰۹/۱۲ وارد کنید.")
    try:
        result = jdatetime.date(*map(int, text.split("/"))).togregorian()
    except (ValueError, OverflowError) as exc:
        raise ValidationError("تاریخ نامعتبر است.") from exc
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


def jalali_datetime(value: datetime | None) -> str:
    """Present a local timestamp without dropping its time component."""
    if value is None:
        return "—"
    local = timezone.localtime(value) if timezone.is_aware(value) else value
    return f"{jalali(local)} {local:%H:%M:%S}"


def toman_number(value: int) -> str:
    """Display exact signed integer amounts when the column already names the unit."""
    return format_amount(value).translate(PERSIAN)


def toman(value: int) -> str:
    """Format exact integer toman amounts without float or implicit unit conversion."""
    return f"{toman_number(value)} تومان"
