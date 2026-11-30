#!/usr/bin/env python3
"""Offline unit tests for `tools/tdf_pack.py` (.tdf TDIH signing, CRC-32, round-trip & safety guards)."""

from __future__ import annotations

import hashlib
import struct
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
sys.path.insert(0, str(TOOLS_DIR))

import tdf_pack  # noqa: E402


def _make_synthetic_base_hdr(model: str = "5N", build_tag: int = 0x007BBDAF) -> bytes:
    hdr = bytearray(tdf_pack.TDIH_HEADER_SIZE)
    struct.pack_into(">II4sI", hdr, 0x000, tdf_pack.TDIH_HEADER_SIZE, 1, tdf_pack.TDIH_MAGIC, build_tag)
    m = model.encode("ascii")[:28]
    hdr[0x010 : 0x010 + len(m)] = m
    return bytes(hdr)


class TestTdfPack(unittest.TestCase):
    def test_known_official_signatures(self) -> None:
        """Exact `flashCheckSignature` formula proven against official Drobo 5N (5/5) and Drobo 5D (6/6) releases."""
        vectors = [
            # (release, build_tag, payload_size, payload_crc, expected_sig)
            ("5N 3.1.1", 0x0023002D, 50_099_367, 0xB0FD47C9, 0xAAA31346),
            ("5N 4.1.2", 0x00739C98, 53_367_133, 0xD1A992D2, 0xCA757F12),
            ("5N 4.2.1", 0x007BBDAF, 53_588_953, 0xA7F8F416, 0xBC33DA65),
            ("5N 4.3.0", 0x007DCA98, 53_607_167, 0x154A9E36, 0x0E878E54),
            ("5N 4.3.1", 0x007ECAF9, 53_607_167, 0xCA5F185A, 0xD1910859),
            ("5D 3.2.2", 0x00A6309C, 18_799_530, 0xDCA5E774, 0xC59C2C47),
            ("5D 3.5.3", 0x00B663FB, 18_150_881, 0x29AD77DC, 0x308EC1C3),
            ("5D 3.5.4", 0x00B86BB4, 18_151_289, 0x3426A78E, 0x2D0B1B46),
            ("5D 4.1.3", 0x00C49DE2, 21_521_417, 0x6ABC96E0, 0x73B14F0E),
            ("5D 4.2.1", 0x00C5C302, 20_187_316, 0x606DC43E, 0x791D2F8D),
            ("5D 4.2.3", 0x00C7C564, 20_187_920, 0x774DE68E, 0x6E3F08FF),
        ]
        for ver, bt, sz, pcrc, expected in vectors:
            with self.subTest(release=ver):
                self.assertEqual(tdf_pack.compute_tdih_signature(bt, sz, pcrc), expected)

    def test_synthetic_rebuild_and_corruption_detection(self) -> None:
        base_hdr = _make_synthetic_base_hdr()
        segs = [
            ("VXI2", b"VXWORKS_DUMMY_ELF" * 16, 1, 0x007BBDAF),
            ("RTPI", b"RUNESA_DUMMY_VXE" * 16, 1, 0x007BBDAF),
            ("LXKI", b"LINUX_UIMAGE_BIN" * 16, 1, 0x007BBDAF),
            ("LXFS", b"\x85\x19\x01\xe0" + b"JFFS2_ROOTFS" * 32, 1, 0x007BBDAF),
        ]
        built = tdf_pack.rebuild_tdf(base_hdr, segs)
        ok, _ = tdf_pack.verify_tdf_bytes(built)
        self.assertTrue(ok)

        # Flip one payload byte -> must fail verification
        corrupted_payload = bytearray(built)
        corrupted_payload[-1] ^= 0x01
        ok_bad, _ = tdf_pack.verify_tdf_bytes(bytes(corrupted_payload))
        self.assertFalse(ok_bad)

        # Flip one signature byte -> must fail verification
        corrupted_sig = bytearray(built)
        corrupted_sig[0x138] ^= 0x80
        ok_sig, _ = tdf_pack.verify_tdf_bytes(bytes(corrupted_sig))
        self.assertFalse(ok_sig)

    def test_cli_patch_and_uboot_safety_guard(self) -> None:
        base_hdr = _make_synthetic_base_hdr()
        base_tdf = tdf_pack.rebuild_tdf(
            base_hdr,
            [
                ("UBSW", b"UBOOT_ORIG" * 8, 1, 0x0023002D),
                ("LXFS", b"ROOTFS_ORIG" * 8, 1, 0x0023002D),
            ],
            build_tag=0x0023002D,
        )
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            base_p = tdp / "base.tdf"
            new_fs = tdp / "new_fs.jffs2"
            out_p = tdp / "patched.tdf"
            base_p.write_bytes(base_tdf)
            new_fs.write_bytes(b"ROOTFS_CUSTOM_SSH" * 12)

            # Replacing LXFS succeeds and verifies cleanly
            rc = tdf_pack.main(["patch", "--base", str(base_p), "--replace", f"LXFS={new_fs}", "--out", str(out_p)])
            self.assertEqual(rc, 0)
            ok, _ = tdf_pack.verify_tdf_bytes(out_p.read_bytes())
            self.assertTrue(ok)

            # Replacing UBSW without --allow-uboot MUST be refused
            out_ub = tdp / "patched_ub.tdf"
            rc_ub = tdf_pack.main(["patch", "--base", str(base_p), "--replace", f"UBSW={new_fs}", "--out", str(out_ub)])
            self.assertNotEqual(rc_ub, 0)
            self.assertFalse(out_ub.exists())

            # Replacing 5D/Mini U-Boot tags (UBBB / UBWH) without --allow-uboot MUST also be refused
            base_5d = tdf_pack.rebuild_tdf(
                _make_synthetic_base_hdr(model="5D/Mini", build_tag=0x00C49DE2),
                [
                    ("UBBB", b"UBOOT_5D" * 8, 1, 0x00C49DE2),
                    ("UBWH", b"UBOOT_MINI" * 8, 1, 0x00C49DE2),
                    ("VXIM", b"VXWORKS_5D" * 8, 1, 0x00C49DE2),
                ],
                build_tag=0x00C49DE2,
            )
            base_5d_p = tdp / "base5d.tdf"
            base_5d_p.write_bytes(base_5d)
            for tag in ("UBBB", "UBWH"):
                out_5d_ub = tdp / f"patched_{tag}.tdf"
                rc_5d = tdf_pack.main(
                    ["patch", "--base", str(base_5d_p), "--replace", f"{tag}={new_fs}", "--out", str(out_5d_ub)]
                )
                self.assertNotEqual(rc_5d, 0)
                self.assertFalse(out_5d_ub.exists())

    def test_official_firmware_round_trip_if_present(self) -> None:
        """If official 5N/5D .tdf + unpacked/ are present in repo, prove byte-for-byte SHA-256 round-trip."""
        targets = [
            (
                "5N 4.2.1",
                REPO_ROOT / "devices" / "drobo-5n" / "firmware" / "4.2.1" / "release.Drobo5N.4-2-1.tdf",
                REPO_ROOT / "devices" / "drobo-5n" / "firmware" / "4.2.1" / "unpacked",
            ),
            (
                "5D 4.1.3",
                REPO_ROOT / "devices" / "drobo-5d" / "firmware" / "4.1.3" / "release.Drobo5D.4-1-3.tdf",
                REPO_ROOT / "devices" / "drobo-5d" / "firmware" / "4.1.3" / "unpacked",
            ),
            (
                "5D 4.2.3",
                REPO_ROOT / "devices" / "drobo-5d" / "firmware" / "4.2.3" / "release.Drobo5D.4-2-3.tdf",
                REPO_ROOT / "devices" / "drobo-5d" / "firmware" / "4.2.3" / "unpacked",
            ),
        ]
        tested = 0
        with tempfile.TemporaryDirectory() as td:
            for label, tdf_p, unpacked in targets:
                if not (tdf_p.exists() and unpacked.is_dir()):
                    continue
                tested += 1
                with self.subTest(release=label):
                    rebuilt = Path(td) / f"rebuilt_{tested}.tdf"
                    rc = tdf_pack.main(["pack", "--base", str(tdf_p), "--from-dir", str(unpacked), "--out", str(rebuilt)])
                    self.assertEqual(rc, 0)
                    self.assertEqual(
                        hashlib.sha256(tdf_p.read_bytes()).hexdigest(),
                        hashlib.sha256(rebuilt.read_bytes()).hexdigest(),
                    )
        if tested == 0:
            self.skipTest("No official unpacked firmware files present locally")


if __name__ == "__main__":
    unittest.main()
