"""Prepare the existing launcher to load an explicitly approved newer manager.

Run from a separate verified stable-tag checkout, not from the live release.
The handoff changes only the clean source checkout; it does not deploy the site.
"""

from __future__ import annotations

import argparse
import stat
import tomllib
from pathlib import Path

from apps.operations.storage import fence, regular, require
from deploy import advanced, manager
from deploy.render import SHA_RE

LAUNCHER = b"""#!/usr/bin/env bash
# DRD Finance managed operator entrypoint.
set -Eeuo pipefail
umask 077
root=/home/pouria/drd-finance
[[ $(id -u) != 0 && $(id -un) == pouria && $(hostname -s) == white-raven ]] || exit 1
runtime=python3.13
if [[ -x "$root/current/.venv/bin/python" ]]; then runtime="$root/current/.venv/bin/python"; fi
exec "$runtime" -B "$root/source/deploy/manager.py" "$@"
"""


def verify_launcher(path):
    info = path.lstat()
    require(stat.S_IMODE(info.st_mode) == 0o700, "Unexpected launcher mode.")
    require(
        regular(path, 8192) == LAUNCHER,
        "Existing launcher is not the known managed entrypoint; preserve and review.",
    )


def verify_candidate_checkout(commit, root):
    def git(*args):
        return manager.output("git", "-C", root, *args, timeout=120)

    require(SHA_RE.fullmatch(commit), "Explicit full approved commit required.")
    require(
        root.resolve() == Path(git("rev-parse", "--show-toplevel")).resolve(),
        "Expected separate Git checkout.",
    )
    require(
        git("remote", "get-url", "--all", "origin") == manager.REMOTE, "Unexpected checkout origin."
    )
    require(
        git("rev-parse", "HEAD") == commit
        and not git("status", "--porcelain", "--untracked-files=all"),
        "Candidate checkout is not the approved clean commit.",
    )
    version = tomllib.loads(git("show", f"{commit}:pyproject.toml"))["project"]["version"]
    require(version in {"1.0.1", "1.0.2", "1.0.3"}, "Unsupported handoff version.")
    tag = "refs/tags/v" + version
    refs = dict(
        (line.split()[1], line.split()[0])
        for line in git(
            "ls-remote", "--exit-code", "origin", "refs/heads/main", tag, tag + "^{}"
        ).splitlines()
    )
    require(
        refs.get("refs/heads/main") == commit and refs.get(tag + "^{}", refs.get(tag)) == commit,
        "Current main and released tag must match.",
    )


def handoff(commit, confirmation, root):
    require(confirmation == "PREPARE_MANAGER", "Explicit PREPARE_MANAGER confirmation required.")
    require(
        not root.resolve().is_relative_to(manager.ROOT), "Run from a separate verified checkout."
    )
    verify_candidate_checkout(commit, root)
    manager.host_guard()
    with fence(manager.ROOT):
        manager.ensure_idle()
        state = manager.get_state()
        manager.verify_release(state["active"])
        advanced.verify_active_links(manager, state)
        verify_launcher(Path("/home/pouria/.local/bin/drd-finance-manager"))
        manager.approved_source(commit)
        require(
            manager.git("rev-parse", "HEAD") == commit,
            "Prepared source differs from approved commit.",
        )
    print(
        "[PASS] Manager source prepared. No deployment, database, unit, certificate or launcher change."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--confirm", required=True)
    args = parser.parse_args()
    handoff(args.commit, args.confirm, Path(__file__).resolve().parents[1])


if __name__ == "__main__":
    main()
