"""Unit tests for Emulation Tier 2 (`tier2_rootfs_harness.py`) & Tier 3 (`tier3_unicorn_oracle.py`)."""

from __future__ import annotations

import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
EMU_DIR = REPO_ROOT / "tools" / "emulation"
if str(EMU_DIR) not in sys.path:
    sys.path.insert(0, str(EMU_DIR))

import tier2_rootfs_harness as t2  # noqa: E402
import tier3_unicorn_oracle as t3  # noqa: E402


def _pad4(buf: bytearray) -> None:
    rem = len(buf) % 4
    if rem:
        buf.extend(b"\xff" * (4 - rem))


def _make_jffs2_dirent(endian: str, pino: int, ver: int, ino: int, name: str) -> bytes:
    nb = name.encode("utf-8")
    totlen = 40 + len(nb)
    hdr = struct.pack(endian + "HHII", t2.JFFS2_MAGIC, t2.JFFS2_NODETYPE_DIRENT, totlen, 0)
    body = struct.pack(endian + "IIIIB3xII", pino, ver, ino, 0, len(nb), 0, 0)
    out = bytearray(hdr + body + nb)
    _pad4(out)
    return bytes(out)


def _make_jffs2_inode(endian: str, ino: int, ver: int, data: bytes, compress_zlib: bool = True) -> bytes:
    if compress_zlib:
        payload = zlib.compress(data)
        compr = t2.JFFS2_COMPR_ZLIB
    else:
        payload = data
        compr = t2.JFFS2_COMPR_NONE
    totlen = 68 + len(payload)
    hdr = struct.pack(endian + "HHII", t2.JFFS2_MAGIC, t2.JFFS2_NODETYPE_INODE, totlen, 0)
    # offsets 12..67: ino(12), ver(16), mode(20), uid(24), gid(26), isize(28),
    # atime(32), mtime(36), ctime(40), offset(44), csize(48), dsize(52),
    # compr(56), usercompr(57), flags(58), data_crc(60), node_crc(64)
    body = struct.pack(
        endian + "IIIHHIIIIIIIBBHII",
        ino,
        ver,
        0o100644,
        0,
        0,
        len(data),
        0,
        0,
        0,
        0,
        len(payload),
        len(data),
        compr,
        0,
        0,
        0,
        0,
    )
    out = bytearray(hdr + body + payload)
    _pad4(out)
    return bytes(out)


class EmulationTiers2And3Tests(unittest.TestCase):
    def test_tier2_big_endian_and_little_endian_jffs2_extraction(self) -> None:
        """Verify auto-detected Big-Endian (B1200i MIPS) AND Little-Endian (5N/5N2 ARM) JFFS2."""
        for endian, expected_label in ((">", "big"), ("<", "little")):
            img = bytearray()
            # /etc (ino 2), /etc/init.d (ino 3), /etc/init.d/rcS (ino 4), /var (ino 5), /var/labmode (ino 6), /vxWorks (ino 7)
            img += _make_jffs2_dirent(endian, 1, 1, 2, "etc")
            img += _make_jffs2_dirent(endian, 2, 1, 3, "init.d")
            img += _make_jffs2_dirent(endian, 3, 1, 4, "rcS")
            img += _make_jffs2_dirent(endian, 1, 1, 5, "var")
            img += _make_jffs2_dirent(endian, 5, 1, 6, "labmode")
            img += _make_jffs2_dirent(endian, 1, 1, 7, "vxWorks")
            # Version 1 + Version 2 overwrite of /etc/init.d/rcS (latest version must win!)
            img += _make_jffs2_inode(endian, 4, 1, b"#!/bin/sh\necho OLD\n", compress_zlib=False)
            img += _make_jffs2_inode(endian, 4, 2, b"#!/bin/sh\necho B1200I_OK\n", compress_zlib=True)
            img += _make_jffs2_inode(endian, 6, 1, b"LABMODE=1\n", compress_zlib=True)
            img += _make_jffs2_inode(endian, 7, 1, b"\x7fELF_FAKE_VXWORKS", compress_zlib=True)

            blob = bytes(img)
            self.assertEqual(t2.detect_jffs2_endian(blob), endian)

            paths = t2.list_jffs2_paths(blob)
            self.assertIn("/etc/init.d/rcS", paths)
            self.assertIn("/var/labmode", paths)
            self.assertIn("/vxWorks", paths)

            extracted = t2.extract_jffs2_files(blob, {"/etc/init.d/rcS", "/var/labmode", "/vxWorks"})
            self.assertEqual(extracted["/etc/init.d/rcS"], b"#!/bin/sh\necho B1200I_OK\n")
            self.assertEqual(extracted["/var/labmode"], b"LABMODE=1\n")
            self.assertEqual(extracted["/vxWorks"], b"\x7fELF_FAKE_VXWORKS")

            rep = t2.audit_rootfs_jffs2(blob)
            self.assertEqual(rep["endian"], expected_label)
            self.assertTrue(rep["has_init_rcs"])
            self.assertTrue(rep["has_b1200i_vxworks"])

    def test_tier2_audits_custom_5n_tdf_and_emits_qemu_kit(self) -> None:
        tdf = (
            REPO_ROOT
            / "devices"
            / "drobo-5n"
            / "custom-firmware"
            / "5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS"
            / "5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf"
        )
        if not tdf.is_file():
            self.skipTest(f"Custom 5N .tdf not present: {tdf}")

        jffs2_bytes = t2.load_lxfs_from_tdf(tdf)
        self.assertGreater(len(jffs2_bytes), 1024 * 1024)

        rep = t2.audit_rootfs_jffs2(jffs2_bytes)
        self.assertEqual(rep["endian"], "little")
        self.assertTrue(rep["zero_phone_home_hosts"], f"Expected Zero Phone-Home in /etc/hosts: {rep}")
        self.assertTrue(rep["has_opendrobo_release"], f"Expected /etc/opendrobo-release: {rep}")
        self.assertTrue(rep["has_boot_cylon_script"], f"Expected Boot Cylon script: {rep}")
        self.assertIn("OPENDROBO_IMMORTAL_PMU=", rep["opendrobo_release"])

        with tempfile.TemporaryDirectory() as td:
            out = t2.emit_qemu_arm_static_kit(Path(td) / "kit", jffs2_bytes[:4096])
            self.assertTrue(out["dockerfile"].is_file())
            self.assertTrue(out["mock_esa"].is_file())
            self.assertTrue(out["test_script"].is_file())
            self.assertIn("qemu-arm-static", out["dockerfile"].read_text(encoding="utf-8"))

    def test_tier3_oracle_resolves_real_5n_runesa_vxe_symbols(self) -> None:
        elf = REPO_ROOT / "devices" / "drobo-5n" / "firmware" / "4.2.1" / "unpacked" / "runesa.vxe"
        if not elf.is_file():
            self.skipTest(f"Unpacked 5N runesa.vxe not present: {elf}")

        res = t3.run_understand_layout_oracle(elf)
        self.assertGreater(res["pt_load_segments"], 0)
        self.assertGreater(res["symbol_count"], 5000)
        self.assertIn("understandLayout", res["understandLayout_symbol"])
        self.assertFalse(res["is_supercompatible_patched"])
        self.assertEqual(len(res["understandLayout_prologue"]), 16)


if __name__ == "__main__":
    unittest.main()
