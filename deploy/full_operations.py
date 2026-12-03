"""Integrate explicit offline full bundles with the existing managed service fence."""

import json
import sqlite3
from contextlib import closing

from apps.operations.full_backup import FullBackupStore, recover_database
from apps.operations.storage import fence, identifier, require, safe


def execute(manager, args):
    """The manager owns host checks, maintenance mode and controlled activation."""
    action = args.action
    root = manager.ROOT
    state = manager.get_state()
    manager.verify_release(state["active"])
    if action == "full-verify":
        with fence(root):
            print(
                json.dumps(
                    FullBackupStore(root).verify_full(identifier(args.backup_id)), sort_keys=True
                )
            )
        return
    manager.approve(args.confirm, action.upper().replace("-", "_"))
    with fence(root):
        store = FullBackupStore(root)
        require(not manager.JOURNAL.exists(), "Deployment recovery pending.")
        if action in {"full-recover", "database-recover"}:
            require(store.journal.is_file(), "No interrupted full restore.")
            bid = identifier(args.backup_id)
        else:
            manager.ensure_idle()
            bid = identifier(args.backup_id) if action == "full-restore" else None
        if bid:
            if action == "database-recover":
                store.verify(bid)
            else:
                store.verify_full(bid)
        manager.nginx_config(state, maintenance=True)
        manager.stop_writers()
        # A stopped WAL database can persist its WAL journal mode even without
        # sidecars. Switch offline to DELETE before the full-file swap.
        db = safe(root, "db.sqlite3")
        if db.exists():
            with closing(sqlite3.connect(db.as_uri() + "?mode=rw", uri=True, timeout=5)) as conn:
                conn.execute("PRAGMA trusted_schema=OFF")
                require(
                    conn.execute("PRAGMA journal_mode=DELETE").fetchone()[0] == "delete",
                    "Cannot checkpoint stopped database.",
                )
        if action == "full-backup":
            result = store.create_full(offline_confirmed=True)
        elif action == "full-restore":
            result = store.restore_full(bid, offline_confirmed=True, confirmation=bid)
        elif action == "full-recover":
            result = store.recover_full(bid, offline_confirmed=True, confirmation=bid)
        elif action == "database-recover":
            result = recover_database(store, bid, offline_confirmed=True, confirmation=bid)
        else:
            raise ValueError("Unsupported full operation.")
        # Print the emergency UUID before readiness checks so the operator can
        # recover even if activation fails after a successful file swap.
        print(json.dumps(result, sort_keys=True), flush=True)
        manager.finish_activation(state)
