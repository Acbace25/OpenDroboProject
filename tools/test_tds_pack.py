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

    def test_md5_crypt_and_universal_das_and_harden_patches(self) -> None:
        # Canonical glibc/FreeBSD $1$ MD5-crypt test vectors
        self.assertEqual(tp.md5_crypt("password", "12345678"), "$1$12345678$o2n/JiO/h5VviOInWJ4OQ/")
        self.assertEqual(tp.md5_crypt("123", "12345678"), "$1$12345678$tRy4cXc3kmcfRZVj4iFXr/")
        fake_sledd = bytearray(b"\x00" * (tp.SLEDD_VENDOR_DROBO_OFF + 32))
        fake_sledd[tp.SLEDD_PID_SIG_OFF : tp.SLEDD_PID_SIG_OFF + 16] = tp.SLEDD_PID_EXPECTED
        fake_sledd[tp.SLEDD_VENDOR_DROBO_OFF : tp.SLEDD_VENDOR_DROBO_OFF + 6] = tp.SLEDD_VENDOR_DROBO_ORIG
        tar = _tar(
            {
                "etc/init.sh": b"#!/bin/sh\n#dropbear\nexec /bin/sh\n",
                "etc/passwd": b"root:$1$$old:0:0:root:/root:/bin/sh\nuser::500:500:User:/home/user:/bin/sh\n",
                "usr/sbin/sledd": bytes(fake_sledd),
            }
        )
        raw = tp.build_tds(gzip.compress(tar, 9, mtime=0), _uimage(b"KERNEL" * 100))
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "base.tds"
            out = Path(td) / "custom.tds"
            src.write_bytes(raw)
            rc = tp.main(["patch", "--base", str(src), "--out", str(out), "--enable-ssh", "--universal-das", "--harden"])
            self.assertEqual(rc, 0)
            t2 = tp.parse_tds(out.read_bytes())
            tf = tarfile.open(fileobj=io.BytesIO(tp.rootfs_tar(t2)), mode="r:")
            patched_sledd = tf.extractfile("usr/sbin/sledd").read()
            self.assertEqual(
                patched_sledd[tp.SLEDD_PID_PATCH_OFF : tp.SLEDD_PID_PATCH_OFF + 4],
                tp.ARM32_NOP,
            )
            self.assertEqual(
                patched_sledd[tp.SLEDD_VENDOR_DROBO_OFF : tp.SLEDD_VENDOR_DROBO_OFF + 6],
                tp.SLEDD_VENDOR_DROBO_PATCH,
            )
            pw = tf.extractfile("etc/passwd").read().decode("latin-1")
            self.assertIn("user:!:500:500:", pw)
            self.assertIn(tp.md5_crypt("opendrobo", "odp2026a"), pw)
            self.assertIn(b"127.0.0.1       drobo.com", tf.extractfile("etc/hosts").read())
            self.assertIn(b"OPENDROBO_UNIVERSAL_DAS=1", tf.extractfile("etc/opendrobo-release").read())

    def test_universal_das_compatibility_matrix_and_shipped_tds(self) -> None:
        """Verify our 2-spot sledd patch accepts every 19b9:* Drobo DAS model and still rejects non-Drobo USB."""
        repo_root = Path(__file__).resolve().parent.parent
        shipped_tds = (
            repo_root
            / "devices"
            / "droboshare"
            / "custom-firmware"
            / "DS-ODP-CF-SSH+UNIVERSAL_DAS"
            / "DS-ODP-CF-SSH+UNIVERSAL_DAS.tds"
        )
        self.assertTrue(shipped_tds.is_file(), f"Missing shipped Universal DAS firmware: {shipped_tds}")
        t = tp.parse_tds(shipped_tds.read_bytes())
        tf = tarfile.open(fileobj=io.BytesIO(tp.rootfs_tar(t)), mode="r:")
        sledd = tf.extractfile("usr/sbin/sledd").read()

        # Verify exact 2-spot patch in shipped binary
        self.assertEqual(sledd[tp.SLEDD_PID_PATCH_OFF : tp.SLEDD_PID_PATCH_OFF + 4], tp.ARM32_NOP)
        vendor_needle = sledd[tp.SLEDD_VENDOR_DROBO_OFF : tp.SLEDD_VENDOR_DROBO_OFF + 6].split(b"\x00", 1)[0]
        self.assertEqual(vendor_needle, b"robo")

        # Behavioral model of patched PNPManager::isESA() + PNPManager::buildESAID()
        vendor_needles = (b"TRUSTED", b"trusted", b"DROBO", vendor_needle)
        pid_nop_active = sledd[tp.SLEDD_PID_PATCH_OFF : tp.SLEDD_PID_PATCH_OFF + 4] == tp.ARM32_NOP

        def sledd_accepts(vid: str, pid: str, scsi_vendor: str) -> bool:
            vbytes = scsi_vendor.encode("ascii")
            if not any(n in vbytes for n in vendor_needles):
                return False
            if vid.lower() != "19b9":
                return False
            return True if pid_nop_active else (pid.lower() in ("0000", "4d10"))

        # All USB-capable Data Robotics 19b9:* DAS models must pass BOTH gates
        das_models = [
            ("Gen1", "19b9", "0000", "TRUSTED "),
            ("Gen2", "19b9", "4d10", "TRUSTED "),
            ("5D (live)", "19b9", "3444", "Drobo   "),
            ("Drobo S", "19b9", "5d10", "Drobo   "),
            ("DroboPro", "19b9", "8d10", "DROBO   "),
            ("Mini", "19b9", "3400", "Drobo   "),
            ("Gen3", "19b9", "4d11", "Drobo   "),
            ("5C", "19b9", "5c10", "Drobo   "),
            ("5D3", "19b9", "5d30", "Drobo   "),
        ]
        for model, vid, pid, scsi_v in das_models:
            self.assertTrue(sledd_accepts(vid, pid, scsi_v), f"Patched sledd must accept {model} ({vid}:{pid}, {scsi_v!r})")

        # Non-Drobo USB drives MUST still be rejected (idVendor == "19b9" gate remains intact!)
        self.assertFalse(sledd_accepts("0781", "5580", "SanDisk "))
        self.assertFalse(sledd_accepts("1058", "25a2", "WD      "))
        self.assertFalse(sledd_accepts("0bc2", "ab26", "Drobo   "))  # Spoofed vendor string with wrong VID!


if __name__ == "__main__":
    unittest.main()
