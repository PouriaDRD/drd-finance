#!/usr/bin/env bash
# Bootstrap only from an explicitly approved main release. No OS mutation.
set -Eeuo pipefail
umask 077
[[ $(id -u) != 0 && $(id -un) == pouria ]] || { echo 'Run as pouria, never root.' >&2; exit 1; }
[[ $(hostname -s) == white-raven && "$HOME" == /home/pouria ]] || { echo 'Unexpected host/home.' >&2; exit 1; }
root=/home/pouria/drd-finance
source="$root/source"
[[ ! -L "$root" && ! -L "$source" ]] || { echo 'Linked managed path.' >&2; exit 1; }
command -v python3.13 >/dev/null
mkdir -p "$root" "$HOME/.local/bin"
if [[ ! -e "$source" ]]; then
  git clone --single-branch --branch main https://github.com/PouriaDRD/drd-finance.git "$source"
fi
[[ $(git -C "$source" remote get-url origin) == https://github.com/PouriaDRD/drd-finance.git && $(git -C "$source" branch --show-current) == main && -z $(git -C "$source" status --porcelain) ]] || { echo 'Expected clean main checkout.' >&2; exit 1; }
[[ -f "$source/deploy/manager.py" && ! -L "$source/deploy/manager.py" ]] || { echo 'Approved release manager missing from main.' >&2; exit 1; }
python3.13 - "$source/pyproject.toml" <<'PY'
import re,sys,tomllib
with open(sys.argv[1], 'rb') as f:
    version=tomllib.load(f)['project']['version']
if not re.fullmatch(r'\d+\.\d+\.\d+',version):
    raise SystemExit('Development candidate cannot be bootstrapped.')
PY
# The stable source version alone is not release acceptance. Require the exact
# published tag (annotated or lightweight) and current remote main commit.
version=$(python3.13 -c 'import sys,tomllib; print(tomllib.load(open(sys.argv[1], "rb"))["project"]["version"])' "$source/pyproject.toml")
head=$(git -C "$source" rev-parse HEAD)
remote_main=$(git -C "$source" ls-remote --exit-code origin refs/heads/main)
[[ "$remote_main" == "$head"$'\t'refs/heads/main ]] || { echo 'Source is not current origin/main.' >&2; exit 1; }
tag="refs/tags/v$version"
remote_tag=$(git -C "$source" ls-remote --exit-code origin "$tag" "$tag^{}")
# A peeled annotated tag takes precedence over its tag-object SHA.
release_commit=$(printf '%s\n' "$remote_tag" | awk -v ref="$tag" '$2 == ref {direct=$1} $2 == ref "^{}" {peeled=$1} END {print (peeled ? peeled : direct)}')
[[ "$release_commit" == "$head" ]] || { echo 'Main does not match the published version tag.' >&2; exit 1; }
# Compare the bootstrap being executed to the verified source before writing a launcher.
cmp -s -- "${BASH_SOURCE[0]}" "$source/install.sh" || { echo 'Bootstrap source mismatch.' >&2; exit 1; }
launcher="$HOME/.local/bin/drd-finance-manager"
[[ ! -e "$launcher" && ! -L "$launcher" ]] || { echo 'Manager launcher already exists; preserve it.' >&2; exit 1; }
cat > "$launcher" <<'EOF'
#!/usr/bin/env bash
# DRD Finance managed operator entrypoint.
set -Eeuo pipefail
umask 077
root=/home/pouria/drd-finance
[[ $(id -u) != 0 && $(id -un) == pouria && $(hostname -s) == white-raven ]] || exit 1
runtime=python3.13
if [[ -x "$root/current/.venv/bin/python" ]]; then runtime="$root/current/.venv/bin/python"; fi
exec "$runtime" -B "$root/source/deploy/manager.py" "$@"
EOF
chmod 0700 "$launcher"
echo "Manager installed at $launcher. No deployment performed. Use an explicitly approved main commit and domain."
echo 'Add $HOME/.local/bin to PATH if needed.'
