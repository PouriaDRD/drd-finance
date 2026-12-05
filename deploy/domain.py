"""Explicit domain cutover with a pre-issued certificate and recoverable config journal.

No DNS mutation, ACME issuance, key deletion, schema changes or other service changes.
"""

from __future__ import annotations

import ipaddress
import shlex
import stat
from pathlib import Path

from apps.operations.storage import fence, regular, require, safe, write_json
from deploy import advanced
from deploy.render import BACKUP, DOMAIN_RE, SERVICE, TIMERS, WORKER, nginx, units, validate

SERVICES = (SERVICE, WORKER, BACKUP)


def states(journal):
    require(journal.get("kind") == "domain", "Invalid domain journal.")
    old, new = journal["old"], journal["new"]
    for value in (old, new):
        require(isinstance(value, dict), "Invalid recorded state.")
        validate(value["domain"], value["port"], value["active"])
    require(
        old["domain"] != new["domain"] and {**old, "domain": new["domain"]} == new,
        "Domain journal must preserve every other deployment setting.",
    )
    require(
        isinstance(journal.get("timers"), list)
        and journal["timers"] == [unit for unit in TIMERS if unit in journal["timers"]],
        "Invalid recorded timer list.",
    )
    return old, new


def dns_preflight(manager, domain):
    output = manager.output("getent", "ahosts", domain, timeout=10)
    addresses = {
        ipaddress.ip_address(line.split()[0]) for line in output.splitlines() if line.strip()
    }
    require(
        addresses and all(address.is_global for address in addresses),
        "Public DNS resolution is required.",
    )


def certificate_preflight(manager, domain):
    """Use the already issued named lineage; do not touch the previous certificate."""
    require(DOMAIN_RE.fullmatch(domain), "Invalid certificate domain.")
    base = Path("/etc/letsencrypt/live") / domain
    manager.sudo(
        "openssl",
        "verify",
        "-purpose",
        "sslserver",
        "-verify_hostname",
        domain,
        "-untrusted",
        base / "chain.pem",
        base / "cert.pem",
        timeout=20,
        capture=True,
    )
    manager.sudo("test", "-f", base / "fullchain.pem")
    manager.sudo("test", "-f", base / "privkey.pem")


def verify_dropins(manager, unit, value):
    """Allow only explicit single-line allowlisted environment overrides; never rewrite them."""
    for entry in shlex.split(value):
        path = Path(entry)
        require(
            path.parent == manager.SYSTEMD / (unit + ".d")
            and path.suffix == ".conf"
            and not path.parent.is_symlink(),
            "Unknown service drop-in; review required.",
        )
        info = path.lstat()
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_uid == 0
            and not info.st_mode & 0o022
            and info.st_nlink == 1,
            "Unsafe service drop-in.",
        )
        lines = [
            line.strip()
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
        require(lines and lines[0] == "[Service]", "Unsupported service drop-in.")
        for line in lines[1:]:
            require(
                line.startswith("Environment="), "Non-environment service override requires review."
            )
            parts = shlex.split(line.removeprefix("Environment="))
            require(
                parts and all("=" in part for part in parts),
                "Invalid service environment override.",
            )
            for part in parts:
                key, setting = part.split("=", 1)
                require(key in advanced.KEYS, "Unexpected service override; domain change refused.")
                advanced.validate_value(
                    key, setting.strip("/") if key == "DRD_ADMIN_PATH" else setting
                )


def effective_domain(manager, domain):
    for unit in SERVICES:
        props = advanced.systemd_properties(
            manager,
            unit,
            "FragmentPath",
            "NeedDaemonReload",
            "DropInPaths",
            "Environment",
            "EnvironmentFiles",
            "PassEnvironment",
            "UnsetEnvironment",
        )
        require(
            props["FragmentPath"] == str(manager.SYSTEMD / unit)
            and props["NeedDaemonReload"] == "no",
            "Unit configuration is not current.",
        )
        require(
            not any(
                props[key] for key in ("EnvironmentFiles", "PassEnvironment", "UnsetEnvironment")
            ),
            "External unit environment requires review.",
        )
        verify_dropins(manager, unit, props["DropInPaths"])
        pairs = [part.split("=", 1) for part in shlex.split(props["Environment"]) if "=" in part]
        for key, expected in (
            ("DRD_PUBLIC_ORIGIN", "https://" + domain),
            ("DRD_ALLOWED_HOSTS", domain),
        ):
            require(
                [v for k, v in pairs if k == key] == [expected],
                "Effective domain configuration differs.",
            )


def known_configuration(manager, old, new, *, initial=False):
    require(
        manager.ENABLED.is_symlink() and manager.ENABLED.resolve() == manager.SITE,
        "Unexpected enabled site.",
    )

    def render(state, maintenance=False):
        return nginx(state["domain"], state["port"], state["active"], maintenance=maintenance)

    allowed = (
        {render(old)}
        if initial
        else {render(state, maintenance) for state in (old, new) for maintenance in (False, True)}
    )
    require(
        manager.owned_file(manager.SITE) in allowed,
        "Nginx configuration differs from known managed state.",
    )
    old_units = units(old["domain"], old["port"], old["active"])
    new_units = units(new["domain"], new["port"], new["active"])
    for unit in SERVICES:
        expected = {old_units[unit]} if initial else {old_units[unit], new_units[unit]}
        require(
            manager.owned_file(manager.SYSTEMD / unit) in expected,
            "Managed unit differs from known state.",
        )


def activate(manager, journal, target):
    old, new = states(journal)
    require(target in (old, new), "Unknown target state.")
    require(
        manager.get_state() in (old, new), "Deployment state changed outside domain transaction."
    )
    manager.verify_release(old["active"])
    advanced.verify_active_links(manager, old)
    known_configuration(manager, old, new)
    # Inspect the existing drop-ins even if a prior attempt left daemon-reload pending.
    for unit in SERVICES:
        verify_dropins(
            manager, unit, advanced.systemd_properties(manager, unit, "DropInPaths")["DropInPaths"]
        )
    manager.nginx_config(manager.get_state(), maintenance=True)
    manager.stop_writers()
    manager.nginx_config(target, maintenance=True)
    manager.tls_probe(target["domain"], maintenance=True)
    rendered = units(target["domain"], target["port"], target["active"])
    for unit in SERVICES:
        manager.publish_os(manager.SYSTEMD / unit, rendered[unit])
    manager.sudo("systemctl", "daemon-reload")
    effective_domain(manager, target["domain"])
    release = manager.release_path(target["active"])
    manager.manage(release, target["domain"], "check", "--deploy", "--fail-level", "ERROR")
    manager.sudo("systemctl", "start", SERVICE)
    try:
        manager.direct_probe(target)
        write_json(manager.STATE, target)
        manager.nginx_config(target)
        manager.tls_probe(target["domain"])
        for unit in journal["timers"]:
            manager.sudo("systemctl", "start", unit)
            require(manager.unit_state(unit) == "active", "Timer failed to resume.")
    except (Exception, KeyboardInterrupt):
        manager.nginx_config(target, maintenance=True)
        manager.stop_writers()
        raise
    # Activation has passed. A journal cleanup error must not undo healthy services.
    advanced.finish_journal(manager)


def switch(manager, args):
    require(
        isinstance(args.domain, str) and DOMAIN_RE.fullmatch(args.domain),
        "Valid target domain required.",
    )
    manager.approve(args.confirm, "SWITCH_DOMAIN")
    with fence(manager.ROOT):
        manager.ensure_idle()
        old, release = advanced.configured_state(manager)
        require((release / "deploy/domain.py").is_file(), "Activate an I03 release first.")
        require(args.domain != old["domain"], "Target domain is already active.")
        new = {**old, "domain": args.domain}
        advanced.verify_active_links(manager, old)
        known_configuration(manager, old, new, initial=True)
        effective_domain(manager, old["domain"])
        private_env = advanced.parse_env(regular(safe(manager.ROOT, ".env"), 16384))
        require(
            not any(
                private_env.get(key)
                for key in ("DRD_CORS_ALLOWED_ORIGINS", "DRD_CSRF_TRUSTED_ORIGINS")
            ),
            "Custom cross-origin policy requires domain-change review.",
        )
        manager.domain_available(args.domain)
        # Regex server names are not covered by the exact/wildcard collision test.
        config = manager.output("sudo", "-n", "nginx", "-T", timeout=60)
        require(
            not any(
                line.strip().startswith("server_name") and "~" in line
                for line in config.splitlines()
            ),
            "Regex server names require manual review.",
        )
        dns_preflight(manager, args.domain)
        certificate_preflight(manager, args.domain)
        manager.direct_probe(old)
        manager.tls_probe(old["domain"])
        manager.manage(release, new["domain"], "check", "--deploy", "--fail-level", "ERROR")
        journal = {
            "kind": "domain",
            "old": old,
            "new": new,
            "timers": advanced.active_timers(manager),
        }
        write_json(advanced.journal_path(manager), journal, replace=False)
        activate(manager, journal, new)
        print("[PASS] New domain active. Previous certificate and all private data retained.")


def recover(manager, journal):
    """Called under the already-approved config-recovery fence; restore old state."""
    old, _ = states(journal)
    certificate_preflight(manager, old["domain"])
    activate(manager, journal, old)
    print("[PASS] Previous domain recovered; certificates retained.")
