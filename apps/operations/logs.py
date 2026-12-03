"""Bounded, safe log presentation; never expose arbitrary upstream log messages."""

from __future__ import annotations

import os
import re
import stat
from datetime import datetime
from pathlib import Path

from .storage import OperationError, require, safe

SOURCES = {
    "info": "info.log",
    "warning": "warning.log",
    "error": "error.log",
    "security": "security.log",
    "audit": "audit.log",
    "nginx": "nginx.log",
    "gunicorn": "gunicorn.log",
    "systemd": "systemd.log",
}
LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
MAX_TAIL = 512 * 1024
UUID_RE = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
APP_LINE = re.compile(
    r"^\[(?P<stamp>\d{2}/[A-Za-z]{3}/\d{4} \d{2}:\d{2}:\d{2})\] \[(?P<level>DEBUG|INFO|WARNING|ERROR|CRITICAL)\] \[[^\]\r\n]{1,160}\] \[[^\]\r\n]{1,160}\] \[request_id=(?P<request>"
    + UUID_RE
    + r"|-)\] (?P<event>[a-z_.]{1,100})(?: |$)"
)
EXTERNAL_LINE = re.compile(
    r"^(?P<stamp>\d{4}[-/]\d{2}[-/]\d{2}[T ]\d{2}:\d{2}:\d{2})(?:[^\n]{0,40})?\s\[(?P<level>debug|info|notice|warn|warning|error|crit|alert|emerg|critical)\]",
    re.I,
)


def tail(path: Path) -> list[str]:
    require(not path.is_symlink() and not path.is_junction(), "Linked log file.")
    if not path.exists():
        return []
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "Invalid log file.")
    fd = os.open(
        path,
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_BINARY", 0),
    )
    try:
        opened = os.fstat(fd)
        require(
            stat.S_ISREG(opened.st_mode)
            and opened.st_nlink == 1
            and (opened.st_dev, opened.st_ino) == (info.st_dev, info.st_ino),
            "Log identity changed.",
        )
        with os.fdopen(fd, "rb", closefd=False) as handle:
            offset = max(0, opened.st_size - MAX_TAIL)
            handle.seek(offset)
            chunk = handle.read(MAX_TAIL)
        lines = chunk.decode("utf-8", errors="replace").splitlines()
        if offset:
            lines = lines[1:]
        return lines[-5000:]
    finally:
        os.close(fd)


def sanitize(line, source, allowed_events):
    if len(line) > 2048:
        return None
    if source in {"nginx", "gunicorn", "systemd"}:
        match = EXTERNAL_LINE.match(line)
        if not match:
            return None
        level = match["level"].upper()
        level = {
            "WARN": "WARNING",
            "NOTICE": "INFO",
            "CRIT": "CRITICAL",
            "ALERT": "CRITICAL",
            "EMERG": "CRITICAL",
        }.get(level, level)
        return {
            "timestamp": match["stamp"].replace("/", "-").replace("T", " "),
            "level": level,
            "request_id": "-",
            "event": source + ".event",
        }
    match = APP_LINE.match(line)
    if not match or match["event"] not in allowed_events:
        return None
    try:
        stamp = datetime.strptime(match["stamp"], "%d/%b/%Y %H:%M:%S").isoformat(sep=" ")
    except ValueError:
        return None
    # Do not expose logger names, locations, exception text or arbitrary suffixes.
    return {
        "timestamp": stamp,
        "level": match["level"],
        "request_id": match["request"],
        "event": match["event"],
    }


def query(
    root: Path,
    source: str,
    *,
    allowed_events,
    level="",
    search="",
    request_id="",
    since="",
    until="",
    page=1,
    page_size=50,
):
    require(source in SOURCES, "Unknown log source.")
    require(not level or level in LEVELS, "Invalid severity.")
    require(
        len(search) <= 80 and (not request_id or re.fullmatch(UUID_RE, request_id)),
        "Invalid log filter.",
    )
    require(1 <= page <= 100 and 1 <= page_size <= 500, "Invalid log page.")
    for value in (since, until):
        if value:
            try:
                require(
                    datetime.fromisoformat(value).isoformat(sep=" ", timespec="seconds") == value,
                    "Use YYYY-MM-DD HH:MM:SS.",
                )
            except ValueError as exc:
                raise OperationError("Invalid log time.") from exc
    if since and until:
        require(since <= until, "Invalid time range.")
    rows = []
    for line in reversed(tail(safe(root, "logs", SOURCES[source]))):
        row = sanitize(line, source, allowed_events)
        if (
            row is None
            or (level and row["level"] != level)
            or (request_id and row["request_id"] != request_id)
        ):
            continue
        if since and row["timestamp"] < since or until and row["timestamp"] > until:
            continue
        if search and search.casefold() not in " ".join(row.values()).casefold():
            continue
        rows.append(row)
    start = (page - 1) * page_size
    return {
        "rows": rows[start : start + page_size],
        "total": len(rows),
        "page": page,
        "has_next": len(rows) > start + page_size,
        "has_previous": page > 1,
    }
