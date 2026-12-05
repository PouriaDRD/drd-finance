"""Operate the same job engine as Django Admin, with explicit offline restore."""

import json
import os
import sqlite3
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connections

from apps.operations.backups import BackupStore
from apps.operations.engine import Engine, Operation
from apps.operations.health import diagnostics
from apps.operations.integration import (
    allowed_events,
    audit_finished,
    audit_requested,
    authorized,
    data_root,
    expected_migrations,
)
from apps.operations.logs import SOURCES, query
from apps.operations.service_snapshot import scheduled_refresh
from apps.operations.storage import OperationBusy, fence, require, safe


class Command(BaseCommand):
    help = "Private allowlisted DRD Finance operations. Never runs arbitrary shell commands."

    def add_arguments(self, parser):
        parser.add_argument(
            "action",
            choices=(
                "init-keys",
                "rotate-key",
                "backup",
                "verify",
                "list",
                "jobs",
                "worker",
                "restore-request",
                "restore",
                "cancel",
                "health",
                "logs",
                "retain",
                "prune-jobs",
            ),
        )
        parser.add_argument("--id")
        parser.add_argument("--confirm")
        parser.add_argument("--offline-confirmed", action="store_true")
        parser.add_argument("--keep", type=int, default=None)
        parser.add_argument("--source", choices=sorted(SOURCES), default="info")
        parser.add_argument("--level", default="")
        parser.add_argument("--search", default="")
        parser.add_argument("--request-id", default="")
        parser.add_argument("--since", default="")
        parser.add_argument("--until", default="")
        parser.add_argument("--page", type=int, default=1)

    def handle(self, *args, **opts):
        root = data_root()
        action = opts["action"]
        try:
            require(Path(root).is_dir(), "Data root does not exist.")
            if action == "health":
                result = diagnostics(root, thorough=True, expected_migrations=expected_migrations())
            elif action == "logs":
                result = query(
                    root,
                    opts["source"],
                    allowed_events=allowed_events(),
                    level=opts["level"],
                    search=opts["search"],
                    request_id=opts["request_id"],
                    since=opts["since"],
                    until=opts["until"],
                    page=opts["page"],
                )
            elif action in {"init-keys", "rotate-key", "list", "retain"}:
                with fence(root, wait_seconds=30 if action == "retain" else 0):
                    require(
                        not safe(root, ".operations", "restore.json").exists(),
                        "Restore recovery pending.",
                    )
                    require(
                        not safe(root, ".operations", "deployment.json").exists(),
                        "Deployment recovery pending.",
                    )
                    require(
                        not safe(root, ".operations", "manager-config.json").exists(),
                        "Configuration recovery pending.",
                    )
                    store = BackupStore(root)
                    if action == "list":
                        result = store.list()
                    elif action == "init-keys":
                        result = {"key_id": store.rotate(initial=True)}
                    elif action == "rotate-key":
                        require(opts["confirm"] == "ROTATE", "Confirm with ROTATE.")
                        result = {"key_id": store.rotate()}
                    else:
                        require(opts["confirm"] == "RETAIN", "Confirm with RETAIN.")
                        result = {
                            "deleted": store.retain(
                                opts["keep"]
                                if opts["keep"] is not None
                                else settings.APP_CONFIG.backup_keep,
                                protected=Engine(root).protected_backups(),
                            )
                        }
            else:
                engine = Engine(root)
                if action == "jobs":
                    result = engine.list()
                elif action == "prune-jobs":
                    require(opts["confirm"] == "PRUNE", "Confirm with PRUNE.")
                    result = {"deleted": engine.prune()}
                elif action == "worker":
                    result = engine.work(authorized, job_id=opts["id"])
                    if not opts["id"]:
                        scheduled_refresh(root)
                elif action == "cancel":
                    result = engine.cancel(opts["id"], actor="local")
                elif action in {"backup", "verify", "restore-request"}:
                    operation = {
                        "backup": Operation.BACKUP,
                        "verify": Operation.VERIFY,
                        "restore-request": Operation.RESTORE,
                    }[action]
                    backup_id = opts["id"] if action != "backup" else None
                    if action == "restore-request":
                        result = engine.submit(operation, actor="local", backup_id=backup_id)
                        audit_requested()
                    else:
                        result = engine.run_local(
                            operation,
                            backup_id=backup_id,
                            requested=audit_requested,
                            authorized=authorized,
                        )
                elif action == "restore":
                    require(opts["offline_confirmed"], "Stop all writers first.")
                    # Production restore is initiated by the local manager, not the web or worker.
                    if not settings.DEBUG:
                        require(
                            os.environ.get("DRD_OFFLINE_OPERATOR") == "1",
                            "Use the production manager for offline restore.",
                        )

                    # Re-check actor permission before closing Django connections.
                    def offline_authorized(actor):
                        try:
                            return authorized(actor)
                        finally:
                            connections.close_all()

                    connections.close_all()
                    result = engine.restore(
                        opts["id"],
                        confirmation=opts["confirm"],
                        offline_confirmed=True,
                        authorized=offline_authorized,
                    )
                else:
                    raise CommandError("Unsupported action.")
            if isinstance(result, dict) and result.get("state") == "succeeded":
                audit_finished()
            elif isinstance(result, dict) and result.get("state") in {"failed", "needs_review"}:
                audit_finished(success=False)
            self.stdout.write(json.dumps(result, indent=2, ensure_ascii=True))
            if isinstance(result, dict) and result.get("state") in {"failed", "needs_review"}:
                raise CommandError("Operation requires review.")
        except OperationBusy as exc:
            if action == "worker" and not opts["id"]:
                scheduled_refresh(root)
                self.stdout.write(json.dumps({"state": "deferred", "code": "operation_busy"}))
                return
            raise CommandError(
                "Operation busy; retry after the current operation completes."
            ) from exc
        except (OSError, RuntimeError, ValueError, KeyError, sqlite3.Error) as exc:
            raise CommandError(
                f"Operation refused or failed ({type(exc).__name__}). Review private state."
            ) from exc
