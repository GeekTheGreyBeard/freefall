#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $(uname -s) == Linux ]] || { echo "Run this installer on Linux." >&2; exit 1; }
command -v uv >/dev/null || { echo "Install uv to manage Python 3.12." >&2; exit 1; }
if [[ ! -e .venv ]]; then
    uv venv --python 3.12 .venv
fi
.venv/bin/python -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))' || {
    echo "Move the existing .venv aside and rerun to create a Python 3.12 environment." >&2
    exit 1
}
uv pip install --quiet --link-mode copy --python .venv/bin/python -e '.[dev,linux]'
if [[ ${1:-} == --brain ]]; then exit 0; fi
cargo build --release --locked --manifest-path clients/Cargo.toml -p freefall-linux
if [[ -f ui/linux/Makefile ]]; then
    make -C ui/linux
elif [[ -f ui/linux/Cargo.toml ]]; then
    cargo build --release --locked --manifest-path ui/linux/Cargo.toml
elif [[ ! -x ui/linux/freefall-tray ]]; then
    echo "Tray build unavailable in this checkout. Built the brain and client only." >&2
fi
