#!/usr/bin/env bash
set -eu
cd -- "$(dirname -- "$0")"
if [[ -x .venv/bin/python ]]; then
    exec .venv/bin/python bridge.py
fi
if command -v uv >/dev/null 2>&1; then
    exec uv run --python 3.12 --with-requirements requirements.txt bridge.py
fi
echo "Install uv or follow the Linux setup without uv in README.md." >&2
exit 1
