"""Atomic user-scoped financial writes."""

from django.core.exceptions import ValidationError
from django.db import transaction

from apps.core.logging.events import Event, audit_on_commit
from apps.core.money import validate_stored_amount
from apps.finance.models import CategoryModel, TransactionModel
from apps.finance.repositories.transaction import owned_transactions


def _signed_amount(amount: int, category: CategoryModel) -> int:
    validate_stored_amount(amount, signed=False)
    return amount if category.type == "income" else -amount


@transaction.atomic
def create_transaction(*, user, category_id, amount: int, date, description=""):
    """Create a transaction using an active category owned by the caller."""
    category = CategoryModel.objects.get(pk=category_id, user=user, is_archived=False)
    row = TransactionModel.objects.create(
        user=user,
        category=category,
        type=category.type,
        amount=_signed_amount(amount, category),
        date=date,
        description=description,
    )
    audit_on_commit(Event.TRANSACTION_CREATED)
    return row


@transaction.atomic
def update_transaction(*, user, transaction_id, category_id, amount: int, date, description=""):
    """Update an owned transaction, allowing its existing archived category."""
    row = owned_transactions(user).get(pk=transaction_id)
    if category_id is None:
        if row.category_id is not None:
            raise ValidationError({"category": "Category is required."})
        validate_stored_amount(amount, signed=False)
        row.amount = amount if row.type == "income" else -amount
    else:
        category = CategoryModel.objects.get(pk=category_id, user=user)
        if category.is_archived and category.pk != row.category_id:
            raise ValidationError({"category": "Category is archived."})
        row.category, row.type, row.amount = (
            category,
            category.type,
            _signed_amount(amount, category),
        )
    row.date, row.description = date, description
    row.save()
    audit_on_commit(Event.TRANSACTION_UPDATED)
    return row


@transaction.atomic
def delete_transaction(*, user, transaction_id):
    """Delete only a transaction belonging to the caller."""
    owned_transactions(user).get(pk=transaction_id).delete()
    audit_on_commit(Event.TRANSACTION_DELETED)
