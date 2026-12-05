"""Shared allowlisted job engine for Admin, management CLI and scheduled worker."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from uuid import uuid4

from .backups import BackupStore, utc_now
from .storage import (
    OperationBusy,
    OperationError,
    fence,
    identifier,
    private_dir,
    read_json,
    require,
    safe,
    write_json,
)


class Operation(StrEnum):
    BACKUP = "backup"
    VERIFY = "verify"
    RESTORE = "restore"


TERMINAL = {"succeeded", "failed", "needs_review", "cancelled"}
STATES = TERMINAL | {"queued", "awaiting_operator", "running"}


class Engine:
    """File-backed queue outside SQLite, so restore cannot rewind operational state.

    All writers share the same OS fence. An interrupted running job is never
    silently retried. A privileged restore is deliberately not a worker action.
    """

    def __init__(self, root: Path):
        self.root = root.absolute()
        self.ops = private_dir(safe(self.root, ".operations"))
        self.jobs = private_dir(safe(self.ops, "jobs"))

    def _path(self, job_id):
        return safe(self.jobs, identifier(job_id) + ".json")

    def _load(self, job_id):
        row = read_json(self._path(job_id))
        require(
            row.get("id") == job_id
            and row.get("operation") in set(Operation)
            and row.get("state") in STATES,
            "Invalid job record.",
        )
        require(row.get("actor") == "local" or identifier(row.get("actor")), "Invalid job actor.")
        if row["operation"] != Operation.BACKUP:
            identifier(row.get("backup_id"))
        return row

    def _rows(self):
        paths = list(self.jobs.glob("*.json"))
        require(len(paths) <= 1000, "Job catalog limit reached; archive reviewed records.")
        return sorted(
            [self._load(identifier(path.stem)) for path in paths],
            key=lambda row: (row["created_at"], row["id"]),
        )

    def _update(self, row, state, result=None):
        require(state in STATES, "Unknown job state.")
        value = {**row, "state": state, "updated_at": utc_now(), "result": result or {}}
        write_json(self._path(row["id"]), value)
        return value

    def _recover(self):
        rows = self._rows()
        return [
            self._update(row, "needs_review", {"code": "interrupted"})
            if row["state"] == "running"
            else row
            for row in rows
        ]

    def _ready(self, *, deployment_owned=False):
        if safe(self.ops, "manager-config.json").exists():
            raise OperationBusy("Configuration recovery pending.")
        require(not safe(self.ops, "restore.json").exists(), "Restore recovery pending.")
        require(
            deployment_owned or not safe(self.ops, "deployment.json").exists(),
            "Deployment recovery pending.",
        )
        return self._recover()

    def protected_backups(self):
        """Protect queued targets and recovery artifacts from scheduled retention."""
        protected = set()
        for row in self._rows():
            if row["state"] not in TERMINAL or row["state"] == "needs_review":
                if row.get("backup_id"):
                    protected.add(row["backup_id"])
            if row["operation"] == Operation.RESTORE and row.get("result", {}).get("recovery_id"):
                protected.add(row["result"]["recovery_id"])
        return protected

    def list(self):
        return list(reversed(self._rows()))[:100]

    def submit(self, operation: Operation, *, actor: str, backup_id=None, request_id=None):
        with fence(self.root):
            return self._submit_locked(
                operation, actor=actor, backup_id=backup_id, request_id=request_id
            )

    def _submit_locked(self, operation: Operation, *, actor: str, backup_id=None, request_id=None):
        operation = Operation(operation)
        if actor != "local":
            identifier(actor)
        if operation != Operation.BACKUP:
            backup_id = identifier(backup_id)
        else:
            require(backup_id is None, "Backup operation takes no target.")
        job_id = identifier(request_id) if request_id else str(uuid4())
        rows = self._ready()
        path = self._path(job_id)
        if path.exists():
            row = self._load(job_id)
            require(
                (row["operation"], row["actor"], row["backup_id"]) == (operation, actor, backup_id),
                "Idempotency key conflict.",
            )
            return row
        require(
            len(rows) < 1000 and sum(row["state"] not in TERMINAL for row in rows) < 32,
            "Job queue is full.",
        )
        if operation != Operation.BACKUP:
            require(BackupStore(self.root).path(backup_id).is_file(), "Backup not found.")
        row = {
            "id": job_id,
            "operation": operation.value,
            "actor": actor,
            "backup_id": backup_id,
            "state": "awaiting_operator" if operation == Operation.RESTORE else "queued",
            "created_at": utc_now(),
            "updated_at": utc_now(),
            "result": {},
        }
        write_json(path, row, replace=False)
        return row

    def _execute(self, row, action):
        row = self._update(row, "running")
        try:
            result = action()
        except Exception as exc:
            # Never include paths, file contents, credentials or exception messages.
            self._update(
                row,
                "needs_review" if row["operation"] == Operation.RESTORE else "failed",
                {"code": "operation_failed", "error_type": type(exc).__name__},
            )
            raise OperationError("Operation failed; inspect private job state.") from exc
        return self._update(row, "succeeded", result)

    def work(self, authorized, *, job_id=None):
        with fence(self.root):
            return self._work_locked(authorized, job_id=job_id)

    def run_local(self, operation, *, backup_id=None, requested, authorized):
        """Reserve and execute a synchronous CLI job under one fence."""
        require(operation in {Operation.BACKUP, Operation.VERIFY}, "Invalid synchronous operation.")
        with fence(self.root, wait_seconds=30):
            row = self._submit_locked(operation, actor="local", backup_id=backup_id)
            requested()
            return self._work_queued(row, authorized)

    def _work_locked(self, authorized, *, job_id=None):
        rows = self._ready()
        rows = [self._load(job_id)] if job_id else rows
        row = next((item for item in rows if item["state"] == "queued"), None)
        if row is None:
            return None
        return self._work_queued(row, authorized)

    def _work_queued(self, row, authorized):
        require(row["state"] == "queued", "Job is not queued.")
        require(row["operation"] in {Operation.BACKUP, Operation.VERIFY}, "Worker cannot restore.")
        if row["actor"] != "local" and not authorized(row["actor"]):
            return self._update(row, "failed", {"code": "authorization_revoked"})
        store = BackupStore(self.root)
        if row["operation"] == Operation.BACKUP:
            # Artifact identity equals job identity: recovery can locate completed output.
            return self._execute(row, lambda: store.create(row["id"]))
        return self._execute(row, lambda: store.verify(row["backup_id"]))

    def restore_locked(
        self, job_id, *, confirmation, offline_confirmed, authorized, deployment_owned=False
    ):
        """Restore while the trusted local manager already owns the fence."""
        self._ready(deployment_owned=deployment_owned)
        row = self._load(job_id)
        require(
            row["operation"] == Operation.RESTORE and row["state"] == "awaiting_operator",
            "Job is not a pending restore.",
        )
        require(
            offline_confirmed and confirmation == row["backup_id"],
            "Explicit offline backup confirmation required.",
        )
        if row["actor"] != "local" and not authorized(row["actor"]):
            return self._update(row, "failed", {"code": "authorization_revoked"})
        return self._execute(
            row,
            lambda: BackupStore(self.root).restore(
                row["backup_id"], offline_confirmed=offline_confirmed, confirmation=confirmation
            ),
        )

    def restore(self, job_id, *, confirmation, offline_confirmed, authorized):
        with fence(self.root):
            return self.restore_locked(
                job_id,
                confirmation=confirmation,
                offline_confirmed=offline_confirmed,
                authorized=authorized,
            )

    def cancel(self, job_id, *, actor):
        with fence(self.root):
            self._ready()
            row = self._load(job_id)
            require(actor == "local" or actor == row["actor"], "Job is owned by another operator.")
            require(row["state"] in {"queued", "awaiting_operator"}, "Job cannot be cancelled.")
            return self._update(row, "cancelled")

    def prune(self, days=90):
        require(30 <= days <= 365, "Invalid job retention.")
        with fence(self.root):
            self._ready()
            rows = self._rows()
            now = datetime.now(timezone.utc)
            count = 0
            for row in rows[:-100]:
                age = now - datetime.fromisoformat(row["updated_at"])
                if row["state"] in {"succeeded", "failed", "cancelled"} and age.days >= days:
                    self._path(row["id"]).unlink()
                    count += 1
            return count
