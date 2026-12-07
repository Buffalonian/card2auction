#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ ! -d .venv ]]; then
  echo "Creating .venv…"
  python3 -m venv .venv
fi

# shellcheck disable=SC1091
source .venv/bin/activate

if ! python -c "import card2auction" 2>/dev/null; then
  echo "Installing card2auction (editable)…"
  pip install -e .
fi

if [[ ! -f .env ]]; then
  cp .env.example .env
  echo "Created .env from .env.example — fill eBay keys in Setup."
fi

export PYTHONPATH="${ROOT}/src${PYTHONPATH:+:$PYTHONPATH}"

HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8765}"

echo "card2auction → http://${HOST}:${PORT}"
echo "  inbox:  ${ROOT}/data/inbox"
echo "  setup:  http://${HOST}:${PORT}/setup"
exec python -m card2auction
