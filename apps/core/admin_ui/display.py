"""Consistent escaped badges and financial values for administration tables."""

import jdatetime
from django.utils.html import format_html
from django.utils.safestring import SafeString

from apps.core.money import format_amount


def badge(label: str, tone: str = "neutral") -> SafeString:
    """Render a semantic status without accepting arbitrary class names."""
    tone = tone if tone in {"positive", "negative", "neutral", "accent"} else "neutral"
    return format_html('<span class="drd-status drd-status--{}">{}</span>', tone, label)


def code_value(value: object) -> SafeString:
    """Escape identities and use an explicit empty-state marker."""
    return format_html('<code class="drd-code">{}</code>', value if value is not None else "—")


def amount_value(value: int) -> SafeString:
    """Display signed integer toman amounts without float conversion."""
    return format_html(
        '<span class="drd-amount drd-status--{}" dir="ltr">{}</span>',
        "positive" if value > 0 else "negative",
        format_amount(value, explicit_sign=True),
    )


def persian_date(value) -> str:
    """Format the authoritative Gregorian transaction date for Persian readers."""
    return jdatetime.date.fromgregorian(date=value).strftime("%Y/%m/%d")
