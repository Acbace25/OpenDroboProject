"""Hands-free countdown TI MSP430F2252 Spy-Bi-Wire (SBW) flasher & verifier.

Designed specifically for flashing Drobo 5D / 5N / 5N2 motherboards via TI's
`MSP430.dll` (`MSP-FET430UIF`) — including hands-free countdown + audible beeps
and automatic `SPYBIWIRE_IF` / `AUTOMATIC_IF` speed cycling so you can use BOTH
hands to hold probes directly onto `U30` (`MSP430F2252`) pins!

SAFETY GUARANTEES:
  1. Refuses any TI-TXT image containing Info Segment A (`0x10C0`..`0x10FF`) or
     Info Segment C (`0x1040`..`0x107F`) BEFORE touching the programmer.
  2. Sets `MSP430_Configure(LOCKED_FLASH_ACCESS=11, 0)` so TI's DLL keeps Info A
     hardware-locked at all times.
  3. Backs up Info Segment A (`0x1000`..`0x10FF`) in memory + optional file
     before erasing, and ONLY erases Info D (`0x1000`), Info C (`0x1040`),
     Info B (`0x1080`), and Main (`0xC000`..`0xFFFF`) — NEVER `ERASE_ALL`!
  4. Reads back and byte-verifies 100% of written flash AND confirms Info A
     (`0x10C0`..`0x10FF`) is 100% unchanged before releasing reset!

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import argparse
import ctypes
import sys
import time
from pathlib import Path

# Reuse helpers from sibling msp430_sbw_dump.py & build_immortal_pmu.py
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from build_immortal_pmu import parse_ti_txt  # noqa: E402
from msp430_sbw_dump import analyze_dump, find_msp430_dll, load_dll  # noqa: E402

# TI MSP430.dll v3 constants
ERASE_SEGMENT = 0
ERASE_MAIN = 1
WRITE = 0
READ = 1
LOCKED_FLASH_ACCESS = 11  # 0 = keep Info A locked (protected!)
INTERFACE_MODE = 8        # SPYBIWIRE_IF=1, AUTOMATIC_IF=3
SET_INTERFACE_SPEED = 15  # FAST=0, MEDIUM=1, SLOW=2


def beep(freq: int = 880, dur_ms: int = 120) -> None:
    """Audible cue so you don't need to look at the monitor while holding pins."""
    try:
        import winsound

        winsound.Beep(freq, dur_ms)
    except Exception:
        print("\a", end="", flush=True)


def validate_image_safety(mem: dict[int, int]) -> list[tuple[int, bytes]]:
    """Verify image never touches Info A or Info C, and group into contiguous chunks."""
    if not mem:
        raise ValueError("TI-TXT image is empty!")
    for addr in mem:
        if 0x1040 <= addr <= 0x107F:
            raise ValueError(f"Refusing to flash image writing to Info C (0x{addr:04X})")
        if 0x10C0 <= addr <= 0x10FF:
            raise ValueError(f"Refusing to flash image writing to protected Info A (0x{addr:04X})")
        if not ((0x1000 <= addr <= 0x103F) or (0x1080 <= addr <= 0x10BF) or (0xC000 <= addr <= 0xFFFF)):
            raise ValueError(f"Unexpected address outside MSP430F2252 flash map: 0x{addr:04X}")

    # Group sorted addresses into contiguous (start_addr, bytes) chunks
    addrs = sorted(mem)
    chunks: list[tuple[int, bytes]] = []
    start = addrs[0]
    buf = bytearray([mem[start]])
    prev = start
    for a in addrs[1:]:
        if a == prev + 1:
            buf.append(mem[a])
        else:
            chunks.append((start, bytes(buf)))
            start = a
            buf = bytearray([mem[a]])
        prev = a
    chunks.append((start, bytes(buf)))
    return chunks


def load_flash_dll(dll_path: Path):
    dll = load_dll(dll_path)
    dll.MSP430_Erase.argtypes = [ctypes.c_long, ctypes.c_long, ctypes.c_long]
    dll.MSP430_Erase.restype = ctypes.c_long
    return dll


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Hands-free countdown MSP430F2252 Spy-Bi-Wire flasher (protects Info Segment A!)."
    )
    ap.add_argument("--image", type=Path, required=True, help="TI-TXT firmware image to flash")
    ap.add_argument(
        "--delay",
        type=int,
        default=10,
        help="Seconds to count down before probing so you can hold probes with both hands (default: 10)",
    )
    ap.add_argument(
        "--retries",
        type=int,
        default=10,
        help="Number of full interface/speed scan cycles to retry while connecting (default: 10)",
    )
    ap.add_argument(
        "--backup-dir",
        type=Path,
        default=None,
        help="Optional directory to save pre-flash Info A backup before erasing",
    )
    ap.add_argument("--dll", default=None, help="Explicit path to TI MSP430.dll")
    ap.add_argument("--dry-run", action="store_true", help="Validate image & countdown without touching hardware")
    args = ap.parse_args(argv)

    print(f"Validating TI-TXT image: {args.image}")
    mem = parse_ti_txt(args.image)
    chunks = validate_image_safety(mem)
    print(f"  [OK] Image validated ({len(mem)} bytes across {len(chunks)} safe sections; Info A & C absent):")
    for st, data in chunks:
        print(f"       0x{st:04X}..0x{st + len(data) - 1:04X} ({len(data)} B)")

    if args.dry_run:
        print("[DRY-RUN] Validation passed. Exiting without touching hardware.")
        return 0

    dll_path = find_msp430_dll(args.dll)
    print(f"Loading TI MSP430.dll: {dll_path}")
    dll = load_flash_dll(dll_path)

    def err_str() -> str:
        code = dll.MSP430_Error_Number()
        msg = dll.MSP430_Error_String(code)
        return f"err={code} ({msg.decode('latin1', errors='replace') if msg else '?'})"

    num = ctypes.c_long(0)
    rc = dll.MSP430_GetNumberOfUsbIfs(ctypes.byref(num))
    names: list[bytes] = []
    for i in range(num.value):
        nm = ctypes.c_char_p()
        st = ctypes.c_long(0)
        dll.MSP430_GetNameOfUsbIf(i, ctypes.byref(nm), ctypes.byref(st))
        names.append(nm.value or b"")
    target_if = names[0] if names else b"TIUSB"
    ver = ctypes.c_long(0)
    rc = dll.MSP430_Initialize(target_if, ctypes.byref(ver))
    print(f"Initialize({target_if!r}): rc={rc}, version={ver.value}, {err_str()}")
    if rc != 0:
        print("[ERROR] Close TI UniFlash or any other program using COM5 and retry.")
        return 1

    try:
        # Hands-free countdown so you can position BOTH hands on the chip pins!
        if args.delay > 0:
            print(f"\n>>> POSITION PROBES NOW! Flashing starts in {args.delay} seconds... <<<")
            for sec in range(args.delay, 0, -1):
                print(f"  {sec}...", flush=True)
                if sec <= 3:
                    beep(660, 100)
                time.sleep(1.0)
            beep(1046, 200)
            print("  GO! HOLD PINS STEADY!", flush=True)

        # Keep Info Segment A hardware-locked inside TI MSP430.dll!
        rc_lock = dll.MSP430_Configure(LOCKED_FLASH_ACCESS, 0)
        print(f"Configure(LOCKED_FLASH_ACCESS=0 [Info A Protected]): rc={rc_lock}")

        # Auto-connect loop cycling SPYBIWIRE_IF & AUTOMATIC_IF across SLOW/MEDIUM/FAST
        connected = False
        for attempt in range(1, args.retries + 1):
            mv = ctypes.c_long(0)
            vstate = ctypes.c_long(0)
            dll.MSP430_GetExtVoltage(ctypes.byref(mv), ctypes.byref(vstate))
            v_arg = mv.value if 1800 <= mv.value <= 3600 else 3000
            print(f"\n[Attempt {attempt}/{args.retries}] ext_mV={mv.value} -> scanning SBW & AUTO speeds...")
            for iface_name, iface_val in [("AUTOMATIC_IF", 3), ("SPYBIWIRE_IF", 1)]:
                for spd_name, spd_val in [("SLOW", 2), ("MEDIUM", 1), ("FAST", 0)]:
                    dll.MSP430_Configure(SET_INTERFACE_SPEED, spd_val)
                    dll.MSP430_Configure(INTERFACE_MODE, iface_val)
                    dll.MSP430_VCC(v_arg)
                    rc_od = dll.MSP430_OpenDevice(b"DEVICE_UNKNOWN", b"", 0, 0, 0)
                    print(f"  OpenDevice({iface_name}, {spd_name}): rc={rc_od} ({err_str() if rc_od else 'OK'})")
                    if rc_od == 0:
                        connected = True
                        break
                if connected:
                    break
            if connected:
                break
            time.sleep(0.3)

        if not connected:
            beep(300, 400)
            print("\n[ERROR] Could not detect MSP430F2252. Check probes & Blue Jumper OFF, then retry.")
            return 1

        beep(1320, 120)
        print("CONNECTED!! KEEP HOLDING STEADY (~2 seconds for erase + program + verify)...", flush=True)

        # Step 1: Read & preserve pre-flash Info A (0x10C0..0x10FF)
        pre_info = ctypes.create_string_buffer(0x100)
        rc_pre = dll.MSP430_Memory(0x1000, pre_info, 0x100, READ)
        if rc_pre != 0:
            beep(300, 400)
            print(f"[ERROR] Failed to read pre-flash Info Memory: {err_str()}")
            return 1
        pre_info_a = pre_info.raw[0xC0:0x100]
        print(f"  Pre-flash Info A DCO Cal (0x10F8..0x10FF): {pre_info_a[0x38:0x40].hex(' ').upper()}")
        if args.backup_dir is not None:
            args.backup_dir.mkdir(parents=True, exist_ok=True)
            bp = args.backup_dir / "pre_flash_info_backup.bin"
            bp.write_bytes(pre_info.raw)
            print(f"  Saved pre-flash Info backup: {bp}")

        # Step 2: Erase ONLY Info D (0x1000), Info C (0x1040), Info B (0x1080), and Main (0xC000..0xFFFF)
        # NEVER erase Info A (0x10C0..0x10FF)!
        for label, etype, addr, length in [
            ("Info D (0x1000)", ERASE_SEGMENT, 0x1000, 0x40),
            ("Info C (0x1040)", ERASE_SEGMENT, 0x1040, 0x40),
            ("Info B (0x1080)", ERASE_SEGMENT, 0x1080, 0x40),
            ("Main (0xC000..0xFFFF)", ERASE_MAIN, 0xC000, 0x4000),
        ]:
            rc_e = dll.MSP430_Erase(etype, addr, length)
            print(f"  Erase {label}: rc={rc_e} ({err_str() if rc_e else 'OK'})")
            if rc_e != 0:
                beep(300, 500)
                print(f"[ERROR] Erase failed on {label}! Hold pins steady and retry.")
                return 1

        # Step 3: Program all validated chunks
        for st, data in chunks:
            wbuf = ctypes.create_string_buffer(data, len(data))
            rc_w = dll.MSP430_Memory(st, wbuf, len(data), WRITE)
            print(f"  Write 0x{st:04X}..0x{st + len(data) - 1:04X} ({len(data)} B): rc={rc_w} ({err_str() if rc_w else 'OK'})")
            if rc_w != 0:
                beep(300, 500)
                print(f"[ERROR] Write failed at 0x{st:04X}! Hold pins steady and retry.")
                return 1

        # Step 4: Full Read-Back Byte-for-Byte Verification + Info A Integrity Check!
        post_info = ctypes.create_string_buffer(0x100)
        post_main = ctypes.create_string_buffer(0x4000)
        rc_ri = dll.MSP430_Memory(0x1000, post_info, 0x100, READ)
        rc_rm = dll.MSP430_Memory(0xC000, post_main, 0x4000, READ)
        if rc_ri != 0 or rc_rm != 0:
            beep(300, 500)
            print(f"[ERROR] Read-back verify failed: rc_i={rc_ri}, rc_m={rc_rm}, {err_str()}")
            return 1

        # Verify Info A unchanged
        post_info_a = post_info.raw[0xC0:0x100]
        if post_info_a != pre_info_a:
            beep(300, 600)
            print("[CRITICAL] Info A changed during flash?! Check pre-flash backup immediately!")
            return 1
        print("  [PASS] Info A (0x10C0..0x10FF) 100% UNCHANGED!")

        # Verify every single byte written matches target TI-TXT image!
        mismatches = 0
        for addr, expected in sorted(mem.items()):
            actual = post_info.raw[addr - 0x1000] if addr < 0x1100 else post_main.raw[addr - 0xC000]
            if actual != expected:
                if mismatches < 10:
                    print(f"  [MISMATCH] 0x{addr:04X}: expected=0x{expected:02X}, got=0x{actual:02X}")
                mismatches += 1
        if mismatches:
            beep(300, 500)
            print(f"[ERROR] Verification FAILED with {mismatches} byte mismatches! Retry flashing.")
            return 1
        print(f"  [PASS] 100% VERIFIED ({len(mem)}/{len(mem)} bytes match perfectly!)")

        # Run built-in forensic health check on readback
        analyze_dump(post_info.raw, post_main.raw)

        # Step 5: Release device reset & JTAG cleanly!
        dll.MSP430_Reset(7, 1, 1)
        beep(1046, 120)
        time.sleep(0.08)
        beep(1318, 120)
        time.sleep(0.08)
        beep(1568, 250)
        print("\n=== SUCCESS!! YOU CAN LIFT THE PROBES OFF THE CHIP NOW! ===")
        return 0
    finally:
        dll.MSP430_Close(0)


if __name__ == "__main__":
    raise SystemExit(main())
