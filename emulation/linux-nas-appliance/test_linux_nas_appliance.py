#!/usr/bin/env python3
"""Unit & integration tests for OpenDrobo Universal Linux NAS Appliance."""

from __future__ import annotations

import socket
import struct
import sys
import tempfile
import unittest
from pathlib import Path

_THIS_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _THIS_DIR.parent.parent
for _p in (str(_REPO_ROOT), str(_THIS_DIR), str(_REPO_ROOT / "emulation")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import opendrobo_nas_appliance as nas  # noqa: E402
from beyondraid.open_beyondraid.pool import OpenBeyondRaidPool  # noqa: E402
from emulation.legacy_pack_synthesizer import synthesize_legacy_pack  # noqa: E402


class TestLinuxNasAppliance(unittest.TestCase):
    def test_doctor_and_unit_generators(self) -> None:
        doc = nas.detect_linux_nas_environment()
        self.assertIn("os", doc)
        self.assertIn("modes_supported", doc)
        self.assertTrue(doc["modes_supported"]["obr1_python"])
        self.assertTrue(doc["modes_supported"]["legacy_beyondraid_ro"])
        self.assertTrue(doc["modes_supported"]["official_drobo_dashboard_lan"])

        unit = nas.generate_systemd_unit(install_dir="/opt/opendrobo", config_path="/etc/opendrobo/appliance.json")
        self.assertIn("opendrobo_nas_appliance.py run --config /etc/opendrobo/appliance.json", unit)
        self.assertIn("WantedBy=multi-user.target", unit)

        smb = nas.generate_samba_share_conf(share_name="DroboRescue", mount_path="/mnt/drobo", read_only=True)
        self.assertIn("[DroboRescue]", smb)
        self.assertIn("read only = yes", smb)

    def test_safety_guard_blocks_readynas_md0_mounted_and_unconfirmed_block_devs(self) -> None:
        fake_mdstat = (
            "Personalities : [raid1] [raid5]\n"
            "md0 : active raid1 sda1[0] sdb1[1] sdc1[2]\n"
            "      4191232 blocks super 1.2 [3/3] [UUU]\n"
            "md127 : active raid5 sda3[0] sdb3[1] sdc3[2]\n"
            "      1953511424 blocks super 1.2 level 5, 64k chunk, algorithm 2 [3/3] [UUU]\n"
        )
        fake_mounts = (
            "/dev/md0 / ext4 rw,relatime 0 0\n"
            "/dev/sdd1 /mnt/backup ext4 rw 0 0\n"
        )

        # 1. Raw block device without --confirm-format MUST fail
        ok, errs = nas.check_disk_safety(
            [Path("/dev/sde"), Path("/dev/sdf")],
            confirm_format=False,
            mounts_text=fake_mounts,
            mdstat_text=fake_mdstat,
        )
        self.assertFalse(ok)
        self.assertTrue(any("--confirm-format" in e for e in errs))

        # 2. Netgear ReadyNAS md0 member disk MUST fail EVEN WITH --confirm-format!
        ok2, errs2 = nas.check_disk_safety(
            [Path("/dev/sdb"), Path("/dev/sde")],
            confirm_format=True,
            mounts_text=fake_mounts,
            mdstat_text=fake_mdstat,
        )
        self.assertFalse(ok2)
        self.assertTrue(any("MD-RAID" in e and "md0" in e for e in errs2))

        # 3. Active mounted disk MUST fail EVEN WITH --confirm-format!
        ok3, errs3 = nas.check_disk_safety(
            [Path("/dev/sdd")],
            confirm_format=True,
            mounts_text=fake_mounts,
            mdstat_text=fake_mdstat,
        )
        self.assertFalse(ok3)
        self.assertTrue(any("mounted" in e for e in errs3))

        # 4. Truly unused spare block devices WITH --confirm-format PASS!
        ok4, errs4 = nas.check_disk_safety(
            [Path("/dev/sde"), Path("/dev/sdf")],
            confirm_format=True,
            mounts_text=fake_mounts,
            mdstat_text=fake_mdstat,
        )
        self.assertTrue(ok4, errs4)

    def test_obr1_appliance_init_probe_and_live_server(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            disks = []
            for idx, kb in enumerate((256, 320, 384)):
                p = root / f"bay{idx}.img"
                p.write_bytes(b"\x00" * (kb * 1024))
                disks.append(p)

            cfg_path = root / "appliance.json"
            rc = nas.main([
                "init",
                "--disks", *[str(d) for d in disks],
                "--redundancy", "1",
                "--model", "5n",
                "--name", "ReadyNAS-OpenDrobo-Test",
                "--config", str(cfg_path),
            ])
            self.assertEqual(rc, 0)
            self.assertTrue(cfg_path.is_file())

            probed = nas.probe_disk_headers(disks)
            self.assertTrue(all(h["format"] == "obr1" for h in probed))

            with nas.LinuxNasAppliance(
                mode="obr1",
                disks=disks,
                model_key="5n",
                name="ReadyNAS-OpenDrobo-Test",
                host="127.0.0.1",
                notify_port=0,
                cmd_port=0,
                discovery_port=0,
                nbd_port=0,
                webdav_port=0,
                iscsi_port=0,
            ) as app:
                st = app.status()
                self.assertTrue(st["running"])
                self.assertFalse(st["read_only"])
                self.assertGreater(st["ports"]["notify_port"], 0)
                self.assertGreater(st["ports"]["nbd_port"], 0)
                self.assertGreater(st["ports"]["iscsi_port"], 0)

                # Verify Official Drobo Dashboard TCP 5000 notify stream responds cleanly!
                with socket.create_connection(("127.0.0.1", st["ports"]["notify_port"]), timeout=3.0) as sk:
                    hdr = sk.recv(16)
                    self.assertEqual(hdr[:8], b"DRINASD\x00")
                    plen = struct.unpack(">I", hdr[12:16])[0]
                    payload = b""
                    while len(payload) < plen:
                        chunk = sk.recv(plen - len(payload))
                        if not chunk:
                            break
                        payload += chunk
                    self.assertIn(b"<ESATMUpdate>", payload)
                    self.assertIn(b"ReadyNAS-OpenDrobo-Test", payload)

    def test_legacy_beyondraid_ro_appliance_mode(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "pack5n"
            res = synthesize_legacy_pack(root, profile_key="5n")
            disk_paths = [Path(p) for p in res["disk_paths"]]

            # Verify probe_disk_headers detects real BeyondRAID DIS magic (0xFEEDBEEF)!
            probed = nas.probe_disk_headers(disk_paths)
            self.assertTrue(
                all(h["format"] == "legacy-beyondraid" for h in probed),
                f"Expected legacy-beyondraid for synthesized DIS disks, got: {probed}",
            )

            with nas.LinuxNasAppliance(
                mode="legacy-ro",
                disks=disk_paths,
                model_key="5n",
                name="Dead-5N-On-ReadyNAS",
                host="127.0.0.1",
                notify_port=0,
                cmd_port=0,
                discovery_port=0,
                nbd_port=0,
                webdav_port=None,
                iscsi_port=None,
            ) as app:
                st = app.status()
                self.assertTrue(st["running"])
                self.assertTrue(st["read_only"])
                self.assertEqual(st["mode"], "legacy-ro")
                self.assertGreater(st["ports"]["notify_port"], 0)


if __name__ == "__main__":
    unittest.main()
