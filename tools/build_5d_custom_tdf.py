#!/usr/bin/env python3
"""OpenDrobo Drobo 5D (`FW 4.2.3`) Custom Firmware Patcher (`SYSOP 0x0A` + Opt-In Offline `tODShow`).

Provides position-independent, ZERO-relocation-hazard ARM32 patches verified directly against
unstripped Drobo 5D `4.2.3` `runesa.vxe` (`.symtab` + `.rela.text`):

  1. **1-Byte `SYSOP 0x0A` (`RunEsaCommand`) Unlock** (`--sysop`, default ON):
     Patches `runesa.vxe + 0x139A90` (`VXIM + 0x43CD08`): `0x1A00000E` (`BNE +0x40`) ->
     `0xEA00000E` (`B +0x40`). **LIVE-VERIFIED ON REAL 5D SILICON (`2026-12-27`)!**
     Unlocks live USB 3.0 / Thunderbolt VxWorks console (all 276 commands: `help`, `ledman`,
     `SmartStatus`), live MSP430 PMU & 18650 battery telemetry (`showBattState`,
     `showPMUTemps`), and Hardware Read-Only mode (`readonly 1/0`) while leaving stock 5D
     front-panel LED behavior 100% untouched!
  2. **100% PC-Relative Native ARM32 Boot Cylon (`tODShow`)** (`--experimental-led-show`,
     default **OFF — parked for offline R&D**):
     - Placed inside `0x003BF8C0..0x003BF9BF` (`256 B`), the largest **ZERO-`.rela.text`**
       window inside dead unit-test function
       `BFCPack<BFCUnitTestParams>::CreateAndLoadBFCs` (`0x003BEFB8`, size `0x1FFC`).
     - Live 5D hardware testing (`2026-12-27`) proved `tODShow` boots cleanly with zero
       crashes and starts while the disk pack loads, **but** (a) only sweeps the 5 vertical
       bay LEDs red rather than a 5N-style blue-bar + bay Cylon, and (b) leaves bay LEDs
       yellow instead of handing status back via `SystemPolicy::SetLEDState()`.
     - Parked as an opt-in offline research flag until full blue-bar + clean status handback
       is completed and bench-verified offline!
  3. **Composable Stacking:** Stacks cleanly on top of our live-proven
     `5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE` `.tdf` (never touches `MSP430F2252` PMU
     S-Records or `SuperCompatible` offsets `0x399150`/`0x3A2674`).

SAFETY NOTICE:
  - Always apply on top of **Immortal PMU (`v124`)** and keep a verified eUSB DOM backup.

Usage:
  # Clean shipping +EXTRAS build (SYSOP 0x0A console/PMU/readonly ONLY — stock LEDs preserved):
  python tools/build_5d_custom_tdf.py --base 5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE.tdf --out 5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf
  python tools/build_5d_custom_tdf.py --verify 5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf

  # Offline R&D build WITH experimental tODShow boot animation:
  python tools/build_5d_custom_tdf.py --base 5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE.tdf --out 5D-LAB-TODSHOW.tdf --experimental-led-show
  python tools/build_5d_custom_tdf.py --verify 5D-LAB-TODSHOW.tdf --expect-led-show

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import argparse
import hashlib
import io
import struct
import sys
import zipfile
from pathlib import Path

_TOOLS_DIR = Path(__file__).resolve().parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

import tdf_pack  # noqa: E402

# Verified byte-exact offsets inside Drobo 5D 4.2.3 VXIM -> embedded /romfs/runesa.vxe
RUNESA_VXIM_OFF = 0x303278
RELA_TEXT_OFF = 0x809E20
RELA_TEXT_SIZE = 0x2FEECC

SYSOP_VA = 0x00139A90
SYSOP_ORIG = 0x1A00000E  # BNE +0x40
SYSOP_PATCH = 0xEA00000E  # B +0x40

LEDMAN_INIT_RET_VA = 0x004F1F94
LEDMAN_INIT_RET_ORIG = 0xE99DA870  # LDMDB fp, {r4,r5,r6,fp,sp,pc}

LEDMAN_SET_SLOT_LED_VA = 0x004F1D08  # _ZN6LEDMan10SetSlotLedEhhh(this, slot, color, blink)
TASK_SPAWN_VA = 0x005F0C7C           # taskSpawn(name, prio, opts, stack, entry, a1..a10)
TASK_DELAY_VA = 0x005F45D4           # taskDelay(ticks)

# Largest ZERO-.rela.text window inside dead BFCPack<BFCUnitTestParams>::CreateAndLoadBFCs
CAVE_VA = 0x003BF8C0
CAVE_SIZE = 256  # 0x003BF8C0..0x003BF9BF (verified 0 .rela.text hits!)


def encode_arm_b(src_va: int, dst_va: int, *, link: bool = False) -> int:
    """Encode ARM32 unconditional `B` or `BL` (`(dst - (src + 8)) >> 2`)."""
    delta = dst_va - (src_va + 8)
    if delta & 3:
        raise ValueError(f"Unaligned ARM branch target 0x{dst_va:x} from 0x{src_va:x}")
    imm24 = (delta >> 2)
    if not (-0x800000 <= imm24 <= 0x7FFFFF):
        raise ValueError(f"ARM branch out of +/-32 MiB range: 0x{src_va:x} -> 0x{dst_va:x}")
    op = 0xEB000000 if link else 0xEA000000
    return op | (imm24 & 0x00FFFFFF)


def encode_arm_adr(rd: int, src_va: int, target_va: int) -> int:
    """Encode 100% PC-relative ARM32 `ADD rd, pc, #imm` or `SUB rd, pc, #imm`."""
    diff = target_va - (src_va + 8)
    if diff >= 0:
        op = 0xE28F0000  # ADD rd, pc, #imm
        val = diff
    else:
        op = 0xE24F0000  # SUB rd, pc, #imm
        val = -diff
    # Encode val as 8-bit immediate with even right-rotation
    for rot in range(0, 32, 2):
        # val == imm8 ROR rot  <=>  imm8 == val ROL rot
        imm8 = ((val << rot) | (val >> (32 - rot))) & 0xFFFFFFFF if rot else val
        if imm8 <= 0xFF:
            return op | ((rd & 0xF) << 12) | ((rot // 2) << 8) | imm8
    raise ValueError(f"Offset {diff} cannot be encoded as ARM rotated immediate")


def assemble_5d_pc_relative_todshow(
    cave_va: int = CAVE_VA,
    *,
    passes: int = 80,
    delay_ticks: int = 8,
) -> tuple[bytes, dict[str, int]]:
    """Assemble 100% PC-relative ARM32 trampoline + `tODShow` 5-bay Boot Cylon payload.

    Returns `(payload_bytes, layout_map)` where `len(payload_bytes) <= CAVE_SIZE` (256 B)
    and EVERY reference is PC-relative (ZERO absolute addresses, ZERO literal pool pointers!).
    """
    # Fixed offsets inside the 256-byte ZERO-relocation cave:
    #   +0x00..+0x4F (80 B):  trampoline (entered from LEDMan::Initialize() @ 0x4F1F94)
    #   +0x50..+0xEF (160 B): tODShow_worker(LEDMan *ledman)
    #   +0xF0..+0xFF (16 B):  "tODShow\0" + 8-byte Cylon sweep table [0,1,2,3,4,3,2,1]
    tramp_va = cave_va
    worker_va = cave_va + 0x50
    str_va = cave_va + 0xF0
    seq_va = cave_va + 0xF8

    # --- 1. Trampoline @ cave_va (+0x00) ---
    # Verified directly from Drobo 5D 4.2.3 runesa.vxe disassembly of LEDMan::Initialize() (0x4F1EC8):
    #   0x4F1ED8: mov r4, r1   -> r4 = LEDMan* (`this`)!
    #   0x4F1EE0: mov r5, r0   -> r5 = C++ hidden `sret` (`ErrorCode*` on caller's stack)!
    #   0x4F1F90: mov r0, r5   -> r0 = `sret` return pointer (NOT LEDMan*!)
    #   0x4F1F94: ldmib sp, {r4, r5, r6, fp, sp, pc}
    # On entry: r4 = LEDMan* (`this`), r0 = sret (`ErrorCode*`) — preserve r0 for caller, pass r4 as arg1!
    # Calls: taskSpawn("tODShow", prio=100, opts=0, stack=8192, entry=worker,
    #                  arg1=ledman (r4), arg2..arg10=0)
    # ARM EABI passes args 1..4 in r0..r3, args 5..15 on stack [sp+0 .. sp+40] (11 words = 44 B;
    # keep 8-byte stack alignment with 52 B + 28 B saved = 80 B!).
    tramp: list[int] = []

    def emit_t(word: int) -> None:
        tramp.append(word)

    def cur_t() -> int:
        return tramp_va + len(tramp) * 4

    emit_t(0xE92D403F)  # STMFD sp!, {r0-r5, lr}       (preserve r0=sret, r4=LEDMan*, r5, lr; 7 words)
    emit_t(0xE24DD034)  # SUB   sp, sp, #52            (44 B for stack args + 8 B pad = 8B aligned!)
    emit_t(0xE1A05004)  # MOV   r5, r4                 (r5 = LEDMan* `this` from r4 — NOT r0/sret!)
    emit_t(0xE3A04000)  # MOV   r4, #0                 (r4 = 0 for args 2..10)
    emit_t(encode_arm_adr(0, cur_t(), worker_va))      # ADR r0, tODShow_worker (PC-relative!)
    emit_t(0xE58D0000)  # STR   r0, [sp, #0]           (stack arg5  = entry = worker_va + reloc!)
    emit_t(0xE58D5004)  # STR   r5, [sp, #4]           (stack arg6  = arg1 = LEDMan*)
    # Zero stack args 7..15 (arg2..arg10 -> [sp+8 .. sp+40], compact 5-insn loop):
    emit_t(0xE28D1008)  # ADD   r1, sp, #8
    emit_t(0xE28D202C)  # ADD   r2, sp, #44
    zloop_va = cur_t()
    emit_t(0xE4814004)  # STR   r4, [r1], #4           (post-indexed zero store)
    emit_t(0xE1510002)  # CMP   r1, r2
    emit_t(0xBA000000 | (((zloop_va - (cur_t() + 8)) >> 2) & 0xFFFFFF))  # BLT .zloop
    emit_t(encode_arm_adr(0, cur_t(), str_va))         # ADR r0, "tODShow" (PC-relative!)
    emit_t(0xE3A01064)  # MOV   r1, #100               (priority = 100)
    emit_t(0xE3A02000)  # MOV   r2, #0                 (options = 0)
    emit_t(0xE3A03A02)  # MOV   r3, #0x2000            (stackSize = 8192)
    emit_t(encode_arm_b(cur_t(), TASK_SPAWN_VA, link=True))  # BL taskSpawn (PC-relative!)
    emit_t(0xE28DD034)  # ADD   sp, sp, #52
    emit_t(0xE8BD403F)  # LDMFD sp!, {r0-r5, lr}       (restores r0=sret, r4=LEDMan*, sp!)
    emit_t(LEDMAN_INIT_RET_ORIG)  # LDMIB sp, {r4,r5,r6,fp,sp,pc} (original LEDMan::Initialize return!)

    assert len(tramp) * 4 <= (worker_va - tramp_va), f"Trampoline overflow: {len(tramp)*4} B"

    # --- 2. tODShow_worker(LEDMan *ledman) @ worker_va (+0x60) ---
    # r0 = LEDMan* (passed via taskSpawn arg1!).
    # Registers:
    #   r4 = LEDMan* (this)
    #   r5 = pass counter (0 .. passes-1)
    #   r6 = seq pointer (PC-relative ADR to [0,1,2,3,4,3,2,1])
    #   r7 = step index (0..7)
    #   r8 = previous slot (or 0xFF initially)
    wrk: list[int] = []

    def emit_w(word: int) -> None:
        wrk.append(word)

    def cur_w() -> int:
        return worker_va + len(wrk) * 4

    emit_w(0xE92D41F0)  # STMFD sp!, {r4-r8, lr}
    emit_w(0xE3500000)  # CMP   r0, #0                 (null safety check on LEDMan*)
    beq_exit_idx = len(wrk)
    emit_w(0x0A000000)  # BEQ   .exit                  (patched below)
    emit_w(0xE5901004)  # LDR   r1, [r0, #4]           (verify LEDMan->sem != NULL before SetSlotLed!)
    emit_w(0xE3510000)  # CMP   r1, #0
    beq_exit_sem_idx = len(wrk)
    emit_w(0x0A000000)  # BEQ   .exit                  (patched below)
    emit_w(0xE1A04000)  # MOV   r4, r0                 (r4 = LEDMan*)
    emit_w(encode_arm_adr(6, cur_w(), seq_va))         # ADR r6, cylon_seq (PC-relative!)
    emit_w(0xE3A05000 | (passes & 0xFF))               # MOV r5, #passes
    emit_w(0xE3A080FF)  # MOV   r8, #0xFF              (prev_slot = none)

    outer_loop_va = cur_w()
    emit_w(0xE3A07000)  # MOV   r7, #0                 (step = 0)

    inner_loop_va = cur_w()
    # If prev_slot != 0xFF: LEDMan::SetSlotLed(r4, r8, color=0 (OFF), blink=0)
    emit_w(0xE35800FF)  # CMP   r8, #0xFF
    beq_skip_off_idx = len(wrk)
    emit_w(0x0A000000)  # BEQ   .skip_off
    emit_w(0xE1A00004)  # MOV   r0, r4
    emit_w(0xE1A01008)  # MOV   r1, r8
    emit_w(0xE3A02000)  # MOV   r2, #0                 (OFF)
    emit_w(0xE3A03000)  # MOV   r3, #0
    emit_w(encode_arm_b(cur_w(), LEDMAN_SET_SLOT_LED_VA, link=True))

    skip_off_va = cur_w()
    wrk[beq_skip_off_idx] = 0x0A000000 | (((skip_off_va - (worker_va + beq_skip_off_idx * 4 + 8)) >> 2) & 0xFFFFFF)

    # Load active slot = seq[r7], turn ON bay LED (live-verified enum: 0=OFF, 1=RED, 2=GREEN, 3=YELLOW), remember in r8
    emit_w(0xE7D68007)  # LDRB  r8, [r6, r7]           (r8 = seq[step])
    emit_w(0xE1A00004)  # MOV   r0, r4
    emit_w(0xE1A01008)  # MOV   r1, r8
    emit_w(0xE3A02001)  # MOV   r2, #1                 (RED ON — verified live on 5D 2026-12-27!)
    emit_w(0xE3A03000)  # MOV   r3, #0
    emit_w(encode_arm_b(cur_w(), LEDMAN_SET_SLOT_LED_VA, link=True))

    # taskDelay(delay_ticks)
    emit_w(0xE3A00000 | (delay_ticks & 0xFF))          # MOV r0, #delay_ticks
    emit_w(encode_arm_b(cur_w(), TASK_DELAY_VA, link=True))

    # step++ ; if step < 8 -> inner_loop
    emit_w(0xE2877001)  # ADD   r7, r7, #1
    emit_w(0xE3570008)  # CMP   r7, #8
    emit_w(0xBA000000 | (((inner_loop_va - (cur_w() + 8)) >> 2) & 0xFFFFFF))  # BLT inner_loop

    # passes-- ; if passes > 0 -> outer_loop
    emit_w(0xE2555001)  # SUBS  r5, r5, #1
    emit_w(0x1A000000 | (((outer_loop_va - (cur_w() + 8)) >> 2) & 0xFFFFFF))  # BNE outer_loop

    # Clean up final lit slot before exiting
    emit_w(0xE35800FF)  # CMP   r8, #0xFF
    beq_exit2_idx = len(wrk)
    emit_w(0x0A000000)  # BEQ   .exit
    emit_w(0xE1A00004)  # MOV   r0, r4
    emit_w(0xE1A01008)  # MOV   r1, r8
    emit_w(0xE3A02000)  # MOV   r2, #0
    emit_w(0xE3A03000)  # MOV   r3, #0
    emit_w(encode_arm_b(cur_w(), LEDMAN_SET_SLOT_LED_VA, link=True))

    exit_va = cur_w()
    wrk[beq_exit_idx] = 0x0A000000 | (((exit_va - (worker_va + beq_exit_idx * 4 + 8)) >> 2) & 0xFFFFFF)
    wrk[beq_exit_sem_idx] = 0x0A000000 | (((exit_va - (worker_va + beq_exit_sem_idx * 4 + 8)) >> 2) & 0xFFFFFF)
    wrk[beq_exit2_idx] = 0x0A000000 | (((exit_va - (worker_va + beq_exit2_idx * 4 + 8)) >> 2) & 0xFFFFFF)
    emit_w(0xE8BD81F0)  # LDMFD sp!, {r4-r8, pc}

    assert len(wrk) * 4 <= (str_va - worker_va), f"Worker overflow: {len(wrk)*4} B > {str_va - worker_va} B"

    # Assemble 256-byte cave image (NOP-padded between regions)
    buf = bytearray(b"\x00\xf0\x20\xe3" * (CAVE_SIZE // 4))  # ARM NOPs
    for idx, w in enumerate(tramp):
        struct.pack_into("<I", buf, idx * 4, w)
    for idx, w in enumerate(wrk):
        struct.pack_into("<I", buf, (worker_va - cave_va) + idx * 4, w)
    buf[str_va - cave_va : str_va - cave_va + 8] = b"tODShow\x00"
    buf[seq_va - cave_va : seq_va - cave_va + 8] = bytes([0, 1, 2, 3, 4, 3, 2, 1])

    return bytes(buf), {
        "cave_va": cave_va,
        "trampoline_va": tramp_va,
        "trampoline_bytes": len(tramp) * 4,
        "worker_va": worker_va,
        "worker_bytes": len(wrk) * 4,
        "str_va": str_va,
        "seq_va": seq_va,
        "total_bytes": CAVE_SIZE,
    }


def load_base_5d_tdf(path: Path) -> bytes:
    raw = path.read_bytes()
    if raw[:4] == b"PK\x03\x04":
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            for info in zf.infolist():
                if info.filename.lower().endswith(".tdf"):
                    return zf.read(info.filename)
        raise ValueError(f"No .tdf inside {path}")
    return raw


def audit_zero_relocations(vxim: bytes, start_va: int, end_va: int, extra_vas: tuple[int, ...]) -> int:
    """Assert ZERO `.rela.text` entries overlap `[start_va, end_va)` or any hook site."""
    rela_base = RUNESA_VXIM_OFF + RELA_TEXT_OFF
    hits = 0
    for i in range(0, RELA_TEXT_SIZE, 12):
        r_off = struct.unpack_from("<I", vxim, rela_base + i)[0]
        if (start_va <= r_off < end_va) or (r_off in extra_vas):
            hits += 1
    return hits


def patch_5d_tdf(
    base_path: Path,
    out_path: Path,
    *,
    enable_sysop: bool = True,
    enable_led_show: bool = False,
    passes: int = 80,
) -> dict[str, object]:
    """Patch Drobo 5D 4.2.3 `.tdf` with `SYSOP 0x0A` unlock and (opt-in offline R&D) `tODShow`."""
    raw = load_base_5d_tdf(base_path)
    ok_in, _ = tdf_pack.verify_tdf_bytes(raw)
    if not ok_in:
        raise ValueError("Base Drobo 5D 4.2.3 .tdf failed TDIH verification")

    hdr, segs = tdf_pack.parse_tdf(raw)
    if len(segs) != 1 or segs[0][0] != "VXIM":
        raise ValueError(f"Expected single VXIM segment for Drobo 5D, got {[s[0] for s in segs]}")

    vxim = bytearray(raw[tdf_pack.TDIH_HEADER_SIZE :])
    if vxim[RUNESA_VXIM_OFF : RUNESA_VXIM_OFF + 4] != b"\x7fELF":
        raise ValueError("Could not locate embedded runesa.vxe ELF at VXIM+0x303278")

    # Safety Gate: verify ZERO .rela.text conflicts across cave + hooks!
    rela_conflicts = audit_zero_relocations(
        bytes(vxim), CAVE_VA, CAVE_VA + CAVE_SIZE, (SYSOP_VA, LEDMAN_INIT_RET_VA)
    )
    if rela_conflicts != 0:
        raise RuntimeError(f"Found {rela_conflicts} .rela.text conflicts — aborting!")

    applied: list[str] = []

    if enable_sysop:
        off = RUNESA_VXIM_OFF + SYSOP_VA
        cur = struct.unpack_from("<I", vxim, off)[0]
        if cur not in (SYSOP_ORIG, SYSOP_PATCH):
            raise ValueError(f"Unexpected word at SYSOP 0x0A (0x{SYSOP_VA:x}): 0x{cur:08x}")
        struct.pack_into("<I", vxim, off, SYSOP_PATCH)
        applied.append("SYSOP_0x0A_UNLOCK")

    layout: dict[str, int] = {}
    if enable_led_show:
        hook_off = RUNESA_VXIM_OFF + LEDMAN_INIT_RET_VA
        cur_hook = struct.unpack_from("<I", vxim, hook_off)[0]
        branch_word = encode_arm_b(LEDMAN_INIT_RET_VA, CAVE_VA, link=False)
        if cur_hook not in (LEDMAN_INIT_RET_ORIG, branch_word):
            raise ValueError(f"Unexpected word at LEDMan::Initialize ret (0x{LEDMAN_INIT_RET_VA:x}): 0x{cur_hook:08x}")
        payload, layout = assemble_5d_pc_relative_todshow(CAVE_VA, passes=passes)
        cave_off = RUNESA_VXIM_OFF + CAVE_VA
        vxim[cave_off : cave_off + len(payload)] = payload
        struct.pack_into("<I", vxim, hook_off, branch_word)
        applied.append("PC_RELATIVE_TODSHOW_17LED")

    tag, _rel, _sz, flags, seg_bt, _crc = segs[0]
    out_raw = tdf_pack.rebuild_tdf(hdr, [(tag, bytes(vxim), flags, seg_bt)])

    ok_out, lines = tdf_pack.verify_tdf_bytes(out_raw)
    if not ok_out:
        raise RuntimeError("Rebuilt 5D .tdf failed TDIH verification:\n" + "\n".join(lines))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(out_raw)
    return {
        "out_path": str(out_path),
        "size": len(out_raw),
        "sha256": hashlib.sha256(out_raw).hexdigest(),
        "rela_conflicts": rela_conflicts,
        "patches": applied,
        "layout": layout,
    }


def verify_5d_tdf(tdf_path: Path, *, expect_led_show: bool = False) -> tuple[bool, list[str]]:
    raw = tdf_path.read_bytes()
    ok, lines = tdf_pack.verify_tdf_bytes(raw)
    if not ok:
        return False, lines
    vxim = raw[tdf_pack.TDIH_HEADER_SIZE :]
    rela_hits = audit_zero_relocations(vxim, CAVE_VA, CAVE_VA + CAVE_SIZE, (SYSOP_VA, LEDMAN_INIT_RET_VA))
    sysop_w = struct.unpack_from("<I", vxim, RUNESA_VXIM_OFF + SYSOP_VA)[0]
    hook_w = struct.unpack_from("<I", vxim, RUNESA_VXIM_OFF + LEDMAN_INIT_RET_VA)[0]
    expected_hook = encode_arm_b(LEDMAN_INIT_RET_VA, CAVE_VA, link=False)
    tag_bytes = vxim[RUNESA_VXIM_OFF + CAVE_VA + 0xF0 : RUNESA_VXIM_OFF + CAVE_VA + 0xF8]
    checks = [
        ("zero_rela_conflicts", rela_hits == 0),
        ("sysop_0x0a_unlocked", sysop_w == SYSOP_PATCH),
    ]
    if expect_led_show:
        checks.extend([
            ("ledman_pc_rel_hook", hook_w == expected_hook),
            ("todshow_string_in_cave", tag_bytes == b"tODShow\x00"),
        ])
    else:
        checks.append(("ledman_stock_untouched", hook_w == LEDMAN_INIT_RET_ORIG))
    for name, passed in checks:
        lines.append(f"  5D check [{name}]: {'OK' if passed else 'FAIL'}")
        ok &= passed
    return ok, lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Drobo 5D 4.2.3 SYSOP 0x0A patcher (with opt-in offline experimental tODShow)"
    )
    ap.add_argument("--base", type=Path, help="Base Drobo 5D 4.2.3 .tdf (stock or Immortal+SuperCompatible) or .zip")
    ap.add_argument("--out", type=Path, help="Output patched .tdf")
    ap.add_argument("--no-sysop", action="store_true", help="Skip SYSOP 0x0A unlock")
    ap.add_argument(
        "--experimental-led-show",
        "--led-show",
        dest="led_show",
        action="store_true",
        help="Opt-in offline R&D ONLY: inject experimental PC-relative tODShow boot animation (parked/OFF by default)",
    )
    ap.add_argument(
        "--no-led-show",
        action="store_true",
        help="Explicitly disable tODShow boot animation (already default OFF)",
    )
    ap.add_argument("--passes", type=int, default=80, help="Experimental Boot Cylon sweep passes (default 80)")
    ap.add_argument("--verify", type=Path, help="Verify an existing patched 5D .tdf")
    ap.add_argument(
        "--expect-led-show",
        action="store_true",
        help="When used with --verify, assert experimental tODShow hook is present instead of stock LEDMan",
    )
    args = ap.parse_args(argv)

    if args.verify:
        ok, lines = verify_5d_tdf(args.verify, expect_led_show=args.expect_led_show)
        print("\n".join(lines))
        return 0 if ok else 1

    if not args.base or not args.out:
        ap.error("Provide --base and --out (or --verify)")

    enable_led_show = bool(args.led_show and not args.no_led_show)
    res = patch_5d_tdf(
        args.base,
        args.out,
        enable_sysop=not args.no_sysop,
        enable_led_show=enable_led_show,
        passes=args.passes,
    )
    print(f"[PASS] Built {res['out_path']} ({res['size']:,} B)")
    print(f"  SHA-256        : {res['sha256']}")
    print(f"  .rela conflicts: {res['rela_conflicts']} (ZERO relocation hazard!)")
    print(f"  Patches        : {', '.join(res['patches'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
