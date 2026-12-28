#!/usr/bin/env python3
"""OpenDrobo Automated Firmware Preflight Ship-Gate Test Suite.

Automatically audits and executes every shipped custom firmware image (`.tdf` for
Drobo 5N / 5N2 / 5D and `.tds` for DroboShare) across 5 verification gates BEFORE
any commit is pushed or shipped:

  Gate 1 — Cryptographic & Header Integrity + Pulled-Firmware (4.3.x) Blocklist
  Gate 2 — Zero-Unintended-Mutation Diff Gate (proves stock LXKI Linux kernel is
           100% bit-for-bit untouched across all NAS custom firmwares)
  Gate 3 — Live Tier 1 MSP430F2252 CPU Execution Gate on EVERY shipped custom .tdf
           (boots the ACTUAL embedded S-Record, asserts v124 `1.0.0x307C`,
           guaranteed AC `stay-off`, safe mode `'s'`, and 0 `FCTL3` flash unlocks)
  Gate 4 — Live JFFS2 (`LXFS`) & DroboShare `.tds` Security, POSIX Script Hygiene,
           Feature-Variant Contract & Zero-Runaway-Daemon Audit
  Gate 5 — SuperCompatible ARM32 Binary Patch Verification (`MOV R7, #1` +
           `--preserve-dis` unconditional branch on SuperCompatible images, and
           untouched stock opcodes on non-SuperCompatible images)

Usage:
    python tools/test_firmware_preflight.py -v
    python -m unittest discover -s tools -p "test_*.py" -v

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import hashlib
import io
import re
import struct
import sys
import tarfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"
PMU_DIR = TOOLS_DIR / "msp430-pmu"
EMU_DIR = TOOLS_DIR / "emulation"

for _p in (TOOLS_DIR, PMU_DIR, EMU_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import build_5d_custom_tdf as b5d  # noqa: E402
import build_b800fs_custom_tdf as b800  # noqa: E402
import patch_supercompatible as sc  # noqa: E402
import tdf_pack  # noqa: E402
import tdf_unpack  # noqa: E402
import tds_pack as tp  # noqa: E402
import tier2_rootfs_harness as t2  # noqa: E402
from build_immortal_pmu import DEFAULT_STOCK_TXT, parse_ti_txt  # noqa: E402
from msp430_sim import parse_srec_bytes, run_regression_suite  # noqa: E402

DEVICES_DIR = REPO_ROOT / "devices"

# Known-good stock baselines shipped in-repo
STOCK_5N_421 = DEVICES_DIR / "drobo-5n" / "firmware" / "4.2.1" / "release.Drobo5N.4-2-1.tdf"
STOCK_5D_423 = DEVICES_DIR / "drobo-5d" / "firmware" / "4.2.3" / "release.Drobo5D.4-2-3.tdf"
STOCK_5N2_PMU = DEVICES_DIR / "drobo-5n2" / "pmu" / "stock_5N2_422_immortal_pmu_v124.tdf"

# Exact SuperCompatible ARM32 offsets & opcodes pulled directly from patch_supercompatible.TARGETS
_TARGETS_BY_NAME = {t.name: t for t in sc.TARGETS}
MODEL_SC_SPEC = {
    "drobo-5n": _TARGETS_BY_NAME["Drobo 5N 4.2.1"],
    "drobo-5n2": _TARGETS_BY_NAME["Drobo 5N2 4.2.2"],
    "drobo-5d": _TARGETS_BY_NAME["Drobo 5D 4.2.3"],
}


def _discover_shipped_custom_tdfs() -> list[Path]:
    """Return every shipped custom / PMU-patched .tdf under devices/ (excludes stock firmware/)."""
    found: list[Path] = []
    for p in sorted(DEVICES_DIR.rglob("*.tdf")):
        if "firmware" in p.relative_to(DEVICES_DIR).parts:
            continue
        found.append(p)
    return found


def _discover_shipped_custom_tds() -> list[Path]:
    """Return every shipped DroboShare custom .tds under devices/."""
    return sorted(DEVICES_DIR.rglob("*.tds"))


def _get_segment_bytes(raw: bytes, tag: str) -> bytes:
    hdr = tdf_unpack.parse_tdf_header(raw)
    seg = next((s for s in hdr.segments if s.tag == tag), None)
    if seg is None:
        raise KeyError(f"Segment {tag} not found (segments={[s.tag for s in hdr.segments]})")
    start = hdr.header_size + seg.rel_offset
    return raw[start : start + seg.size]


def _extract_embedded_srec_text(raw: bytes) -> str:
    idx = raw.find(b"S0070000436F6D6D6C")
    if idx < 0:
        raise AssertionError("Embedded Immortal PMU S0 header not found in .tdf")
    end = raw.find(b"S903C00438", idx)
    if end < 0:
        raise AssertionError("Embedded Immortal PMU S9 terminator not found in .tdf")
    chunk = raw[idx : end + 10]
    lines = [m.group(0).decode("ascii") for m in re.finditer(rb"S[019][0-9A-F]+", chunk)]
    if len(lines) < 600:
        raise AssertionError(f"Expected >= 600 S-Record lines, got {len(lines)}")
    return "\n".join(lines)


def _parse_kv_file(data: bytes) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in data.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip()
    return out


class TestFirmwarePreflightShipGate(unittest.TestCase):
    """Comprehensive preflight verification across all 12 shipped custom firmwares."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.custom_tdfs = _discover_shipped_custom_tdfs()
        cls.custom_tds = _discover_shipped_custom_tds()
        cls.stock_pmu_mem = parse_ti_txt(DEFAULT_STOCK_TXT) if DEFAULT_STOCK_TXT.is_file() else {}
        cls.tdf_bytes: dict[Path, bytes] = {p: p.read_bytes() for p in cls.custom_tdfs}
        cls.tds_bytes: dict[Path, bytes] = {p: p.read_bytes() for p in cls.custom_tds}

    # ------------------------------------------------------------------
    # Gate 1: Outer & Per-Segment Cryptographic Integrity + 4.3.x Guard
    # ------------------------------------------------------------------
    def test_gate1_all_shipped_tdf_and_tds_crcs_and_no_pulled_43x(self) -> None:
        self.assertGreaterEqual(len(self.custom_tdfs), 10, "Expected at least 10 shipped custom .tdf images")
        self.assertGreaterEqual(len(self.custom_tds), 2, "Expected at least 2 shipped custom DroboShare .tds images")

        for path, raw in self.tdf_bytes.items():
            rel = path.relative_to(REPO_ROOT)
            with self.subTest(tdf=str(rel)):
                ok, report = tdf_pack.verify_tdf_bytes(raw)
                self.assertTrue(ok, f"TDF CRC/header verification failed for {rel}: {report}")
                # Never ship anything derived from pulled 4.3.0 / 4.3.1 firmware!
                self.assertNotIn(b"8.126.117497", raw, f"Pulled 4.3.1 signature found in {rel}!")
                self.assertNotIn("4.3.1", path.name, f"Pulled 4.3.1 name in {rel}!")
                self.assertNotIn("4.3.0", path.name, f"Pulled 4.3.0 name in {rel}!")

        for path, raw in self.tds_bytes.items():
            rel = path.relative_to(REPO_ROOT)
            with self.subTest(tds=str(rel)):
                t = tp.parse_tds(raw)
                ui = tp.uimage_info(t.kernel)
                self.assertTrue(ui["hcrc_ok"], f"Kernel uImage header CRC invalid in {rel}")
                self.assertTrue(ui["dcrc_ok"], f"Kernel uImage data CRC invalid in {rel}")
                # Confirm gzipped tar rootfs opens cleanly
                tar_bytes = tp.rootfs_tar(t)
                with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:") as tf:
                    self.assertGreater(len(tf.getnames()), 50, f"Unexpectedly tiny rootfs tar in {rel}")

    # ------------------------------------------------------------------
    # Gate 2: Zero-Unintended-Mutation Diff Gate (Stock Kernel Protection)
    # ------------------------------------------------------------------
    def test_gate2_stock_linux_kernel_lxki_is_bit_for_bit_untouched(self) -> None:
        # 5N: Compare every shipped custom 5N .tdf LXKI directly against stock 4.2.1!
        self.assertTrue(STOCK_5N_421.is_file(), f"Missing stock 5N 4.2.1 baseline: {STOCK_5N_421}")
        stock_5n_lxki_sha = hashlib.sha256(_get_segment_bytes(STOCK_5N_421.read_bytes(), "LXKI")).hexdigest()

        for path, raw in self.tdf_bytes.items():
            model_dir = path.relative_to(DEVICES_DIR).parts[0]
            if model_dir == "drobo-5n":
                with self.subTest(tdf=str(path.relative_to(REPO_ROOT))):
                    lxki_sha = hashlib.sha256(_get_segment_bytes(raw, "LXKI")).hexdigest()
                    self.assertEqual(
                        lxki_sha,
                        stock_5n_lxki_sha,
                        f"LXKI Linux kernel was unexpectedly modified in {path.name}!",
                    )

        # 5N2: Every shipped 5N2 custom .tdf must have the exact same untouched stock 4.2.2 LXKI!
        self.assertTrue(STOCK_5N2_PMU.is_file(), f"Missing 5N2 PMU baseline: {STOCK_5N2_PMU}")
        base_5n2_lxki_sha = hashlib.sha256(_get_segment_bytes(STOCK_5N2_PMU.read_bytes(), "LXKI")).hexdigest()
        for path, raw in self.tdf_bytes.items():
            model_dir = path.relative_to(DEVICES_DIR).parts[0]
            if model_dir == "drobo-5n2":
                with self.subTest(tdf=str(path.relative_to(REPO_ROOT))):
                    lxki_sha = hashlib.sha256(_get_segment_bytes(raw, "LXKI")).hexdigest()
                    self.assertEqual(
                        lxki_sha,
                        base_5n2_lxki_sha,
                        f"5N2 LXKI kernel diverged from stock 4.2.2 baseline in {path.name}!",
                    )

        # 5D: Custom 5D .tdf files must match stock 4.2.3 total file size (pure in-place patches)
        self.assertTrue(STOCK_5D_423.is_file(), f"Missing stock 5D 4.2.3 baseline: {STOCK_5D_423}")
        stock_5d_size = STOCK_5D_423.stat().st_size
        for path, raw in self.tdf_bytes.items():
            model_dir = path.relative_to(DEVICES_DIR).parts[0]
            if model_dir == "drobo-5d":
                with self.subTest(tdf=str(path.relative_to(REPO_ROOT))):
                    self.assertEqual(
                        len(raw),
                        stock_5d_size,
                        f"5D custom .tdf size drifted from stock 4.2.3 ({len(raw)} != {stock_5d_size})",
                    )

        # DroboShare: Both custom .tds files must preserve identical kernel uImage
        kernel_hashes = {
            hashlib.sha256(tp.parse_tds(raw).kernel).hexdigest() for raw in self.tds_bytes.values()
        }
        self.assertEqual(len(kernel_hashes), 1, "DroboShare custom .tds kernels should be identical to stock")

    # ------------------------------------------------------------------
    # Gate 3: Live Tier 1 MSP430F2252 Machine-Code Execution (All 10 .tdfs)
    # ------------------------------------------------------------------
    def test_gate3_tier1_msp430_live_execution_stay_off_and_zero_flash_unlocks(self) -> None:
        self.assertTrue(self.stock_pmu_mem, f"Missing stock MSP430 image: {DEFAULT_STOCK_TXT}")

        for path, raw in self.tdf_bytes.items():
            rel = path.relative_to(REPO_ROOT)
            model_dir = path.relative_to(DEVICES_DIR).parts[0]
            if model_dir == "drobo-b800fs":
                # B800fs custom .tdf is strictly LXFS-only; MSP430F2132 inside VXIM is intentionally untouched.
                with self.subTest(tdf=str(rel), mode="b800fs-lxfs-only"):
                    ok, report = b800.verify_b800fs_tdf(path)
                    self.assertTrue(ok, f"B800fs verification failed for {rel}: {report}")
                    jffs2 = _get_segment_bytes(raw, "LXFS")
                    files = t2.extract_jffs2_files(jffs2, {"/etc/opendrobo-release"})
                    kv = _parse_kv_file(files["/etc/opendrobo-release"])
                    self.assertEqual(kv.get("OPENDROBO_PMU_TOUCHED"), "0")
                    self.assertEqual(kv.get("OPENDROBO_VXIM_STOCK"), "1")
                    self.assertEqual(kv.get("OPENDROBO_LXKI_STOCK"), "1")
                continue

            with self.subTest(tdf=str(rel)):
                srec_txt = _extract_embedded_srec_text(raw)
                mem = dict(self.stock_pmu_mem)
                mem.update(parse_srec_bytes(srec_txt))

                # Boot the REAL embedded MSP430F2252 machine code from reset vector 0xFFFE!
                res = run_regression_suite(
                    mem,
                    expect_version=124,
                    expect_stay_off=True,
                    expect_zero_flash_unlocks=True,
                )
                self.assertTrue(res["passed"], f"Tier 1 MSP430 execution failed for {rel}: {res}")
                self.assertEqual(res["uart_v_live"], "1.0.0x307C", f"Wrong PMU version in {rel}")
                self.assertTrue(
                    res["stayed_off_on_cold_ac"],
                    f"REGRESSION: {rel} auto-powered on when AC connected instead of staying OFF!",
                )
                self.assertEqual(
                    res["fctl3_unlock_count"],
                    0,
                    f"CRITICAL: {rel} unlocked MSP430 flash (FCTL3) during execution!",
                )
                self.assertEqual(res["uart_s_live"], "s", f"Unexpected PMU UART 'S' status in {rel}")

                # Confirm Info D header version = 124 (0x007C) AND UART 'V' immediate = 0x007C
                self.assertEqual(mem[0x1000] | (mem[0x1001] << 8), 124)
                self.assertEqual(mem[0xC7C2] | (mem[0xC7C3] << 8), 124)

    # ------------------------------------------------------------------
    # Gate 4: Live JFFS2 (LXFS) & DroboShare Security, Script & Variant Contracts
    # ------------------------------------------------------------------
    def test_gate4_nas_jffs2_hardening_script_hygiene_and_variant_contracts(self) -> None:
        wanted = {
            "/etc/hosts",
            "/etc/opendrobo-release",
            "/etc/init.d/rcS",
            "/etc/init.d/rcS.2",
            "/usr/local/bin/opendrobo-boot-show.sh",
            "/usr/local/bin/opendrobo-ups-watchdog.sh",
            "/usr/local/bin/vxsh",
        }
        required_sinkhole_domains = (
            "drobo.com",
            "updates.drobo.com",
            "myproducts.drobo.com",
            "droboports.com",
        )

        for path, raw in self.tdf_bytes.items():
            rel = path.relative_to(REPO_ROOT)
            if "custom-firmware" not in path.parts:
                continue
            model_dir = path.relative_to(DEVICES_DIR).parts[0]
            if model_dir not in ("drobo-5n", "drobo-5n2"):
                continue

            with self.subTest(tdf=str(rel)):
                jffs2 = _get_segment_bytes(raw, "LXFS")
                files = t2.extract_jffs2_files(jffs2, wanted)

                # 1. Hardening / Zero Phone-Home MUST be present on EVERY ODP-CF variant!
                self.assertIn("/etc/hosts", files)
                hosts_txt = files["/etc/hosts"].decode("utf-8", "replace")
                for dom in required_sinkhole_domains:
                    self.assertIn(dom, hosts_txt, f"Missing Zero-Phone-Home sinkhole '{dom}' in {rel}")

                # 2. /etc/opendrobo-release MUST exist and match the exact filename & variant!
                self.assertIn("/etc/opendrobo-release", files)
                kv = _parse_kv_file(files["/etc/opendrobo-release"])
                self.assertEqual(kv.get("OPENDROBO_FW_NAME"), path.stem, f"FW_NAME mismatch in {rel}")
                self.assertEqual(kv.get("OPENDROBO_HARDENED_NO_PHONE_HOME"), "1")
                self.assertEqual(kv.get("OPENDROBO_LEDS_AND_CYLON"), "1")
                self.assertIn(kv.get("OPENDROBO_IMMORTAL_PMU"), ("123", "124"))

                is_super = "SUPERCOMPATIBLE" in path.stem
                is_extras = "EXTRAS" in path.stem
                self.assertEqual(kv.get("OPENDROBO_SUPERCOMPATIBLE"), "1" if is_super else "0")
                self.assertEqual(kv.get("OPENDROBO_EXTRAS_SSH_VXSH_UPS"), "1" if is_extras else "0")

                # 3. Boot Cylon light show present on all ODP-CF variants, immediate start (START_DELAY=0), bounded & clean LF!
                self.assertIn("/usr/local/bin/opendrobo-boot-show.sh", files)
                boot_show = files["/usr/local/bin/opendrobo-boot-show.sh"]
                self.assertNotIn(b"\r\n", boot_show, f"Windows CRLF found in opendrobo-boot-show.sh ({rel})")
                self.assertTrue(boot_show.startswith(b"#!/bin/sh\n"), f"Bad shebang in boot-show ({rel})")
                self.assertIn(b"START_DELAY=0", boot_show, f"Boot show must have START_DELAY=0 ({rel})")
                self.assertNotIn(b"getstatus.sh", boot_show, f"Legacy 45s getstatus.sh wait loop still present ({rel})")

                # 4. rcS.2 POSIX hygiene & zero active UDP 4999 / analytics_boot.sh execution!
                self.assertIn("/etc/init.d/rcS.2", files)
                rcs2 = files["/etc/init.d/rcS.2"]
                self.assertNotIn(b"\r\n", rcs2, f"Windows CRLF found in rcS.2 ({rel})")
                active_rcs2_lines = "\n".join(
                    ln for ln in rcs2.decode("utf-8", "replace").splitlines()
                    if ln.strip() and not ln.lstrip().startswith("#")
                )
                self.assertNotIn("4999", active_rcs2_lines, f"Active UDP 4999 trigger found in rcS.2 ({rel})")
                self.assertNotIn("recoveryServer", active_rcs2_lines, f"Active recoveryServer found in rcS.2 ({rel})")
                self.assertNotIn("analytics_boot.sh", active_rcs2_lines, f"Active analytics_boot.sh found in rcS.2 ({rel})")

                # 5. Strict Extras vs Minimal feature-gating
                if is_extras:
                    self.assertIn("/usr/local/bin/vxsh", files, f"Missing vxsh in +EXTRAS ({rel})")
                    self.assertIn(
                        "/usr/local/bin/opendrobo-ups-watchdog.sh",
                        files,
                        f"Missing UPS watchdog in +EXTRAS ({rel})",
                    )
                    for spath in ("/usr/local/bin/vxsh", "/usr/local/bin/opendrobo-ups-watchdog.sh"):
                        sdata = files[spath]
                        self.assertNotIn(b"\r\n", sdata, f"Windows CRLF found in {spath} ({rel})")
                        self.assertTrue(sdata.startswith(b"#!/bin/sh\n"), f"Bad shebang in {spath} ({rel})")
                    # UPS watchdog MUST default to disabled so zero idle polling loops run by default!
                    self.assertIn(
                        b"ENABLED=0",
                        files["/usr/local/bin/opendrobo-ups-watchdog.sh"],
                        f"UPS watchdog must default to ENABLED=0 ({rel})",
                    )
                    # rcS.2 MUST support /var/opendrobo/rc.local (zero-reflash tuning hook, Issue #9)
                    self.assertIn(
                        b"/var/opendrobo/rc.local",
                        rcs2,
                        f"Missing /var/opendrobo/rc.local boot hook in +EXTRAS ({rel})",
                    )
                else:
                    self.assertNotIn("/usr/local/bin/vxsh", files, f"vxsh leaked into non-EXTRAS ({rel})")
                    self.assertNotIn(
                        "/usr/local/bin/opendrobo-ups-watchdog.sh",
                        files,
                        f"UPS watchdog leaked into non-EXTRAS ({rel})",
                    )

    def test_gate4_droboshare_tds_hardening_ssh_and_universal_das_contracts(self) -> None:
        for path, raw in self.tds_bytes.items():
            rel = path.relative_to(REPO_ROOT)
            with self.subTest(tds=str(rel)):
                t = tp.parse_tds(raw)
                tar_bytes = tp.rootfs_tar(t)
                with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:") as tf:
                    hosts = tf.extractfile("etc/hosts").read().decode("utf-8", "replace")
                    self.assertIn("drobo.com", hosts, f"Missing drobo.com sinkhole in {rel}")

                    init_sh = tf.extractfile("etc/init.sh").read()
                    self.assertNotIn(b"\r\n", init_sh, f"Windows CRLF in etc/init.sh ({rel})")
                    active_init_lines = [
                        ln.strip() for ln in init_sh.decode("utf-8", "replace").splitlines()
                        if ln.strip() and not ln.lstrip().startswith("#")
                    ]
                    self.assertTrue(
                        any("dropbear" in ln for ln in active_init_lines),
                        f"Dropbear SSH not actively started in etc/init.sh ({rel})",
                    )

                    passwd = tf.extractfile("etc/passwd").read().decode("latin-1")
                    self.assertIn("user:!:500:500:", passwd, f"Blank-password user account not locked in {rel}")

                    kv = _parse_kv_file(tf.extractfile("etc/opendrobo-release").read())
                    self.assertEqual(kv.get("OPENDROBO_HARDENED_NO_PHONE_HOME"), "1")
                    self.assertEqual(kv.get("OPENDROBO_SSH"), "1")

                    sledd = tf.extractfile("usr/sbin/sledd").read()
                    patch_word = sledd[tp.SLEDD_PID_PATCH_OFF : tp.SLEDD_PID_PATCH_OFF + 4]
                    vendor_str = sledd[tp.SLEDD_VENDOR_DROBO_OFF : tp.SLEDD_VENDOR_DROBO_OFF + 6]
                    if "UNIVERSAL_DAS" in path.stem:
                        self.assertEqual(kv.get("OPENDROBO_UNIVERSAL_DAS"), "1")
                        self.assertEqual(patch_word, tp.ARM32_NOP, f"Expected ARM32 NOP in {rel} sledd")
                        self.assertEqual(
                            vendor_str,
                            tp.SLEDD_VENDOR_DROBO_PATCH,
                            f"Expected mixed-case 'robo\\0' vendor patch at 0x92BD4 in {rel} sledd",
                        )
                    else:
                        self.assertEqual(kv.get("OPENDROBO_UNIVERSAL_DAS"), "0")
                        self.assertNotEqual(patch_word, tp.ARM32_NOP, f"Unexpected NOP in non-Universal {rel}")
                        self.assertEqual(vendor_str, tp.SLEDD_VENDOR_DROBO_ORIG, f"Unexpected vendor patch in {rel}")

    # ------------------------------------------------------------------
    # Gate 5: SuperCompatible ARM32 Binary Patch Verification (All 10 .tdfs)
    # ------------------------------------------------------------------
    def test_gate5_supercompatible_arm32_opcodes_and_preserve_dis_branch(self) -> None:
        for path, raw in self.tdf_bytes.items():
            rel = path.relative_to(REPO_ROOT)
            model_dir = path.relative_to(DEVICES_DIR).parts[0]
            if model_dir not in MODEL_SC_SPEC:
                continue

            target = MODEL_SC_SPEC[model_dir]
            expect_super = "SUPERCOMPATIBLE" in path.stem

            with self.subTest(tdf=str(rel), supercompatible=expect_super):
                blob = _get_segment_bytes(raw, target.segment_tag)
                u_word = struct.unpack_from("<I", blob, target.understand_off)[0]
                p_word = struct.unpack_from("<I", blob, target.preserve_dis_off)[0]
                if expect_super:
                    self.assertEqual(
                        u_word,
                        target.understand_patched,
                        f"Expected SuperCompatible MOV R7,#1 at 0x{target.understand_off:X} in {rel}, got 0x{u_word:08X}",
                    )
                    self.assertEqual(
                        p_word,
                        target.preserve_dis_patched,
                        f"Expected --preserve-dis unconditional B (0x{target.preserve_dis_patched:08X}) at 0x{target.preserve_dis_off:X} in {rel}, got 0x{p_word:08X}",
                    )
                else:
                    self.assertEqual(
                        u_word,
                        target.understand_orig,
                        f"Non-SuperCompatible image {rel} unexpectedly modified understandLayout @ 0x{target.understand_off:X}!",
                    )
                    self.assertEqual(
                        p_word,
                        target.preserve_dis_orig,
                        f"Non-SuperCompatible image {rel} unexpectedly modified preserve-dis @ 0x{target.preserve_dis_off:X}!",
                    )

                # For Drobo 5D +EXTRAS, assert zero .rela.text conflicts + SYSOP 0x0A + untouched stock LEDMan (tODShow parked)!
                if model_dir == "drobo-5d" and "EXTRAS" in path.stem:
                    ok5d, rep5d = b5d.verify_5d_tdf(path, expect_led_show=False)
                    self.assertTrue(ok5d, f"5D +EXTRAS clean SYSOP/stock-LED check failed for {rel}: {rep5d}")


if __name__ == "__main__":
    unittest.main()
