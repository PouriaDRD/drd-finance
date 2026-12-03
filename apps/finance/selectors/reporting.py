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


def grouped_summary(user, *, year, month=None, by="month", split_direction=False):
    """Aggregate a bounded group key; no caller-supplied ORM expressions."""
    if by not in {"month", "date", "category__name"}:
        raise ValueError("Unsupported grouping.")
    if split_direction and by != "category__name":
        raise ValueError("Direction split requires category grouping.")
    fields = (by, "type") if split_direction else (by,)
    rows = _period(user, year, month)
    try:
        result = list(rows.order_by().values(*fields).annotate(**_aggregates()).order_by(*fields))
    except OperationalError as error:
        if not _overflow(rows, error):
            raise
        grouped = {}
        for key, amount, kind in (
            rows.order_by(*fields).values_list(by, "amount", "type").iterator(chunk_size=1000)
        ):
            group = (key, kind) if split_direction else (key,)
            _add(grouped.setdefault(group, _zero()), amount, kind)
        return [
            {**dict(zip(fields, key, strict=True)), **values} for key, values in grouped.items()
        ]
    for row in result:
        row["expense"] = -row["expense"]
    return result
