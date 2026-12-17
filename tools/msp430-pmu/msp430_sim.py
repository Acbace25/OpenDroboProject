#!/usr/bin/env python3
"""Compatibility wrapper -> canonical `emulation/msp430_sim.py` (MSP430F2252 & MSP430F2272)."""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from emulation.msp430_sim import *  # noqa: F401,F403,E402
from emulation.msp430_sim import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
