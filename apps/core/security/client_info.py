"""Best-effort, bounded client metadata; trust only the configured local proxy."""

import ipaddress
import re


def canonical_address(value):
    if not isinstance(value, str) or not value or len(value) > 64 or "%" in value:
        return None
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return str(address)


def resolve_client_address(meta, *, trust_proxy):
    """Ignore arbitrary forwarding chains; Nginx replaces X-Real-IP."""
    peer = canonical_address(meta.get("REMOTE_ADDR"))
    if trust_proxy and peer in {"127.0.0.1", "::1"}:
        # Missing or malformed proxy metadata is unknown, not a made-up address.
        return canonical_address(meta.get("HTTP_X_REAL_IP"))
    return peer


_BROWSER_PATTERNS = (
    (r"(?:Edg|EdgA|EdgiOS)/([0-9.]{1,24})", "Microsoft Edge"),
    (r"(?:OPR|Opera)/([0-9.]{1,24})", "Opera"),
    (r"SamsungBrowser/([0-9.]{1,24})", "Samsung Internet"),
    (r"(?:Firefox|FxiOS)/([0-9.]{1,24})", "Firefox"),
    (r"(?:Chrome|CriOS)/([0-9.]{1,24})", "Chrome"),
    (r"Version/([0-9.]{1,24}).*Safari/", "Safari"),
)


def user_agent_metadata(value):
    """Return labels from fixed tokens, never arbitrary client-provided labels."""
    agent = value[:2048] if isinstance(value, str) else ""
    # Keep only printable characters in the stored header. Never log this value.
    agent = "".join(char for char in agent if char.isprintable())
    browser = None
    for pattern, label in _BROWSER_PATTERNS:
        match = re.search(pattern, agent, re.I)
        if match:
            browser = f"{label} {match[1]}"
            break
    if browser is None and "Safari/" in agent:
        browser = "Safari"
    system = None
    device = None
    for pattern, label in (
        (r"(?:iPhone OS|CPU OS) ([0-9_]{1,24})", "iOS / iPadOS"),
        (r"Android(?: ([0-9.]{1,24}))?", "Android"),
        (r"Windows NT ([0-9.]{1,24})", "Windows NT"),
        (r"Mac OS X(?: ([0-9_.]{1,24}))?", "macOS"),
        (r"CrOS(?: [A-Za-z0-9_]+ ([0-9.]{1,24}))?", "ChromeOS"),
        (r"Linux()", "Linux"),
    ):
        match = re.search(pattern, agent, re.I)
        if match:
            system = label + (" " + match[1].replace("_", ".") if match[1] else "")
            break
    lower = agent.lower()
    if re.search(r"iPad|Tablet", agent, re.I) or ("android" in lower and "mobile" not in lower):
        device = "Tablet"
    elif re.search(r"iPhone|iPod|Mobile", agent, re.I):
        device = "Mobile"
    elif system and not system.startswith(("iOS", "Android")):
        device = "Desktop"
    return {
        "user_agent": agent or None,
        "device": device,
        "browser": browser,
        "operating_system": system,
    }


def login_metadata(meta, *, trust_proxy):
    return {
        "ip_address": resolve_client_address(meta, trust_proxy=trust_proxy),
        **user_agent_metadata(meta.get("HTTP_USER_AGENT")),
    }
