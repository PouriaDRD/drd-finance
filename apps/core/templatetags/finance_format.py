"""Presentation-only formatting; no monetary calculation in templates."""

from django import template

register = template.Library()


@register.filter
def toman(value):
    """Display integer tomans with Persian digits."""
    return f"{int(value):,} تومان".translate(str.maketrans("0123456789,", "۰۱۲۳۴۵۶۷۸۹٬"))
