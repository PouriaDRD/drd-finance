"""Stable event names shared by infrastructure and domain services."""

import logging
from enum import StrEnum
from functools import partial

from .context import get_request_id


class Event(StrEnum):
    """Enumerate allowed events; never accept arbitrary user text as an event."""

    HTTP_COMPLETED = "http.request.completed"
    HTTP_FAILED = "http.request.failed"
    LOGIN_SUCCEEDED = "auth.login.succeeded"
    LOGIN_FAILED = "auth.login.failed"
    LOGOUT = "auth.logout"
    SESSION_REVOKED = "auth.session.revoked"
    CATEGORY_CREATED = "finance.category.created"
    CATEGORY_UPDATED = "finance.category.updated"
    CATEGORIES_BULK_UPDATED = "finance.categories.bulk_updated"
    CATEGORIES_BULK_DELETED = "finance.categories.bulk_deleted"
    TRANSACTIONS_BULK_DELETED = "finance.transactions.bulk_deleted"
    TRANSACTION_CREATED = "finance.transaction.created"
    TRANSACTION_UPDATED = "finance.transaction.updated"
    TRANSACTION_DELETED = "finance.transaction.deleted"
    TRANSACTIONS_IMPORTED = "finance.transactions.imported"
    FILE_REJECTED = "security.file_rejected"
    RATE_LIMITED = "security.rate_limited"
    CSRF_REJECTED = "security.csrf_rejected"
    ACCOUNT_CREATED = "accounts.created"
    ACCOUNT_UPDATED = "accounts.updated"
    ACCOUNT_DELETED = "accounts.deleted"
    ACCOUNT_PASSWORD_CHANGED = "accounts.password.changed"
    OPERATION_REQUESTED = "operations.requested"
    OPERATION_COMPLETED = "operations.completed"
    OPERATION_FAILED = "operations.failed"


def emit(logger: logging.Logger, event: Event, level: int = logging.INFO, **metadata) -> None:
    """Emit a structured event; the formatter independently allowlists metadata."""
    logger.log(level, event.value, extra={"drd_event": event, "drd_metadata": metadata})


def audit_on_commit(event: Event) -> None:
    """Publish financial events only after the enclosing transaction commits."""
    from django.db import transaction

    callback = partial(
        emit,
        logging.getLogger("drd.audit"),
        event,
        correlation=get_request_id(),
    )
    transaction.on_commit(callback, robust=True)
