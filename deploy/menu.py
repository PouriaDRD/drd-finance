"""Interactive front end for the existing guarded CLI; no privileged logic here."""

from __future__ import annotations

import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class Item:
    title: str
    action: str
    fields: tuple = ()
    confirmation: str = ""
    fixed: tuple = ()


SHA = (("--commit", "Approved full commit SHA"),)
UUID = (("--id", "Backup UUID"),)
FULL = (("--backup-id", "Full backup UUID"),)
GROUPS = (
    (
        "Install / Update",
        (
            Item(
                "Install approved release",
                "install",
                SHA + (("--domain", "Domain"), ("--email", "ACME email")),
                "INSTALL",
            ),
            Item("Update approved release", "update", SHA, "UPDATE"),
            Item(
                "Recover deployment",
                "recover-deployment",
                (("--email", "ACME email (blank if not needed)"),),
                "RECOVER",
            ),
        ),
    ),
    (
        "Services",
        (
            Item("Service status", "service-status"),
            Item("Start web", "start", confirmation="START"),
            Item("Stop web", "stop", confirmation="STOP"),
            Item("Restart web", "restart", confirmation="RESTART"),
            Item(
                "Start managed timer",
                "timer-start",
                (("--unit", "operations or backup"),),
                "START_TIMER",
            ),
            Item(
                "Stop managed timer",
                "timer-stop",
                (("--unit", "operations or backup"),),
                "STOP_TIMER",
            ),
        ),
    ),
    (
        "System health",
        (
            Item("Health and readiness", "status"),
            Item("Resource summary", "resources"),
            Item("Deployment security", "security"),
        ),
    ),
    (
        "Backup management",
        (
            Item("Create encrypted database backup", "backup", confirmation="BACKUP"),
            Item("List backups", "list"),
            Item("Verify backup", "verify", UUID),
            Item("Full offline bundle", "full-backup", confirmation="FULL_BACKUP"),
            Item("Verify full bundle", "full-verify", FULL),
            Item("Backup schedule", "schedule-show"),
            Item(
                "Set daily backup time",
                "schedule-set",
                (("--value", "Server local HH:MM"),),
                "SCHEDULE",
            ),
            Item("Reset daily backup schedule", "schedule-reset", confirmation="SCHEDULE"),
            Item(
                "Set scheduled local retention",
                "config-set",
                (("--value", "2 to 90 backups"),),
                "CONFIGURE",
                ("--key", "DRD_BACKUP_KEEP"),
            ),
            Item(
                "Apply local retention now",
                "retain",
                (("--keep", "Verified backups to retain"),),
                "RETAIN",
            ),
        ),
    ),
    (
        "Restore / Recovery",
        (
            Item("Queue database restore", "restore-request", UUID, "QUEUE_RESTORE"),
            Item(
                "Restore queued database backup",
                "restore",
                (("--id", "Job UUID"), ("--backup-id", "Backup UUID")),
                "RESTORE",
            ),
            Item("Restore full bundle", "full-restore", FULL, "FULL_RESTORE"),
            Item("Recover full restore", "full-recover", FULL, "FULL_RECOVER"),
            Item("Recover database restore", "database-recover", FULL, "DATABASE_RECOVER"),
            Item("Jobs", "jobs"),
            Item(
                "Recover interrupted configuration", "config-recover", confirmation="RECOVER_CONFIG"
            ),
        ),
    ),
    (
        "Domain / SSL",
        (
            Item("Current domain and certificate", "domain-ssl"),
            Item("Renew current certificate", "renew-tls", confirmation="RENEW"),
            Item(
                "Preflight a proposed domain (no change)",
                "domain-plan",
                (("--domain", "Proposed domain"),),
            ),
            Item(
                "Switch to pre-issued TLS domain",
                "domain-switch",
                (("--domain", "New domain (DNS and certificate ready)"),),
                "SWITCH_DOMAIN",
            ),
        ),
    ),
    (
        "Configuration",
        (
            Item("Effective configuration (non-secret)", "config-show"),
            Item(
                "Set registration",
                "config-set",
                (("--value", "0 or 1"),),
                "CONFIGURE",
                ("--key", "DRD_ALLOW_REGISTRATION"),
            ),
            Item(
                "Set admin path",
                "config-set",
                (("--value", "New path"),),
                "CONFIGURE",
                ("--key", "DRD_ADMIN_PATH"),
            ),
            Item(
                "Set rate limit",
                "config-set",
                (("--value", "Requests per minute"),),
                "CONFIGURE",
                ("--key", "DRD_RATE_LIMIT"),
            ),
        ),
    ),
    (
        "User management",
        (
            Item("List administrator metadata", "admin-list"),
            Item("Create superuser", "bootstrap-admin", confirmation="BOOTSTRAP"),
            Item(
                "Change active superuser password",
                "admin-password",
                (("--email", "Administrator email"),),
                "PASSWORD",
            ),
        ),
    ),
    (
        "Logs / Security",
        (
            Item(
                "Redacted logs",
                "logs",
                (
                    (
                        "--source",
                        "info / warning / error / security / audit / nginx / gunicorn / systemd",
                    ),
                ),
            ),
            Item("Refresh sanitized OS summaries", "sync-logs", confirmation="SYNC_LOGS"),
            Item("Security checks", "security"),
        ),
    ),
    (
        "Releases / Rollback",
        (
            Item("Release inventory", "releases"),
            Item("Rollback to recorded previous release", "rollback", SHA, "ROLLBACK"),
        ),
    ),
    (
        "Maintenance / Cleanup",
        (
            Item("Preview inactive release cleanup", "cleanup-plan"),
            Item("Remove verified inactive release", "cleanup", SHA, "CLEANUP"),
            Item("Approved package index", "mirrors"),
            Item(
                "Uninstall managed units (preserve private data)",
                "uninstall",
                confirmation="UNINSTALL",
            ),
        ),
    ),
)
# Some confirmations are a menu-only second factor for an existing read/write CLI.
MENU_ONLY = {"BACKUP", "QUEUE_RESTORE", "SYNC_LOGS"}


def choose(prompt, count, ask, emit):
    while True:
        value = ask(prompt).strip()
        if value.isascii() and value.isdigit() and len(value) <= 3 and 0 <= int(value) <= count:
            return int(value)
        emit("Invalid selection.")


def arguments(item, ask, emit):
    args = [item.action, *item.fixed]
    for flag, prompt in item.fields:
        value = ask(prompt + ": ").strip()
        if not value:
            if item.action == "recover-deployment" and flag == "--email":
                continue
            emit("Cancelled: required value missing.")
            return None
        if value.startswith("-") or any(ord(c) < 32 for c in value):
            emit("Invalid value; cancelled.")
            return None
        args += [flag, value]
    if item.confirmation:
        if ask(f"Type {item.confirmation} to continue: ").strip() != item.confirmation:
            emit("Cancelled. No action executed.")
            return None
        if item.confirmation not in MENU_ONLY:
            args += ["--confirm", item.confirmation]
    return args


def run(dispatch, snapshot, *, ask=input, emit=print):
    """One input loop; EOF/Ctrl+C cancels the menu, never approves a mutation."""
    try:
        while True:
            emit("\nDRD FINANCE / UNIFIED OPERATIONS MANAGER")
            emit("=" * 54)
            for line in snapshot():
                emit(line)
            for number, (title, _) in enumerate(GROUPS, 1):
                emit(f" {number:02d}  {title}")
            emit(" 00  Exit")
            group = choose("Select: ", len(GROUPS), ask, emit)
            if not group:
                return 0
            title, items = GROUPS[group - 1]
            while True:
                emit("\n" + title)
                for number, item in enumerate(items, 1):
                    emit(f" {number:02d}  {item.title}")
                emit(" 00  Back")
                index = choose("Select: ", len(items), ask, emit)
                if not index:
                    break
                args = arguments(items[index - 1], ask, emit)
                if args is not None:
                    try:
                        code = dispatch(args)
                    except SystemExit as exc:
                        code = exc.code
                    emit(f"Action exit code: {code}")
    except (EOFError, KeyboardInterrupt):
        emit("\nMenu closed. Inspect pending recovery state if an action was interrupted.")
        return 0


def interactive():
    return sys.stdin.isatty() and sys.stdout.isatty()
