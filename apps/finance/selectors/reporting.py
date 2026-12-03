"""One aggregation contract for dashboard, reports and future exports."""

from django.db.models import Count, Q, Sum

from apps.finance.repositories.transaction import owned_transactions


def period_summary(user, *, year=None, month=None):
    """Return unsigned income/expense, signed balance and transaction count."""
    rows = owned_transactions(user)
    if year is not None:
        rows = rows.filter(year=year)
    if month is not None:
        rows = rows.filter(month=month)
    values = rows.aggregate(
        income=Sum("amount", filter=Q(type="income"), default=0),
        expense=Sum("amount", filter=Q(type="expense"), default=0),
        balance=Sum("amount", default=0),
        count=Count("id"),
    )
    values["expense"] = -values["expense"]
    return values
