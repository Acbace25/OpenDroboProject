"""Standalone PyInstaller entry point for OpenDrobo Desktop Recovery GUI."""

import sys

from beyondraid.recovery.gui import launch_gui

if __name__ == "__main__":
    raise SystemExit(launch_gui(sys.argv[1:]))
