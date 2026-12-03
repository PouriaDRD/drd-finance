"""Owner-scoped persistence operations."""

from apps.finance.models import TransactionModel


def owned_transactions(user):
    """Return transactions belonging to one authenticated user."""
    if not user.is_authenticated:
        return TransactionModel.objects.none()
    return TransactionModel.objects.filter(user=user).select_related("category")
