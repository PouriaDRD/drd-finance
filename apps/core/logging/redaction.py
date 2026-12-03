"""Allowlist operational metadata instead of attempting to scrub arbitrary text."""

import math
import re
from uuid import UUID

SAFE_ROUTE = re.compile(r"[A-Za-z0-9_.:/-]{1,160}")
SAFE_METHODS = frozenset(
    {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE", "CONNECT"}
)


def safe_identifier(value: object) -> str:
    """Return a canonical UUID; reject any free-form correlation text."""
    if not isinstance(value, str):
        return "-"
    try:
        return str(UUID(value)) if len(value) == 36 else "-"
    except ValueError:
        return "-"


def safe_metadata(metadata: object) -> str:
    """Only serialize finite timing, status, method and static route names."""
    if not isinstance(metadata, dict):
        return ""
    parts = []
    method = metadata.get("method")
    if isinstance(method, str) and method in SAFE_METHODS:
        parts.append(f"method={method}")
    route = metadata.get("route")
    if isinstance(route, str) and SAFE_ROUTE.fullmatch(route):
        parts.append(f"route={route}")
    status = metadata.get("status")
    if type(status) is int and 100 <= status <= 599:
        parts.append(f"status={status}")
    duration = metadata.get("duration_ms")
    if type(duration) in (float, int) and 0 <= duration <= 1e12 and math.isfinite(duration):
        parts.append(f"duration_ms={duration:.2f}")
    reason = metadata.get("reason_code")
    if isinstance(reason, str) and reason in {"origin", "referer", "cookie", "token", "other"}:
        parts.append(f"reason_code={reason}")
    correlation = safe_identifier(metadata.get("correlation"))
    if correlation != "-":
        parts.append(f"origin_request_id={correlation}")
    return " ".join(parts)
