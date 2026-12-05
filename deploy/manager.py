#!/usr/bin/env python3
"""DRD Finance Linux manager; run as the approved SSH user, never as root.

No deployment of development candidates. All privileged commands are fixed,
operator-initiated OS operations. No HTTP view imports this module.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import ssl
import stat
import subprocess
import sys
import tempfile
import time
import tomllib
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

# The approved source checkout is not run as root. The helper is deliberately
# independent of Django so initial staging can use the system Python 3.13.
SOURCE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE_DIR))
from apps.operations.storage import (  # noqa: E402
    OperationError,
    atomic_replace,
    atomic_write,
    fence,
    private_dir,
    read_json,
    regular,
    require,
    safe,
    sync_directory,
    write_json,
)
from deploy.render import (  # noqa: E402
    BACKUP,
    DOMAIN_RE,
    MARKER,
    ROOT,
    SERVICE,
    SHA_RE,
    TIMERS,
    WEBROOT,
    WORKER,
    logrotate,
    nginx,
    units,
    validate,
)

from deploy.reliability import (  # noqa: E402
    FRESH_PROTOCOL,
    ManagedCommandError,
    https_probe,
    validate_fresh_journal,
)

REMOTE = "https://github.com/PouriaDRD/drd-finance.git"
SOURCE = ROOT / "source"
RELEASES = ROOT / "releases"
STATE = ROOT / ".deploy-state"
OPS = ROOT / ".operations"
JOURNAL = OPS / "deployment.json"
SITE = Path("/etc/nginx/sites-available/drd-finance-managed")
ENABLED = Path("/etc/nginx/sites-enabled/drd-finance-managed")
STATIC_ROOT = Path("/var/www/drd-finance")
SYSTEMD = Path("/etc/systemd/system")
ROTATE = Path("/etc/logrotate.d/drd-finance")
UNIT_NAMES = (SERVICE, WORKER, BACKUP, *TIMERS)
PRIVATE = re.compile(
    r"(^|/)(\.env(?:$|\.(?!example$))|\.git|\.github|\.venv|var|media|staticfiles|backups|secrets|logs|\.operations|\.deploy-state|__pycache__)(/|$)|\.(sqlite3?|db|csv|xlsx|xls|log|pem|key|zip|whl|pyc|drdbak|drdfull)$",
    re.I,
)


def clean_env(**extra):
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(("DRD_", "PIP_", "PYTHON", "GIT_"))
        and k != "DJANGO_SETTINGS_MODULE"
    }
    env.update(
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONUTF8="1",
        PIP_CONFIG_FILE=os.devnull,
        PIP_DISABLE_PIP_VERSION_CHECK="1",
        PIP_NO_INPUT="1",
        **extra,
    )
    return env


def command(*args, cwd=None, env=None, capture=False, timeout=120, check=True):
    interactive = (
        args[:2] == ("sudo", "-v") or "createsuperuser" in args or "finance_manager_admin" in args
    )
    try:
        return subprocess.run(
            [str(x) for x in args],
            cwd=cwd,
            env=env or clean_env(),
            stdout=subprocess.PIPE if capture else None,
            stderr=None if interactive and not capture else subprocess.PIPE,
            check=check,
            timeout=timeout,
        )
    except subprocess.CalledProcessError as exc:
        raise ManagedCommandError(args, exit_code=exc.returncode, stderr=exc.stderr) from None
    except subprocess.TimeoutExpired:
        if not check:
            raise
        raise ManagedCommandError(args, timed_out=True) from None


def output(*args, **kwargs):
    return command(*args, capture=True, **kwargs).stdout.decode("utf-8").strip()


def sudo(*args, **kwargs):
    return command("sudo", "-n", *args, **kwargs)


def host_guard():
    require(
        sys.platform.startswith("linux") and os.geteuid() != 0,
        "Run on Linux as the approved non-root SSH account.",
    )
    require(socket.gethostname().split(".")[0] == "white-raven", "Unexpected host.")
    import pwd

    identity = pwd.getpwuid(os.geteuid())
    require(
        identity.pw_name == "pouria" and identity.pw_dir == "/home/pouria",
        "Unexpected service user or home.",
    )
    require(sys.version_info[:2] == (3, 13), "Python 3.13 required; do not replace system Python.")
    require(
        Path("/etc/os-release").is_file()
        and re.search(r'^ID=(?:"?ubuntu"?)$', Path("/etc/os-release").read_text(), re.M),
        "Ubuntu required.",
    )
    for tool in (
        "git",
        "sudo",
        "systemctl",
        "nginx",
        "curl",
        "certbot",
        "ss",
        "fuser",
        "logrotate",
    ):
        require(shutil.which(tool), f"Missing prerequisite: {tool}")
    require(not ROOT.is_symlink() and not ROOT.is_junction(), "Unsafe data root.")
    ROOT.mkdir(mode=0o700, exist_ok=True)
    require(ROOT.stat().st_uid == os.geteuid(), "Wrong data-root owner.")
    for name in ("releases", "backups", "secrets", "logs", "media", ".operations"):
        private_dir(safe(ROOT, name))


def approve(token, expected):
    require(token == expected, f"Explicit --confirm {expected} required.")
    command("sudo", "-v", timeout=60)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def git(*args, binary=False):
    result = command("git", "-C", SOURCE, *args, capture=True, timeout=180).stdout
    return result if binary else result.decode("utf-8").strip()


def approved_source(commit):
    require(
        isinstance(commit, str) and SHA_RE.fullmatch(commit),
        "Explicit full approved commit required.",
    )
    if not SOURCE.exists():
        command("git", "clone", "--branch", "main", "--single-branch", REMOTE, SOURCE, timeout=300)
    require(
        not SOURCE.is_symlink() and git("remote", "get-url", "--all", "origin") == REMOTE,
        "Unexpected source checkout.",
    )
    require(
        git("branch", "--show-current") == "main"
        and not git("status", "--porcelain", "--untracked-files=all"),
        "Source must be clean main.",
    )
    git("fetch", "--prune", "origin")
    require(git("rev-parse", "origin/main") == commit, "Approved SHA is not origin/main.")
    metadata = tomllib.loads(git("show", f"{commit}:pyproject.toml"))
    version = metadata["project"]["version"]
    require(re.fullmatch(r"\d+\.\d+\.\d+", version), "Development candidate cannot be deployed.")
    tag = "refs/tags/v" + version
    refs = dict(
        (row.split()[1], row.split()[0])
        for row in git(
            "ls-remote", "--exit-code", "origin", "refs/heads/main", tag, tag + "^{}"
        ).splitlines()
    )
    require(
        refs.get("refs/heads/main") == commit and refs.get(tag + "^{}", refs.get(tag)) == commit,
        "Approved main is not the published version tag.",
    )
    command("git", "-C", SOURCE, "merge", "--ff-only", "origin/main", timeout=120)
    require(git("rev-parse", "HEAD") == commit, "Main checkout mismatch.")


def export(commit, release):
    files = {}
    for entry in git("ls-tree", "-r", "-z", "--full-tree", commit, binary=True).split(b"\0"):
        if not entry:
            continue
        meta, name = entry.decode("utf-8").split("\t", 1)
        mode, kind, oid = meta.split()
        require(mode in {"100644", "100755"} and kind == "blob", "Unsafe release member.")
        posix = PurePosixPath(name)
        require(
            not posix.is_absolute() and posix.as_posix() == name and not PRIVATE.search(name),
            "Private or unsafe release path.",
        )
        target = safe(release, *posix.parts)
        data = git("cat-file", "blob", oid, binary=True)
        require(
            hashlib.sha1(
                b"blob " + str(len(data)).encode() + b"\0" + data, usedforsecurity=False
            ).hexdigest()
            == oid,
            "Git blob verification failed.",
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(target, data, replace=False)
        if mode == "100755":
            target.chmod(0o700)
        files[name] = sha(data)
    require(
        len(files) >= 232 and "manage.py" in files and "deploy/manager.py" in files,
        "Unexpected release inventory.",
    )
    return files


def release_path(commit):
    require(isinstance(commit, str) and SHA_RE.fullmatch(commit), "Invalid release SHA.")
    return safe(RELEASES, commit)


def verify_release(commit):
    release = release_path(commit)
    manifest = read_json(safe(release, ".release-manifest.json"), 1024 * 1024)
    require(
        manifest.get("commit") == commit and manifest.get("qa") == "PASS", "Incomplete release."
    )
    for name, digest in manifest["source"].items():
        require(
            sha(regular(safe(release, *PurePosixPath(name).parts), 20 * 1024 * 1024)) == digest,
            "Release source hash mismatch.",
        )
    require((release / ".venv/bin/python").is_file(), "Release runtime missing.")
    command(release / ".venv/bin/python", "-m", "pip", "check", cwd=release)
    return release


def django_env(domain, *, root=ROOT, production=True):
    return clean_env(
        DRD_DATA_ROOT=str(root),
        DJANGO_SETTINGS_MODULE="config.settings.production"
        if production
        else "config.settings.development",
        DRD_PUBLIC_ORIGIN="https://" + domain if production else "http://127.0.0.1:8000",
        DRD_ALLOWED_HOSTS=domain + ",localhost,127.0.0.1,testserver" if root != ROOT else domain,
        DRD_TRUST_PROXY="1" if production else "0",
        DRD_DEBUG_TOOLBAR="0",
    )


def manage(release, domain, *args, capture=False, extra_env=None, timeout=180):
    env = django_env(domain)
    env["DRD_STATIC_ROOT"] = str(release / "staticfiles")
    env.update(extra_env or {})
    return command(
        release / ".venv/bin/python",
        "manage.py",
        *args,
        cwd=release,
        env=env,
        capture=capture,
        timeout=timeout,
    )


def stage(commit, domain, index):
    """Resolve Linux wheels, audit/test in an independent venv, then stage runtime."""
    release = release_path(commit)
    if release.exists():
        return verify_release(commit)
    release.mkdir(mode=0o700)
    # Interrupted staging is deliberately not reused. Keep it for operator review.
    source_hashes = export(commit, release)
    with tempfile.TemporaryDirectory(prefix="release-qa-", dir=OPS) as tmp:
        qa = Path(tmp)
        wheelhouse = qa / "wheels"
        wheelhouse.mkdir()
        env = django_env(domain, root=qa / "data", production=False)
        (qa / "data").mkdir(mode=0o700)
        env["DRD_SECRET_KEY"] = secrets.token_urlsafe(64)
        # No unreviewed alternate index, plaintext transport or trusted-host bypass.
        require(index == "pypi", "Only the verified HTTPS PyPI index is configured.")
        command(sys.executable, "-m", "venv", qa / "venv", env=env, timeout=300)
        qa_python = qa / "venv/bin/python"
        command(
            qa_python,
            "-m",
            "pip",
            "download",
            "--index-url",
            "https://pypi.org/simple",
            "--only-binary=:all:",
            "--dest",
            wheelhouse,
            "pip==26.3",
            "-r",
            "requirements/security.txt",
            "-r",
            "requirements/production.txt",
            cwd=release,
            env=env,
            timeout=1200,
        )
        wheel_hashes = {p.name: sha(p.read_bytes()) for p in wheelhouse.iterdir() if p.is_file()}
        offline = ("--no-index", "--find-links", wheelhouse, "--only-binary=:all:")
        command(
            qa_python,
            "-m",
            "pip",
            "install",
            *offline,
            "pip==26.3",
            "-r",
            "requirements/security.txt",
            "-r",
            "requirements/production.txt",
            cwd=release,
            env=env,
            timeout=1200,
        )
        command(
            qa_python,
            "-m",
            "pip_audit",
            "--strict",
            "--progress-spinner",
            "off",
            cwd=release,
            env=env,
            timeout=1200,
        )
        command(qa_python, "-m", "ruff", "format", "--check", ".", cwd=release, env=env)
        command(qa_python, "-m", "ruff", "check", ".", cwd=release, env=env)
        command(
            qa_python,
            "-m",
            "bandit",
            "-r",
            "apps",
            "config",
            "scripts",
            "deploy",
            "-lll",
            "-ii",
            cwd=release,
            env=env,
        )
        command(
            qa_python, "manage.py", "makemigrations", "--check", "--dry-run", cwd=release, env=env
        )
        command(
            qa_python,
            "manage.py",
            "test",
            "--settings=config.settings.testing",
            "--noinput",
            cwd=release,
            env=env,
            timeout=1200,
        )
        production_root = qa / "production"
        production_root.mkdir(mode=0o700)
        prod = django_env(domain, root=production_root)
        prod["DRD_SECRET_KEY"] = secrets.token_urlsafe(64)
        prod["DRD_STATIC_ROOT"] = str(release / "staticfiles")
        command(
            qa_python,
            "manage.py",
            "check",
            "--deploy",
            "--fail-level",
            "ERROR",
            cwd=release,
            env=prod,
        )
        command(qa_python, "manage.py", "migrate", "--noinput", cwd=release, env=prod)
        command(qa_python, "manage.py", "collectstatic", "--noinput", cwd=release, env=prod)
        command(qa_python, "manage.py", "finance_ops", "init-keys", cwd=release, env=prod)
        command(qa_python, "manage.py", "finance_ops", "backup", cwd=release, env=prod)
        freeze = command(qa_python, "-m", "pip", "freeze", "--all", capture=True, env=env).stdout
        atomic_write(qa / "constraints.txt", freeze)
        require(
            wheel_hashes
            == {p.name: sha(p.read_bytes()) for p in wheelhouse.iterdir() if p.is_file()},
            "Wheelhouse changed after audit.",
        )
        command(sys.executable, "-m", "venv", release / ".venv", env=env, timeout=300)
        command(
            release / ".venv/bin/python",
            "-m",
            "pip",
            "install",
            *offline,
            "-c",
            qa / "constraints.txt",
            "pip==26.3",
            "-r",
            "requirements/production.txt",
            cwd=release,
            env=env,
            timeout=1200,
        )
        command(release / ".venv/bin/python", "-m", "pip", "check", cwd=release, env=env)
        runtime_freeze = (
            command(
                release / ".venv/bin/python", "-m", "pip", "freeze", "--all", capture=True, env=env
            )
            .stdout.decode()
            .splitlines()
        )
        audited = set(freeze.decode().splitlines())
        require(set(runtime_freeze) <= audited, "Runtime differs from audited dependency versions.")
        for name, digest in source_hashes.items():
            require(
                sha((release / name).read_bytes()) == digest, "Staged source changed during QA."
            )
        write_json(
            release / ".release-manifest.json",
            {
                "commit": commit,
                "qa": "PASS",
                "source": source_hashes,
                "wheel_sha256": wheel_hashes,
                "runtime_dependencies": runtime_freeze,
                "static_sha256": static_inventory(release / "staticfiles"),
            },
            replace=False,
        )
    return verify_release(commit)


def get_state(required=True):
    if not STATE.exists():
        require(not required, "No installed release.")
        return None
    state = read_json(STATE)
    validate(state["domain"], state["port"], state["active"])
    if state.get("previous"):
        require(SHA_RE.fullmatch(state["previous"]), "Invalid previous release.")
    return state


def port_free(port):
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def choose_port():
    for port in range(18640, 18840):
        if port_free(port):
            return port
    raise OperationError("No free managed loopback port.")


def owned_file(path):
    if not path.exists() and not path.is_symlink():
        return None
    info = path.lstat()
    require(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == 0
        and not info.st_mode & 0o022
        and info.st_nlink == 1,
        "Unmanaged OS file collision.",
    )
    text = output("sudo", "-n", "cat", path)
    require(text.startswith(MARKER + "\n"), "OS configuration is not managed by DRD Finance.")
    return text + "\n"


def publish_os(path, text):
    owned_file(path)
    require(text.startswith(MARKER + "\n"), "Missing managed configuration marker.")
    with tempfile.TemporaryDirectory(prefix="os-config-", dir=OPS) as tmp:
        file = Path(tmp) / "config"
        atomic_write(file, text.encode(), replace=False)
        sudo("install", "-o", "root", "-g", "root", "-m", "0644", file, path)


def nginx_config(state, *, maintenance=False, tls=True):
    old = owned_file(SITE)
    had_link = ENABLED.is_symlink()
    require(not ENABLED.exists() or had_link, "Unmanaged enabled-site collision.")
    if had_link:
        require(ENABLED.resolve() == SITE, "Unexpected enabled-site target.")
    publish_os(
        SITE,
        nginx(state["domain"], state["port"], state["active"], maintenance=maintenance, tls=tls),
    )
    try:
        if not had_link:
            sudo("ln", "-s", SITE, ENABLED)
        sudo("nginx", "-t")
        sudo("systemctl", "reload", "nginx.service")
    except Exception:
        if old is not None:
            publish_os(SITE, old)
        else:
            sudo("rm", "--", SITE)
        if not had_link and ENABLED.is_symlink():
            sudo("rm", "--", ENABLED)
        sudo("nginx", "-t")
        sudo("systemctl", "reload", "nginx.service")
        raise


def domain_available(domain, *, own_site=False):
    config = output("sudo", "-n", "nginx", "-T", timeout=60)
    # Ignore only the independently verified Finance site section on recovery.
    # Refuse exact/wildcard collisions elsewhere; do not print other configs.
    managed_section = False
    for line in config.splitlines():
        section = re.fullmatch(r"# configuration file (.+):", line)
        if section:
            managed_section = own_site and section[1] in {str(SITE), str(ENABLED)}
        if managed_section:
            continue
        match = re.match(r"\s*server_name\s+([^;]+);", line)
        if match:
            for name in match[1].split():
                if (
                    name == domain
                    or name.startswith("*.")
                    and domain.endswith(name[1:])
                    or name.startswith(".")
                    and (domain == name[1:] or domain.endswith(name))
                ):
                    raise OperationError("Domain collides with an existing Nginx server_name.")


def tls_probe(domain, *, maintenance=False):
    https_probe(domain, command, maintenance=maintenance)


def ensure_certificate(state, email):
    domain = state["domain"]
    cert = Path("/etc/letsencrypt/live") / domain / "fullchain.pem"
    if sudo("test", "-f", cert, check=False).returncode != 0:
        require(
            email and re.fullmatch(r"[A-Za-z0-9._+%-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,63}", email),
            "Email required for ACME certificate issuance.",
        )
        sudo("install", "-d", "-m", "0755", WEBROOT)
        nginx_config(state, maintenance=True, tls=False)
        sudo(
            "certbot",
            "certonly",
            "--webroot",
            "-w",
            WEBROOT,
            "--cert-name",
            domain,
            "-d",
            domain,
            "--non-interactive",
            "--agree-tos",
            "--email",
            email,
            timeout=300,
        )
    nginx_config(state, maintenance=True)
    tls_probe(domain, maintenance=True)


def publish_static(commit):
    release = verify_release(commit)
    source = safe(release, "staticfiles")
    require(source.is_dir(), "Collected static missing.")
    target = STATIC_ROOT / commit / "staticfiles"
    require(
        not STATIC_ROOT.is_symlink()
        and not (STATIC_ROOT / commit).is_symlink()
        and not target.is_symlink(),
        "Unsafe public static destination.",
    )
    sudo("install", "-d", "-o", "root", "-g", "root", "-m", "0755", target)
    count = 0
    for path in sorted(source.rglob("*")):
        require(not path.is_symlink() and not path.is_junction(), "Linked collected static.")
        if path.is_file():
            relative = path.relative_to(source)
            require(
                all(
                    re.fullmatch(r"[A-Za-z0-9_.@+-]+", part) and part not in {".", ".."}
                    for part in relative.parts
                ),
                "Unsupported static path.",
            )
            dest = target / relative
            for parent in (dest, *dest.parents):
                require(not parent.is_symlink(), "Linked static destination.")
                if parent == STATIC_ROOT:
                    break
            require(
                not dest.exists()
                or stat.S_ISREG(dest.lstat().st_mode)
                and dest.stat().st_nlink == 1,
                "Unsafe static target.",
            )
            sudo("install", "-d", "-o", "root", "-g", "root", "-m", "0755", dest.parent)
            sudo("install", "-o", "root", "-g", "root", "-m", "0644", path, dest)
            count += 1
    require(count > 0, "Empty collected static.")


def publish_units(state):
    require(getpass.getuser() == "pouria", "Unexpected operator.")
    for name, text in units(state["domain"], state["port"], state["active"]).items():
        publish_os(SYSTEMD / name, text)
    publish_os(ROTATE, logrotate())
    sudo("systemctl", "daemon-reload")
    sudo("logrotate", "--debug", ROTATE, capture=True)


def unit_state(name):
    require(name in UNIT_NAMES or name in {"nginx.service", "certbot.timer"}, "Unknown service.")
    return output("systemctl", "show", "--property=ActiveState", "--value", name)


def stop_writers():
    sudo("systemctl", "stop", *TIMERS, WORKER, BACKUP, SERVICE, timeout=120)
    failed_oneshots = []
    for unit in UNIT_NAMES:
        status = unit_state(unit)
        if unit in {WORKER, BACKUP} and status == "failed":
            failed_oneshots.append(unit)
        else:
            require(status == "inactive", "Managed writer did not stop: " + unit)
        if unit in {WORKER, BACKUP, SERVICE}:
            for prop in ("MainPID", "ControlPID"):
                require(
                    output("systemctl", "show", "--property=" + prop, "--value", unit) == "0",
                    "Managed service processes remain: " + unit,
                )
    verify_no_db_users()
    for unit in failed_oneshots:
        print(
            "[NOTICE] Stopped one-shot was failed; clearing its state after database check: " + unit
        )
        sudo("systemctl", "reset-failed", unit)
    require(
        all(unit_state(name) == "inactive" for name in UNIT_NAMES),
        "Managed writers did not stop cleanly.",
    )


def verify_no_db_users():
    db = safe(ROOT, "db.sqlite3")
    if db.exists():
        for path in (
            db,
            *(safe(ROOT, "db.sqlite3" + suffix) for suffix in ("-wal", "-shm", "-journal")),
        ):
            if path.exists():
                info = path.lstat()
                require(
                    stat.S_ISREG(info.st_mode)
                    and info.st_nlink == 1
                    and info.st_uid == os.geteuid(),
                    "Unsafe SQLite file.",
                )
                result = sudo("fuser", path, capture=True, check=False)
                require(
                    result.returncode == 1 and not result.stdout and not result.stderr,
                    "Database still has users or writer check failed.",
                )


def direct_probe(state):
    domain, port = state["domain"], state["port"]
    for _ in range(20):
        if unit_state(SERVICE) == "active":
            pid = output("systemctl", "show", "--property=MainPID", "--value", SERVICE)
            listener = output("sudo", "-n", "ss", "-ltnp", f"sport = :{port}")
            if (
                pid.isdigit()
                and int(pid) > 0
                and f"pid={pid}," in listener
                and f"127.0.0.1:{port}" in listener
            ):
                result = command(
                    "curl",
                    "--disable",
                    "--noproxy",
                    "*",
                    "--silent",
                    "--fail",
                    "--max-time",
                    "3",
                    "-H",
                    f"Host: {domain}",
                    "-H",
                    "X-Forwarded-Proto: https",
                    f"http://127.0.0.1:{port}/readyz/",
                    capture=True,
                    check=False,
                )
                if result.returncode == 0:
                    try:
                        if json.loads(result.stdout) == {"status": "ok"}:
                            return
                    except (ValueError, UnicodeError):
                        pass
        time.sleep(1)
    raise OperationError("Managed service failed readiness or loopback ownership check.")


def switch_links(state):
    for name, suffix in (("current", ""), ("staticfiles", "staticfiles")):
        link = ROOT / name
        require(not link.exists() or link.is_symlink(), "Managed release link collision.")
        if link.is_symlink():
            require(link.resolve().is_relative_to(RELEASES), "Unexpected release link.")
        target = release_path(state["active"])
        if suffix:
            target /= suffix
        temporary = ROOT / (".switch-" + secrets.token_hex(8))
        temporary.symlink_to(target, target_is_directory=True)
        atomic_replace(temporary, link)
    sync_directory(ROOT)


def enable_services(state):
    sudo("systemctl", "enable", SERVICE, *TIMERS)
    sudo("systemctl", "start", *TIMERS)
    require(
        all(unit_state(name) == "active" for name in (SERVICE, *TIMERS)),
        "Service or timer activation failed.",
    )
    print("[PASS] Managed web and timers active.")


def finish_activation(state, *, fresh_journal=None):
    sudo("systemctl", "start", SERVICE)
    direct_probe(state)
    tls_probe(state["domain"], maintenance=True)
    switch_links(state)
    write_json(STATE, state)
    nginx_config(state)
    try:
        tls_probe(state["domain"])
        enable_services(state)
        if fresh_journal is not None:
            fresh_journal["phase"] = "post_activation"
            write_json(JOURNAL, fresh_journal)
    except Exception:
        nginx_config(state, maintenance=True)
        stop_writers()
        raise
    JOURNAL.unlink(missing_ok=True)
    sync_directory(OPS)


def ensure_idle():
    require(
        not JOURNAL.exists()
        and not safe(OPS, "restore.json").exists()
        and not safe(OPS, "manager-config.json").exists(),
        "Unresolved recovery journal; no mutation allowed.",
    )


def backup_store():
    # The manager wrapper uses the active release's audited venv after first setup.
    from apps.operations.backups import BackupStore

    return BackupStore(ROOT)


def static_inventory(root, *, public=False):
    require(
        root.is_dir() and not root.is_symlink() and not root.is_junction(), "Static root missing."
    )
    owner = 0 if public else os.geteuid()
    info = root.lstat()
    require(info.st_uid == owner and not info.st_mode & 0o022, "Unmanaged static root.")
    files = {}
    for path in sorted(root.rglob("*")):
        require(not path.is_symlink() and not path.is_junction(), "Linked static path.")
        info = path.lstat()
        require(info.st_uid == owner and not info.st_mode & 0o022, "Unmanaged static path.")
        if path.is_file():
            files[path.relative_to(root).as_posix()] = sha(
                regular(path, 20 * 1024 * 1024, private=False)
            )
        else:
            require(path.is_dir(), "Unexpected static file type.")
    require(files, "Empty static inventory.")
    return files


def verify_fresh_release(journal, state):
    release = verify_release(state["active"])
    path = safe(release, ".release-manifest.json")
    require(
        sha(regular(path, 1024 * 1024)) == journal["release_manifest_sha256"],
        "Staged manifest changed.",
    )
    manifest = read_json(path, 1024 * 1024)
    expected_static = manifest.get("static_sha256")
    require(
        isinstance(expected_static, dict) and expected_static, "Missing audited static inventory."
    )
    require(
        static_inventory(safe(release, "staticfiles")) == expected_static, "Staged static changed."
    )
    public_root = safe(STATIC_ROOT, state["active"], "staticfiles")
    require(static_inventory(public_root, public=True) == expected_static, "Public static changed.")
    frozen = output(
        release / ".venv/bin/python", "-m", "pip", "freeze", "--all", cwd=release
    ).splitlines()
    require(sorted(frozen) == sorted(manifest["runtime_dependencies"]), "Staged runtime changed.")
    return release


def verify_fresh_paths(journal, state):
    """Validate provenance and every managed OS collision before any resumed mutation."""
    phase = journal["phase"]
    target = release_path(state["active"])
    for name, expected in (("current", target), ("staticfiles", target / "staticfiles")):
        link = ROOT / name
        if link.exists() or link.is_symlink():
            require(
                phase in {"activation", "post_activation"}
                and link.is_symlink()
                and link.resolve() == expected,
                "Unexpected fresh release link.",
            )
    require(not safe(OPS, "restore.json").exists(), "Restore journal requires review.")
    env = safe(ROOT, ".env")
    if env.exists():
        require(sha(regular(env, 32768)) == journal.get("env_sha256"), "Fresh environment changed.")
    else:
        require(phase == "prepared", "Fresh environment missing after preparation.")
    db = safe(ROOT, "db.sqlite3")
    if phase == "prepared":
        require(
            not db.exists()
            and all(not any(safe(ROOT, n).iterdir()) for n in ("media", "backups", "secrets")),
            "Unexpected fresh private data.",
        )
        require(
            not any(
                safe(ROOT, "db.sqlite3" + suffix).exists()
                for suffix in ("-wal", "-shm", "-journal")
            ),
            "Unexpected fresh SQLite sidecars.",
        )
    elif db.exists():
        info = db.lstat()
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_uid == os.geteuid()
            and info.st_nlink == 1
            and not info.st_mode & 0o077,
            "Unsafe fresh database.",
        )
    else:
        require(
            phase == "migration"
            and all(
                not any(safe(ROOT, name).iterdir()) for name in ("media", "backups", "secrets")
            ),
            "Fresh database missing after private state was created.",
        )
        require(
            not any(
                safe(ROOT, "db.sqlite3" + suffix).exists()
                for suffix in ("-wal", "-shm", "-journal")
            ),
            "Unexpected SQLite sidecars without database.",
        )
    expected_site = [
        nginx(state["domain"], state["port"], state["active"], maintenance=True, tls=tls)
        for tls in (True, False)
    ]
    if phase in {"activation", "post_activation"}:
        expected_site.append(nginx(state["domain"], state["port"], state["active"]))
    site = owned_file(SITE)
    require(site is None or site in expected_site, "Fresh Nginx configuration changed.")
    require(not ENABLED.exists() or ENABLED.is_symlink(), "Unexpected Nginx enabled site.")
    if ENABLED.is_symlink():
        require(ENABLED.resolve() == SITE, "Unexpected Nginx link.")
    require(owned_file(ROTATE) in (None, logrotate()), "Fresh logrotate configuration changed.")
    existing = []
    for name, expected in units(state["domain"], state["port"], state["active"]).items():
        # Fresh installation has no operator overrides to inherit. Existing updates preserve them.
        dropin = SYSTEMD / (name + ".d")
        require(
            not dropin.exists() and not dropin.is_symlink(), "Fresh unit override requires review."
        )
        content = owned_file(SYSTEMD / name)
        require(content in (None, expected), "Fresh service configuration changed.")
        if content is not None:
            require(phase != "prepared", "Unexpected service before migration.")
            existing.append(name)
        unit = command(
            "systemctl",
            "show",
            "--property=LoadState",
            "--property=FragmentPath",
            "--property=ActiveState",
            name,
            capture=True,
            check=False,
        )
        values = dict(
            line.split("=", 1) for line in unit.stdout.decode("utf-8").splitlines() if "=" in line
        )
        require(
            values.get("LoadState") in {"loaded", "not-found"}, "Unexpected service load state."
        )
        if values.get("LoadState") == "loaded":
            require(
                content is not None and values.get("FragmentPath") == str(SYSTEMD / name),
                "Unexpected loaded service.",
            )
        else:
            require(values.get("ActiveState") == "inactive", "Unexpected active missing service.")
    return existing, site is not None


def resume_fresh(journal, email):
    """Resume only the new, versioned fresh install journal under the manager fence."""
    state = validate_fresh_journal(journal, get_state(required=False))
    release = verify_fresh_release(journal, state)
    existing_units, has_site = verify_fresh_paths(journal, state)
    domain = state["domain"]
    domain_available(domain, own_site=has_site)
    if has_site:
        # Keep HTTP-only maintenance if issuance did not complete yet.
        cert = Path("/etc/letsencrypt/live") / domain / "fullchain.pem"
        has_tls = sudo("test", "-f", cert, check=False).returncode == 0
        nginx_config(state, maintenance=True, tls=has_tls)
    if existing_units:
        sudo("systemctl", "daemon-reload")
        sudo("systemctl", "stop", *existing_units, timeout=120)
        require(
            all(unit_state(name) == "inactive" for name in existing_units),
            "Fresh writers did not stop.",
        )
    verify_no_db_users()
    require(
        port_free(state["port"]),
        "Fresh managed port occupied; review without stopping other services.",
    )
    if journal["phase"] == "prepared":
        env = safe(ROOT, ".env")
        if not env.exists():
            # No database/key/media/backup exists at this phase. Never overwrite a secret.
            data = (
                "DRD_SECRET_KEY="
                + secrets.token_urlsafe(64)
                + "\nDRD_ADMIN_PATH=admin\nDRD_ALLOW_REGISTRATION=1\n"
            ).encode()
            journal["env_sha256"] = sha(data)
            write_json(JOURNAL, journal)
            atomic_write(env, data, replace=False)
        ensure_certificate(state, email)
        journal["phase"] = "migration"
        write_json(JOURNAL, journal)
    else:
        ensure_certificate(state, email)
    if journal["phase"] == "migration":
        manage(release, domain, "migrate", "--noinput")
        manage(release, domain, "migrate", "--check")
        manage(release, domain, "audit_money")
        # Idempotent only when a valid active key already exists. Orphan keys refuse.
        command(
            release / ".venv/bin/python",
            "-c",
            "from pathlib import Path; from apps.operations.backups import BackupStore; BackupStore(Path('/home/pouria/drd-finance')).rotate(initial=True)",
            cwd=release,
            env=django_env(domain),
        )
        publish_units(state)
        nginx_config(state, maintenance=True)
        journal["phase"] = "activation"
        write_json(JOURNAL, journal)
    else:
        manage(release, domain, "migrate", "--check")
        manage(release, domain, "audit_money")
        # Verify the existing key; activation must never create a missing key.
        command(
            release / ".venv/bin/python",
            "-c",
            "from pathlib import Path; from apps.operations.backups import BackupStore; BackupStore(Path('/home/pouria/drd-finance')).active_key()",
            cwd=release,
            env=django_env(domain),
        )
        publish_units(state)
    finish_activation(state, fresh_journal=journal)


def install_or_update(args, *, update):
    approve(args.confirm, "UPDATE" if update else "INSTALL")
    with fence(ROOT):
        ensure_idle()
        old = get_state(required=update)
        require(bool(old) == update, "Install/update state mismatch.")
        domain = old["domain"] if old else args.domain
        require(domain and DOMAIN_RE.fullmatch(domain), "Explicit valid domain required.")
        require(not args.domain or args.domain == domain, "Use a separate domain-change procedure.")
        if old:
            require(args.commit != old["active"], "Release already active.")
            verify_release(old["active"])
        else:
            require(
                not safe(ROOT, "db.sqlite3").exists()
                and not safe(ROOT, ".env").exists()
                and not any(
                    (ROOT / name).exists() or (ROOT / name).is_symlink()
                    for name in ("current", "staticfiles")
                )
                and all(
                    not any(safe(ROOT, name).iterdir()) for name in ("media", "backups", "secrets")
                ),
                "Existing private state; fresh install refused.",
            )
            domain_available(domain)
            for path in (SITE, ENABLED, ROTATE, *(SYSTEMD / name for name in UNIT_NAMES)):
                require(
                    not path.exists() and not path.is_symlink(),
                    "Managed-name collision; investigate before installing.",
                )
        approved_source(args.commit)
        release = stage(args.commit, domain, args.index)
        port = old["port"] if old else choose_port()
        state = {
            "domain": domain,
            "port": port,
            "active": args.commit,
            "previous": old["active"] if old else None,
            "previous_schema": None,
        }
        command("sudo", "-v", timeout=60)
        publish_static(args.commit)
        journal = {
            "action": "update" if update else "install",
            "old": old,
            "new": state,
            "phase": "prepared",
            "backup_id": None,
        }
        if not old:
            journal.update(
                fresh_protocol=FRESH_PROTOCOL,
                env_sha256=None,
                release_manifest_sha256=sha(
                    regular(release / ".release-manifest.json", 1024 * 1024)
                ),
            )
        write_json(JOURNAL, journal, replace=False)
        try:
            if not old:
                resume_fresh(journal, args.email)
                print("[PASS] Release active; no other services changed.")
                return
            if old:
                nginx_config(old, maintenance=True)
                stop_writers()
                recovery = backup_store().create()
                journal["backup_id"] = recovery["backup_id"]
                state["previous_schema"] = {
                    key: recovery[key] for key in ("schema_sha256", "migration_sha256")
                }
                write_json(JOURNAL, journal)
                # Refuse unapproved schema changes before touching the database.
                check = manage(release, domain, "migrate", "--check", capture=True)
                require(
                    check.returncode == 0,
                    "Schema migration requires the final recovery-approved cutover.",
                )
            journal["phase"] = "migration"
            write_json(JOURNAL, journal)
            manage(release, domain, "migrate", "--noinput")
            manage(release, domain, "migrate", "--check")
            manage(release, domain, "audit_money")
            publish_units(state)
            nginx_config(state, maintenance=True)
            journal["phase"] = "activation"
            write_json(JOURNAL, journal)
            finish_activation(state)
        except Exception:
            print(
                "[STOP] Deployment journal retained. Inspect state before recovery; do not rerun install blindly.",
                file=sys.stderr,
            )
            raise
    print("[PASS] Release active; no other services changed.")


def rollback_or_recover(args, *, recover):
    approve(args.confirm, "RECOVER" if recover else "ROLLBACK")
    with fence(ROOT):
        if recover:
            require(JOURNAL.is_file(), "No deployment recovery journal.")
            journal = read_json(JOURNAL)
            old = journal.get("old")
            if old is None:
                target = validate_fresh_journal(journal, get_state(required=False))
                require(
                    not args.commit or args.commit == target["active"], "Fresh commit mismatch."
                )
                approved_source(target["active"])
                resume_fresh(journal, args.email)
                print("[PASS] Fresh deployment recovered.")
                return
            require(journal.get("backup_id"), "Ambiguous deployment requires manual recovery.")
            validate(old["domain"], old["port"], old["active"])
            # Never automatically restore an older schema or discard live data.
            target = verify_release(old["active"])
            nginx_config(old, maintenance=True)
            stop_writers()
            require(
                not safe(OPS, "restore.json").exists(), "Restore recovery journal requires review."
            )
            recovery = backup_store().verify(journal["backup_id"])
            from apps.operations.backups import inspect_db

            require(
                inspect_db(ROOT / "db.sqlite3")
                == {key: recovery[key] for key in ("schema_sha256", "migration_sha256")},
                "Database schema differs; automatic recovery refused.",
            )
            require(
                journal.get("action") != "restore",
                "Interrupted restore requires explicit offline review.",
            )
            manage(target, old["domain"], "migrate", "--check")
            publish_units(old)
            finish_activation(old)
        else:
            ensure_idle()
            state = get_state()
            previous = state.get("previous")
            require(previous and args.commit == previous, "Specify the recorded previous commit.")
            release = verify_release(previous)
            from apps.operations.backups import inspect_db

            require(
                inspect_db(ROOT / "db.sqlite3") == state.get("previous_schema"),
                "Schema differs; code-only rollback refused.",
            )
            target = {
                **state,
                "active": previous,
                "previous": state["active"],
                "previous_schema": state["previous_schema"],
            }
            journal = {
                "action": "rollback",
                "old": state,
                "new": target,
                "phase": "prepared",
                "backup_id": None,
            }
            write_json(JOURNAL, journal, replace=False)
            nginx_config(state, maintenance=True)
            stop_writers()
            journal["backup_id"] = backup_store().create()["backup_id"]
            write_json(JOURNAL, journal)
            manage(release, state["domain"], "migrate", "--check")
            publish_units(target)
            nginx_config(target, maintenance=True)
            finish_activation(target)
    print("[PASS] Managed release activated.")


def restore_request(args):
    approve(args.confirm, "RESTORE")
    from apps.operations.engine import Engine
    from apps.operations.storage import identifier

    identifier(args.id)
    identifier(args.backup_id)
    state = get_state()
    with fence(ROOT):
        ensure_idle()
        engine = Engine(ROOT)
        row = engine._load(args.id)
        require(
            row["operation"] == "restore"
            and row["state"] == "awaiting_operator"
            and row["backup_id"] == args.backup_id,
            "Restore request mismatch.",
        )
        backup_store().verify(args.backup_id)
        journal = {
            "action": "restore",
            "old": state,
            "new": state,
            "phase": "prepared",
            "backup_id": None,
            "job_id": args.id,
        }
        write_json(JOURNAL, journal, replace=False)
        nginx_config(state, maintenance=True)
        stop_writers()

        def authorized(actor):
            db = ROOT / "db.sqlite3"
            # The existing account model uses SQLite's canonical char32 UUID.
            with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=5)) as conn:
                conn.execute("PRAGMA trusted_schema=OFF")
                conn.execute("PRAGMA query_only=ON")
                return (
                    conn.execute(
                        "SELECT 1 FROM accounts_usermodel WHERE id=? AND is_superuser=1 AND status='active'",
                        (identifier(actor).replace("-", ""),),
                    ).fetchone()
                    is not None
                )

        try:
            result = engine.restore_locked(
                args.id,
                confirmation=args.backup_id,
                offline_confirmed=True,
                authorized=authorized,
                deployment_owned=True,
            )
            require(result["state"] == "succeeded", "Restore not authorized or failed.")
            emergency = result["result"]["recovery_id"]
            journal.update(phase="activation", backup_id=emergency)
            write_json(JOURNAL, journal)
            try:
                finish_activation(state)
            except Exception:
                nginx_config(state, maintenance=True)
                stop_writers()
                backup_store().restore(emergency, offline_confirmed=True, confirmation=emergency)
                finish_activation(state)
                raise OperationError(
                    "Restored application failed readiness; emergency data restored."
                )
        except Exception:
            print(
                "[STOP] Restore requires review; service may remain in maintenance.",
                file=sys.stderr,
            )
            raise


def health_status():
    state = get_state(required=False)
    services = {name: unit_state(name) for name in (*UNIT_NAMES, "nginx.service", "certbot.timer")}
    result = {
        "services": services,
        "recovery_pending": JOURNAL.exists()
        or (OPS / "restore.json").exists()
        or (OPS / "manager-config.json").exists(),
        "active": state["active"] if state else None,
        "port": state["port"] if state else None,
        "tls_expires": None,
    }
    if state:
        try:
            context = ssl.create_default_context()
            with socket.create_connection(("127.0.0.1", 443), timeout=3) as raw:
                with context.wrap_socket(raw, server_hostname=state["domain"]) as conn:
                    result["tls_expires"] = conn.getpeercert()["notAfter"]
        except (OSError, ssl.SSLError, KeyError):
            result["tls_expires"] = "unavailable"
        result["domain"] = state["domain"]
    result["checked_at"] = datetime.now(timezone.utc).isoformat()
    if state:
        from apps.operations.service_snapshot import refresh

        try:
            snapshot = refresh(ROOT, force=True)
        except (OSError, RuntimeError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            snapshot = None
        if snapshot:
            result = snapshot
        else:
            # Keep the last known detailed snapshot; do not make stale data look fresh.
            result["snapshot_publication"] = "unavailable"
    else:
        write_json(safe(OPS, "system-health.json"), result)
    print(json.dumps(result, indent=2))
    if state:
        manage(verify_release(state["active"]), state["domain"], "finance_ops", "health")


def sync_logs():
    """Operator-only import of redacted external event summaries, not raw logs."""
    from apps.operations.logs import sanitize

    command("sudo", "-v", timeout=60)
    journal = sudo(
        "journalctl",
        "-u",
        SERVICE,
        "-u",
        WORKER,
        "-u",
        BACKUP,
        "--lines=500",
        "--output=json",
        "--output-fields=__REALTIME_TIMESTAMP,PRIORITY",
        "--no-pager",
        capture=True,
    ).stdout
    require(len(journal) <= 512 * 1024, "Journal output exceeds limit.")
    rows = []
    for line in journal.splitlines():
        item = json.loads(line)
        stamp = datetime.fromtimestamp(
            int(item["__REALTIME_TIMESTAMP"]) / 1_000_000, timezone.utc
        ).strftime("%Y-%m-%d %H:%M:%S")
        level = {
            0: "critical",
            1: "critical",
            2: "critical",
            3: "error",
            4: "warning",
            5: "info",
            6: "info",
            7: "debug",
        }.get(int(item.get("PRIORITY", 6)), "info")
        rows.append(f"{stamp} [{level}]")
    atomic_write(safe(ROOT, "logs", "systemd.log"), ("\n".join(rows) + "\n").encode())
    raw = sudo(
        "tail", "-c", "524288", "/var/log/nginx/drd-finance-error.log", capture=True, check=False
    )
    nginx_rows = []
    if raw.returncode == 0:
        for line in raw.stdout.decode("utf-8", errors="replace").splitlines()[1:]:
            row = sanitize(line, "nginx", set())
            if row:
                nginx_rows.append(f"{row['timestamp']} [{row['level'].lower()}]")
    atomic_write(safe(ROOT, "logs", "nginx.log"), ("\n".join(nginx_rows) + "\n").encode())
    print(
        "[PASS] Sanitized external log summaries refreshed; Gunicorn events are included in systemd."
    )


def uninstall(args):
    approve(args.confirm, "UNINSTALL")
    with fence(ROOT):
        ensure_idle()
        get_state()
        for path in (SITE, ROTATE, *(SYSTEMD / name for name in UNIT_NAMES)):
            require(owned_file(path) is not None, "Missing managed configuration; stop.")
        require(ENABLED.is_symlink() and ENABLED.resolve() == SITE, "Unexpected enabled site.")
        stop_writers()
        sudo("systemctl", "disable", SERVICE, *TIMERS)
        sudo("rm", "--", ENABLED)
        try:
            sudo("nginx", "-t")
            sudo("systemctl", "reload", "nginx.service")
        except Exception:
            sudo("ln", "-s", SITE, ENABLED)
            sudo("nginx", "-t")
            sudo("systemctl", "reload", "nginx.service")
            raise
        for path in (SITE, ROTATE, *(SYSTEMD / name for name in UNIT_NAMES)):
            sudo("rm", "--", path)
        sudo("systemctl", "daemon-reload")
        # Preserve .env, source, releases, keys, data, state and backups. No cert deletion.
        print("[PASS] Managed units/site removed; all private data and release history retained.")


def main(argv=None):
    from deploy import advanced, menu

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        nargs="?",
        default="menu",
        choices=(
            "menu",
            "install",
            "update",
            "rollback",
            "recover-deployment",
            "status",
            "start",
            "stop",
            "restart",
            "backup",
            "verify",
            "list",
            "jobs",
            "restore-request",
            "restore",
            "full-backup",
            "full-verify",
            "full-restore",
            "full-recover",
            "database-recover",
            "legacy-cutover",
            "logs",
            "sync-logs",
            "retain",
            "rotate-key",
            "backup-schedule",
            "domain-ssl",
            "renew-tls",
            "environment",
            "security",
            "mirrors",
            "legacy-audit",
            "cleanup",
            "bootstrap-admin",
            "uninstall",
            *sorted(advanced.ACTIONS),
        ),
    )
    parser.add_argument("--commit")
    parser.add_argument("--domain")
    parser.add_argument("--email")
    parser.add_argument("--index", choices=("pypi",), default="pypi")
    parser.add_argument("--id")
    parser.add_argument("--backup-id")
    parser.add_argument("--confirm")
    parser.add_argument(
        "--source",
        default="info",
        choices=("info", "warning", "error", "security", "audit", "nginx", "gunicorn", "systemd"),
    )
    parser.add_argument("--legacy-source", type=Path)
    parser.add_argument("--legacy-sha256")
    parser.add_argument("--legacy-xlsx", action="append", type=Path, default=[])
    parser.add_argument("--keep", type=int, default=14)
    parser.add_argument("--unit", choices=("operations", "backup"))
    parser.add_argument("--key", choices=sorted(advanced.KEYS))
    parser.add_argument("--value")
    args = parser.parse_args(argv)
    try:
        host_guard()
        if advanced.journal_path(sys.modules[__name__]).exists():
            require(
                args.action in advanced.READ_ONLY | {"config-recover"},
                "Configuration recovery pending.",
            )
        if args.action in advanced.ACTIONS:
            advanced.execute(sys.modules[__name__], args)
        elif args.action == "menu":
            if menu.interactive():
                return menu.run(main, lambda: advanced.snapshot(sys.modules[__name__]))
            print("DRD FINANCE | OPERATIONS MANAGER\n" + "=" * 44)
            for action, description in (
                ("install", "Approved release setup"),
                ("update", "Stage and activate approved main"),
                ("rollback", "Same-schema rollback"),
                ("status", "System & service health"),
                ("logs", "Redacted log center"),
                ("backup", "Encrypted backup"),
                ("full-backup", "Offline database and media bundle"),
                ("full-verify", "Verify complete encrypted bundle"),
                ("full-restore", "Offline full restore"),
                ("full-recover", "Interrupted full restore recovery"),
                ("database-recover", "Interrupted database restore recovery"),
                ("legacy-cutover", "Explicit fresh-target legacy cutover"),
                ("restore-request", "Queue offline restore"),
                ("restore", "Execute confirmed restore request"),
                ("backup-schedule", "Backup timers"),
                ("domain-ssl", "TLS and domain status"),
                ("environment", "Private configuration status"),
                ("security", "Deployment checks"),
                ("mirrors", "Approved package index"),
                ("legacy-audit", "Read-only legacy audit"),
                ("cleanup", "Remove approved inactive release"),
                ("uninstall", "Remove units, preserve data"),
            ):
                print(f"  {action:20} {description}")
            print(
                "\nUse drd-finance-manager ACTION --help for explicit arguments; no implicit mutation."
            )
            print("Additional I02 commands: " + ", ".join(sorted(advanced.ACTIONS)))
        elif args.action in {"install", "update"}:
            install_or_update(args, update=args.action == "update")
        elif args.action in {"rollback", "recover-deployment"}:
            rollback_or_recover(args, recover=args.action == "recover-deployment")
        elif args.action == "restore":
            restore_request(args)
        elif args.action in {
            "full-backup",
            "full-verify",
            "full-restore",
            "full-recover",
            "database-recover",
        }:
            from deploy.full_operations import execute

            execute(sys.modules[__name__], args)
        elif args.action == "legacy-cutover":
            from deploy.legacy_cutover import cutover

            cutover(sys.modules[__name__], args)
        elif args.action in {"status", "domain-ssl", "backup-schedule"}:
            health_status()
        elif args.action == "sync-logs":
            sync_logs()
        elif args.action == "uninstall":
            schedule = advanced.schedule_path(sys.modules[__name__])
            require(
                not schedule.exists() and not schedule.is_symlink(),
                "Reset managed schedule before uninstall.",
            )
            uninstall(args)
        elif args.action == "mirrors":
            print("pypi: https://pypi.org/simple (TLS verification mandatory)")
        else:
            state = get_state()
            release = verify_release(state["active"])
            if args.action in {"start", "stop", "restart"}:
                approve(args.confirm, args.action.upper())
                with fence(ROOT):
                    ensure_idle()
                    sudo("systemctl", args.action, SERVICE)
                    if args.action != "stop":
                        direct_probe(state)
            elif args.action == "renew-tls":
                approve(args.confirm, "RENEW")
                with fence(ROOT):
                    ensure_idle()
                    sudo("certbot", "renew", "--cert-name", state["domain"], timeout=300)
                    sudo("nginx", "-t")
                    sudo("systemctl", "reload", "nginx.service")
                    tls_probe(state["domain"])
            elif args.action == "environment":
                envfile = safe(ROOT, ".env")
                require(
                    envfile.is_file()
                    and not envfile.is_symlink()
                    and envfile.stat().st_mode & 0o077 == 0,
                    "Insecure environment file.",
                )
                print(
                    "Private .env exists with restricted permissions; values intentionally omitted."
                )
            elif args.action == "security":
                manage(release, state["domain"], "check", "--deploy", "--fail-level", "ERROR")
                manage(release, state["domain"], "audit_money")
                health_status()
            elif args.action == "legacy-audit":
                require(
                    args.legacy_source
                    and args.legacy_source.is_absolute()
                    and args.legacy_source.is_file()
                    and not args.legacy_source.is_symlink(),
                    "Explicit regular legacy source required.",
                )
                manage(release, state["domain"], "audit_legacy", "--source", args.legacy_source)
            elif args.action == "bootstrap-admin":
                require(args.confirm == "BOOTSTRAP", "Explicit --confirm BOOTSTRAP required.")
                manage(release, state["domain"], "createsuperuser", timeout=300)
            elif args.action == "cleanup":
                approve(args.confirm, "CLEANUP")
                with fence(ROOT):
                    ensure_idle()
                    require(
                        args.commit and args.commit not in {state["active"], state.get("previous")},
                        "Active and rollback releases are protected.",
                    )
                    advanced.verify_active_links(sys.modules[__name__], state)
                    target = verify_release(args.commit)
                    require(
                        target.parent == RELEASES and not target.is_symlink(),
                        "Unsafe cleanup target.",
                    )
                    shutil.rmtree(target)
                    # Root-owned static files are left in place for independent review.
                    print("Inactive source release removed; public static retained.")
            else:
                params = ["finance_ops", args.action]
                if args.id:
                    params += ["--id", args.id]
                if args.confirm:
                    params += ["--confirm", args.confirm]
                if args.action == "logs":
                    params += ["--source", args.source]
                if args.action == "retain":
                    params += ["--keep", str(args.keep)]
                manage(release, state["domain"], *params, timeout=300)
        return 0
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        # Avoid dumping command arguments, configuration, subprocess stderr or private data.
        if isinstance(exc, OperationError):
            print(f"[STOP] {exc}", file=sys.stderr)
        else:
            print(f"[STOP] {type(exc).__name__}; inspect private managed state.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
