#!/usr/bin/env python3
"""Unit tests for TDIH v4 (Gen 1 RaptorM), B800fs/FS LXFS builder, and 5N/5N2/B810n builder."""

from __future__ import annotations

import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

_TOOLS_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _TOOLS_DIR.parent
for _p in (str(_REPO_ROOT), str(_TOOLS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import build_5n_5n2_custom_tdf as b5n  # noqa: E402
import build_b800fs_custom_tdf as bb8  # noqa: E402
import tdf_pack  # noqa: E402
import tdf_unpack  # noqa: E402


def _make_synthetic_tdih_v4(payload: bytes = b"RAPTOR_M_VXWORKS_PAYLOAD" * 8) -> bytes:
    """Build a valid 484-byte (0x1E4) TDIH v4 header + payload (Drobo Gen 1 RaptorM)."""
    hdr = bytearray(tdf_pack.TDIH_V4_HEADER_SIZE)
    struct.pack_into(">II4s", hdr, 0x000, tdf_pack.TDIH_V4_HEADER_SIZE, 4, b"TDIH")
    build_tag = 0x00010203
    struct.pack_into(">I", hdr, 0x00C, build_tag)
    hdr[0x010 : 0x010 + 7] = b"RaptorM"
    pay_crc = zlib.crc32(payload) & 0xFFFFFFFF
    struct.pack_into(">II", hdr, 0x02C, len(payload), pay_crc)
    # Minimal 1-segment entry in v4 header at 0x16C (if present in 0x1E4)
    hdr_sig = tdf_pack.compute_tdih_signature(build_tag, len(payload), pay_crc)
    struct.pack_into(">I", hdr, 0x138, hdr_sig)
    hdr_crc = tdf_pack.compute_tdih_header_crc(hdr)
    struct.pack_into(">I", hdr, 0x134, hdr_crc)
    return bytes(hdr) + payload


class TestTdihV4AndNasBuilders(unittest.TestCase):
    def test_tdih_v4_verify_and_unpack(self) -> None:
        raw = _make_synthetic_tdih_v4()
        ok, lines = tdf_pack.verify_tdf_bytes(raw)
        self.assertTrue(ok, "\n".join(lines))
        hdr, segs = tdf_pack.parse_tdf(raw)
        self.assertEqual(len(hdr), 0x1E4)
        self.assertEqual(len(segs), 1)
        self.assertEqual(segs[0][0], "VXIM")
        self.assertEqual(segs[0][2], len(raw) - 0x1E4)
        # Also verify tdf_unpack inspects it cleanly
        parsed = tdf_unpack.parse_tdf_header(raw)
        self.assertEqual(parsed.version, 4)
        self.assertEqual(parsed.header_size, 0x1E4)
        self.assertEqual(parsed.model, "RaptorM")
        self.assertEqual(len(parsed.segments), 1)
        self.assertEqual(parsed.segments[0].tag, "VXIM")

    def test_tdih_v4_corrupt_payload_fails_verification(self) -> None:
        raw = bytearray(_make_synthetic_tdih_v4())
        raw[-1] ^= 0xFF
        ok, _ = tdf_pack.verify_tdf_bytes(bytes(raw))
        self.assertFalse(ok)

    def test_5n_builder_rejects_pulled_43x_and_bad_args(self) -> None:
        with self.assertRaises(ValueError):
            b5n.build_nas_custom_tdf(b"header 8.126.117497 payload", model="5n", tier="immortal")
        with self.assertRaises(ValueError):
            b5n.build_nas_custom_tdf(b"data", model="unknown", tier="immortal")
        with self.assertRaises(ValueError):
            b5n.build_nas_custom_tdf(b"data", model="5n", tier="invalid")

    def test_b800fs_and_fs_model_metadata_and_release_files(self) -> None:
        for model, expected in (
            ("b800fs", b"B800FS-ODP-CF-SSH+HARDENED"),
            ("fs", b"FS-ODP-CF-SSH+HARDENED"),
        ):
            rel = bb8.make_release_content(model)
            sh = bb8.make_status_sh(model)
            self.assertIn(expected, rel)
            self.assertIn(b"OPENDROBO_PMU_TOUCHED=0", rel)
            self.assertTrue(sh.startswith(b"#!/bin/sh\n"))

    def test_fs_127_live_source_roundtrip_if_present(self) -> None:
        fs_zip = (
            _REPO_ROOT.parent
            / "Drobo - SOURCE FOLDER DO NOT ADD OR CHANGE FILES"
            / "Software and firmware"
            / "DroboApps_Full - Dhomas1"
            / "DroboFSFirmware"
            / "Drobo-FS-firmware-1.2.7.zip"
        )
        if not fs_zip.exists():
            self.skipTest("Local stock Drobo FS 1.2.7 archive not present")
        with tempfile.TemporaryDirectory() as td:
            out_tdf = Path(td) / "FS-ODP-CF-SSH+HARDENED.tdf"
            res = bb8.build_b800fs_hardened_tdf(fs_zip, out_tdf, model="fs")
            self.assertEqual(res["model"], "fs")
            self.assertEqual(res["variant"], "FS-ODP-CF-SSH+HARDENED")
            ok, lines = bb8.verify_b800fs_tdf(out_tdf)
            self.assertTrue(ok, "\n".join(lines))


if __name__ == "__main__":
    unittest.main()
