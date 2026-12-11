#!/usr/bin/env bash
# OpenDrobo Stage 4A — macOS Plug-and-Play Read-Only Recovery Launcher
# Works on Apple Silicon (M1/M2/M3/M4) & Intel Macs — ZERO kernel extensions, ZERO macFUSE!
# Mounts recovered Drobo packs (ext4, NTFS, HFS+/HFSX, exFAT) strictly READ-ONLY in macOS Finder
# via macOS's native built-in `mount_webdav -i -o rdonly`.
#
# Usage:
#   bash beyondraid/recovery/launchers/recover_macos.sh
#   bash beyondraid/recovery/launchers/recover_macos.sh --folder ~/DroboDump
#   sudo bash beyondraid/recovery/launchers/recover_macos.sh   (for raw /dev/rdisk* USB/SATA caddy)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
PYTHON_BIN="${PYTHON_BIN:-$(command -v python3 || true)}"

if [ -z "$PYTHON_BIN" ]; then
  echo "ERROR: python3 not found! Install Python 3 from https://www.python.org/downloads/macos/ or via Homebrew (brew install python)."
  exit 1
fi

export PYTHONPATH="$REPO_ROOT:${PYTHONPATH:-}"
WEBDAV_PORT="${WEBDAV_PORT:-8089}"
MOUNT_POINT="${MOUNT_POINT:-}"

# Direct offline --folder shortcut (no sudo needed!)
if [ "${1:-}" = "--folder" ] && [ -n "${2:-}" ]; then
  FOLDER="$2"
  echo "=== OpenDrobo macOS Read-Only Finder Mount (Offline .img Folder) ==="
  echo "  Folder: $FOLDER"
  echo "  Press Ctrl+C when done to cleanly unmount Finder."
  if [ -n "$MOUNT_POINT" ]; then
    exec "$PYTHON_BIN" -m beyondraid.recovery mount --folder "$FOLDER" --mode webdav --webdav-port "$WEBDAV_PORT" --mount-point "$MOUNT_POINT"
  else
    exec "$PYTHON_BIN" -m beyondraid.recovery mount --folder "$FOLDER" --mode webdav --webdav-port "$WEBDAV_PORT"
  fi
fi

echo "================================================================="
echo "  OpenDroboProject — macOS Read-Only Recovery Launcher (Stage 4A)"
echo "================================================================="
echo "  * 100% STRICTLY READ-ONLY — never writes to your Drobo drives!"
echo "  * IMPORTANT: If macOS pops up 'The disk you attached was not"
echo "    readable by this computer', ALWAYS click IGNORE (never Initialize!)"
echo ""
echo "  [1] Mount Plugged-In USB/SATA Caddy Drives in Finder (Read-Only, uses sudo)"
echo "  [2] Mount Existing .img / .dd Backup Folder in Finder (Read-Only, no sudo!)"
echo "  [3] Launch OpenDrobo Desktop Recovery GUI"
echo "  [4] Scan Attached Physical Drives (Read-Only live-scan, uses sudo)"
echo "  [5] Launch OpenDrobo Web Dashboard (5N / 5N2 / B800fs over LAN)"
echo "  [q] Quit"
echo ""
read -r -p "Choose an option [1-5/q]: " CHOICE

case "$CHOICE" in
  1)
    echo ""
    echo "Scanning plugged-in drives & mounting strictly READ-ONLY in macOS Finder..."
    if [ "$(id -u)" -ne 0 ]; then
      exec sudo env PYTHONPATH="$REPO_ROOT" "$PYTHON_BIN" -m beyondraid.recovery mount --live-disks --mode webdav --webdav-port "$WEBDAV_PORT"
    else
      exec "$PYTHON_BIN" -m beyondraid.recovery mount --live-disks --mode webdav --webdav-port "$WEBDAV_PORT"
    fi
    ;;
  2)
    echo ""
    read -r -p "Drag & drop your .img backup folder here (then press Enter): " IMG_DIR
    # Strip surrounding quotes / trailing spaces added by macOS Terminal drag-and-drop
    IMG_DIR="${IMG_DIR%\"}"
    IMG_DIR="${IMG_DIR#\"}"
    IMG_DIR="${IMG_DIR%\'}"
    IMG_DIR="${IMG_DIR#\'}"
    IMG_DIR="$(echo "$IMG_DIR" | sed 's/\\ / /g; s/[[:space:]]*$//')"
    exec "$PYTHON_BIN" -m beyondraid.recovery mount --folder "$IMG_DIR" --mode webdav --webdav-port "$WEBDAV_PORT"
    ;;
  3)
    exec "$PYTHON_BIN" -m beyondraid.recovery gui
    ;;
  4)
    if [ "$(id -u)" -ne 0 ]; then
      exec sudo env PYTHONPATH="$REPO_ROOT" "$PYTHON_BIN" -m beyondraid.recovery live-scan
    else
      exec "$PYTHON_BIN" -m beyondraid.recovery live-scan
    fi
    ;;
  5)
    exec "$PYTHON_BIN" "$REPO_ROOT/dashboard/web/opendrobo_web.py"
    ;;
  q|Q)
    exit 0
    ;;
  *)
    echo "Invalid choice: $CHOICE"
    exit 1
    ;;
esac
