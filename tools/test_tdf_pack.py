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

    def test_drobo5n_leds_encoding_shows_and_labmode_tdf(self) -> None:
        """Verify Drobo 5N LED encoders, all light-show presets (default 'apeshit'), and Lab-Mode .tdf patch."""
        leds_dir = TOOLS_DIR / "drobo5n-leds"
        if str(leds_dir) not in sys.path:
            sys.path.insert(0, str(leds_dir))
        import drobo5n_leds

        # 50% blue capacity = logical LEDs 0..4 -> hw bits 0,4,1,5,2 = 0x37, port1 = 0x00
        self.assertEqual(drobo5n_leds.encode_blue_leds(0b0000011111), (0x37, 0x00))
        self.assertEqual(drobo5n_leds.encode_blue_leds(0x3FF), (0xFF, 0x03))
        self.assertEqual(drobo5n_leds.encode_blue_leds(0x000), (0x00, 0x00))
        self.assertEqual(drobo5n_leds.parse_blue_spec("50%"), 0b0000011111)
        self.assertEqual(drobo5n_leds.parse_blue_spec("0x155"), 0x155)

        # Bay LEDs active-LOW: all green = (0xAA, 0x02), all red = (0x55, 0x01), all amber = (0x00, 0x00)
        self.assertEqual(drobo5n_leds.encode_bay_leds(["green"] * 5), (0xAA, 0x02))
        self.assertEqual(drobo5n_leds.encode_bay_leds(["red"] * 5), (0x55, 0x01))
        self.assertEqual(drobo5n_leds.encode_bay_leds(["amber"] * 5), (0x00, 0x00))
        self.assertEqual(drobo5n_leds.encode_bay_leds(["off"] * 5), (0xFF, 0x03))

        # MSP430 UART2 PWM dimming + stock esa ledLevel scaling
        self.assertEqual(drobo5n_leds.encode_pmu_brightness(25), b"LT25\n")
        self.assertEqual(drobo5n_leds.encode_pmu_brightness(5, immediate=True), b"LA05\n")
        self.assertEqual(drobo5n_leds.pmu_to_esa_ledlevel(0), 1)
        self.assertEqual(drobo5n_leds.pmu_to_esa_ledlevel(31), 64)

        # TCP 5001 TMCmd frame encoding (verified live pcap format with <?xml?> + <Params> + <ESAID>)
        frame = drobo5n_leds.build_tmcmd_frame(26, "<Params><IdentifyInterval>10</IdentifyInterval></Params>", esaid="DRB123")
        self.assertTrue(frame.startswith(b"DRINETTM\x0a\x01\x00\x00"))
        self.assertIn(b"<TMCmd><CmdID>26</CmdID><Params><IdentifyInterval>10</IdentifyInterval></Params><ESAID>DRB123</ESAID></TMCmd>\x00", frame)
        disc = drobo5n_leds.build_discovery_packet()
        self.assertEqual(len(disc), 306)
        self.assertEqual(disc[8:13], b"\x00\x00\x00\x00\xc0")
        self.assertEqual(len(drobo5n_leds.build_login_frame("DRB123")), 16 + 220)

        # Verify ALL light-show presets build valid frames, render ASCII front-panel, and chunk for `esa`
        apeshit_frames = drobo5n_leds.build_preset_frames("apeshit")
        self.assertGreaterEqual(len(apeshit_frames), 50)
        self.assertIn("Act 1/6", apeshit_frames[0].label)
        self.assertIn("Act 6/6", apeshit_frames[-1].label)
        for preset_name in drobo5n_leds.PRESET_DESCRIPTIONS:
            with self.subTest(preset=preset_name):
                frs = drobo5n_leds.build_preset_frames(preset_name)
                self.assertGreater(len(frs), 0)
                panel = drobo5n_leds.render_front_panel(frs[0], use_ansi=False)
                self.assertIn("drobo", panel)
                batches = drobo5n_leds.build_esa_chunk_commands(frs, 0.16)
                self.assertGreater(len(batches), 0)
                self.assertTrue(batches[0][0][0].startswith("ledseq capacity loop 1 "))

        # Default CLI invocation (no subcommand) + test-net must route cleanly in dry-run mode
        self.assertEqual(drobo5n_leds.main(["--cycles", "1", "--dry-run", "--mode", "esa"]), 0)
        self.assertEqual(drobo5n_leds.main(["--cycles", "1", "--preview", "--dry-run", "--no-color"]), 0)
        self.assertEqual(drobo5n_leds.main(["test-net", "--host", "192.168.1.50", "--dry-run"]), 0)

        # End-to-end 1-byte surgical CmdID 51 patch (default!) AND optional --full-labmode on 4.2.1 & 4.3.1
        for ver, expected_off in drobo5n_leds.KNOWN_RUNESA_GATE_OFFSETS.items():
            tdf_p = REPO_ROOT / "devices" / "drobo-5n" / "firmware" / ver / f"release.Drobo5N.{ver.replace('.', '-')}.tdf"
            if not tdf_p.exists():
                continue
            with self.subTest(cmd51_release=ver), tempfile.TemporaryDirectory() as td:
                out_tdf = Path(td) / f"custom_5n_{ver}_cmd51.tdf"
                info = drobo5n_leds.build_labmode_tdf(tdf_p, out_tdf)
                self.assertEqual(info["patch_kind"], "cmd51-1byte")
                self.assertEqual(info["patch_offset"], expected_off)
                ok, _ = tdf_pack.verify_tdf_bytes(out_tdf.read_bytes())
                self.assertTrue(ok)
                # Exact same file size; LITERALLY ONLY 1 SINGLE PAYLOAD BYTE differs (`0x1A -> 0xEA`)!
                orig_raw = tdf_p.read_bytes()
                new_raw = out_tdf.read_bytes()
                self.assertEqual(len(orig_raw), len(new_raw))
                payload_diffs = [
                    i
                    for i in range(tdf_pack.TDIH_HEADER_SIZE, len(orig_raw))
                    if orig_raw[i] != new_raw[i]
                ]
                self.assertEqual(len(payload_diffs), 1)
                self.assertEqual((orig_raw[payload_diffs[0]], new_raw[payload_diffs[0]]), (0x1A, 0xEA))

                # Also verify opt-in --full-labmode (7 changed payload bytes)
                out_full = Path(td) / f"custom_5n_{ver}_labmode.tdf"
                info_full = drobo5n_leds.build_labmode_tdf(tdf_p, out_full, full_labmode=True)
                self.assertEqual(info_full["patch_offset"], drobo5n_leds.KNOWN_INLABMODE_OFFSETS[ver])
                ok_full, _ = tdf_pack.verify_tdf_bytes(out_full.read_bytes())
                self.assertTrue(ok_full)

    def test_v2_sha512_bays_jffs2_and_menu(self) -> None:
        """Verify glibc SHA-512-crypt ($6$), v2 5-bay mask encoding, v2 TDF builder (4.2.1/4.3.1), and menu."""
        leds_dir = TOOLS_DIR / "drobo5n-leds"
        if str(leds_dir) not in sys.path:
            sys.path.insert(0, str(leds_dir))
        import drobo5n_leds
        import drobo5n_menu

        # 1. Ulrich Drepper official glibc SHA-512-crypt ($6$) reference vectors (bit-for-bit!)
        drepper_vectors = [
            (
                "Hello world!",
                "saltstring",
                5000,
                "$6$saltstring$svn8UoSVapNtMuq1ukKS4tPQd8iKwSMHWjl/O817G3uBnIFNjnQJu"
                "esI68u4OTLiBFdcbYEdFCoEOfaS35inz1",
            ),
            (
                "Hello world!",
                "saltstringsaltstring",
                10000,
                "$6$rounds=10000$saltstringsaltst$OW1/O6BYHV6BcXZu8QVeXbDWra3Oeqh0sb"
                "HbbMCVNSnCM/UrjmM0Dp8vOuZeHBy/YTBmSK6H9qs/y3RnOaw5v.",
            ),
            (
                "This is just a test",
                "toolongsaltstring",
                5000,
                "$6$toolongsaltstrin$lQ8jolhgVRVhY4b5pZKaysCLi0QBxGoNeKQzQ3glMhwllF7oGDZxUhx1yxdYcz/e1JSbq3y6JMxxl8audkUEm0",
            ),
        ]
        for pw, sa, rds, exp in drepper_vectors:
            self.assertEqual(drobo5n_leds.sha512_crypt(pw, sa, rds), exp)

        # 2. VxWorks LEDMan 12/14-bit slot + Activity LED mask encoding (0=amber, 1=red, 2=green, 3=off; slot 5=0b11)
        self.assertEqual(drobo5n_leds.encode_bay_leds_vxworks(["green"] * 5), 0xEAA)
        self.assertEqual(drobo5n_leds.encode_bay_leds_vxworks(["red"] * 5), 0xD55)
        self.assertEqual(drobo5n_leds.encode_bay_leds_vxworks(["amber"] * 5), 0xC00)
        self.assertEqual(drobo5n_leds.encode_bay_leds_vxworks(["off"] * 5), 0xFFF)
        self.assertEqual(drobo5n_leds.encode_bay_leds_vxworks(["red", "off", "off", "off", "off"]), 0xFFD)
        self.assertEqual(drobo5n_leds.encode_bay_leds_vxworks(["green"] * 5, activity=False), 0x1EAA)
        self.assertEqual(drobo5n_leds.encode_bay_leds_vxworks(["green"] * 5, activity=True), 0x3EAA)

        # 3. v2 LAN streaming, static --bays, vxsh dry-run & menu module checks
        self.assertEqual(
            drobo5n_leds.main(["show", "cylon", "--mode", "net", "--host", "192.0.2.10", "--bays-v2", "--cycles", "1", "--dry-run"]),
            0,
        )
        self.assertEqual(
            drobo5n_leds.main(["set", "--mode", "net", "--host", "192.0.2.10", "--bays", "green", "amber", "red", "off", "green", "--activity", "on", "--dry-run"]),
            0,
        )
        self.assertEqual(drobo5n_leds.main(["vxsh", "--host", "192.0.2.10", "--dry-run"]), 0)
        self.assertTrue(callable(drobo5n_menu.run_menu))

        # 4. End-to-end v2 TDF build (5-bay + Activity LED + JFFS2 Admin SSH + vxsh) on known-good 4.2.1 ONLY!
        for ver in ("4.2.1",):
            tdf_p = REPO_ROOT / "devices" / "drobo-5n" / "firmware" / ver / f"release.Drobo5N.{ver.replace('.', '-')}.tdf"
            if not tdf_p.exists():
                continue
            with self.subTest(v2_release=ver), tempfile.TemporaryDirectory() as td:
                out_v2 = Path(td) / f"custom_5n_{ver}_v2.tdf"
                info = drobo5n_leds.build_v2_tdf(tdf_p, out_v2, root_password="test-password-123")
                raw_v2 = out_v2.read_bytes()
                raw_orig = tdf_p.read_bytes()
                self.assertEqual(len(raw_v2), len(raw_orig))
                ok, _ = tdf_pack.verify_tdf_bytes(raw_v2)
                self.assertTrue(ok)

                # Confirm LXKI unchanged, VXI2 Activity LED patched cleanly, RTPI hex14 & JFFS2 CRC pass!
                _, o_segs = tdf_pack.parse_tdf(raw_orig)
                _, v_segs = tdf_pack.parse_tdf(raw_v2)
                op = raw_orig[tdf_pack.TDIH_HEADER_SIZE :]
                vp = raw_v2[tdf_pack.TDIH_HEADER_SIZE :]
                omap = {t: op[o : o + s] for t, o, s, *_ in o_segs}
                vmap = {t: vp[o : o + s] for t, o, s, *_ in v_segs}
                self.assertEqual(omap["LXKI"], vmap["LXKI"])
                vxi_diffs = sum(1 for a, b in zip(omap["VXI2"], vmap["VXI2"]) if a != b)
                self.assertGreater(vxi_diffs, 20)
                self.assertLessEqual(vxi_diffs, 48)
                self.assertIn(b" [v2]: power <col> | bays <hex14>\x00", vmap["RTPI"])

                scan = drobo5n_leds.jffs2_scan(vmap["LXFS"], verify_all_crcs=True)
                self.assertTrue(scan["trailing_all_ff"])
                _, rcs2, _, _ = drobo5n_leds.jffs2_read_file(vmap["LXFS"], scan, "/etc/init.d/rcS.2")
                _, shadow, _, _ = drobo5n_leds.jffs2_read_file(vmap["LXFS"], scan, "/etc/shadow")
                _, vxsh, _, vxsh_mode = drobo5n_leds.jffs2_read_file(vmap["LXFS"], scan, "/usr/local/bin/vxsh")
                self.assertIn(b"/usr/local/sbin/dropbear.sh start &", rcs2)
                self.assertIn(info["ssh_meta"]["root_hash"].encode("ascii"), shadow)  # type: ignore[index]
                self.assertIn(b"/bin/esa vxcmd", vxsh)
                self.assertEqual(vxsh_mode, 0o100755)

        # 4a. HARD SAFETY GUARD: CLI builders MUST REFUSE pulled/bad 4.3.0 & 4.3.1 base images!
        for bad_ver in ("4.3.0", "4.3.1"):
            bad_p = REPO_ROOT / "devices" / "drobo-5n" / "firmware" / bad_ver / f"release.Drobo5N.{bad_ver.replace('.', '-')}.tdf"
            if bad_p.exists():
                with tempfile.TemporaryDirectory() as td:
                    with self.assertRaises(ValueError):
                        drobo5n_leds.build_labmode_tdf(bad_p, Path(td) / "nope_v1.tdf")
                    with self.assertRaises(ValueError):
                        drobo5n_leds.build_v2_tdf(bad_p, Path(td) / "nope_v2.tdf")

        # 4b. Verify Activity LED patcher ALSO resolves & patches cleanly on Drobo 5D 4.2.3 VXIM!
        tdf_5d = REPO_ROOT / "devices" / "drobo-5d" / "firmware" / "4.2.3" / "release.Drobo5D.4-2-3.tdf"
        if tdf_5d.exists():
            raw_5d = tdf_5d.read_bytes()
            _, segs_5d = tdf_pack.parse_tdf(raw_5d)
            pl_5d = raw_5d[tdf_pack.TDIH_HEADER_SIZE :]
            vxim = next(pl_5d[o : o + s] for t, o, s, *_ in segs_5d if t == "VXIM")
            vxim_patched, meta_5d = drobo5n_leds.patch_vxworks_v2_activity(vxim)
            self.assertEqual(len(vxim_patched), len(vxim))
            self.assertEqual(meta_5d["words_patched"], 12)

        # 5. Verify archived custom v1, v2 & v3 firmware images if present
        for rel in (
            "devices/drobo-5n/custom-firmware/v1/custom_5n_421_esacommand.tdf",
            "devices/drobo-5n/custom-firmware/v2/custom_5n_421_v2_leds_ssh.tdf",
            "devices/drobo-5n/custom-firmware/v3/custom_5n_421_v3_hardened.tdf",
        ):
            p = REPO_ROOT / rel
            if p.exists():
                with self.subTest(archived_custom=rel):
                    ok, _ = tdf_pack.verify_tdf_bytes(p.read_bytes())
                    self.assertTrue(ok)

    def test_v3_hardened_boot_cylon_and_ups_builder(self) -> None:
        """Verify Custom FW v3 (4.2.1 base): 60s Boot Cylon + Zero Phone-Home Hardening + UPS/SSH + JFFS2 CRC readback."""
        leds_dir = REPO_ROOT / "tools" / "drobo5n-leds"
        if str(leds_dir) not in sys.path:
            sys.path.insert(0, str(leds_dir))
        import drobo5n_leds

        tdf_421 = REPO_ROOT / "devices" / "drobo-5n" / "firmware" / "4.2.1" / "release.Drobo5N.4-2-1.tdf"
        if not tdf_421.exists():
            self.skipTest("4.2.1 stock .tdf not present")

        with tempfile.TemporaryDirectory() as td:
            out_v3 = Path(td) / "custom_5n_421_v3_test.tdf"
            info = drobo5n_leds.build_v3_tdf(
                tdf_421, out_v3, root_password="testpass_v3", boot_cylon=True, boot_cylon_secs=60
            )
            self.assertEqual(info["output_size"], tdf_421.stat().st_size)
            self.assertEqual(out_v3.stat().st_size, tdf_421.stat().st_size)
            v3m = info["v3_meta"]
            self.assertGreater(v3m["free_bytes_remaining"], 50000)
            self.assertTrue(v3m["boot_cylon"])

            raw = out_v3.read_bytes()
            ok, _ = tdf_pack.verify_tdf_bytes(raw)
            self.assertTrue(ok)

            # Inspect full JFFS2 filesystem readback across all 240 eraseblocks + RTPI [v3] LAN tag
            _, segs = tdf_pack.parse_tdf(raw)
            pl = raw[tdf_pack.TDIH_HEADER_SIZE :]
            rtpi = next(pl[o : o + s] for t, o, s, *_ in segs if t == "RTPI")
            self.assertIn(b" [v3]: power <col> | bays <hex14>\x00", rtpi)
            lxfs = next(pl[o : o + s] for t, o, s, *_ in segs if t == "LXFS")
            vscan = drobo5n_leds.jffs2_scan(lxfs)
            files: dict[str, bytes] = {}
            for pth in (
                "/etc/hosts",
                "/usr/local/bin/analytics.sh",
                "/usr/local/bin/analytics_boot.sh",
                "/bin/DroboAppsAnalytics.sh",
                "/usr/local/bin/drobo-poweroff",
                "/usr/local/bin/opendrobo-boot-show.sh",
                "/usr/local/bin/opendrobo-ups-watchdog.sh",
                "/etc/opendrobo-release",
                "/usr/local/bin/vxsh",
                "/etc/init.d/rcS.2",
                "/etc/shadow",
            ):
                _, data_bytes, _, _ = drobo5n_leds.jffs2_read_file(lxfs, vscan, pth)
                files[pth] = data_bytes

            self.assertIn(b"127.0.0.1\tssl.google-analytics.com", files["/etc/hosts"])
            self.assertIn(b"www.drobo.com", files["/etc/hosts"])
            self.assertIn(b"www.datarobotics.com", files["/etc/hosts"])
            self.assertIn(b"exit 0", files["/usr/local/bin/analytics.sh"])
            self.assertIn(b"exit 0", files["/usr/local/bin/analytics_boot.sh"])
            self.assertIn(b"exit 0", files["/bin/DroboAppsAnalytics.sh"])
            self.assertIn(b"/proc/uptime", files["/usr/local/bin/opendrobo-boot-show.sh"])
            self.assertNotIn(b"$(/bin/date +%s)", files["/usr/local/bin/opendrobo-boot-show.sh"])
            self.assertIn(b"START_DELAY", files["/usr/local/bin/opendrobo-boot-show.sh"])
            self.assertIn(b"ledLevel", files["/usr/local/bin/opendrobo-boot-show.sh"])
            self.assertIn(b"ledtest bays", files["/usr/local/bin/opendrobo-boot-show.sh"])
            self.assertIn(b"/sbin/poweroff", files["/usr/local/bin/drobo-poweroff"])
            self.assertIn(b"ups_watchdog.conf", files["/usr/local/bin/opendrobo-ups-watchdog.sh"])
            self.assertNotIn(b"dropbear.sh rcs_start", files["/etc/init.d/rcS.2"])
            self.assertNotIn(b"analytics_boot.sh", files["/etc/init.d/rcS.2"])
            self.assertIn(b"/var/opendrobo/rc.local", files["/etc/init.d/rcS.2"])
            # Confirm boot-show launches AFTER nasd.sh start!
            rcs2 = files["/etc/init.d/rcS.2"]
            self.assertLess(rcs2.index(b"/etc/init.d/nasd.sh start"), rcs2.index(b"opendrobo-boot-show.sh"))
            self.assertIn(b"v3", files["/etc/opendrobo-release"])

            # Pulled/bad 4.3.1 must STILL be refused by build_v3_tdf
            tdf_431 = REPO_ROOT / "devices" / "drobo-5n" / "firmware" / "4.3.1" / "release.Drobo5N.4-3-1.tdf"
            if tdf_431.exists():
                with self.assertRaises(ValueError):
                    drobo5n_leds.build_v3_tdf(tdf_431, Path(td) / "bad.tdf")

    def test_web_dashboard_api_and_parsers(self) -> None:
        """Verify OpenDrobo Web Dashboard (`dashboard/web/opendrobo_web.py`) tier gating, parsers & REST API."""
        web_dir = REPO_ROOT / "dashboard" / "web"
        if str(web_dir) not in sys.path:
            sys.path.insert(0, str(web_dir))
        import opendrobo_web as w

        html_body = (w.STATIC_DIR / "index.html").read_text(encoding="utf-8")
        self.assertIn("OpenDrobo Web Dashboard", html_body)
        self.assertIn("LAUNCH APESHIT SHOW", html_body)
        self.assertIn("Demo: 5N Stock Official FW", html_body)
        self.assertIn("Demo: Drobo 5D", html_body)
        self.assertIn("Build &amp; Verify Custom .tdf", html_body)
        self.assertIn('id="bld-device"', html_body)
        self.assertIn("isShowOnCurrentHost", html_body)
        self.assertIn("mSATA SSD", html_body)
        self.assertIn("100% Compatible with Official Drobo Dashboard", html_body)
        self.assertNotIn('<option value="4.3.1">', html_body)

        # 1. Telemetry parsers (Battery, PMU temps, Shares XML, History sparklines)
        batt = w.parse_batt_state("AC rail = 12145mV, battery = 12mV (NOTE: batt voltage inaccurate when charging)")
        self.assertEqual(batt["ac_mv"], 12145)
        self.assertEqual(batt["battery_mv"], 12)
        self.assertEqual(batt["battery_status"], "DEAD / FLAT")

        temps = w.parse_pmu_temps(
            "PMU Maximum temp = 32C, Average temp = 30C, Fan speed = 1\n"
            "Slot 0: 30 C, Slot 4: 32 C\nCPU Core Temp = 55 C, PMU Core Temp = 43C"
        )
        self.assertEqual(temps["cpu_c"], 55)
        self.assertEqual(temps["pmu_c"], 43)
        self.assertEqual(temps["slots_c"]["4"], 32)

        shares = w.parse_shares_config(
            b"<Shares><Share><ShareName>Public</ShareName><Protocol>SMB</Protocol><TimeMachineEnabled>0</TimeMachineEnabled><EveryoneAccess>RW</EveryoneAccess></Share>"
            b"<Share><ShareName>TM</ShareName><TimeMachineEnabled>1</TimeMachineEnabled></Share></Shares>"
        )
        self.assertEqual(len(shares), 2)
        self.assertEqual(shares[0]["name"], "Public")
        self.assertTrue(shares[1]["timemachine"])

        hist = w.parse_numeric_history("Battery History: 4095mV 4102mV 4110mV 4120mV")
        self.assertEqual(hist, [4095.0, 4102.0, 4110.0, 4120.0])

        # 2. Firmware tier classification across all 4 tiers
        fw_stock = w.classify_firmware({"cmd51": False, "v2_bays": False, "v2_activity": False, "ssh_open": False})
        self.assertEqual(fw_stock["tier"], "stock")
        self.assertFalse(fw_stock["is_custom"])
        self.assertFalse(fw_stock["features"]["led_shows_basic"])
        self.assertFalse(fw_stock["features"]["vxworks_console"])
        self.assertTrue(fw_stock["features"]["stock_controls"])

        fw_v1 = w.classify_firmware({"cmd51": True, "v2_bays": False, "v2_activity": False, "ssh_open": False})
        self.assertEqual(fw_v1["tier"], "v1")
        self.assertTrue(fw_v1["features"]["led_shows_basic"])
        self.assertFalse(fw_v1["features"]["led_bays"])

        fw_v2b = w.classify_firmware({"cmd51": True, "v2_bays": True, "v2_activity": False, "ssh_open": True})
        self.assertEqual(fw_v2b["tier"], "v2_bays")
        self.assertTrue(fw_v2b["features"]["led_bays"])
        self.assertFalse(fw_v2b["features"]["led_activity"])
        self.assertTrue(fw_v2b["features"]["admin_ssh"])

        fw_v2f = w.classify_firmware({"cmd51": True, "v2_bays": True, "v2_activity": True, "ssh_open": True})
        self.assertEqual(fw_v2f["tier"], "v2_full")
        self.assertTrue(fw_v2f["features"]["led_activity"])
        self.assertFalse(fw_v2f["features"]["v3_hardened"])

        fw_v3 = w.classify_firmware({"cmd51": True, "v2_bays": True, "v2_activity": True, "v3": True, "ssh_open": True})
        self.assertEqual(fw_v3["tier"], "v3")
        self.assertTrue(fw_v3["features"]["v3_hardened"])
        c_v3, st_v3 = w._handle_api_post("/api/status", {"host": "demo-v3"})
        self.assertEqual(c_v3, 200)
        self.assertEqual(st_v3["firmware_info"]["tier"], "v3")
        br_5n = st_v3["beyondraid"]
        self.assertIn("2/18", br_5n["layout_version"])
        self.assertIn("Drobo 5N", br_5n["origin_device"])
        self.assertIn("mSATA", br_5n["msata_status"])
        self.assertGreater(len(br_5n["direct_hardware_targets"]), 0)
        self.assertGreater(len(br_5n["tier_lines"]), 0)

        # 3. Strict backend feature gating on Stock Official FW (`demo-stock`)!
        code, st_stock = w._handle_api_post("/api/status", {"host": "demo-stock"})
        self.assertEqual(code, 200)
        self.assertEqual(st_stock["firmware_info"]["tier"], "stock")
        with self.assertRaises(PermissionError):
            w._handle_api_post("/api/show/start", {"host": "demo-stock", "preset": "apeshit", "speed": 1.0})
        with self.assertRaises(PermissionError):
            w._handle_api_post("/api/leds/set", {"host": "demo-stock", "bays": ["red"] * 5, "blue_mask": 1})
        with self.assertRaises(PermissionError):
            w._handle_api_post("/api/vxcmd", {"host": "demo-stock", "command": "showBattState"})
        with self.assertRaises(PermissionError):
            w._handle_api_post("/api/tmcmd", {"host": "demo-stock", "cmd_id": 51})
        with self.assertRaises(PermissionError):
            w._handle_api_post("/api/action", {"host": "demo-stock", "action": "readonly_on"})

        # Stock actions, Raw <TMCmd> (non-51), and Diagnostics Export MUST work on Stock FW!
        for act in ("identify", "night_mode", "sync_time", "stock_dim", "wake_ssh"):
            c_act, r_act = w._handle_api_post("/api/action", {"host": "demo-stock", "action": act, "value": 10})
            self.assertEqual(c_act, 200)
            self.assertTrue(r_act["ok"])
        c_tm, r_tm = w._handle_api_post("/api/tmcmd", {"host": "demo-stock", "cmd_id": 91})
        self.assertEqual(c_tm, 200)
        self.assertIn("UserEventLog", r_tm["raw"])
        c_ex, r_ex = w._handle_api_post("/api/export", {"host": "demo-stock"})
        self.assertEqual(c_ex, 200)
        self.assertEqual(r_ex["status"]["firmware_info"]["tier"], "stock")

        # 4. Unlocked Custom FW v2 Full (`demo`) endpoints
        code, st = w._handle_api_post("/api/status", {"host": "demo"})
        self.assertEqual(code, 200)
        self.assertEqual(st["firmware_info"]["tier"], "v2_full")
        self.assertTrue(st["ok"] and st["capabilities"]["v2_activity"])

        code, vx = w._handle_api_post("/api/vxcmd", {"host": "demo", "command": "showBattState"})
        self.assertEqual(code, 200)
        self.assertIn("12145mV", vx["output"])

        code, ro = w._handle_api_post("/api/action", {"host": "demo", "action": "readonly_on"})
        self.assertEqual(code, 200)
        self.assertTrue(ro["ok"])

        code, ls = w._handle_api_post(
            "/api/leds/set",
            {"host": "demo", "bays": ["red", "amber", "amber", "green", "green"], "blue_mask": 0x3FF, "power": "green", "activity": True, "brightness": 28},
        )
        self.assertEqual(code, 200)
        self.assertTrue(ls["panel"]["activity"])

        code, sh = w._handle_api_post("/api/show/start", {"host": "demo", "preset": "cylon", "speed": 4.0, "cycles": 1})
        self.assertEqual(code, 200)
        self.assertTrue(sh["active"])
        code, sp = w._handle_api_post("/api/show/stop", {"host": "demo"})
        self.assertEqual(code, 200)
        self.assertFalse(sp["active"])

        # 5. Local firmware inventory, pulled-4.3.x refusal & offline verifier API
        fws = w.list_local_firmwares()
        self.assertEqual([s["version"] for s in fws["stock"]], ["4.2.1"])
        with self.assertRaises(ValueError):
            w._handle_api_post("/api/firmware/build", {"base_version": "4.3.1", "variant": "v2"})
        with self.assertRaises(ValueError):
            w._handle_api_post("/api/firmware/build", {"base_version": "4.3.0", "variant": "v1"})
        fw_pulled = w.classify_firmware({"cmd51": False}, firmware_version="4.3.1-8.126.117497")
        self.assertTrue(fw_pulled["is_pulled_bad"])
        self.assertIn("4.2.1", fw_pulled["pulled_warning"])
        self.assertFalse(w.classify_firmware({"cmd51": False}, firmware_version="4.2.1-8.123.114095")["is_pulled_bad"])
        if fws["custom"]:
            c_ver, r_ver = w._handle_api_post("/api/firmware/verify", {"rel_path": fws["custom"][0]["rel_path"]})
            self.assertEqual(c_ver, 200)
            self.assertTrue(r_ver["ok"])

        # 6. Drobo 5D / DAS SCSI Mode Page 0x3A parsers & REST API endpoints
        import drobo_das as das

        self.assertTrue(das.is_das_target("das://\\\\.\\PhysicalDrive3"))
        self.assertTrue(das.is_das_target("\\\\.\\PhysicalDrive2"))
        self.assertTrue(das.is_das_target("/dev/sg2"))
        self.assertTrue(das.is_das_target("das://demo-5d"))
        self.assertFalse(das.is_das_target("192.168.0.112"))

        # Synthetic MODE SENSE (10) replies matching disassembled runesa.vxe byte offsets!
        mp02 = bytes(8) + struct.pack(">BBHQQQQ", 0x7A, 0x02, 32, 1_360_000_000_000, 640_000_000_000, 2_000_000_000_000, 0)
        cap = das.parse_capacity_02(das.extract_mode_page_3a(mp02, 0x02))
        self.assertEqual(cap["total"], 2_000_000_000_000)
        self.assertEqual(cap["used"], 640_000_000_000)

        # Subpage 0x03 (72-byte slot records: rec_len=0x0046, slot_num, phys_cap, managed_cap, status, make[32], fw[16])
        rec0 = struct.pack(">HBQQB", 0x46, 0, 500_107_862_016, 500_107_862_016, 0x03) + b"Hitachi HDS721050".ljust(32, b"\x00") + b"JP2OA3MA".ljust(16, b"\x00") + bytes(4)
        rec1 = struct.pack(">HBQQB", 0x46, 1, 0, 0, 0x80) + bytes(52)
        mp03_body = bytes([0x7A, 0x03]) + struct.pack(">H", 1 + len(rec0) + len(rec1)) + bytes([2]) + rec0 + rec1
        slots_das, leds_das = das.parse_slots_03(das.extract_mode_page_3a(bytes(8) + mp03_body, 0x03))
        self.assertEqual(len(slots_das), 2)
        self.assertEqual(slots_das[0]["health"], "Good")
        self.assertEqual(slots_das[0]["make"], "Hitachi HDS721050")
        self.assertEqual(slots_das[1]["health"], "empty")
        self.assertEqual(leds_das[:2], ["green", "off"])

        mp05 = bytes([0x7A, 0x05, 0x00, 38]) + struct.pack(">Ih", 1796120000, 0) + b"MyDrobo5D".ljust(32, b"\x00")
        st05 = das.parse_settings_05(mp05)
        self.assertEqual(st05["name"], "MyDrobo5D")

        mp08 = bytearray(0xC4)
        mp08[0:4] = struct.pack(">BBH", 0x7A, 0x08, 0xC0)
        mp08[0x0A:0x2A] = b"May 14 2019".ljust(32, b"\x00")
        mp08[0x2A:0x3A] = b"ArmMarvell".ljust(16, b" ")
        mp08[0x3A:0x4E] = b"4.2.3 [8.124.115726]"
        fw08 = das.parse_firmware_08(bytes(mp08))
        self.assertEqual(fw08["version"], "4.2.3 [8.124.115726]")
        self.assertEqual(fw08["arch"], "ArmMarvell")

        mp09 = struct.pack(">BBHIII", 0x7A, 0x09, 12, 0x00000000, 0, 0)
        self.assertEqual(das.parse_status_09(mp09)["health"], "Good")

        mp33 = struct.pack(">BBHIII", 0x7A, 0x33, 12, 0, 86400 + 3600, 33)
        s33 = das.parse_sys_status_33(mp33)
        self.assertEqual((s33["uptime_s"], s33["temperature_c"]), (90000, 33))

        # Web API end-to-end with `das://demo-5d` (status, BeyondRAID profile, Mode Page 0x3A explorer, stock DAS actions)
        c_5d, st_5d = w._handle_api_post("/api/status", {"host": "das://demo-5d"})
        self.assertEqual(c_5d, 200)
        self.assertEqual(st_5d["transport"], "das")
        self.assertEqual(st_5d["firmware_info"]["tier"], "das_stock")
        br_5d = st_5d["beyondraid"]
        self.assertIn("0/34", br_5d["layout_version"])
        self.assertIn("Drobo 5D", br_5d["origin_device"])
        self.assertIn("TI0Z-MA", br_5d["alignment"])
        self.assertTrue(any("HStripe3" in ln for ln in br_5d["tier_lines"]))
        self.assertTrue(any("Reserved for Expansion" in ln for ln in br_5d["tier_lines"]))
        self.assertTrue(das.parse_options_0b(struct.pack(">BBHI", 0x7A, 0x0B, 4, 0x06))["ddr_enabled"])
        self.assertEqual(das.parse_config_01(struct.pack(">BBHBBQ", 0x7A, 0x01, 10, 5, 1, 64 * (1024**4)))["max_slots"], 5)

        # 8. Permanent GitHub MathJax regression guard across all Markdown docs!
        import re as _re
        for md in REPO_ROOT.rglob("*.md"):
            in_fence = False
            for ln_no, ln in enumerate(md.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                if ln.strip().startswith("```"):
                    in_fence = not in_fence
                    continue
                if in_fence:
                    continue
                if "$$" in ln or _re.search(r"\$[^$\n]*\\[a-zA-Z]+", ln):
                    self.assertNotIn(
                        r"\_",
                        ln,
                        f"GitHub MathJax strips \\_ in math mode (causes '_' allowed only in math mode): {md.relative_to(REPO_ROOT)}:{ln_no}",
                    )

        c_mp, r_mp = w._handle_api_post("/api/das/modepage", {"host": "das://demo-5d", "subpage": 0x08})
        self.assertEqual(c_mp, 200)
        self.assertIn("7a 08", r_mp["hex"])

        c_ev, r_ev = w._handle_api_post("/api/tmcmd", {"host": "das://demo-5d", "cmd_id": 91})
        self.assertEqual(c_ev, 200)
        self.assertIn("Drobo 5D", r_ev["raw"])

        for act in ("identify", "night_mode", "stock_dim", "sync_time", "standby"):
            c_da, r_da = w._handle_api_post("/api/action", {"host": "das://demo-5d", "action": act, "value": 10})
            self.assertEqual(c_da, 200)
            self.assertTrue(r_da["ok"])
        with self.assertRaises(PermissionError):
            w._handle_api_post("/api/show/start", {"host": "das://demo-5d", "preset": "apeshit"})
        with self.assertRaises(PermissionError):
            w._handle_api_post("/api/action", {"host": "das://demo-5d", "action": "wake_ssh"})

        # 7. 17-Device Auto-Selecting Firmware Catalog, pulled 4.3.x blocking & non-5N build guard
        cat = w.build_device_firmware_catalog()
        self.assertEqual(len(cat), 17)
        by_id = {d["id"]: d for d in cat}
        self.assertIn("5n", by_id)
        self.assertIn("5d", by_id)
        self.assertTrue(by_id["5n"]["custom_build"])
        self.assertFalse(by_id["5d"]["custom_build"])
        self.assertFalse(by_id["5n2"]["custom_build"])
        fw5n = {f["version"]: f for f in by_id["5n"]["firmwares"]}
        self.assertTrue(fw5n["4.2.1"]["buildable"])
        self.assertFalse(fw5n["4.2.1"]["pulled_bad"])
        fw5d = {f["version"]: f for f in by_id["5d"]["firmwares"]}
        self.assertFalse(fw5d["4.2.3"]["buildable"])
        if "4.3.1" in fw5n:
            self.assertTrue(fw5n["4.3.1"]["pulled_bad"])
            self.assertFalse(fw5n["4.3.1"]["buildable"])
        if "4.3.0" in fw5n:
            self.assertTrue(fw5n["4.3.0"]["pulled_bad"])
            self.assertFalse(fw5n["4.3.0"]["buildable"])
        with self.assertRaises(ValueError):
            w._handle_api_post("/api/firmware/build", {"device_id": "5n2", "base_version": "4.2.2", "variant": "v3"})
        with self.assertRaises(ValueError):
            w._handle_api_post("/api/firmware/build", {"device_id": "5d", "base_version": "4.2.3", "variant": "v3"})
        with self.assertRaises(ValueError):
            w._handle_api_post("/api/firmware/build", {"device_id": "5n", "base_version": "4.3.1", "variant": "v3"})

        # Web API end-to-end with `das://demo-5d-v3` (unlocked 17-LED Studio + USB/TB VxWorks Console + Read-Only!)
        c_5dv3, st_5dv3 = w._handle_api_post("/api/status", {"host": "das://demo-5d-v3"})
        self.assertEqual(c_5dv3, 200)
        self.assertEqual(st_5dv3["firmware_info"]["tier"], "das_v3")
        self.assertTrue(st_5dv3["capabilities"]["v3"] and st_5dv3["capabilities"]["v2_activity"])
        c_5dvx, r_5dvx = w._handle_api_post("/api/vxcmd", {"host": "das://demo-5d-v3", "command": "showBattState"})
        self.assertEqual(c_5dvx, 200)
        self.assertIn("mV", r_5dvx["output"])
        c_5dro, r_5dro = w._handle_api_post("/api/action", {"host": "das://demo-5d-v3", "action": "readonly_on"})
        self.assertEqual(c_5dro, 200)
        self.assertTrue(r_5dro["ok"])
        c_5dsh, r_5dsh = w._handle_api_post("/api/show/start", {"host": "das://demo-5d-v3", "preset": "cylon", "speed": 5.0, "cycles": 1})
        self.assertEqual(c_5dsh, 200)
        self.assertTrue(r_5dsh["active"])
        w._handle_api_post("/api/show/stop", {"host": "das://demo-5d-v3"})

        # Mocked DroboDasClient SCSI 0xEA SYSOP 0x0A (`run_esa_command`) CDB verification!
        calls: list[tuple[bytes, bytes, int]] = []

        class _FakeDas(das.DroboDasClient):
            def scsi_command(self, cdb: bytes, *, data_out: bytes = b"", data_in_len: int = 0) -> bytes:
                calls.append((cdb, data_out, data_in_len))
                if data_in_len > 0:
                    return b"ledtest [v3]: power <col> | bays <hex14>\n"
                return b""

        fake_das = _FakeDas("demo-mock")
        reply = fake_das.run_esa_command("ledtest")
        self.assertEqual(reply, "ledtest [v3]: power <col> | bays <hex14>")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][0][:4], bytes([0xEA, 0x10, 0x00, 0x0A]))
        self.assertEqual(calls[0][1], b"ledtest")
        self.assertEqual(calls[1][0][:4], bytes([0xEA, 0x10, 0x80, 0x0A]))
        self.assertEqual(calls[1][2], 4096)

        # If local DroboApps_Full archive exists, verify straight from a zip read-only!
        arch_fw = next((f for d in cat for f in d["firmwares"] if f.get("source") == "archive_zip" and f.get("verifiable")), None)
        if arch_fw is not None:
            c_av, r_av = w._handle_api_post("/api/firmware/verify", {"rel_path": arch_fw["rel_path"]})
            self.assertEqual(c_av, 200)
            self.assertTrue(r_av["ok"])

    def test_drobo5d_v3_custom_firmware_builder(self) -> None:
        """Verify Drobo 5D 4.2.3 Custom Firmware v3 builder (SYSOP 0x0A + 17 LEDs + native ARM32 60s Boot Cylon)."""
        leds_dir = REPO_ROOT / "tools" / "drobo5n-leds"
        if str(leds_dir) not in sys.path:
            sys.path.insert(0, str(leds_dir))
        import drobo5n_leds

        base_5d = REPO_ROOT / "devices" / "drobo-5d" / "firmware" / "4.2.3" / "release.Drobo5D.4-2-3.tdf"
        if not base_5d.exists():
            self.skipTest("Official Drobo 5D 4.2.3 .tdf not present")

        with tempfile.TemporaryDirectory() as td:
            out_v3 = Path(td) / "custom_5d_423_v3.tdf"
            # Must refuse by default while 5D v3 is paused after live RTP relocation crash!
            with self.assertRaises(ValueError):
                drobo5n_leds.build_5d_v3_tdf(base_5d, out_v3)
            info = drobo5n_leds.build_5d_v3_tdf(
                base_5d, out_v3, boot_cylon=True, boot_cylon_secs=60, start_delay_secs=40, allow_experimental_5d=True
            )
            self.assertEqual(info["output_size"], base_5d.stat().st_size)
            self.assertEqual(info["romfs_runesa_offset"], 0x00303278)
            self.assertEqual(info["romfs_runesa_size"], 11_898_048)
            self.assertIsNotNone(info["cylon_meta"])

            raw = out_v3.read_bytes()
            ok, _ = tdf_pack.verify_tdf_bytes(raw)
            self.assertTrue(ok)

            # Inspect embedded ROMFS runesa.vxe inside rebuilt VXIM
            vx = raw[tdf_pack.TDIH_HEADER_SIZE:]
            vxe = vx[0x303278 : 0x303278 + 11_898_048]
            self.assertEqual(vxe[:4], b"\x7fELF")
            # 1-byte SYSOP 0x0A gate patch (0x1A -> 0xEA)
            self.assertEqual(vxe[0x139A8C : 0x139A98], drobo5n_leds.RUNESA_5D_GATE_PATCHED)
            # [v3] probe tag & bays string
            self.assertIn(b" [v3]: power <col> | bays <hex14>\x00", vxe)
            self.assertIn(b"tODShow\x00", vxe[0x3BEFB8 : 0x3BF300])
            # Hook instructions installed cleanly
            init_hook_w, = struct.unpack_from("<I", vxe, 0x4F1F90)
            loop_hook_w, = struct.unpack_from("<I", vxe, 0x4F1A0C)
            self.assertEqual(init_hook_w >> 24, 0xEB)  # BL od_maybe_spawn_boot_show
            self.assertEqual(loop_hook_w >> 24, 0xEA)  # B  od_ledloop_guard

            # Also verify --no-boot-cylon leaves LEDMan hooks untouched while keeping SYSOP 0x0A + 17 LEDs!
            out_nocylon = Path(td) / "custom_5d_423_v3_nocylon.tdf"
            info_nc = drobo5n_leds.build_5d_v3_tdf(base_5d, out_nocylon, boot_cylon=False, allow_experimental_5d=True)
            self.assertIsNone(info_nc["cylon_meta"])
            ok_nc, _ = tdf_pack.verify_tdf_bytes(out_nocylon.read_bytes())
            self.assertTrue(ok_nc)
            vxe_nc = out_nocylon.read_bytes()[tdf_pack.TDIH_HEADER_SIZE + 0x303278 : tdf_pack.TDIH_HEADER_SIZE + 0x303278 + 11_898_048]
            self.assertEqual(vxe_nc[0x4F1F90 : 0x4F1F94], bytes.fromhex("0500a0e1"))  # untouched mov r0, r5

        # Pre-built repo artifact must pass verification if present
        prebuilt = REPO_ROOT / "devices" / "drobo-5d" / "custom-firmware" / "v3" / "custom_5d_423_v3.tdf"
        if prebuilt.exists():
            ok_pre, _ = tdf_pack.verify_tdf_bytes(prebuilt.read_bytes())
            self.assertTrue(ok_pre)


if __name__ == "__main__":
    unittest.main()
