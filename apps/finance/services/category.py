"""Category writes with historical classification protection."""

from django.core.exceptions import ValidationError
from django.db import transaction

from apps.core.logging.events import Event, audit_on_commit
from apps.finance.models import CategoryModel


@transaction.atomic
def save_category(
    *, user, name: str, kind: str, description="", is_archived=False, category_id=None
):
    """Create/update an owned category without silently reclassifying history."""
    row = (
        CategoryModel.objects.get(pk=category_id, user=user)
        if category_id
        else CategoryModel(user=user)
    )
    if category_id and row.type != kind and row.transactions.exists():
        raise ValidationError({"type": "A category with transactions cannot change direction."})
    row.name, row.type, row.description, row.is_archived = (
        name.strip(),
        kind,
        description,
        is_archived,
    )
    row.full_clean()
    row.save()
    audit_on_commit(Event.CATEGORY_UPDATED if category_id else Event.CATEGORY_CREATED)
    return row
