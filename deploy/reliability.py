"""Pure, bounded helpers for managed release reliability and diagnostics."""

from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path

from apps.operations.storage import OperationError, require
from deploy.render import DOMAIN_RE, validate

TRANSIENT_CURL_CODES = {7, 28, 52, 55, 56}


def https_probe(domain, run, *, maintenance=False, clock=time.monotonic, sleep=time.sleep):
    """Retry only transport/reload transients, never certificate or redirect failures."""
    require(DOMAIN_RE.fullmatch(domain), "Invalid managed probe domain.")
    expected = "503" if maintenance else "200"
    transient_status = {"502", "504", "200" if maintenance else "503"}
    deadline = clock() + 30
    reason = "deadline"
    for attempt in range(6):
        remaining = deadline - clock()
        if remaining < 1:
            break
        limit = min(5, int(remaining))
        try:
            response = run(
                "curl",
                "--disable",
                "--noproxy",
                "*",
                "--silent",
                "--show-error",
                "--proto",
                "=https",
                "--connect-timeout",
                str(min(3, limit)),
                "--max-time",
                str(limit),
                "--resolve",
                f"{domain}:443:127.0.0.1",
                "--output",
                os.devnull,
                "--write-out",
                "%{http_code}",
                f"https://{domain}/healthz/",
                capture=True,
                check=False,
                timeout=limit + 1,
            )
        except subprocess.TimeoutExpired:
            reason = "timeout"
        else:
            if response.returncode == 0:
                status = response.stdout.decode("ascii", errors="replace").strip()
                if status == expected:
                    return
                if status not in transient_status:
                    raise OperationError("TLS probe refused: unexpected HTTP status.")
                reason = "reload_status_" + status
            elif response.returncode in TRANSIENT_CURL_CODES:
                reason = f"transport_exit_{response.returncode}"
            else:
                # TLS trust, hostname, syntax, redirects and other errors are hard failures.
                raise OperationError(f"TLS probe refused: curl exit {response.returncode}.")
        remaining = deadline - clock()
        if attempt < 5 and remaining > 1:
            sleep(min(0.5 * (attempt + 1), remaining - 1))
    raise OperationError(f"TLS probe exhausted bounded retry ({reason}).")


_COMMANDS = {
    "git",
    "sudo",
    "systemctl",
    "nginx",
    "curl",
    "certbot",
    "ss",
    "fuser",
    "logrotate",
    "python",
    "python3",
    "python3.13",
    "install",
    "test",
    "cat",
    "ln",
    "rm",
    "journalctl",
}
_ACTIONS = {
    "start",
    "stop",
    "reload",
    "restart",
    "enable",
    "disable",
    "show",
    "status",
    "daemon-reload",
    "renew",
    "certonly",
    "pip",
    "venv",
    "manage.py",
    "fetch",
    "merge",
    "clone",
    "ls-remote",
    "-t",
    "-T",
    "-v",
}


def command_label(args):
    """Only fixed executable/action labels; never serialize command arguments."""
    parts = [Path(str(arg)).name for arg in args[:4]]
    if not parts:
        return "command"
    tool = parts[0] if parts[0] in _COMMANDS else "command"
    if tool == "sudo" and len(parts) > 2 and parts[1] == "-n" and parts[2] in _COMMANDS:
        tool = parts[2]
        parts = parts[2:]
    for action in parts[1:]:
        if action in _ACTIONS:
            return tool + ":" + action
    return tool


def stderr_class(raw):
    """Classify only; no arbitrary subprocess stderr is retained or printed."""
    value = (raw or b"")[:65536].decode("utf-8", errors="replace").lower()
    for patterns, label in (
        (
            ("certificate verify failed", "ssl certificate problem", "certificate has expired"),
            "tls_validation",
        ),
        (("permission denied", "access is denied", "not permitted"), "permission"),
        (("address already in use", "port is already allocated"), "port_busy"),
        (("no module named pip", "ensurepip is not available"), "pip_bootstrap"),
        (("no space left", "disk full"), "storage_capacity"),
        (("connection refused", "connection timed out", "temporary failure"), "transport"),
    ):
        if any(pattern in value for pattern in patterns):
            return label
    return "unclassified"


class ManagedCommandError(OperationError):
    def __init__(self, args, *, exit_code=None, stderr=None, timed_out=False):
        self.command = command_label(args)
        self.exit_code = exit_code
        self.category = "timeout" if timed_out else stderr_class(stderr)
        code = "timeout" if timed_out else str(exit_code)
        super().__init__(
            f"Managed command {self.command} failed (exit={code}, category={self.category})."
        )


FRESH_PROTOCOL = 1
FRESH_PHASES = {"prepared", "migration", "activation", "post_activation"}


def validate_fresh_journal(journal, state):
    """Refuse unversioned/ambiguous evidence before any OS or DB mutation."""
    require(isinstance(journal, dict), "Invalid fresh journal.")
    require(
        journal.get("action") == "install"
        and journal.get("old") is None
        and journal.get("backup_id") is None
        and type(journal.get("fresh_protocol")) is int
        and journal.get("fresh_protocol") == FRESH_PROTOCOL
        and isinstance(journal.get("phase"), str)
        and journal.get("phase") in FRESH_PHASES,
        "Fresh journal has no supported recovery provenance; review manually.",
    )
    target = journal.get("new")
    require(
        isinstance(target, dict)
        and set(target)
        == {
            "domain",
            "port",
            "active",
            "previous",
            "previous_schema",
        },
        "Invalid fresh target.",
    )
    require(
        isinstance(target["domain"], str) and isinstance(target["active"], str),
        "Invalid fresh domain or release.",
    )
    validate(target["domain"], target["port"], target["active"])
    require(
        target["previous"] is None and target["previous_schema"] is None,
        "Unexpected prior release.",
    )
    for key in ("release_manifest_sha256", "env_sha256"):
        value = journal.get(key)
        if key == "env_sha256" and journal["phase"] == "prepared" and value is None:
            continue
        require(
            isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value),
            "Missing fresh provenance.",
        )
    require(
        state is None
        or (journal["phase"] in {"activation", "post_activation"} and state == target),
        "Installed state conflicts with fresh journal.",
    )
    return target
