#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x ".venv/bin/python" ]; then
  echo "Please run ./start_detector.sh first to initialize the environment."
  exit 1
fi

(sleep 1 && command -v xdg-open >/dev/null && xdg-open "http://127.0.0.1:8080" >/dev/null 2>&1) &
exec .venv/bin/python scripts/serve_web.py --output-dir reports --port 8080
