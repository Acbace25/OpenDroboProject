#!/usr/bin/env bash
# OpenDrobo Virtual Drobo Emulator — Linux Launcher (GUI with automatic headless CLI fallback)
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
cd "$REPO_ROOT"

if [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] && python3 -c "import tkinter" >/dev/null 2>&1; then
    exec python3 emulation/virtual_drobo_gui.py "$@"
else
    echo "[INFO] Headless environment or python3-tk not installed; launching Virtual Drobo CLI..."
    exec python3 emulation/virtual_drobo.py "$@"
fi
