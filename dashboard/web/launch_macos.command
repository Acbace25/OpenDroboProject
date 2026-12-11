#!/usr/bin/env bash
# Double-click this file in macOS Finder to launch OpenDrobo Web Dashboard v2.0!
# Opens http://127.0.0.1:8085 in your default macOS browser automatically.
# (First time on macOS: right-click -> Open, or run `chmod +x launch_macos.command` in Terminal.)

set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PYTHON_BIN="$(command -v python3 || true)"

if [ -z "$PYTHON_BIN" ]; then
  echo "ERROR: python3 not found! Install Python 3 from https://www.python.org/downloads/macos/ or via Homebrew."
  read -r -p "Press Enter to close..."
  exit 1
fi

echo "Starting OpenDrobo Web Dashboard v2.0 on http://127.0.0.1:8085 ..."
exec "$PYTHON_BIN" "$SCRIPT_DIR/opendrobo_web.py" "$@"
