#!/usr/bin/env python3
"""Compatibility shim — canonical implementation lives at `emulation/tier3_unicorn_oracle.py`."""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_REPO_ROOT), str(_REPO_ROOT / "emulation")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from emulation.tier3_unicorn_oracle import *  # noqa: E402, F401, F403
from emulation.tier3_unicorn_oracle import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
