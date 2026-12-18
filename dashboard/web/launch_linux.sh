#!/usr/bin/env bash
# 1-click Linux launcher for OpenDrobo Web Dashboard v2.0!
# Starts http://127.0.0.1:8085 (or pass --lan for phone/tablet access).
# Works on Ubuntu, Debian, Fedora, Arch, Proxmox, TrueNAS, Unraid, and WSL2.

set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PYTHON_BIN="$(command -v python3 || true)"

if [ -z "$PYTHON_BIN" ]; then
  echo "ERROR: python3 not found! Install python3 via your package manager."
  exit 1
fi

echo "Starting OpenDrobo Web Dashboard v2.0 on http://127.0.0.1:8085 ..."
exec "$PYTHON_BIN" "$SCRIPT_DIR/opendrobo_web.py" "$@"
