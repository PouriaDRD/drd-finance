"""Review reachable Git history without printing file contents or potential secrets."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

PRIVATE = re.compile(
    r"(^|/)(\.env(?:$|\.(?!example$))|\.venv|var|media|staticfiles|backups|secrets|logs|\.operations|\.deploy-state|\.github|__pycache__)(/|$)|\.(?:sqlite3?|db)(?:-(?:wal|shm|journal))?$|\.(?:xlsx|xls|xlsm|csv|pem|key|log|zip|whl|pyc|drdbak|drdfull)$",
    re.I,
)
PATTERNS = (
    re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----"),
    re.compile(rb"(?:ghp_|github_pat_|sk_live_)[A-Za-z0-9_]{20,}"),
    re.compile(
        rb"(?i)\b(?:DRD_SECRET_KEY|SMTP_PASSWORD|EMAIL_HOST_PASSWORD|DRD_ADMIN_PASSWORD)[ \t]*=[ \t]*['\"]?(?![ \t]*(?:$|['\"]|replace|change|example|synthetic|django-insecure|\$|\{))[A-Za-z0-9_+/=-]{24,}"
    ),
)
MAX_BLOB = 20 * 1024 * 1024


def audit(repo):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args], timeout=120)

    commits = git("rev-list", "--all").decode().splitlines()
    if not commits or len(commits) > 500:
        raise RuntimeError("History limit; review in dedicated audit.")
    findings, seen, trees = [], set(), set()
    for commit in commits:
        raw_commit = git("cat-file", "commit", commit)
        if any(pattern.search(raw_commit) for pattern in PATTERNS):
            findings.append({"object": commit, "kind": "commit_secret_candidate"})
        tree = git("rev-parse", commit + "^{tree}").decode().strip()
        if tree in trees:
            continue
        trees.add(tree)
        for entry in git("ls-tree", "-r", "-z", "--full-tree", commit).split(b"\0"):
            if not entry:
                continue
            meta, name = entry.split(b"\t", 1)
            mode, kind, oid = meta.decode().split()
            path = name.decode("utf-8")
            if mode not in {"100644", "100755"} or kind != "blob" or PRIVATE.search(path):
                findings.append(
                    {
                        "object": oid,
                        "kind": "private_or_nonregular_path",
                        "path_sha256": hashlib.sha256(name).hexdigest(),
                    }
                )
            if kind != "blob" or oid in seen:
                continue
            seen.add(oid)
            if int(git("cat-file", "-s", oid)) > MAX_BLOB:
                findings.append({"object": oid, "kind": "oversized_unreviewed_blob"})
                continue
            data = git("cat-file", "blob", oid)
            if any(pattern.search(data) for pattern in PATTERNS):
                findings.append({"object": oid, "kind": "blob_secret_candidate"})
    for row in (
        git("for-each-ref", "--format=%(objecttype) %(objectname)", "refs/tags")
        .decode()
        .splitlines()
    ):
        kind, oid = row.split()
        if kind == "tag" and any(
            pattern.search(git("cat-file", "tag", oid)) for pattern in PATTERNS
        ):
            findings.append({"object": oid, "kind": "tag_secret_candidate"})
    return {
        "scope": "all_local_reachable_refs",
        "commits": len(commits),
        "trees": len(trees),
        "unique_blobs": len(seen),
        "findings": findings,
        "status": "REVIEW_REQUIRED" if findings else "PASS",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    args = parser.parse_args()
    result = audit(args.repo.resolve())
    print(json.dumps(result, indent=2))
    return int(bool(result["findings"]))


if __name__ == "__main__":
    raise SystemExit(main())
