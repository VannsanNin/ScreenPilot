#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_PYTHON="$APP_DIR/.venv/bin/python"

if [[ -x "$VENV_PYTHON" ]]; then
    exec "$VENV_PYTHON" "$APP_DIR/main.py"
fi

exec python3 "$APP_DIR/main.py"
