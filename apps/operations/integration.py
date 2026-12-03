"""Django adapters for the independent operations engine."""

from functools import lru_cache
from pathlib import Path

from django.conf import settings
from django.db.migrations.loader import MigrationLoader

from apps.accounts.models import UserModel
from apps.core.logging.events import Event, audit_on_commit


def data_root() -> Path:
    return Path(settings.DATA_ROOT).absolute()


def authorized(actor: str) -> bool:
    return UserModel.objects.filter(pk=actor, is_superuser=True, status="active").exists()


def audit_requested():
    audit_on_commit(Event.OPERATION_REQUESTED)


def audit_finished(*, success=True):
    audit_on_commit(Event.OPERATION_COMPLETED if success else Event.OPERATION_FAILED)


def allowed_events():
    return {event.value for event in Event} | {"framework.event"}


@lru_cache(maxsize=1)
def expected_migrations():
    """Return current graph nodes, excluding migrations replaced by squashed nodes."""
    graph = MigrationLoader(None, ignore_no_migrations=True).graph
    return frozenset(node for leaf in graph.leaf_nodes() for node in graph.forwards_plan(leaf))
