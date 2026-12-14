#!/usr/bin/env python3
"""PyInstaller GUI entry point for OpenDrobo Virtual Drobo Emulator (.exe / .app / Linux)."""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_REPO_ROOT), str(_REPO_ROOT / "emulation"), str(_REPO_ROOT / "tools" / "msp430-pmu")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from emulation.virtual_drobo_gui import launch_gui  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(launch_gui())
