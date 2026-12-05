"""Bounded private systemd telemetry; never invoked by an HTTP request."""

from __future__ import annotations

import socket
import ssl
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from apps.operations.storage import read_json, safe, write_json
from deploy.render import BACKUP, DOMAIN_RE, ROOT, SERVICE, SHA_RE, TIMERS, WORKER

UNITS = (SERVICE, WORKER, BACKUP, *TIMERS, "nginx.service", "certbot.timer")
STATES = {
    "active",
    "inactive",
    "failed",
    "activating",
    "deactivating",
    "reloading",
    "unknown",
    "unavailable",
}
SUBSTATES = {
    "running",
    "dead",
    "exited",
    "waiting",
    "elapsed",
    "start",
    "start-pre",
    "start-post",
    "stop",
    "failed",
    "auto-restart",
    "listening",
}
RESULTS = {
    "success",
    "exit-code",
    "signal",
    "timeout",
    "watchdog",
    "resources",
    "protocol",
    "core-dump",
    "start-limit-hit",
    "oom-kill",
}
INTERVAL = 120


def clean_unit(row):
    """Only fixed enum values survive; raw systemctl output is not persisted."""
    if not isinstance(row, dict):
        return {"active": "unavailable", "sub": "unknown", "result": "unknown"}
    active = row.get("active")
    sub = row.get("sub")
    result = row.get("result")
    return {
        "active": active if isinstance(active, str) and active in STATES else "unavailable",
        "sub": sub if isinstance(sub, str) and sub in SUBSTATES else "unknown",
        "result": result if isinstance(result, str) and result in RESULTS else "unknown",
    }


def display_state(unit, row, *, recent):
    row = clean_unit(row)
    if not recent:
        return "Unknown (stale)"
    active = row["active"]
    if active == "failed" or row["result"] not in {"success", "unknown"}:
        return "Failed"
    if unit in {WORKER, BACKUP} and active == "inactive":
        return "Idle" if row["result"] == "success" else "Inactive (result unknown)"
    return active.capitalize()


def query_units(run=subprocess.run):
    rows = {unit: clean_unit(None) for unit in UNITS}
    # One bounded invocation rather than a process per unit.
    proc = run(
        ["systemctl", "show", "--no-pager", "--property=Id,ActiveState,SubState,Result", *UNITS],
        capture_output=True,
        check=False,
        timeout=5,
        env={"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C"},
    )
    if proc.returncode or len(proc.stdout) > 32768:
        return rows
    for block in proc.stdout.decode("utf-8", errors="replace").split("\n\n"):
        data = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        unit = data.get("Id")
        if unit in rows:
            rows[unit] = clean_unit(
                {
                    "active": data.get("ActiveState"),
                    "sub": data.get("SubState"),
                    "result": data.get("Result"),
                }
            )
    return rows


def expiry(domain):
    try:
        context = ssl.create_default_context()
        with socket.create_connection(("127.0.0.1", 443), timeout=3) as raw:
            with context.wrap_socket(raw, server_hostname=domain) as conn:
                return conn.getpeercert()["notAfter"]
    except (OSError, ssl.SSLError, KeyError):
        return "unavailable"


def refresh(root: Path, *, force=False, now=None, query=query_units, tls=expiry):
    """Collect only on the approved host path; preserve stale data on failed collection."""
    if not sys.platform.startswith("linux") or root != ROOT:
        return None
    path = safe(root, ".operations", "system-health.json")
    stamp = now or datetime.now(timezone.utc)
    if not force:
        try:
            previous = read_json(path)
            age = (stamp - datetime.fromisoformat(previous["checked_at"])).total_seconds()
            if 0 <= age < INTERVAL and "service_details" in previous:
                return None
        except (OSError, RuntimeError, TypeError, ValueError, KeyError):
            pass
    state = read_json(safe(root, ".deploy-state"))
    domain, commit, port = state["domain"], state["active"], state["port"]
    if not (
        isinstance(domain, str)
        and DOMAIN_RE.fullmatch(domain)
        and isinstance(commit, str)
        and SHA_RE.fullmatch(commit)
        and type(port) is int
        and 1024 <= port <= 65535
    ):
        raise RuntimeError("Invalid managed snapshot identity.")
    rows = {unit: clean_unit(row) for unit, row in query().items() if unit in UNITS}
    if not rows or all(row["active"] == "unavailable" for row in rows.values()):
        raise RuntimeError("Service snapshot unavailable.")
    result = {
        "services": {name: row["active"] for name, row in rows.items()},
        "service_details": rows,
        "active": commit,
        "port": port,
        "domain": domain,
        "tls_expires": tls(domain),
        "recovery_pending": any(
            safe(root, ".operations", name).exists()
            for name in ("deployment.json", "restore.json", "manager-config.json")
        ),
        "checked_at": stamp.isoformat(),
    }
    write_json(path, result)
    return result


def scheduled_refresh(root):
    """Telemetry failure must not change a successful queue job into a failure."""
    try:
        refresh(root)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return False
    return True
