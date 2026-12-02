"""Standalone PyInstaller entry point for OpenDrobo Recovery CLI & Stage 4A Mount."""

from beyondraid.recovery.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
