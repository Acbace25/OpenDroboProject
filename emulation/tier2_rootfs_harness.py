#!/usr/bin/env python3
"""OpenDrobo Emulation Tier 2 — Linux Userland (`rootfs.jffs2`, LE + BE) & `qemu-arm-static` Harness.

Canonical shim synced with `tools/emulation/tier2_rootfs_harness.py` so scripts in
both `emulation/` and `tools/emulation/` expose the identical Little-Endian (5N/5N2/B810n)
AND Big-Endian (MIPS32 BE B1200i) JFFS2 extractor, auditor, and `qemu-arm-static` Docker kit.

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_TOOLS_EMU = _REPO_ROOT / "tools" / "emulation"
if str(_TOOLS_EMU) not in sys.path:
    sys.path.insert(0, str(_TOOLS_EMU))

from tier2_rootfs_harness import (  # noqa: E402, F401
    B1200I_BE_AUDIT_PATHS,
    DEFAULT_AUDIT_PATHS,
    JFFS2_COMPR_NONE,
    JFFS2_COMPR_RTIME,
    JFFS2_COMPR_ZERO,
    JFFS2_COMPR_ZLIB,
    JFFS2_MAGIC,
    JFFS2_NODETYPE_DIRENT,
    JFFS2_NODETYPE_INODE,
    audit_rootfs_jffs2,
    detect_jffs2_endian,
    emit_qemu_arm_static_kit,
    extract_jffs2_files,
    list_jffs2_paths,
    load_lxfs_from_tdf,
    main,
)

if __name__ == "__main__":
    raise SystemExit(main())
