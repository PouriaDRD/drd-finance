"""One exact aggregation contract for dashboard, reports and exports."""

from django.db.models import Count, Q, Sum

from apps.finance.repositories.transaction import owned_transactions


def _period(user, year=None, month=None):
    """Build an owner-scoped period queryset."""
    rows = owned_transactions(user)
    if year is not None:
        rows = rows.filter(year=year)
    if month is not None:
        rows = rows.filter(month=month)
    return rows


def _aggregates():
    """Reuse exact signed integer expressions in every reporting view."""
    return {
        "income": Sum("amount", filter=Q(type="income"), default=0),
        "expense": Sum("amount", filter=Q(type="expense"), default=0),
        "balance": Sum("amount", default=0),
        "count": Count("id"),
    }


def period_summary(user, *, year=None, month=None):
    """Return unsigned income/expense, signed balance and transaction count."""
    values = _period(user, year, month).aggregate(**_aggregates())
    values["expense"] = -values["expense"]
    return values


def grouped_summary(user, *, year, month=None, by="month"):
    """Aggregate a bounded group key; no caller-supplied ORM expressions."""
    if by not in {"month", "date", "category__name"}:
        raise ValueError("Unsupported grouping.")
    result = list(
        _period(user, year, month).order_by().values(by).annotate(**_aggregates()).order_by(by)
    )
    for row in result:
        row["expense"] = -row["expense"]
    return result
