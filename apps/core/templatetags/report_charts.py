"""Render chart geometry from already-selected data without additional queries."""

from django import template
from apps.finance.charting import chart_geometry

register = template.Library()


@register.inclusion_tag("components/report_chart.html")
def report_chart(rows, year, month=None, show_totals=False):
    return {"chart": chart_geometry(rows, year, month), "show_totals": show_totals}


@register.filter
def month_name(month):
    from apps.finance.views import MONTHS

    return MONTHS[month - 1] if isinstance(month, int) and 1 <= month <= 12 else "—"
