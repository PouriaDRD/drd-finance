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
