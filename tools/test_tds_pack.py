#!/usr/bin/env python3
"""Offline unit tests for tools/tds_pack.py (DroboShare .tds / DSIH v1)."""
from __future__ import annotations

import gzip
import io
import struct
import sys
import tarfile
import tempfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tds_pack as tp  # noqa: E402


def _uimage(body: bytes) -> bytes:
    hdr = bytearray(64)
    struct.pack_into(">IIIIIIIBBBB", hdr, 0, tp.UIMAGE_MAGIC, 0, 0, len(body), 0x8000, 0x8000,
                     zlib.crc32(body) & 0xFFFFFFFF, 5, 2, 2, 0)
    hdr[32:32 + 19] = b"Linux-2.6.12.6-arm1"
    hdr[4:8] = struct.pack(">I", zlib.crc32(bytes(hdr)) & 0xFFFFFFFF)
    return bytes(hdr) + body


def _tar(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w", format=tarfile.GNU_FORMAT) as t:
        for n, d in files.items():
            ti = tarfile.TarInfo(n); ti.size = len(d); ti.mode = 0o755
            t.addfile(ti, io.BytesIO(d))
    return out.getvalue()


class TestTdsPack(unittest.TestCase):
    def _sample(self) -> bytes:
        tar = _tar({"etc/init.sh": b"#!/bin/sh\n#dropbear\nexec /bin/sh\n", "version/version": b"1.1.2 [51.14990]\n"})
        return tp.build_tds(gzip.compress(tar, 9, mtime=0), _uimage(b"KERNEL" * 100))

    def test_roundtrip_and_header_layout(self) -> None:
        raw = self._sample()
        self.assertEqual(raw[8:12], b"DSIH")
        self.assertEqual(struct.unpack(">I", raw[:4])[0], 0x118)
        t = tp.parse_tds(raw)
        self.assertEqual(tp.build_tds(t.rootfs, t.kernel, t.build, t.version), raw)
        self.assertFalse(any(t.reserved) or any(t.pad))
        ui = tp.uimage_info(t.kernel)
        self.assertTrue(ui["hcrc_ok"] and ui["dcrc_ok"])
        self.assertEqual((ui["load"], ui["entry"]), (0x8000, 0x8000))

    def test_rejects_bad_magic_and_size(self) -> None:
        raw = bytearray(self._sample())
        bad = bytes(raw[:8]) + b"XXXX" + bytes(raw[12:])
        with self.assertRaises(tp.TdsError):
            tp.parse_tds(bad)
        with self.assertRaises(tp.TdsError):
            tp.parse_tds(bytes(raw) + b"\x00")

    def test_enable_ssh_patch_only_touches_init_sh(self) -> None:
        raw = self._sample()
        t = tp.parse_tds(raw)
        tar = tp.rootfs_tar(t)
        new_tar = tp.patch_tar(tar, tp.enable_ssh_edits(tar))
        tf = tarfile.open(fileobj=io.BytesIO(new_tar))
        self.assertIn(b"\ndropbear\n", tf.extractfile("etc/init.sh").read())
        self.assertEqual(tf.extractfile("version/version").read(), b"1.1.2 [51.14990]\n")
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "a.tds"; out = Path(td) / "b.tds"; src.write_bytes(raw)
            self.assertEqual(tp.main(["patch", "--base", str(src), "--out", str(out), "--enable-ssh"]), 0)
            t2 = tp.parse_tds(out.read_bytes())
            self.assertEqual(t2.kernel, t.kernel)

    def test_fix_uimage_crcs(self) -> None:
        k = bytearray(_uimage(b"abc" * 50)); k[70] ^= 0xFF
        self.assertFalse(tp.uimage_info(bytes(k))["dcrc_ok"])
        self.assertTrue(tp.uimage_info(tp.fix_uimage_crcs(bytes(k)))["dcrc_ok"])


if __name__ == "__main__":
    unittest.main()
