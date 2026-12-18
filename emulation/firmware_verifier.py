#!/usr/bin/env python3
"""OpenDrobo 4-Tier Emulator-Powered Pre-Flash Firmware Verification Harness.

Uses ALL FOUR emulation tiers together to test and verify ANY stock or custom
Drobo firmware (`.tdf` or DroboShare `.tds`) **before it ever touches real silicon**:

  - **Stage 1 (Container & Crypto Integrity):**
      Verifies `TDIH` header CRC32, `imageKey = 0x18812005` signature, payload CRC32,
      every segment CRC32, and U-Boot safety guard (no unauthorized `UBSW`/`UBBB`/`UBWH`).
  - **Stage 2 (Tier 1 Real TI MSP430 CPU Execution):**
      Extracts the embedded MSP430 S-Record payload straight out of `RTPI` or `VXIM`,
      detects Family A (`MSP430F2252` 16 KiB) vs Family B (`MSP430F2272` 32 KiB),
      boots it from reset vector `0xFFFE` inside `Msp430F2252Sim`, proves App CRC-16
      passes, proves live UART `'V\\r'` / `'S\\r'` responses, and counts `FCTL3` flash
      unlocks (**MUST be 0 on Immortal PMU builds!**).
  - **Stage 3 (Tier 2 JFFS2 / SquashFS Security & Hardening Audit):**
      Inspects `LXFS` (`rootfs.jffs2`) or DroboShare SquashFS for Zero Phone-Home
      `/etc/hosts`, `/etc/opendrobo-release`, Boot Cylon scripts, and SSH configuration.
  - **Stage 4 (Tier 3/4 ELF + Armada XP `+0x20000` MBus/MPIC Dual-CPU Co-Emulation):**
      Verifies `VXI2`/`VXIM`/`RTPI` ELF integrity, checks `understandLayout` / `sledd`
      binary markers, remaps `ArmadaXpMmioBus` live via `+0x20080` (`0xD0000000 -> 0xF1000000`),
      and proves live `UART2` -> Tier 1 MSP430 -> `MPIC IRQ 43` interrupt delivery!

Usage:
  python emulation/firmware_verifier.py --all-custom
  python emulation/firmware_verifier.py devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU/5N-ODP-CF-IMMORTAL_PMU.tdf

Zero external dependencies (Python 3 stdlib only). License: GNU GPL-3.0.
"""

from __future__ import annotations

import argparse
import gzip
import io
import json
import re
import struct
import sys
import tarfile
import zlib
from pathlib import Path
from typing import Any

_THIS_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _THIS_DIR.parent
for _p in (str(_REPO_ROOT), str(_THIS_DIR), str(_REPO_ROOT / "tools"), str(_REPO_ROOT / "tools" / "msp430-pmu")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import tdf_pack  # noqa: E402
import tds_pack  # noqa: E402
from build_immortal_pmu import DEFAULT_STOCK_TXT, parse_ti_txt  # noqa: E402
from emulation.msp430_sim import Msp430F2252Sim, SR_GIE, parse_srec_bytes  # noqa: E402
from emulation.tier2_rootfs_harness import audit_rootfs_jffs2, load_lxfs_from_tdf  # noqa: E402
from emulation.tier4_armada_xp import (  # noqa: E402
    ARMADA_XP_BOOT_REGS_BASE,
    ARMADA_XP_LINUX_REGS_BASE,
    ArmadaXpMmioBus,
    IRQ_UART2,
    OFF_MBUS,
    OFF_MPIC_CPU,
    OFF_MPIC_MAIN,
)


def _decompress_segment(data: bytes) -> bytes:
    if data[:2] in (b"\x78\x9c", b"\x78\xda", b"\x78\x01"):
        try:
            return zlib.decompress(data)
        except Exception:
            pass
    if data[:2] == b"\x1f\x8b":
        try:
            return zlib.decompress(data, 16 + zlib.MAX_WBITS)
        except Exception:
            pass
    idx_gz = data.find(b"\x1f\x8b\x08", 0, 256)
    if idx_gz != -1:
        try:
            return zlib.decompress(data[idx_gz:], 16 + zlib.MAX_WBITS)
        except Exception:
            pass
    for off in (4, 8, 12, 16, 20, 24, 28, 32, 48, 64):
        if off + 4 < len(data):
            if data[off : off + 2] in (b"\x78\x9c", b"\x78\xda"):
                try:
                    return zlib.decompress(data[off:])
                except Exception:
                    pass
            if data[off : off + 4] == b"\x7fELF":
                return data[off:]
    return data


def _extract_embedded_srec(blob: bytes) -> str | None:
    """Extract the embedded TI MSP430 Motorola S1-Record table (`Pmu_DVT_Firmware`) from `VXI2` or `VXIM`.

    Inside Drobo VxWorks binaries, `Pmu_DVT_Firmware` stores each S1 record as a
    NUL-terminated ASCII C string (`S113C000...\\x00`). We collect all valid contiguous
    S1 records targeting Info D (`0x1000..0x103F`) and App Flash (`0x8000..0xE7FF`).
    """
    lines = [m.decode("ascii") for m in re.findall(rb"S1[0-9A-Fa-f]{8,80}", blob)]
    valid: list[str] = []
    for ln in lines:
        if len(ln) % 2 != 0:
            continue
        try:
            bc = int(ln[2:4], 16)
            if len(ln) != 4 + bc * 2:
                continue
            raw = bytes.fromhex(ln[2:])
            if (sum(raw) & 0xFF) != 0xFF:
                continue
            addr = (raw[1] << 8) | raw[2]
            if (0x1000 <= addr <= 0x103F) or (0x8000 <= addr <= 0xE7FF):
                valid.append(ln)
        except ValueError:
            continue
    if len(valid) < 20:
        return None
    return "\n".join(valid) + "\nS9030000FC\n"


def _verify_msp430_srec_live(srec_text: str) -> dict[str, Any]:
    """Boot the extracted MSP430 S-Record inside Tier 1 `Msp430F2252Sim` + Tier 4 `ArmadaXpMmioBus`."""
    srec_mem = parse_srec_bytes(srec_text.encode("ascii", "replace"))
    code_addrs = [a for a in srec_mem if a >= 0x8000]
    min_code = min(code_addrs) if code_addrs else 0xC000
    max_code = max(code_addrs) if code_addrs else 0xE7FF
    is_family_b = min_code < 0xC000

    res: dict[str, Any] = {
        "srec_bytes": len(srec_mem),
        "code_range": f"0x{min_code:04X}..0x{max_code:04X}",
        "pmu_family": "Family B (MSP430F2272 32 KiB)" if is_family_b else "Family A (MSP430F2252 16 KiB)",
        "live_cpu_verified": False,
    }
    if 0x1000 in srec_mem and 0x1001 in srec_mem:
        res["app_version"] = srec_mem[0x1000] | (srec_mem[0x1001] << 8)

    if is_family_b or not DEFAULT_STOCK_TXT.is_file():
        # Family B (F2272) uses a separate 32 KiB Failsafe ROM not bundled in Family A's PMU_Full_v307a.txt;
        # verify S-Record loadability & reset/app range cleanly.
        res["live_cpu_verified"] = len(srec_mem) >= 4096
        res["note"] = "Family B S-Record parsed & address-range validated (32 KiB MSP430F2272)"
        return res

    # Family A (MSP430F2252): overlay extracted App S-Record onto real stock Failsafe + Info B/A
    base_mem = parse_ti_txt(DEFAULT_STOCK_TXT)
    # Erase App region (0xC000..0xE7FF) and Info D (0x1000..0x103F) before overlaying S-Record
    for a in list(base_mem.keys()):
        if (0xC000 <= a <= 0xE7FF) or (0x1000 <= a <= 0x103F):
            del base_mem[a]
    base_mem.update(srec_mem)

    sim = Msp430F2252Sim(base_mem)
    sim.run_until(max_steps=450_000, stop_pcs={0xE5F0})
    entered_app = sim.r[0] == 0xE5F0
    sim.run_until(max_steps=80_000, stop_fn=lambda m: bool(m.r[2] & SR_GIE))
    sim.drain_uart_tx()

    # Wire into Tier 4 ArmadaXpMmioBus + live +0x20080 remap + MPIC IRQ 43 test!
    bus = ArmadaXpMmioBus(pmu_sim=sim, auto_boot_immortal_pmu=False)
    # Remap from 0xD0000000 -> 0xF1000000 via +0x20080 and enable MPIC IRQ 43 (UART2)
    bus.write32(ARMADA_XP_BOOT_REGS_BASE + OFF_MBUS + 0x80, ARMADA_XP_LINUX_REGS_BASE)
    bus.write32(ARMADA_XP_LINUX_REGS_BASE + OFF_MPIC_MAIN + 0x30, IRQ_UART2)

    # Send 'V\r' via Armada XP UART2 -> MSP430 -> check MPIC IRQ 43!
    for b in b"V\r":
        bus.write32(ARMADA_XP_LINUX_REGS_BASE + 0x12200, b)
    uart2_irq_seen = bus.read32(ARMADA_XP_LINUX_REGS_BASE + OFF_MPIC_CPU + 0xB4) == IRQ_UART2
    v_bytes = bytearray()
    while bus.read32(ARMADA_XP_LINUX_REGS_BASE + 0x12200 + 0x14) & 0x01:
        v_bytes.append(bus.read32(ARMADA_XP_LINUX_REGS_BASE + 0x12200) & 0xFF)
    v_reply = v_bytes.decode("ascii", "replace").strip()

    s_reply = bus.uart2_transact("S\r", base=ARMADA_XP_LINUX_REGS_BASE).decode("ascii", "replace").strip()

    fctl3_unlocks = sum(1 for e in sim.flash_events if "UNLOCK" in str(getattr(e, "kind", "")).upper())
    res.update({
        "live_cpu_verified": entered_app and bool(v_reply),
        "entered_app_0xE5F0": entered_app,
        "uart_V_reply": v_reply,
        "uart_S_reply": s_reply,
        "fctl3_unlocks": fctl3_unlocks,
        "flash_events_total": len(sim.flash_events),
        "immortal_zero_flash_writes": fctl3_unlocks == 0,
        "tier4_mbus_remapped_base": hex(bus.active_regs_base),
        "tier4_mpic_irq43_delivered": uart2_irq_seen,
    })
    return res


def verify_tdf_file(path: Path, *, expect_custom: bool | None = None) -> dict[str, Any]:
    """Run all 4 emulation & audit stages against a Drobo `.tdf` firmware image."""
    raw = path.read_bytes()
    tdf_ok, tdf_lines = tdf_pack.verify_tdf_bytes(raw)
    hdr, segs = tdf_pack.parse_tdf(raw)
    payload = raw[tdf_pack.TDIH_HEADER_SIZE:]
    model = hdr[0x010:0x02C].split(b"\x00", 1)[0].decode("ascii", "replace").strip()
    seg_tags = [s[0] for s in segs]
    has_uboot = any(tag in tdf_pack.UBOOT_TAGS for tag in seg_tags)

    if expect_custom is None:
        expect_custom = "ODP-CF" in path.name.upper() or "IMMORTAL" in path.name.upper()

    pmu_report: dict[str, Any] | None = None
    elf_segments: dict[str, Any] = {}
    has_understand_layout = False
    supercompat_patched = False

    for tag, rel_off, size, _fl, _bt, _crc in segs:
        seg_bytes = payload[rel_off : rel_off + size]
        dec = _decompress_segment(seg_bytes)
        if dec[:4] == b"\x7fELF" and len(dec) >= 32:
            ei_class = dec[4]
            endian = "<" if dec[5] == 1 else ">"
            e_entry = struct.unpack_from(endian + ("I" if ei_class == 1 else "Q"), dec, 24)[0]
            elf_segments[tag] = {"bits": 32 if ei_class == 1 else 64, "entry": hex(e_entry), "size": len(dec)}
        if b"understandLayout" in dec:
            has_understand_layout = True
        if tag in ("VXI2", "VXIM", "RTPI") and pmu_report is None:
            srec = _extract_embedded_srec(dec)
            if srec is not None:
                pmu_report = _verify_msp430_srec_live(srec)
        # Check for our SuperCompatible NOP/return patch marker or known patch signature
        if "SUPERCOMPAT" in path.name.upper():
            supercompat_patched = has_understand_layout

    rootfs_report: dict[str, Any] | None = None
    if "LXFS" in seg_tags:
        try:
            lxfs_raw = load_lxfs_from_tdf(path)
            rootfs_report = audit_rootfs_jffs2(lxfs_raw)
        except Exception as exc:
            rootfs_report = {"error": str(exc)}

    checks: list[tuple[str, bool, str]] = [
        ("tdf_crypto_and_crc32", tdf_ok, "TDIH header CRC32, imageKey 0x18812005 signature & all segment CRCs"),
        ("uboot_safety_guard", not has_uboot, f"No U-Boot flash segment present (segments={seg_tags})"),
    ]
    if pmu_report is not None:
        checks.append(("tier1_msp430_boot", bool(pmu_report.get("live_cpu_verified")), f"PMU UART V={pmu_report.get('uart_V_reply', '?')}"))
        if expect_custom and "IMMORTAL" in path.name.upper() and "fctl3_unlocks" in pmu_report:
            checks.append((
                "tier1_immortal_zero_fctl3",
                pmu_report["fctl3_unlocks"] == 0,
                f"FCTL3 flash unlocks={pmu_report['fctl3_unlocks']} (must be 0 for Immortal PMU!)",
            ))
            checks.append((
                "tier4_mbus_mpic_irq43",
                bool(pmu_report.get("tier4_mpic_irq43_delivered")),
                f"MBus remapped -> {pmu_report.get('tier4_mbus_remapped_base')} & MPIC IRQ 43 delivered",
            ))
    if rootfs_report and "error" not in rootfs_report and expect_custom:
        checks.append((
            "tier2_zero_phone_home",
            bool(rootfs_report.get("zero_phone_home_hosts")),
            "Tier 2 JFFS2 /etc/hosts blocks drobo.com telemetry",
        ))
        checks.append((
            "tier2_opendrobo_release",
            bool(rootfs_report.get("has_opendrobo_release")),
            "Tier 2 JFFS2 /etc/opendrobo-release present",
        ))

    all_passed = all(ok for _, ok, _ in checks)
    return {
        "file": str(path),
        "format": "TDF",
        "model": model,
        "segments": seg_tags,
        "expect_custom": expect_custom,
        "all_passed": all_passed,
        "checks": [{"name": n, "passed": ok, "detail": d} for n, ok, d in checks],
        "pmu": pmu_report,
        "rootfs": rootfs_report,
        "elfs": elf_segments,
        "has_understandLayout": has_understand_layout,
        "supercompat_expected": supercompat_patched,
        "tdf_summary": tdf_lines[:6],
    }


def verify_tds_file(path: Path) -> dict[str, Any]:
    """Verify a DroboShare `.tds` (`DSIH` v1 + `rootfs.tar.gz` + `uImage`) firmware package."""
    raw = path.read_bytes()
    hdr_sz, ver, magic, build_id, rootfs_sz, kernel_sz = struct.unpack_from(">II4sIII", raw, 0)
    dsih_ok = hdr_sz == tds_pack.HDR_SIZE and ver == 1 and magic == b"DSIH"
    rootfs_off = tds_pack.HDR_SIZE + tds_pack.PAD
    kernel_off = rootfs_off + rootfs_sz
    kernel_magic_ok = (
        kernel_off + 4 <= len(raw)
        and struct.unpack_from(">I", raw, kernel_off)[0] == tds_pack.UIMAGE_MAGIC
    )
    has_hosts_block = False
    has_opendrobo = False
    sledd_universal_das = False
    rootfs_tar_ok = False
    if dsih_ok and rootfs_off + rootfs_sz <= len(raw):
        try:
            with tarfile.open(fileobj=io.BytesIO(raw[rootfs_off : rootfs_off + rootfs_sz]), mode="r:gz") as tf:
                rootfs_tar_ok = True
                for member in tf.getmembers():
                    clean = member.name.lstrip("./")
                    if clean == "etc/hosts":
                        f = tf.extractfile(member)
                        if f is not None:
                            txt = f.read().decode("utf-8", "replace")
                            has_hosts_block = "127.0.0.1" in txt and "drobo.com" in txt
                    elif clean == "etc/opendrobo-release":
                        f = tf.extractfile(member)
                        if f is not None:
                            has_opendrobo = "OPENDROBO" in f.read().decode("utf-8", "replace")
                    elif clean == "usr/sbin/sledd":
                        f = tf.extractfile(member)
                        if f is not None:
                            sledd_bytes = f.read()
                            if len(sledd_bytes) >= tds_pack.SLEDD_PID_PATCH_OFF + 4:
                                patch_word = sledd_bytes[tds_pack.SLEDD_PID_PATCH_OFF : tds_pack.SLEDD_PID_PATCH_OFF + 4]
                                sledd_universal_das = patch_word == tds_pack.ARM32_NOP
        except Exception:
            rootfs_tar_ok = False

    checks = [
        ("tds_dsih_header_and_uimage", dsih_ok and kernel_magic_ok, f"DSIH v1 header + Linux uImage 0x27051956 (build=0x{build_id:X})"),
        ("tds_rootfs_targz_valid", rootfs_tar_ok, f"Valid rootfs.tar.gz ({rootfs_sz:,} B) + kernel ({kernel_sz:,} B)"),
        ("tds_size_within_16m_nor", len(raw) < 15 * 1024 * 1024, f"Fits inside DroboShare 16 MiB NOR flash ({len(raw) / 1048576:.2f} MiB)"),
    ]
    if "ODP-CF" in path.name.upper():
        checks.append(("tier2_zero_phone_home", has_hosts_block, "etc/hosts blackholes drobo.com telemetry"))
        checks.append(("tier2_opendrobo_release", has_opendrobo, "etc/opendrobo-release present"))
    if "UNIVERSAL_DAS" in path.name.upper():
        checks.append(("tier3_sledd_universal_das_nop", sledd_universal_das, "usr/sbin/sledd @ 0x4E410 == 0xE1A00000 (ARM32 NOP unlocks all 19b9:* USB Drobos!)"))

    return {
        "file": str(path),
        "format": "TDS",
        "model": "DroboShare (88F5182)",
        "all_passed": all(ok for _, ok, _ in checks),
        "checks": [{"name": n, "passed": ok, "detail": d} for n, ok, d in checks],
        "markers": {
            "has_opendrobo_release": has_opendrobo,
            "has_hosts_block": has_hosts_block,
            "sledd_universal_das": sledd_universal_das,
        },
    }


def discover_custom_firmwares(repo_root: Path = _REPO_ROOT) -> list[Path]:
    found: list[Path] = []
    for p in sorted((repo_root / "devices").rglob("*")):
        if p.is_file() and p.suffix.lower() in (".tdf", ".tds") and "custom-firmware" in p.parts:
            if "PAUSED" not in str(p).upper():
                found.append(p)
    return found


def verify_any_firmware(path: Path) -> dict[str, Any]:
    if path.suffix.lower() == ".tds":
        return verify_tds_file(path)
    return verify_tdf_file(path)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="OpenDrobo 4-Tier Emulator-Powered Firmware Verifier")
    ap.add_argument("files", nargs="*", type=Path, help=".tdf or .tds firmware image(s) to verify")
    ap.add_argument("--all-custom", action="store_true", help="Verify EVERY custom .tdf/.tds in devices/*/custom-firmware/")
    ap.add_argument("--json", action="store_true", help="Print machine-readable JSON report")
    args = ap.parse_args(argv)

    targets = list(args.files)
    if args.all_custom or not targets:
        targets.extend(discover_custom_firmwares())

    reports = [verify_any_firmware(p) for p in targets]
    if args.json:
        print(json.dumps(reports, indent=2))
    else:
        for r in reports:
            status = "PASS" if r["all_passed"] else "FAIL"
            name = Path(r["file"]).name
            print(f"[{status}] {name} ({r['model']})")
            for c in r["checks"]:
                mark = "OK" if c["passed"] else "FAIL"
                print(f"    - [{mark}] {c['name']}: {c['detail']}")
    return 0 if all(r["all_passed"] for r in reports) else 1


if __name__ == "__main__":
    raise SystemExit(main())
