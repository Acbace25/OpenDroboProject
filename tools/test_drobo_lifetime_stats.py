#!/usr/bin/env python3
"""Offline unit tests for tools/drobo_lifetime_stats.py (OpenDrobo Lifetime Biography Extractor)."""

from __future__ import annotations

import json
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

_TOOLS_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _TOOLS_DIR.parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

import drobo_lifetime_stats as dls  # noqa: E402


def _encrypt_v2(plaintext: str) -> bytes:
    """Inverse of decrypt_v2 for building synthetic Drobo Dashboard Diagnostics .zip tests."""
    seed = dls.V2_SEED
    raw = plaintext.encode("latin-1")
    out = bytearray(len(raw))
    for i, p in enumerate(raw):
        seed = (1664525 * seed + 1013904223) & 0xFFFFFFFF
        xv = (seed >> 24) & 0xFF
        seed = (1664525 * seed + 1013904223) & 0xFFFFFFFF
        rv = ((seed >> 24) & 0xFF) % 8
        xored = p ^ xv
        # Inverse of left-rotate by rv is right-rotate by rv
        out[i] = ((xored >> rv) | (xored << (8 - rv))) & 0xFF
    return dls.V2_ENC_HEADER + bytes(out)


def _pack_binary_eventlog(records: list[tuple[int, str]], sw_ver: str = "4.2.1") -> bytes:
    """Build a synthetic 108-byte BinaryHdr + 72-byte eventLogHdr + 128-byte records blob."""
    el_hdr = struct.pack(
        "<II60sI",
        len(records),
        0,
        sw_ver.encode("ascii")[:60].ljust(60, b"\x00"),
        (2 << 16) | 18,
    )
    body = bytearray(el_hdr)
    for ts, txt in records:
        body += struct.pack("<II120s", ts, 0, txt.encode("ascii")[:120].ljust(120, b"\x00"))
    bhdr = struct.pack(
        dls.BINARY_HDR_FMT,
        1,                       # HeaderVersion
        dls.BIN_TYPE_DISK_LOG,   # DiagBinaryType
        3,                       # DiagBinaryFormatVersion
        10,                      # Platform = 5N
        0,                       # ARM
        0,                       # LittleEndian
        sw_ver.encode("ascii").ljust(32, b"\x00"),
        0,                       # VxWorks
        b"VxWorks 6.8".ljust(32, b"\x00"),
        1700000000,
        0, 0,
        len(body),
    )
    return bhdr + bytes(body)


class TestDroboLifetimeStats(unittest.TestCase):
    def test_v2_encrypt_decrypt_roundtrip_and_plaintext(self) -> None:
        sample = "PMU Reports Voltages: (AC == 12.100V) (Batt == 4.120V)\nTotal = 5:12 in 9 cycles\n"
        enc = _encrypt_v2(sample)
        self.assertTrue(enc.startswith(dls.V2_ENC_HEADER))
        self.assertEqual(dls.decrypt_v2(enc), sample)
        self.assertEqual(dls.decrypt_v2(b"plain ascii log\n"), "plain ascii log\n")

    def test_duration_parser_and_ring_wrap(self) -> None:
        self.assertEqual(dls.parse_drobo_duration_secs("10Days:2Hrs:3Mins:4Secs"), 10 * 86400 + 2 * 3600 + 184)
        self.assertEqual(dls.parse_drobo_duration_secs("58Secs"), 58)
        self.assertEqual(dls.parse_drobo_duration_secs("not a duration"), -1)

        # Build a tiny wrapped 4-slot DOM ring (write_idx=6 -> wrapped at slot 2)
        buf = bytearray(struct.pack("<I", 6))
        entries = [
            (1700000300, "entry-3"),
            (1700000400, "entry-4"),
            (1700000100, "entry-1"),
            (1700000200, "entry-2"),
        ]
        for ts, msg in entries:
            buf += struct.pack("<II120s", ts, 0, msg.encode("ascii").ljust(120, b"\x00"))
        recs, meta = dls.parse_eventlog_bytes(bytes(buf), "test_ring")
        self.assertTrue(meta["wrapped"])
        self.assertEqual([r.text for r in recs], ["entry-1", "entry-2", "entry-3", "entry-4"])

    def test_synthetic_dashboard_diag_zip_with_smart_and_net(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            zpath = tdp / "DRB999999999999_20261208.zip"
            dump_dir = tdp / "decrypted"

            ev_bin = _pack_binary_eventlog([
                (1420070400, "ELM: Boot 5N DRB999999999999 Flags: 0xc0, ver: 8.123.114095(4.2.1)"),
                (1420070410, "DPM: slot 0 contains LD #0 (3.64TiB) WWN=>WD-HEIRLOOM01 WDCWD40EFRX-68WT0N0 82.00A82"),
                (1420156800, "DUD: Array uptime is 100Days:5Hrs:0Mins:0Secs, Capacity: Free=2.00TiB(50.00%), Used=2.00TiB(50.00%)"),
                (1500000000, "SCRUB::scrub finished. Scrubbed 4000 userdata Zones in 2Hrs:10Secs at a rate of 2 seconds per Zone (~420 MiB/s)"),
                (1500001000, "DPM::hotplug: disk REMOVED from slot 2 has no associated LD, probably failed or expunged"),
                (1500002000, "LM: rebuild completed in 4Hrs:12Mins"),
            ])
            locked_txt = (
                "PMU Version: 1.0.0x007B, Download Version 123\n"
                "Total = 12:45 in 14 cycles\n"
                "PMU Reports Voltages:  (AC == 12.088V)    (Batt == 4.050V)\n"
                "CPU Core Temp: 44 C, PMU Core Temp = 33 C\n"
                "Slot 0 Serial: WD-HEIRLOOM01\n"
                "  5 Reallocated_Sector_Ct   0x0033   200   200   140    Pre-fail  Always       -       0\n"
                "  9 Power_On_Hours          0x0032   010   010   000    Old_age   Always       -       87654\n"
                "194 Temperature_Celsius     0x0022   115   108   000    Old_age   Always       -       34\n"
                "241 Total_LBAs_Written      0x0032   100   100   000    Old_age   Always       -       987654321\n"
                "242 Total_LBAs_Read         0x0032   100   100   000    Old_age   Always       -       1234567890\n"
            )
            lx_txt = (
                "eth0      Link encap:Ethernet\n"
                "          RX bytes:1234567890 (1.1 GiB)  TX bytes:9876543210 (9.1 GiB)\n"
            )

            with zipfile.ZipFile(zpath, "w") as zf:
                zf.writestr("EventLog.bin", ev_bin)
                zf.writestr("vxLockedDiags.txt", _encrypt_v2(locked_txt))
                zf.writestr("LxSystemInfo.txt", lx_txt)

            diag_data = dls.collect_from_diag_zip(zpath, dump_dir=dump_dir)
            stats = dls.analyze_lifetime_stats(diag_data=diag_data)

            self.assertEqual(stats["identity"]["serial"], "DRB999999999999")
            self.assertEqual(stats["identity"]["created_sw_version"], "4.2.1")
            self.assertEqual(stats["identity"]["created_pack_version"], "2/18")
            self.assertAlmostEqual(stats["uptime"]["total_logged_hours"], 2405.0, places=1)
            self.assertIn("WD-HEIRLOOM01", stats["drives"])
            self.assertEqual(stats["smart_drives"]["WD-HEIRLOOM01"]["attrs"]["9:Power_On_Hours"], 87654)
            self.assertEqual(stats["smart_drives"]["WD-HEIRLOOM01"]["attrs"]["241:Total_LBAs_Written"], 987654321)
            self.assertEqual(stats["pmu_battery_cycles"][-1]["cycles"], 14)
            self.assertEqual(stats["linux_net_counters"][0]["tx_bytes"], 9876543210)
            self.assertEqual(len(stats["failures_and_rebuilds"]["expunged_or_failed_events"]), 1)
            self.assertEqual(stats["failures_and_rebuilds"]["rebuilds_completed"], 1)
            self.assertEqual(stats["maintenance"]["total_userdata_zones_scrubbed"], 4000)
            self.assertTrue((dump_dir / "vxLockedDiags.txt.txt").is_file())

            md = dls.render_markdown_report(stats)
            self.assertIn("87,654", md)
            self.assertIn("WD-HEIRLOOM01", md)
            # Ensure terminal output encodes cleanly under Windows cp1252
            dls.render_terminal_summary(stats).encode("cp1252")

    def test_real_5n_live_dom_end_to_end(self) -> None:
        dom_dir = _REPO_ROOT / "devices" / "drobo-5n" / "dom" / "live-files"
        if not dom_dir.is_dir():
            self.skipTest("5N live DOM fixtures not present")
        dom_data = dls.collect_from_dom(dom_dir)
        stats = dls.analyze_lifetime_stats(dom_data=dom_data)
        self.assertEqual(stats["identity"]["serial"], "DRB134201A01182")
        self.assertEqual(stats["timeline"]["dom_boot_count"], 124)
        self.assertGreater(stats["uptime"]["total_logged_hours"], 40000.0)
        self.assertGreaterEqual(len(stats["drives"]), 20)
        # Ensure bogus future RTC timestamps (like 2054) are clamped out
        for d in stats["drives"].values():
            self.assertLessEqual(d["last_ts"], 2208988800)
        # Ensure Bay 0-4 HDDs are not mislabeled as mSATA Cache SSD
        self.assertEqual(stats["drives"]["WK303RJP"]["type"], "HDD")
        self.assertEqual(stats["drives"]["S41MNB0K302195T"]["type"], "mSATA Cache SSD")
        # JSON serializable + cp1252 terminal safe
        json.dumps(stats)
        dls.render_terminal_summary(stats).encode("cp1252")


if __name__ == "__main__":
    unittest.main()
