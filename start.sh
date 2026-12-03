#!/usr/bin/env bash
# One documented command: install dependencies, build the UI, seed demo data,
# and start the complete application.
set -euo pipefail
cd "$(dirname "$0")"

PYTHON="${PYTHON:-python3}"
HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-3000}"

if ! command -v "$PYTHON" >/dev/null 2>&1; then
  echo "Python 3 is required (>= 3.10)." >&2
  exit 1
fi
if ! command -v npm >/dev/null 2>&1; then
  echo "Node.js + npm are required (Node >= 18)." >&2
  exit 1
fi

if [ ! -d .venv ]; then
  "$PYTHON" -m venv .venv
fi
.venv/bin/python -m pip install -q --disable-pip-version-check -r requirements.txt

npm --prefix web install --no-audit --no-fund --silent
npm --prefix web run build --silent

.venv/bin/python -m app.seed

echo
echo "Certificate Admin Console: http://${HOST}:${PORT}"
echo "Actor header: X-Actor-Email (alice@east.test or bob@west.test)"
echo
exec .venv/bin/python -m uvicorn app.main:app --host "$HOST" --port "$PORT"
