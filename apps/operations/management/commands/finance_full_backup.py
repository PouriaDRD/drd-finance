"""Explicit offline full-scope snapshots. No HTTP or worker restore path."""

import json
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connections
from apps.operations.full_backup import FullBackupStore
from apps.operations.integration import data_root
from apps.operations.storage import fence, require


class Command(BaseCommand):
    help = "Local full database + media bundle; production mutations use drd-finance-manager."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=("create", "verify", "restore", "recover"))
        parser.add_argument("--id")
        parser.add_argument("--confirm")
        parser.add_argument("--offline-confirmed", action="store_true")

    def handle(self, *args, **opts):
        try:
            action = opts["action"]
            require(
                action == "verify" or settings.DEBUG,
                "Production full operations must use the server manager.",
            )
            connections.close_all()
            with fence(data_root()):
                store = FullBackupStore(data_root())
                if action == "verify":
                    result = store.verify_full(opts["id"])
                elif action == "create":
                    result = store.create_full(offline_confirmed=opts["offline_confirmed"])
                elif action == "restore":
                    result = store.restore_full(
                        opts["id"],
                        offline_confirmed=opts["offline_confirmed"],
                        confirmation=opts["confirm"],
                    )
                else:
                    result = store.recover_full(
                        opts["id"],
                        offline_confirmed=opts["offline_confirmed"],
                        confirmation=opts["confirm"],
                    )
        except Exception as exc:
            raise CommandError(
                f"Full operation failed ({type(exc).__name__}); inspect the private restore journal before retrying."
            ) from None
        self.stdout.write(json.dumps(result, indent=2, sort_keys=True))
