"""Guarded operator actions for the I02 menu and CLI. No HTTP entry points."""

from __future__ import annotations

import base64
import json
import re
import shlex
import shutil
import stat
import tomllib
from datetime import datetime, timezone

from apps.operations.storage import (
    atomic_write,
    fence,
    read_json,
    regular,
    require,
    safe,
    sync_directory,
    write_json,
)
from deploy.render import BACKUP, DOMAIN_RE, MARKER, SERVICE, SHA_RE, TIMERS, WORKER

KEYS = {
    "DRD_ALLOW_REGISTRATION": "1",
    "DRD_ADMIN_PATH": "admin",
    "DRD_RATE_LIMIT": "240",
    "DRD_LOGIN_LIMIT": "10",
    "DRD_REGISTER_LIMIT": "5",
    "DRD_WRITE_LIMIT": "60",
    "DRD_BACKUP_KEEP": "14",
}
RESERVED = {
    "auth",
    "panel",
    "static",
    "media",
    "healthz",
    "livez",
    "readyz",
    "api",
    "__debug__",
    "guide",
    "downloads",
}
ACTIONS = {
    "service-status",
    "resources",
    "timer-start",
    "timer-stop",
    "domain-plan",
    "domain-switch",
    "config-show",
    "config-set",
    "config-recover",
    "schedule-set",
    "schedule-reset",
    "schedule-show",
    "admin-list",
    "admin-password",
    "releases",
    "cleanup-plan",
}
READ_ONLY = {
    "menu",
    "status",
    "service-status",
    "resources",
    "domain-plan",
    "domain-ssl",
    "config-show",
    "environment",
    "backup-schedule",
    "schedule-show",
    "admin-list",
    "releases",
    "cleanup-plan",
    "logs",
    "mirrors",
    "jobs",
}


def journal_path(manager):
    return safe(manager.OPS, "manager-config.json")


def validate_value(key, value):
    require(key in KEYS and isinstance(value, str), "Unsupported configuration key/value.")
    if key == "DRD_ALLOW_REGISTRATION":
        require(value in {"0", "1"}, "Registration must be 0 or 1.")
    elif key == "DRD_ADMIN_PATH":
        require(
            bool(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", value))
            and value.lower() not in RESERVED,
            "Invalid or reserved admin path.",
        )
    else:
        require(bool(re.fullmatch(r"[0-9]{1,5}", value)), "Invalid integer setting.")
        lo, hi = (2, 90) if key == "DRD_BACKUP_KEEP" else (1, 10000)
        require(lo <= int(value) <= hi, "Configuration value out of range.")
        value = str(int(value))
    return value


def parse_env(raw):
    """Preserve unknown lines, but refuse syntax whose meaning could be ambiguous.

    This editor deliberately supports a conservative single-line dotenv subset.
    Complex files must be reviewed by an operator instead of rewritten.
    """
    require(len(raw) <= 16384, "Environment too large for guarded editor.")
    text = raw.decode("utf-8")
    require(
        "\x00" not in text and "\r" not in text, "Unsupported environment encoding/line endings."
    )
    result = {}
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)=([^\r\n]*)", line)
        require(match is not None, "Complex dotenv syntax requires manual review.")
        key, value = match.groups()
        require(key not in result, "Duplicate environment key; review required.")
        require(
            not any(c in value for c in ('"', "'", "\\", "$", "#")) and value == value.strip(),
            "Complex dotenv value requires manual review.",
        )
        result[key] = value
    return result


def edit_env(raw, key, value):
    value = validate_value(key, value)
    old = parse_env(raw)
    text = raw.decode("utf-8")
    if key in old:
        text = re.sub(r"^" + key + r"=.*$", key + "=" + value, text, flags=re.M)
    else:
        text = text.rstrip("\n") + "\n" + key + "=" + value + "\n"
    data = text.encode()
    parsed = parse_env(data)
    require(parsed == {**old, key: value}, "Unexpected environment change.")
    return data


def systemd_properties(manager, unit, *names):
    require(unit in manager.UNIT_NAMES, "Unknown managed unit.")
    raw = manager.output("systemctl", "show", *("--property=" + name for name in names), unit)
    values = dict(line.split("=", 1) for line in raw.splitlines() if "=" in line)
    require(set(values) == set(names), "Incomplete managed unit properties.")
    return values


def unit_overrides(manager, unit):
    values = systemd_properties(
        manager,
        unit,
        "LoadState",
        "FragmentPath",
        "NeedDaemonReload",
        "Environment",
        "EnvironmentFiles",
        "PassEnvironment",
        "UnsetEnvironment",
    )
    require(
        values["LoadState"] == "loaded"
        and values["FragmentPath"] == str(manager.SYSTEMD / unit)
        and values["NeedDaemonReload"] == "no",
        "Managed unit configuration not current.",
    )
    require(
        not any(values[k] for k in ("EnvironmentFiles", "PassEnvironment", "UnsetEnvironment")),
        "External systemd environment source requires operator review.",
    )
    # Read only selected keys. Never emit raw Environment (may contain credentials).
    entries = shlex.split(values["Environment"])
    require(all("=" in entry for entry in entries), "Unsupported systemd environment syntax.")
    result = {}
    for entry in entries:
        key, value = entry.split("=", 1)
        if key in KEYS:
            require(key not in result, "Duplicate systemd setting.")
            if key == "DRD_ALLOW_REGISTRATION" and value in {"true", "false"}:
                value = "1" if value == "true" else "0"
            result[key] = validate_value(
                key, value.strip("/") if key == "DRD_ADMIN_PATH" else value
            )
    return result


def settings_view(manager, raw):
    parsed = parse_env(raw)
    values = {}
    for key, default in KEYS.items():
        value = parsed.get(key, default)
        if key == "DRD_ALLOW_REGISTRATION" and value.lower() in {"true", "false"}:
            value = "1" if value.lower() == "true" else "0"
        values[key] = validate_value(key, value.strip("/") if key == "DRD_ADMIN_PATH" else value)
    units = {}
    for unit in (SERVICE, WORKER, BACKUP):
        overrides = unit_overrides(manager, unit)
        units[unit] = {"values": {**values, **overrides}, "overridden_keys": sorted(overrides)}
    return {"dotenv": values, "units": units}


def configured_state(manager):
    state = manager.get_state()
    release = manager.verify_release(state["active"])
    require(
        (release / "deploy/advanced.py").is_file(),
        "Activate an I02-compatible release before changing configuration.",
    )
    return state, release


def snapshot(manager):
    state = manager.get_state(required=False)
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if not state:
        return [
            "NOT INSTALLED | " + stamp,
            "Recovery pending: " + str(manager.JOURNAL.exists() or journal_path(manager).exists()),
        ]
    release = manager.release_path(state["active"])
    try:
        version = tomllib.loads(regular(release / "pyproject.toml", 32768, private=False).decode())[
            "project"
        ]["version"]
    except (OSError, ValueError, KeyError, RuntimeError):
        version = "unavailable"
    return [
        f"Release: {version} / {state['active'][:12]} | Web: {manager.unit_state(SERVICE)}",
        f"Domain: {state['domain']} | UTC: {stamp}",
        "Recovery pending: "
        + str(
            manager.JOURNAL.exists()
            or journal_path(manager).exists()
            or safe(manager.OPS, "restore.json").exists()
        ),
    ]


def verify_active_links(manager, state):
    release = manager.release_path(state["active"])
    for name, target in (("current", release), ("staticfiles", release / "staticfiles")):
        link = manager.ROOT / name
        require(
            link.is_symlink() and link.resolve() == target.resolve(),
            "Active release link mismatch; cleanup refused.",
        )


def release_inventory(manager):
    state = manager.get_state(required=False) or {}
    current = state.get("active")
    previous = state.get("previous")
    if current:
        verify_active_links(manager, state)
    result = []
    for path in sorted(manager.RELEASES.iterdir()):
        if (
            not SHA_RE.fullmatch(path.name)
            or not path.is_dir()
            or path.is_symlink()
            or path.is_junction()
        ):
            continue
        status = (
            "active"
            if path.name == current
            else "previous"
            if path.name == previous
            else "inactive"
        )
        try:
            manager.verify_release(path.name)
            verified = True
        except (OSError, RuntimeError, ValueError, KeyError):
            verified = False
        result.append(
            {
                "commit": path.name,
                "status": status,
                "verified": verified,
                "cleanup_candidate": bool(
                    current
                    and status == "inactive"
                    and verified
                    and not manager.JOURNAL.exists()
                    and not journal_path(manager).exists()
                    and not safe(manager.OPS, "restore.json").exists()
                ),
            }
        )
    return result


def emit(value):
    print(json.dumps(value, indent=2, ensure_ascii=True))


def active_timers(manager):
    result = []
    for unit in TIMERS:
        status = manager.unit_state(unit)
        require(status in {"active", "inactive"}, "Timer not in a stable state.")
        if status == "active":
            result.append(unit)
    return result


def prepare_env_change(manager, args):
    key, value = args.key, validate_value(args.key, args.value)
    manager.approve(args.confirm, "CONFIGURE")
    with fence(manager.ROOT):
        manager.ensure_idle()
        state, release = configured_state(manager)
        require(
            manager.unit_state(SERVICE) == "active",
            "Web service must be healthy before configuration change.",
        )
        require(
            all(manager.unit_state(name) == "inactive" for name in (WORKER, BACKUP)),
            "Wait for active jobs to finish.",
        )
        path = safe(manager.ROOT, ".env")
        old = regular(path, 16384)
        view = settings_view(manager, old)
        require(
            all(key not in row["overridden_keys"] for row in view["units"].values()),
            "Setting overridden by systemd; preserve override and review manually.",
        )
        new = edit_env(old, key, value)
        if new == old:
            print("Configuration already set; no change.")
            return
        manager.direct_probe(state)
        manager.manage(
            release,
            state["domain"],
            "check",
            "--deploy",
            "--fail-level",
            "ERROR",
            extra_env={key: value},
        )
        timers = active_timers(manager)
        journal = {
            "kind": "environment",
            "active": state["active"],
            "domain": state["domain"],
            "old": base64.b64encode(old).decode(),
            "old_sha": manager.sha(old),
            "new_sha": manager.sha(new),
            "timers": timers,
            "key": key,
        }
        write_json(journal_path(manager), journal, replace=False)
        try:
            activate_env(manager, state, release, journal, new)
        except (Exception, KeyboardInterrupt):
            print(
                "[STOP] Configuration recovery pending. Use config-recover --confirm RECOVER_CONFIG; no unrelated changes permitted."
            )
            raise
        finish_journal(manager)
        print("[PASS] Configuration applied and service verified.")


def activate_env(manager, state, release, journal, data):
    path = safe(manager.ROOT, ".env")
    observed = regular(path, 16384)
    require(
        manager.sha(observed) in {journal["old_sha"], journal["new_sha"]},
        "Environment changed outside manager; manual review required.",
    )
    require(
        manager.sha(data) in {journal["old_sha"], journal["new_sha"]},
        "Invalid configuration recovery bytes.",
    )
    view = settings_view(manager, data)
    require(
        all(journal["key"] not in row["overridden_keys"] for row in view["units"].values()),
        "Systemd override conflicts with recovery; review required.",
    )
    require(
        journal["timers"] == [u for u in TIMERS if u in journal["timers"]],
        "Invalid recorded timer list.",
    )
    manager.nginx_config(state, maintenance=True)
    manager.stop_writers()
    if observed != data:
        atomic_write(path, data)
    manager.manage(release, state["domain"], "check", "--deploy", "--fail-level", "ERROR")
    manager.sudo("systemctl", "start", SERVICE)
    manager.direct_probe(state)
    manager.nginx_config(state)
    try:
        manager.tls_probe(state["domain"])
        for unit in journal["timers"]:
            manager.sudo("systemctl", "start", unit)
            require(manager.unit_state(unit) == "active", "Timer did not resume.")
    except (Exception, KeyboardInterrupt):
        manager.nginx_config(state, maintenance=True)
        manager.stop_writers()
        raise


def finish_journal(manager):
    journal_path(manager).unlink()
    sync_directory(manager.OPS)


def schedule_text(value):
    require(
        isinstance(value, str) and re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value),
        "Use a valid 24-hour HH:MM.",
    )
    return f"{MARKER}\n[Timer]\nOnCalendar=\nOnCalendar=*-*-* {value}:00\n"


def validated_schedule(text):
    if text is not None:
        match = re.fullmatch(
            re.escape(MARKER)
            + r"\n\[Timer\]\nOnCalendar=\nOnCalendar=\*-\*-\* ([0-9]{2}:[0-9]{2}):00\n",
            text,
        )
        require(
            match is not None and text == schedule_text(match[1]),
            "Unexpected managed schedule content.",
        )
    return text


def schedule_path(manager):
    directory = manager.SYSTEMD / (TIMERS[1] + ".d")
    if directory.exists() or directory.is_symlink():
        info = directory.lstat()
        require(
            stat.S_ISDIR(info.st_mode)
            and info.st_uid == 0
            and not info.st_mode & 0o022
            and not directory.is_symlink(),
            "Unsafe schedule override directory.",
        )
    return directory / "90-drd-finance-schedule.conf"


def apply_schedule(manager, path, data, was_active):
    manager.sudo("systemctl", "stop", TIMERS[1])
    if data is not None:
        manager.sudo("install", "-d", "-o", "root", "-g", "root", "-m", "0755", path.parent)
        manager.publish_os(path, data)
    elif manager.owned_file(path) is not None:
        manager.sudo("rm", "--", path)
    manager.sudo("systemctl", "daemon-reload")
    require(manager.owned_file(path) == data, "Schedule file verification failed.")
    props = systemd_properties(
        manager, TIMERS[1], "DropInPaths", "NeedDaemonReload", "FragmentPath"
    )
    require(
        props["NeedDaemonReload"] == "no"
        and props["FragmentPath"] == str(manager.SYSTEMD / TIMERS[1])
        and props["DropInPaths"] == (str(path) if data is not None else ""),
        "Effective timer override mismatch.",
    )
    if was_active:
        manager.sudo("systemctl", "start", TIMERS[1])
    require(
        manager.unit_state(TIMERS[1]) == ("active" if was_active else "inactive"),
        "Timer state mismatch.",
    )


def prepare_schedule(manager, args):
    new = None if args.action == "schedule-reset" else schedule_text(args.value)
    manager.approve(args.confirm, "SCHEDULE")
    with fence(manager.ROOT):
        manager.ensure_idle()
        state, _ = configured_state(manager)
        require(manager.unit_state(BACKUP) == "inactive", "Backup currently running.")
        path = schedule_path(manager)
        props = systemd_properties(
            manager, TIMERS[1], "DropInPaths", "NeedDaemonReload", "FragmentPath"
        )
        require(
            props["NeedDaemonReload"] == "no"
            and props["FragmentPath"] == str(manager.SYSTEMD / TIMERS[1])
            and props["DropInPaths"] in {"", str(path)},
            "Existing timer overrides require review.",
        )
        old = validated_schedule(manager.owned_file(path))
        if old == new:
            print("Schedule already set; no change.")
            return
        if new is not None:
            manager.command(
                "systemd-analyze", "calendar", "*-*-* " + args.value + ":00", capture=True
            )
        journal = {
            "kind": "schedule",
            "active": state["active"],
            "domain": state["domain"],
            "old": old,
            "new": new,
            "timer_active": TIMERS[1] in active_timers(manager),
        }
        write_json(journal_path(manager), journal, replace=False)
        apply_schedule(manager, path, new, journal["timer_active"])
        finish_journal(manager)
        print(
            "[PASS] Daily backup schedule reset to release default."
            if new is None
            else "[PASS] Daily backup schedule set in server local time; existing random delay preserved."
        )


def recover_config(manager, args):
    manager.approve(args.confirm, "RECOVER_CONFIG")
    with fence(manager.ROOT):
        require(
            not manager.JOURNAL.exists() and not safe(manager.OPS, "restore.json").exists(),
            "Other recovery pending; manual review required.",
        )
        journal = read_json(journal_path(manager))
        if journal.get("kind") == "domain":
            from deploy.domain import recover

            return recover(manager, journal)
        state, release = configured_state(manager)
        require(
            (journal["active"], journal["domain"]) == (state["active"], state["domain"]),
            "Release changed since configuration transaction.",
        )
        if journal["kind"] == "environment":
            old = base64.b64decode(journal["old"], validate=True)
            require(
                manager.sha(old) == journal["old_sha"], "Original environment checksum mismatch."
            )
            require(journal["key"] in KEYS, "Unknown recovery key.")
            parse_env(old)
            activate_env(manager, state, release, journal, old)
        elif journal["kind"] == "schedule":
            path = schedule_path(manager)
            old = validated_schedule(journal["old"])
            validated_schedule(journal["new"])
            require(
                manager.owned_file(path) in (old, journal["new"]),
                "Schedule changed since interruption; manual review required.",
            )
            require(type(journal["timer_active"]) is bool, "Invalid timer state.")
            apply_schedule(manager, path, old, journal["timer_active"])
        else:
            require(False, "Unknown configuration journal.")
        finish_journal(manager)
        print("[PASS] Original configuration recovered.")


def execute(manager, args):
    action = args.action
    if action == "config-recover":
        return recover_config(manager, args)
    if action in {"releases", "cleanup-plan"}:
        rows = release_inventory(manager)
        return emit(rows if action == "releases" else [r for r in rows if r["cleanup_candidate"]])
    if action == "service-status":
        return emit(
            {
                unit: systemd_properties(manager, unit, "ActiveState", "SubState", "Result")
                for unit in manager.UNIT_NAMES
            }
        )
    if action == "resources":
        disk = shutil.disk_usage(manager.ROOT)
        return emit(
            {
                "disk_free_bytes": disk.free,
                "disk_total_bytes": disk.total,
                "units": {
                    u: systemd_properties(
                        manager, u, "MemoryCurrent", "CPUUsageNSec", "TasksCurrent"
                    )
                    for u in (SERVICE, WORKER, BACKUP)
                },
            }
        )
    if action == "domain-switch":
        from deploy.domain import switch

        return switch(manager, args)
    if action == "domain-plan":
        state = manager.get_state()
        require(
            args.domain and DOMAIN_RE.fullmatch(args.domain) and args.domain != state["domain"],
            "A different valid domain is required.",
        )
        manager.domain_available(args.domain)
        return emit(
            {
                "current": state["domain"],
                "proposed": args.domain,
                "collision_check": "PASS",
                "mutation": False,
                "required_before_switch": [
                    "DNS validation",
                    "separate certificate issuance",
                    "reviewed Nginx and systemd cutover",
                    "rollback plan",
                ],
            }
        )
    if action == "config-set":
        return prepare_env_change(manager, args)
    if action == "schedule-show":
        return emit(
            systemd_properties(
                manager,
                TIMERS[1],
                "ActiveState",
                "TimersCalendar",
                "NextElapseUSecRealtime",
                "RandomizedDelayUSec",
                "Persistent",
            )
        )
    if action in {"schedule-set", "schedule-reset"}:
        return prepare_schedule(manager, args)
    state, release = configured_state(manager)
    if action == "config-show":
        return emit(settings_view(manager, regular(safe(manager.ROOT, ".env"), 16384)))
    if action in {"timer-start", "timer-stop"}:
        unit = {"operations": TIMERS[0], "backup": TIMERS[1]}.get(args.unit)
        require(unit is not None, "Select a Finance timer.")
        verb = "start" if action == "timer-start" else "stop"
        manager.approve(args.confirm, verb.upper() + "_TIMER")
        with fence(manager.ROOT):
            manager.ensure_idle()
            props = systemd_properties(manager, unit, "FragmentPath", "NeedDaemonReload")
            require(
                props["FragmentPath"] == str(manager.SYSTEMD / unit)
                and props["NeedDaemonReload"] == "no"
                and manager.owned_file(manager.SYSTEMD / unit) is not None,
                "Managed timer identity mismatch.",
            )
            manager.sudo("systemctl", verb, unit)
            require(
                manager.unit_state(unit) == ("active" if verb == "start" else "inactive"),
                "Timer state mismatch.",
            )
        return
    if action == "admin-list":
        return manager.manage(release, state["domain"], "finance_manager_admin", "list")
    if action == "admin-password":
        require(
            args.confirm == "PASSWORD" and args.email,
            "Explicit administrator and confirmation required.",
        )
        with fence(manager.ROOT):
            manager.ensure_idle()
            return manager.manage(
                release,
                state["domain"],
                "finance_manager_admin",
                "password",
                "--email",
                args.email,
                timeout=300,
            )
    require(False, "Unsupported advanced manager action.")
