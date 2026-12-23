#!/usr/bin/env bash
# Local browser client. Run with bash workbench.sh [--personal] [--open].
set -eu
cd "$(dirname "$0")"
export PYTHONPATH="$PWD/src"
export PATH="$HOME/.local/bin:$PATH"
if [ -x .venv/bin/python ] && .venv/bin/python -c 'import fastapi, uvicorn, python_multipart, learnforge' 2>/dev/null; then
    exec .venv/bin/python -m learnforge.webapp "$@"
fi
if command -v uv >/dev/null 2>&1; then
    exec uv run --inexact --extra web --extra feishu python -m learnforge.webapp "$@"
fi
echo "Install Python 3.11+, git and uv, then run: uv sync --extra web --extra feishu" >&2
exit 1
