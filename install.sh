#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
skill="$root/skills/charlotka-game-testing"
if [ ! -f "$skill/SKILL.md" ]; then
    version=0.2.0
    stage=$(mktemp -d "${TMPDIR:-/tmp}/charlotka-install.XXXXXX")
    base="https://github.com/joewebkid/charlotka-game-testing/releases/download/v$version/charlotka-game-testing-$version.tar.gz"
    curl --fail --location --proto '=https' --tlsv1.2 "$base" -o "$stage/skill.tar.gz"
    expected=$(curl --fail --location --proto '=https' --tlsv1.2 "$base.sha256")
    printf '%s' "$expected" | grep -Eq '^[a-f0-9]{64}$' || { echo 'Invalid release checksum' >&2; exit 2; }
    if command -v sha256sum >/dev/null 2>&1; then actual=$(sha256sum "$stage/skill.tar.gz" | awk '{print $1}');
    else actual=$(shasum -a 256 "$stage/skill.tar.gz" | awk '{print $1}'); fi
    [ "$actual" = "$expected" ] || { echo 'Skill archive checksum mismatch' >&2; exit 2; }
    tar -tzf "$stage/skill.tar.gz" | awk '$0 !~ /^charlotka-game-testing\// || $0 ~ /(^|\/)\.\.(\/|$)/ { bad=1 } END { exit bad }'
    tar -xzf "$stage/skill.tar.gz" -C "$stage"
    skill="$stage/charlotka-game-testing"
fi
sh "$skill/setup.sh"
cache_dir=${EMUTEST_HOME:-${XDG_DATA_HOME:-"$HOME/.local/share"}/charlotka-test-kit}
exec "$cache_dir/environments/v2-py312/bin/python" "$skill/scripts/install.py" "$@"
