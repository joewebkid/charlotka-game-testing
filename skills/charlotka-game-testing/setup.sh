#!/bin/sh
set -eu
skill_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cache_dir=${EMUTEST_HOME:-${XDG_DATA_HOME:-"$HOME/.local/share"}/charlotka-test-kit}
case "$cache_dir" in /|"$HOME"|"") echo 'Use a dedicated EMUTEST_HOME directory.' >&2; exit 2;; esac
os=$(uname -s | tr '[:upper:]' '[:lower:]')
case "$(uname -m)" in x86_64|amd64) arch=x86_64;; aarch64|arm64) arch=arm64;; *) echo 'Unsupported architecture' >&2; exit 2;; esac
row=$(awk -v key="$os-$arch" '$1==key { print $2 " " $3 }' "$skill_dir/references/bootstrap-uv.tsv")
[ -n "$row" ] || { echo 'No pinned bootstrap for this platform.' >&2; exit 2; }
url=${row% *}; expected=${row##* }
uv_dir="$cache_dir/bootstrap/uv-0.14.0"
uv="$uv_dir/uv"
if [ ! -x "$uv" ]; then
    mkdir -p "$cache_dir/staging"
    staging=$(mktemp -d "$cache_dir/staging/uv.XXXXXX")
    curl --fail --location --proto '=https' --tlsv1.2 "$url" -o "$staging/uv.tar.gz"
    if command -v sha256sum >/dev/null 2>&1; then
        actual=$(sha256sum "$staging/uv.tar.gz" | awk '{print $1}')
    else actual=$(shasum -a 256 "$staging/uv.tar.gz" | awk '{print $1}'); fi
    [ "$actual" = "$expected" ] || { echo 'Bootstrap archive checksum mismatch.' >&2; exit 2; }
    tar -xzf "$staging/uv.tar.gz" -C "$staging"
    candidate=$(find "$staging" -type f -name uv)
    [ "$(printf '%s\n' "$candidate" | wc -l | tr -d ' ')" = 1 ] || { echo 'Unexpected bootstrap archive.' >&2; exit 2; }
    mkdir -p "$uv_dir"
    cp "$candidate" "$uv"
    chmod u+x "$uv"
fi
export UV_CACHE_DIR="$cache_dir/cache" UV_PYTHON_INSTALL_DIR="$cache_dir/python" UV_PYTHON_INSTALL_BIN=0
venv="$cache_dir/environments/v2-py312"
[ -x "$venv/bin/python" ] || "$uv" venv --python 3.12 --managed-python "$venv"
exec "$venv/bin/python" "$skill_dir/scripts/bootstrap.py" --uv "$uv" --home "$cache_dir" "$@"
