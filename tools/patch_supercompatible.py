#!/usr/bin/env python3
"""OpenDrobo "SuperCompatible" Cross-Chassis Disk-Pack `.tdf` Patcher.

Applies two surgical, 100% position-independent ARM32 patches inside `runesa.vxe`
for known-good stock (or Immortal-PMU-patched!) Drobo `.tdf` firmware releases:

  1. `DiskPackManager::understandLayout()` — Patches the final fallback
     `movne r7, #0` (`0x13A07000`) -> `mov r7, #1` (`0xE3A07001`), allowing
     the Drobo to accept BeyondRAID disk packs from OTHER Drobo models
     (e.g. 5N <-> 5N2, 5D <-> Mini/5D3/5C/Gen3/8D, and cross-class 5N <-> 5D).
  2. `DiskPackManager::diskPackLoadStatus()` (`--preserve-dis`, DEFAULT ON!) —
     Patches the conditional `beq` (`0x0A......`) -> unconditional `b` (`0xEA......`)
     that guards `updating pack layout from ...` / `updateDis()`, so moving a
     foreign disk pack into a SuperCompatible chassis NEVER overwrites its on-disk
     `DIS` layout version! (Pass `--allow-migrate` ONLY if you explicitly want the
     chassis to permanently rewrite the foreign pack's `DIS` layout.)

SAFETY & COMPATIBILITY NOTES:
  - Both patches are 100% position-independent (ZERO literal pools, ZERO absolute
    addresses, ZERO VxWorks RTP `0xCF101000` relocation hazards!).
  - Stacks cleanly on top of our live-verified Immortal PMU (`v123`) `.tdf`s
    (Immortal PMU patches `vxWorks`; SuperCompatible patches `runesa.vxe`).
  - Permanently blocks pulled/bad Drobo `4.3.0` & `4.3.1` firmware!
  - ALWAYS test on non-critical drives / cloned backups first, and use Drobo
    Dashboard Read-Only mode (`Ctrl+Alt+Shift+R`) when reading a foreign pack!

Supported Targets (Byte-Verified Against Official `.tdf` Releases):
  - Drobo 5N  (`4.2.1`): segment `RTPI` (`0x09042C`, `0x08C650`)
  - Drobo 5N2 (`4.2.2`): segment `RTPI` (`0x09048C`, `0x08C698`)
  - Drobo 5D  (`4.2.3`): segment `VXIM` (`0x399150`, `0x3A2674` inside embedded ROMFS `runesa.vxe`)
"""

from __future__ import annotations

import argparse
import hashlib
import struct
import sys
from dataclasses import dataclass
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import tdf_pack  # noqa: E402
import tdf_unpack  # noqa: E402

MOVNE_R7_0 = 0x13A07000
MOV_R7_1 = 0xE3A07001

BLOCKED_VERSION_MARKERS = (
    b"4.3.0-8.124",
    b"4.3.1-8.125",
    b"4.3.0-13.47",
    b"4.3.1-13.48",
    b"4.3.0",
    b"4.3.1",
)


@dataclass(frozen=True)
class SuperCompatTarget:
    name: str
    model_prefix: str
    segment_tag: str
    understand_off: int
    understand_orig: int
    preserve_dis_off: int
    preserve_dis_orig: int
    preserve_dis_patched: int


TARGETS: tuple[SuperCompatTarget, ...] = (
    SuperCompatTarget(
        name="Drobo 5N 4.2.1",
        model_prefix="5N",
        segment_tag="RTPI",
        understand_off=0x09042C,
        understand_orig=MOVNE_R7_0,
        preserve_dis_off=0x08C650,
        preserve_dis_orig=0x0A0000D1,
        preserve_dis_patched=0xEA0000D1,
    ),
    SuperCompatTarget(
        name="Drobo 5N2 4.2.2",
        model_prefix="5N2",
        segment_tag="RTPI",
        understand_off=0x09048C,
        understand_orig=MOVNE_R7_0,
        preserve_dis_off=0x08C698,
        preserve_dis_orig=0x0A0000D1,
        preserve_dis_patched=0xEA0000D1,
    ),
    SuperCompatTarget(
        name="Drobo 5D 4.2.3",
        model_prefix="5D",
        segment_tag="VXIM",
        understand_off=0x399150,
        understand_orig=MOVNE_R7_0,
        preserve_dis_off=0x3A2674,
        preserve_dis_orig=0x0A0000D2,
        preserve_dis_patched=0xEA0000D2,
    ),
)


def _reject_pulled_firmware(tdf_path: Path, header_bytes: bytes) -> None:
    name_l = tdf_path.name.lower()
    if "4-3-0" in name_l or "4-3-1" in name_l or "4.3.0" in name_l or "4.3.1" in name_l:
        raise ValueError(
            f"Refusing to patch pulled/bad 4.3.x firmware ({tdf_path.name}). "
            "Use known-good 5N 4.2.1, 5N2 4.2.2, or 5D 4.2.3!"
        )
    for marker in (b"4.3.0", b"4.3.1", b"4-3-0", b"4-3-1"):
        if marker in header_bytes:
            raise ValueError(
                f"Refusing to patch pulled/bad 4.3.x firmware header ({marker.decode()}). "
                "Use known-good 5N 4.2.1, 5N2 4.2.2, or 5D 4.2.3!"
            )


def detect_target(tdf_data: bytes) -> tuple[SuperCompatTarget, int, bytes]:
    """Identify the exact supported target & segment payload inside a `.tdf`."""
    hdr = tdf_unpack.parse_tdf_header(tdf_data)
    seg_by_tag: dict[str, bytes] = {}
    for seg in hdr.segments:
        abs_off = 556 + seg.rel_offset
        seg_by_tag[seg.tag] = tdf_data[abs_off : abs_off + seg.size]

    for target in TARGETS:
        blob = seg_by_tag.get(target.segment_tag)
        if blob is None:
            continue
        if len(blob) <= max(target.understand_off, target.preserve_dis_off) + 8:
            continue
        w_u, w_u_next = struct.unpack_from("<II", blob, target.understand_off)
        w_p = struct.unpack_from("<I", blob, target.preserve_dis_off)[0]
        if w_u == target.understand_orig and w_u_next == 0x03A07001 and w_p == target.preserve_dis_orig:
            return target, len(blob), blob

    raise ValueError(
        "Could not match a verified SuperCompatible target (expected stock or Immortal-PMU "
        "Drobo 5N 4.2.1, Drobo 5N2 4.2.2, or Drobo 5D 4.2.3 with unpatched understandLayout/diskPackLoadStatus)."
    )


def patch_supercompatible_tdf(
    input_tdf: Path,
    output_tdf: Path,
    *,
    preserve_dis: bool = True,
) -> dict[str, object]:
    """Patch `input_tdf` -> `output_tdf` with SuperCompatible universal disk-pack support."""
    tdf_bytes = input_tdf.read_bytes()
    _reject_pulled_firmware(input_tdf, tdf_bytes[:556])

    target, _seg_len, _seg_blob = detect_target(tdf_bytes)
    hdr, segs = tdf_pack.parse_tdf(tdf_bytes)
    payload = tdf_bytes[tdf_pack.TDIH_HEADER_SIZE :]

    rebuilt_segs: list[tuple[str, bytes, int, int]] = []
    patched_once = False
    for tag, rel_off, size, flags, seg_bt, _crc in segs:
        seg_data = payload[rel_off : rel_off + size]
        if tag == target.segment_tag and not patched_once:
            patched_seg = bytearray(seg_data)
            # Patch 1: DiskPackManager::understandLayout() -> mov r7, #1
            struct.pack_into("<I", patched_seg, target.understand_off, MOV_R7_1)
            # Patch 2 (default ON): DiskPackManager::diskPackLoadStatus() -> skip DIS layout overwrite
            if preserve_dis:
                struct.pack_into("<I", patched_seg, target.preserve_dis_off, target.preserve_dis_patched)
            rebuilt_segs.append((tag, bytes(patched_seg), flags, seg_bt))
            patched_once = True
        else:
            rebuilt_segs.append((tag, seg_data, flags, seg_bt))

    if not patched_once:
        raise ValueError(f"Expected segment {target.segment_tag!r} missing in {input_tdf}")

    out_bytes = tdf_pack.rebuild_tdf(hdr, rebuilt_segs)
    ok, vlines = tdf_pack.verify_tdf_bytes(out_bytes)
    if not ok:
        raise RuntimeError("Generated SuperCompatible .tdf failed tdf_pack.verify_tdf_bytes():\n" + "\n".join(vlines))

    output_tdf.parent.mkdir(parents=True, exist_ok=True)
    output_tdf.write_bytes(out_bytes)

    return {
        "target": target.name,
        "segment": target.segment_tag,
        "understand_off": target.understand_off,
        "preserve_dis": preserve_dis,
        "preserve_dis_off": target.preserve_dis_off if preserve_dis else None,
        "output_size": len(out_bytes),
        "sha256": hashlib.sha256(out_bytes).hexdigest(),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description='Build an OpenDrobo "SuperCompatible" cross-model disk-pack `.tdf` firmware.'
    )
    ap.add_argument("--input", "-i", required=True, type=Path, help="Input stock or Immortal-PMU .tdf (5N 4.2.1, 5N2 4.2.2, or 5D 4.2.3)")
    ap.add_argument("--output", "-o", required=True, type=Path, help="Output SuperCompatible .tdf path")
    ap.add_argument(
        "--allow-migrate",
        action="store_true",
        help="Allow Drobo to permanently rewrite a foreign pack's DIS layout to this chassis's native layout (default: preserve DIS untouched!).",
    )
    args = ap.parse_args(argv)

    info = patch_supercompatible_tdf(
        args.input,
        args.output,
        preserve_dis=not args.allow_migrate,
    )
    print(f"[OK] Built OpenDrobo SuperCompatible .tdf -> {args.output}")
    print(f"  Target            : {info['target']} (segment {info['segment']})")
    print(f"  understandLayout  : +0x{info['understand_off']:06X} (movne r7, #0 -> mov r7, #1)")
    if info["preserve_dis"]:
        print(f"  preserve-DIS mode : ENABLED  (+0x{info['preserve_dis_off']:06X} beq -> b; foreign DIS layout NEVER overwritten)")
    else:
        print("  preserve-DIS mode : DISABLED (--allow-migrate: foreign packs will migrate DIS layout!)")
    print(f"  Output size       : {info['output_size']:,} B")
    print(f"  SHA-256           : {info['sha256']}")
    print("  tdf_pack verify   : PASS (all segment, payload, header CRCs & signature OK)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
