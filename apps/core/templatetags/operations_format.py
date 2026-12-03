"""Presentation-only formatting; retain raw byte counters in diagnostic APIs."""

from decimal import Decimal

from django import template

register = template.Library()


@register.filter
def storage_size(value):
    """Use SI units (1000 bytes per kB); invalid or absent metrics are unknown."""
    if type(value) is not int or value < 0:
        return "—"
    size = Decimal(value)
    units = ("B", "kB", "MB", "GB", "TB", "PB", "EB")
    unit = units[0]
    for next_unit in units[1:]:
        if size < 1000:
            break
        size /= 1000
        unit = next_unit
    if unit == "B":
        return f"{value:,} B"
    return f"{size:,.2f} {unit}"
