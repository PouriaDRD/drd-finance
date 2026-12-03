"""One exact aggregation contract for dashboard, reports and exports."""

from django.db import OperationalError, connections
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


def _overflow(rows, error):
    """Only recover from SQLite's known integer overflow, not arbitrary DB failures."""
    return connections[rows.db].vendor == "sqlite" and "integer overflow" in str(error).lower()


def _zero():
    return {"income": 0, "expense": 0, "balance": 0, "count": 0}


def _add(values, amount, kind):
    """Accumulate signed values without decimal or floating-point coercion."""
    values[kind] += abs(amount)
    values["balance"] += amount
    values["count"] += 1


def period_summary(user, *, year=None, month=None):
    """Return unsigned income/expense, signed balance and transaction count."""
    rows = _period(user, year, month)
    try:
        values = rows.aggregate(**_aggregates())
    except OperationalError as error:
        if not _overflow(rows, error):
            raise
        values = _zero()
        for amount, kind in rows.order_by().values_list("amount", "type").iterator(chunk_size=1000):
            _add(values, amount, kind)
        return values
    values["expense"] = -values["expense"]
    return values


def grouped_summary(user, *, year, month=None, by="month"):
    """Aggregate a bounded group key; no caller-supplied ORM expressions."""
    if by not in {"month", "date", "category__name"}:
        raise ValueError("Unsupported grouping.")
    rows = _period(user, year, month)
    try:
        result = list(rows.order_by().values(by).annotate(**_aggregates()).order_by(by))
    except OperationalError as error:
        if not _overflow(rows, error):
            raise
        grouped = {}
        for key, amount, kind in (
            rows.order_by(by).values_list(by, "amount", "type").iterator(chunk_size=1000)
        ):
            _add(grouped.setdefault(key, _zero()), amount, kind)
        return [{by: key, **values} for key, values in grouped.items()]
    for row in result:
        row["expense"] = -row["expense"]
    return result
