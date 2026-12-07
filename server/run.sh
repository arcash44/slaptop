#!/usr/bin/env bash
# Local development server:  ./run.sh (project root)  then open http://localhost:8000
# Auto-reloads when you edit backend, frontend, server, cloud, or data-layer files. Ctrl+C to stop.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VENV="$ROOT/alpaca/.venv"

# Production runs Python 3.15 (cloud/docker/Dockerfile, .python-version): use the newest
# Python found, and say so if it's older (or if alpaca/.venv was made with an older one).
TARGET="3.15"
pick_python() {
  for candidate in python3.15 python3.14 python3.13 python3.12 python3.11 python3.10 python3; do
    if command -v "$candidate" >/dev/null 2>&1; then echo "$candidate"; return; fi
  done
}
if [ ! -x "$VENV/bin/python" ]; then
  PYTHON="$(pick_python)"
  [ -n "$PYTHON" ] || { echo "Python 3 is required ($TARGET recommended: https://www.python.org/downloads/)"; exit 1; }
  echo "Creating Python environment with $PYTHON..."
  "$PYTHON" -m venv "$VENV"
fi
if ! "$VENV/bin/python" -c "import sys; sys.exit(sys.version_info < tuple(map(int, '$TARGET'.split('.'))))"; then
  echo "Note: $("$VENV/bin/python" --version) here; production uses Python $TARGET. It works, but to match"
  if command -v "python$TARGET" >/dev/null 2>&1; then
    echo "      production: Python $TARGET is installed, so run  rm -rf alpaca/.venv  and start again."
  else
    echo "      production: install Python $TARGET (https://www.python.org/downloads/), then"
    echo "      rm -rf alpaca/.venv  and start again."
  fi
fi
# Install/refresh dependencies only when a requirements file changes.
STAMP="$VENV/.slaptop-deps"
REQS=("$ROOT/requirements-dev.txt" "$ROOT/web/requirements.txt" "$ROOT/server/requirements.txt" "$ROOT/alpaca/pyproject.toml")
NEEDS_INSTALL=0
[ -f "$STAMP" ] || NEEDS_INSTALL=1
for f in "${REQS[@]}"; do [ "$f" -nt "$STAMP" ] && NEEDS_INSTALL=1; done
if [ "$NEEDS_INSTALL" = 1 ]; then
  echo "Installing dependencies..."
  "$VENV/bin/pip" install -q -e "$ROOT/alpaca" -r "$ROOT/requirements-dev.txt"
  touch "$STAMP"
fi

PORT="${PORT:-8000}"
echo "slaptop running at http://localhost:$PORT  (Ctrl+C to stop)"
cd "$ROOT"
export PYTHONPATH="$ROOT/web:$ROOT${PYTHONPATH:+:$PYTHONPATH}"
exec "$VENV/bin/uvicorn" server.app:app --host "${HOST:-127.0.0.1}" --port "$PORT" --reload \
  --reload-dir web/backend --reload-dir web/frontend --reload-dir server --reload-dir cloud \
  --reload-dir alpaca/data_stream \
  --reload-include '*.html' --reload-include '*.css' --reload-include '*.js' --reload-include '*.json' --reload-include '*.svg'
