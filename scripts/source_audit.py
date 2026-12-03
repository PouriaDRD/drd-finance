"""Inventory every staged source file; identify review candidates, never print secrets."""

import ast
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECRET_PATTERNS = (
    re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----"),
    re.compile(rb"(?:ghp_|github_pat_|sk_live_)[A-Za-z0-9_]{20,}"),
)
REVIEW_CALLS = {
    "eval",
    "exec",
    "compile",
    "system",
    "popen",
    "subprocess.run",
    "subprocess.Popen",
    "subprocess.check_output",
    "cursor.execute",
    "conn.execute",
    "extractall",
    "mark_safe",
    "format_html",
}
TEXT = {".py", ".md", ".html", ".css", ".js", ".svg", ".txt", ".toml", ".json"}


def main():
    """Audit the archive source, excluding only generated runtime directories."""
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT
    inventory, findings, suspected = [], [], []
    ignored = {"var", ".venv", ".ruff_cache", "__pycache__", ".git", "staticfiles", "media"}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if any(part in ignored for part in rel.parts) or not path.is_file():
            continue
        if path.is_symlink():
            raise RuntimeError("Linked source path rejected.")
        data = path.read_bytes()
        inventory.append(
            {"path": rel.as_posix(), "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
        )
        if path.suffix not in TEXT and not path.name.startswith("."):
            continue
        if any(pattern.search(data) for pattern in SECRET_PATTERNS):
            suspected.append(rel.as_posix())
        if path.suffix in {".js", ".html"}:
            for line, value in enumerate(data.decode("utf-8", errors="replace").splitlines(), 1):
                if re.search(
                    r"\|safe\b|\.innerHTML\b|\beval\s*\(|\bnew Function\b|document\.write\s*\(",
                    value,
                ):
                    findings.append(
                        {"path": rel.as_posix(), "line": line, "call": "review template/DOM sink"}
                    )
        if path.suffix == ".py":
            tree = ast.parse(data, filename=rel.as_posix())
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    name = ast.unparse(node.func)
                    if name in REVIEW_CALLS or name.rsplit(".", 1)[-1] in {
                        "raw",
                        "execute",
                        "executemany",
                        "extractall",
                        "mark_safe",
                    }:
                        findings.append({"path": rel.as_posix(), "line": node.lineno, "call": name})
    print(
        json.dumps(
            {
                "inventory": inventory,
                "review_candidates": findings,
                "suspected_secret_paths": suspected,
            },
            indent=2,
        )
    )
    return int(bool(suspected))


if __name__ == "__main__":
    raise SystemExit(main())
