"""Exact whole-toman parsing, validation and presentation shared by all entry points."""

import re

from django.core.exceptions import ValidationError

MAX_AMOUNT = 2**63 - 1
DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
AMOUNT_PATTERN = re.compile(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)")


def english_digits(value: object) -> str:
    """Normalize Persian and Arabic-Indic digits to ASCII."""
    return str(value).translate(DIGITS)


def parse_amount(value: object, *, signed: bool = False) -> int:
    """Accept only exact integers or correctly grouped strings, never floats."""
    if type(value) not in (str, int):
        raise ValidationError("مبلغ باید عدد صحیح باشد.")
    text = english_digits(value).strip().replace("٬", ",")
    negative = signed and text.startswith(("-", "−"))
    if negative:
        text = text[1:]
    if not AMOUNT_PATTERN.fullmatch(text):
        raise ValidationError("مبلغ صحیح به تومان وارد کنید.")
    digits = text.replace(",", "")
    if len(digits) > 19:
        raise ValidationError("مبلغ خارج از محدوده است.")
    amount = int(digits)
    if not 0 < amount <= MAX_AMOUNT:
        raise ValidationError("مبلغ خارج از محدوده است.")
    return -amount if negative else amount


def validate_stored_amount(value: object, *, signed: bool = True) -> None:
    """Reject coercion before Django's integer field can truncate a value."""
    if type(value) is not int or not (0 < abs(value) <= MAX_AMOUNT):
        raise ValidationError({"amount": "Enter an exact nonzero integer amount."})
    if not signed and value < 0:
        raise ValidationError({"amount": "Enter a positive integer amount."})


def format_amount(value: int, *, explicit_sign: bool = False) -> str:
    """Group exact integers (including aggregate totals) without numeric coercion."""
    if type(value) is not int:
        raise TypeError("Monetary display requires an integer.")
    return f"{value:+,}" if explicit_sign else f"{value:,}"
