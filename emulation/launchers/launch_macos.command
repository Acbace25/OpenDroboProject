#!/usr/bin/env bash
# OpenDrobo Virtual Drobo Emulator — 1-Click macOS Launcher (Apple Silicon & Intel)
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
cd "$REPO_ROOT"

if command -v python3 >/dev/null 2>&1; then
    exec python3 emulation/virtual_drobo_gui.py "$@"
else
    echo "[ERROR] python3 not found. Install Python 3.11+ (python.org or brew install python-tk) or download OpenDrobo-Emulator-GUI-macos-arm64.zip from GitHub Releases."
    read -r -p "Press Enter to exit..."
    exit 1
fi
