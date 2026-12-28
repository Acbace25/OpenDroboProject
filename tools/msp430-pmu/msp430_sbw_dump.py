"""Strictly read-only TI MSP430 Spy-Bi-Wire (SBW) flash dumper & forensic checker.

Supports Drobo MSP430F2252 (5N/5N2/5D/5D3, 16 KiB @ 0xC000..0xFFFF),
MSP430F2132 (B800fs/DroboPro, 8 KiB @ 0xE000..0xFFFF), and
MSP430F2272 (5C/Gen3/8D/B810n/B810i, 32 KiB @ 0x8000..0xFFFF).

Calls TI's installed MSP430.dll (bundled with TI UniFlash) directly via Python ctypes
to bypass MSP430Flasher silent-exit quirks on Windows, dump Info Flash (0x1000..0x10FF)
and Main Flash strictly read-only, and run an instant forensic health check.

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import argparse
import ctypes
import glob
import os
import struct
import sys
import time
from pathlib import Path

MCU_PROFILES = {
    "f2252": (0xC000, 0x4000, "MSP430F2252 (5N/5N2/5D/5D3)"),
    "f2132": (0xE000, 0x2000, "MSP430F2132 (B800fs/DroboPro)"),
    "f2272": (0x8000, 0x8000, "MSP430F2272 (5C/Gen3/8D/B810*)"),
}

DEFAULT_DLL_GLOBS = [
    r"C:\ti\uniflash_*\deskdb\content\TICloudAgent\win\ccs_base\DebugServer\drivers\MSP430.dll",
    r"C:\ti\ccs*\ccs\ccs_base\DebugServer\drivers\MSP430.dll",
]


def crc16_pmu(buf: bytes) -> int:
    """CRC-16/XMODEM (poly=0x1021, init=0x0000) used by Drobo Failsafe_v3."""
    crc = 0x0000
    for b in buf:
        crc ^= b << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def analyze_dump(info: bytes, main: bytes, mcu: str = "f2252") -> None:
    """Print an instant forensic health report for a 256 B Info + Main dump."""
    if mcu == "f2132" or len(main) == 0x2000:
        if len(info) != 0x100 or len(main) != 0x2000:
            print(f"[WARN] Unexpected F2132 sizes: info={len(info)} B, main={len(main)} B")
            return
        info_d, info_c, info_b, info_a = info[0x00:0x40], info[0x40:0x80], info[0x80:0xC0], info[0xC0:0x100]
        dco_cal = info_a[0x38:0x40]
        rst_vec = struct.unpack_from("<H", main, 0x1FFE)[0]
        main_non_ff = sum(1 for b in main if b != 0xFF)
        print("\n=== Drobo B800fs/Pro MSP430F2132 Forensic Summary ===")
        print(f"Main Flash (0xE000..0xFFFF): {main_non_ff}/8192 non-0xFF bytes, Reset Vector @ 0xFFFE = 0x{rst_vec:04X}")
        print(f"Info D (0x1000..0x103F)    : {sum(b != 0xFF for b in info_d)}/64 non-0xFF, first16={info_d[:16].hex(' ').upper()}")
        print(f"Info C (0x1040..0x107F)    : {sum(b != 0xFF for b in info_c)}/64 non-0xFF, first16={info_c[:16].hex(' ').upper()}")
        print(f"Info B (0x1080..0x10BF)    : {sum(b != 0xFF for b in info_b)}/64 non-0xFF, first16={info_b[:16].hex(' ').upper()}")
        dco_ok = "INTACT" if any(b != 0xFF for b in dco_cal) else "ERASED (0xFF!)"
        print(f"Info A DCO Cal (0x10F8)    : {dco_cal.hex(' ').upper()} -> {dco_ok}")
        return

    if len(info) != 0x100 or len(main) != 0x4000:
        print(f"[WARN] Unexpected sizes: info={len(info)} B, main={len(main)} B")
        return

    info_d = info[0x00:0x40]
    info_c = info[0x40:0x80]
    info_b = info[0x80:0xC0]
    info_a = info[0xC0:0x100]

    app_ver, app_hdr_ver, app_entry, app_start, app_end, app_crc_ptr = struct.unpack_from("<HHHHHH", info_d, 0)
    fs_ver, fs_hdr_ver, fs_jtbl, fs_start, fs_end = struct.unpack_from("<HHHHH", info_b, 0)

    stored_app_crc = struct.unpack_from("<H", main, 0xE7FE - 0xC000)[0]
    calc_app_crc = crc16_pmu(info_d + main[0 : 0xE7FE - 0xC000])

    stored_fs_crc = struct.unpack_from("<H", main, 0xFFDE - 0xC000)[0]
    calc_fs_crc = crc16_pmu(info_b + main[0x2800:0x3FDE] + main[0x3FE0:0x4000])

    info_c_non_ff = sum(1 for b in info_c if b != 0xFF)
    # Info C tail magic bytes at 0x107E..0x107F are literal D3 6C (big-endian 0xD36C).
    # Live runtime counters discovered by github.com/xsrf/Drobo5N:
    #   0x105A..0x105B (BE u16) = system boot counter; 0x1064..0x1065 (BE u16) = PMU start/reset counter.
    info_c_magic = struct.unpack_from(">H", info_c, 0x3E)[0]
    info_c_boot_cnt = struct.unpack_from(">H", info_c, 0x1A)[0]
    info_c_pmu_starts = struct.unpack_from(">H", info_c, 0x24)[0]
    dco_cal = info_a[0x38:0x40]  # 0x10F8..0x10FF
    op_f32c = struct.unpack_from("<H", main, 0xF32C - 0xC000)[0]

    print("\n=== Drobo MSP430F2252 Forensic Health Check ===")
    print(
        f"Info D (App Header)     : ver={app_ver} (0x{app_ver:04X}), hdr={app_hdr_ver}, "
        f"entry=0x{app_entry:04X}, range=0x{app_start:04X}..0x{app_end:04X}, crc_ptr=0x{app_crc_ptr:04X}"
    )
    app_ok = "OK" if calc_app_crc == stored_app_crc else "MISMATCH (CORRUPTED!)"
    print(f"App CRC-16 (0xE7FE)     : stored=0x{stored_app_crc:04X}, computed=0x{calc_app_crc:04X} -> {app_ok}")
    print(
        f"Info B (Failsafe Header): ver=0x{fs_ver:04X}, hdr={fs_hdr_ver}, "
        f"jump_table=0x{fs_jtbl:04X}, range=0x{fs_start:04X}..0x{fs_end:04X}"
    )
    fs_ok = "OK" if calc_fs_crc == stored_fs_crc else "MISMATCH (CORRUPTED OR OLDER BUILD)"
    print(f"Failsafe CRC (0xFFDE)   : stored=0x{stored_fs_crc:04X}, computed=0x{calc_fs_crc:04X} -> {fs_ok}")
    if op_f32c == 0x0000:
        print("validateAppCRC @ 0xF32C : 0x0000 -> CORRUPTED! (Expected 0x90B2 = CMP #0xC000, &0x100A)")
    else:
        print(f"validateAppCRC @ 0xF32C : 0x{op_f32c:04X}")

    if info_c_non_ff == 0:
        c_state = "BLANK (freshly erased / never booted)"
    elif info_c_magic == 0xD36C:
        c_state = (
            f"VALID ({info_c_non_ff}/64 non-0xFF, magic=0xD36C intact; "
            f"sys_boots@0x105A={info_c_boot_cnt}, pmu_starts@0x1064={info_c_pmu_starts})"
        )
    else:
        c_state = (
            f"INCOMPLETE / ABORTED MID-WRITE! ({info_c_non_ff}/64 non-0xFF, "
            f"first4={info_c[:4].hex().upper()}, magic@0x107E=0x{info_c_magic:04X} != 0xD36C)"
        )
    print(f"Info C (0x1040..0x107F) : {c_state}")

    dco_ok = "INTACT" if any(b != 0xFF for b in dco_cal) else "ERASED (0xFF! DCO CAL LOST!)"
    print(f"Info A DCO Cal (0x10F8) : {dco_cal.hex(' ').upper()} -> {dco_ok}")


def find_msp430_dll(explicit: str | None) -> Path:
    if explicit:
        p = Path(explicit)
        if not p.is_file():
            raise FileNotFoundError(f"Specified MSP430.dll not found: {p}")
        return p
    for pattern in DEFAULT_DLL_GLOBS:
        matches = sorted(glob.glob(pattern), reverse=True)
        if matches:
            return Path(matches[0])
    raise FileNotFoundError(
        "Could not auto-locate TI MSP430.dll. Install TI UniFlash or pass --dll <path-to-MSP430.dll>."
    )


def load_dll(dll_path: Path):
    if hasattr(os, "add_dll_directory"):
        os.add_dll_directory(str(dll_path.parent))
    dll = ctypes.CDLL(str(dll_path))

    dll.MSP430_Error_Number.restype = ctypes.c_long
    dll.MSP430_Error_String.argtypes = [ctypes.c_long]
    dll.MSP430_Error_String.restype = ctypes.c_char_p
    dll.MSP430_GetNumberOfUsbIfs.argtypes = [ctypes.POINTER(ctypes.c_long)]
    dll.MSP430_GetNumberOfUsbIfs.restype = ctypes.c_long
    dll.MSP430_GetNameOfUsbIf.argtypes = [
        ctypes.c_long,
        ctypes.POINTER(ctypes.c_char_p),
        ctypes.POINTER(ctypes.c_long),
    ]
    dll.MSP430_GetNameOfUsbIf.restype = ctypes.c_long
    dll.MSP430_Initialize.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_long)]
    dll.MSP430_Initialize.restype = ctypes.c_long
    dll.MSP430_Close.argtypes = [ctypes.c_long]
    dll.MSP430_Close.restype = ctypes.c_long
    dll.MSP430_Configure.argtypes = [ctypes.c_long, ctypes.c_long]
    dll.MSP430_Configure.restype = ctypes.c_long
    dll.MSP430_VCC.argtypes = [ctypes.c_long]
    dll.MSP430_VCC.restype = ctypes.c_long
    dll.MSP430_GetExtVoltage.argtypes = [ctypes.POINTER(ctypes.c_long), ctypes.POINTER(ctypes.c_long)]
    dll.MSP430_GetExtVoltage.restype = ctypes.c_long
    dll.MSP430_OpenDevice.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_long, ctypes.c_long]
    dll.MSP430_OpenDevice.restype = ctypes.c_long
    dll.MSP430_GetFoundDevice.argtypes = [ctypes.c_char_p, ctypes.c_long]
    dll.MSP430_GetFoundDevice.restype = ctypes.c_long
    dll.MSP430_Memory.argtypes = [ctypes.c_long, ctypes.c_char_p, ctypes.c_long, ctypes.c_long]
    dll.MSP430_Memory.restype = ctypes.c_long
    dll.MSP430_Reset.argtypes = [ctypes.c_long, ctypes.c_long, ctypes.c_long]
    dll.MSP430_Reset.restype = ctypes.c_long
    return dll


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Strictly read-only Drobo MSP430 Spy-Bi-Wire flash dumper & forensic analyzer."
    )
    ap.add_argument("--prefix", default="drobo_pmu", help="Output filename prefix (default: drobo_pmu)")
    ap.add_argument("--out-dir", default=".", help="Directory to save *_info.bin and *_main.bin")
    ap.add_argument(
        "--mcu",
        choices=sorted(MCU_PROFILES),
        default="f2252",
        help="Target MSP430 family: f2252 (5N/5N2/5D, 16 KiB), f2132 (B800fs/Pro, 8 KiB), f2272 (5C/8D/B810*, 32 KiB)",
    )
    ap.add_argument("--dll", default=None, help="Explicit path to TI MSP430.dll")
    ap.add_argument(
        "--analyze-only",
        nargs=2,
        metavar=("INFO_BIN", "MAIN_BIN"),
        help="Offline mode: analyze existing 256 B info + main dump without hardware.",
    )
    args = ap.parse_args(argv)

    main_base, main_size, mcu_label = MCU_PROFILES[args.mcu]

    if args.analyze_only:
        info_p, main_p = Path(args.analyze_only[0]), Path(args.analyze_only[1])
        analyze_dump(info_p.read_bytes(), main_p.read_bytes(), mcu=args.mcu)
        return 0

    print(f"Target MCU profile: {mcu_label} (MAIN 0x{main_base:04X}..0x{main_base + main_size - 1:04X}, {main_size} B)")

    dll_path = find_msp430_dll(args.dll)
    print(f"Loading TI MSP430.dll: {dll_path}")
    dll = load_dll(dll_path)

    def err_str() -> str:
        code = dll.MSP430_Error_Number()
        msg = dll.MSP430_Error_String(code)
        return f"err={code} ({msg.decode('latin1', errors='replace') if msg else '?'})"

    num = ctypes.c_long(0)
    rc = dll.MSP430_GetNumberOfUsbIfs(ctypes.byref(num))
    print(f"GetNumberOfUsbIfs: rc={rc}, count={num.value}")
    names: list[bytes] = []
    for i in range(num.value):
        nm = ctypes.c_char_p()
        st = ctypes.c_long(0)
        rc = dll.MSP430_GetNameOfUsbIf(i, ctypes.byref(nm), ctypes.byref(st))
        name_b = nm.value or b""
        names.append(name_b)
        print(f"  [{i}] name={name_b.decode('latin1', 'replace')!r} status={st.value} (rc={rc})")

    target_if = names[0] if names else b"TIUSB"
    ver = ctypes.c_long(0)
    rc = dll.MSP430_Initialize(target_if, ctypes.byref(ver))
    print(f"Initialize({target_if!r}): rc={rc}, version={ver.value}, {err_str()}")
    if rc != 0:
        return 1

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    try:
        mv = ctypes.c_long(0)
        vstate = ctypes.c_long(0)
        rc_v = dll.MSP430_GetExtVoltage(ctypes.byref(mv), ctypes.byref(vstate))
        print(f"GetExtVoltage: rc={rc_v}, ext_mV={mv.value}, state={vstate.value} ({err_str() if rc_v else 'OK'})")

        # INTERFACE_MODE = 8: SPYBIWIRE_IF=1, AUTOMATIC_IF=3
        # SET_INTERFACE_SPEED = 15: FAST=0, MEDIUM=1, SLOW=2
        for iface_name, iface_val in [("SPYBIWIRE_IF", 1), ("AUTOMATIC_IF", 3)]:
            for spd_name, spd_val in [("SLOW", 2), ("MEDIUM", 1), ("FAST", 0)]:
                rc_s = dll.MSP430_Configure(15, spd_val)
                rc_c = dll.MSP430_Configure(8, iface_val)
                print(f"Configure({iface_name}, {spd_name}): rc_s={rc_s}, rc_c={rc_c}")

                v_arg = mv.value if 1800 <= mv.value <= 3600 else 3000
                rc_vcc = dll.MSP430_VCC(v_arg)
                print(f"  MSP430_VCC({v_arg} mV): rc={rc_vcc} ({err_str() if rc_vcc else 'OK'})")
                if mv.value < 1800:
                    time.sleep(0.5)  # allow target decoupling caps to charge from VCC_TOOL

                rc_od = dll.MSP430_OpenDevice(b"DEVICE_UNKNOWN", b"", 0, 0, 0)
                print(f"  OpenDevice({iface_name}, {spd_name}): rc={rc_od} ({err_str() if rc_od else 'OK'})")
                if rc_od == 0:
                    buf = ctypes.create_string_buffer(256)
                    rc_fd = dll.MSP430_GetFoundDevice(buf, 256)
                    dev_id = int.from_bytes(buf.raw[:2], "little")
                    print(f"FOUND DEVICE! rc={rc_fd}, id=0x{dev_id:04X}")

                    # Strictly READ-ONLY dump! (READ = 1)
                    info_buf = ctypes.create_string_buffer(0x100)
                    rc_i = dll.MSP430_Memory(0x1000, info_buf, 0x100, 1)
                    print(f"Read INFO 0x1000..0x10FF: rc={rc_i} ({err_str() if rc_i else 'OK'})")

                    main_buf = ctypes.create_string_buffer(main_size)
                    rc_m = dll.MSP430_Memory(main_base, main_buf, main_size, 1)
                    print(
                        f"Read MAIN 0x{main_base:04X}..0x{main_base + main_size - 1:04X}: "
                        f"rc={rc_m} ({err_str() if rc_m else 'OK'})"
                    )

                    if rc_i == 0:
                        p_info = out_dir / f"{args.prefix}_info.bin"
                        p_info.write_bytes(info_buf.raw)
                        print(f"Saved {p_info} ({len(info_buf.raw)} B)")
                    if rc_m == 0:
                        p_main = out_dir / f"{args.prefix}_main.bin"
                        p_main.write_bytes(main_buf.raw)
                        print(f"Saved {p_main} ({len(main_buf.raw)} B)")

                    if rc_i == 0 and rc_m == 0:
                        analyze_dump(info_buf.raw, main_buf.raw, mcu=args.mcu)

                    dll.MSP430_Reset(7, 1, 1)
                    return 0
    finally:
        dll.MSP430_Close(0)

    print(
        "\n[ERROR] Could not open target MSP430F2252. Verify:\n"
        "  1. The adjacent 2-pin BLUE ISOLATION JUMPER on the Drobo board is REMOVED!\n"
        "  2. Short (<15 cm) direct 4-wire SBW cables to MSP-FET430UIF (Pins 1, 7, 9, 4).\n"
        "  3. Drobo 12V brick is plugged in (VCC ~2.97 V on Pad 1, RST ~2.88 V on Pad 3)."
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
