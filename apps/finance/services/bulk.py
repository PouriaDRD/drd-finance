"""Bounded, atomic, permission-checked financial bulk mutations."""

from uuid import UUID

from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.logging.events import Event, audit_on_commit
from apps.finance.models import CategoryModel, TransactionModel

MAX_SELECTION = 100
SALT = "drd.finance.bulk-confirmation.v1"
ACTIONS = {"categories": {"hide", "activate", "delete"}, "transactions": {"delete"}}


def selection(actor, resource, action, ids, *, administrator=False):
    """Reject mixed/invalid/foreign selections before displaying or executing."""
    if not actor.is_authenticated or not actor.is_active:
        raise PermissionDenied
    if administrator and not (actor.is_staff and actor.is_superuser):
        raise PermissionDenied
    if resource not in ACTIONS or action not in ACTIONS[resource]:
        raise ValidationError("Unsupported action.")
    if not 1 <= len(ids) <= MAX_SELECTION:
        raise ValidationError("Select between 1 and 100 records.")
    try:
        keys = sorted({str(UUID(str(value))) for value in ids})
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValidationError("Invalid selection.") from exc
    if len(keys) != len(ids):
        raise ValidationError("Duplicate selection.")
    model = CategoryModel if resource == "categories" else TransactionModel
    rows = model.objects.filter(pk__in=keys)
    if not administrator:
        rows = rows.filter(user=actor)
    if rows.count() != len(keys):
        raise ValidationError("Selection is unavailable.")
    binding = {
        "actor": str(actor.pk),
        "resource": resource,
        "action": action,
        "ids": keys,
        "administrator": administrator,
    }
    return rows, binding


def confirmation(actor, resource, action, ids, *, administrator=False):
    _, binding = selection(actor, resource, action, ids, administrator=administrator)
    return signing.dumps(binding, salt=SALT)


@transaction.atomic
def execute(actor, resource, action, ids, proof, *, administrator=False):
    """No partial success; deleting a category preserves all linked transactions."""
    rows, binding = selection(actor, resource, action, ids, administrator=administrator)
    try:
        valid = signing.loads(proof, salt=SALT, max_age=300) == binding
    except (signing.BadSignature, TypeError, ValueError):
        valid = False
    if not valid:
        raise ValidationError("Confirmation is invalid or expired.")
    count = len(binding["ids"])
    if action == "delete":
        # CategoryModel uses SET_NULL on TransactionModel.category. Never cascade finance rows.
        rows.delete()
        audit_on_commit(
            Event.CATEGORIES_BULK_DELETED
            if resource == "categories"
            else Event.TRANSACTIONS_BULK_DELETED
        )
    else:
        rows.update(is_archived=action == "hide", updated_at=timezone.now())
        audit_on_commit(Event.CATEGORIES_BULK_UPDATED)
    return count
