#!/bin/sh
set -eu
skill_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
sh "$skill_dir/setup.sh"
cache_dir=${EMUTEST_HOME:-${XDG_DATA_HOME:-"$HOME/.local/share"}/charlotka-test-kit}
exec "$cache_dir/environments/v2-py312/bin/python" "$skill_dir/scripts/emutest.py" "$@"
