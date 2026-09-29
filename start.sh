#!/usr/bin/env bash
# Start the Text-to-Audio Studio server on http://127.0.0.1:8000
set -euo pipefail

cd "$(dirname "$0")"

PORT="${TTS_PORT:-8000}"

# Stop any already-running instance on this port
if pgrep -f "uvicorn backend.app.main:app" >/dev/null 2>&1; then
  echo "A Text-to-Audio server is already running. Stopping it first..."
  pkill -f "uvicorn backend.app.main:app" || true
  sleep 1
fi

echo "Starting Text-to-Audio Studio on http://127.0.0.1:${PORT}"
echo "Press Ctrl+C to stop."
mkdir -p data/output
exec .venv/bin/uvicorn backend.app.main:app --host 127.0.0.1 --port "${PORT}"