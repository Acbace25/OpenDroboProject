#!/usr/bin/env bash
# Double-click this file in macOS Finder to launch OpenDrobo Read-Only Recovery!
# (First time on macOS: right-click -> Open, or run `chmod +x recover_macos.command` in Terminal.)
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
exec bash "$SCRIPT_DIR/recover_macos.sh" "$@"
