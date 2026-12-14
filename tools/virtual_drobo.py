#!/usr/bin/env python3
"""Backwards-compatible shim for `emulation/virtual_drobo.py`."""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from emulation.virtual_drobo import (  # noqa: E402, F401
    MODEL_PROFILES,
    VirtualDroboServer,
    build_drinasd_announce_packet,
    main,
    prepare_virtual_pool,
    resolve_local_ip_for,
)

if __name__ == "__main__":
    raise SystemExit(main())
