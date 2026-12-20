#!/usr/bin/env python3
"""End-to-end tests for:
  1. Full `+0x20000` MBus Dynamic Remap (`0xD0000000 <-> 0xF1000000`), MPIC + SHMQueue Doorbell,
     `mvXor` (`+0x60000`), `mvSata` (`+0xA0000`), and all 8 QEMU 9.2.0 Multi-SoC C drivers.
  2. Live RFC 3720 iSCSI (`TCP`) + Drobo SCSI Mode Page `0x3A` (`0x01`..`0x33`) round-trip
     parsed by `dashboard/web/drobo_das.py` + `0xEA` Vendor Unique SYSOP + RO write-protect.
  3. 4-Tier Pre-Flash Firmware Verifier (`emulation/firmware_verifier.py`) proving Stock
     `FCTL3` flash unlocks > 0 vs Immortal PMU `0` unlocks + DroboShare `DSIH` / `sledd` NOP.
"""

from __future__ import annotations

import socket
import struct
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
for _p in (str(REPO_ROOT), str(REPO_ROOT / "dashboard" / "web"), str(REPO_ROOT / "tools")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import drobo_das  # noqa: E402
from emulation.drobo_scsi_iscsi import (  # noqa: E402
    DroboIscsiTargetServer,
    DroboScsiDevice,
    ISCSI_OP_DATA_IN,
    ISCSI_OP_LOGIN_REQ,
    ISCSI_OP_LOGIN_RSP,
    ISCSI_OP_LOGOUT_REQ,
    ISCSI_OP_LOGOUT_RSP,
    ISCSI_OP_SCSI_CMD,
    ISCSI_OP_SCSI_RSP,
    ISCSI_OP_TEXT_REQ,
    ISCSI_OP_TEXT_RSP,
    SCSI_STATUS_CHECK_CONDITION,
    SCSI_STATUS_GOOD,
    _iscsi_pad,
    _recv_exact,
)
from emulation.firmware_verifier import verify_any_firmware  # noqa: E402
from emulation.tier4_armada_xp import (  # noqa: E402
    ARMADA_XP_BOOT_REGS_BASE,
    ARMADA_XP_LINUX_REGS_BASE,
    ArmadaXpMmioBus,
    IRQ_MVSATA,
    IRQ_MVXOR0,
    IRQ_UART2,
    OFF_MBUS,
    OFF_MPIC_CPU,
    OFF_MPIC_MAIN,
    OFF_MVSATA,
    OFF_MVXOR,
    OFF_SAR_DEVID,
    SOC_FAMILY_MAPS,
)
from emulation.virtual_drobo import VirtualDroboServer, prepare_virtual_pool  # noqa: E402


def _send_iscsi_pdu(sock: socket.socket, opcode: int, flags: int, itt: int, cmd_sn: int,
                    data: bytes = b"", cdb: bytes = b"") -> tuple[int, int, bytes]:
    bhs = bytearray(48)
    bhs[0] = opcode & 0x3F
    bhs[1] = flags & 0xFF
    dlen = len(data)
    bhs[5] = (dlen >> 16) & 0xFF
    bhs[6] = (dlen >> 8) & 0xFF
    bhs[7] = dlen & 0xFF
    struct.pack_into(">I", bhs, 16, itt)
    struct.pack_into(">I", bhs, 24, cmd_sn)
    if cdb:
        bhs[32 : 32 + len(cdb)] = cdb[:16]
    sock.sendall(bytes(bhs) + _iscsi_pad(data))

    rbhs = _recv_exact(sock, 48)
    rop = rbhs[0] & 0x3F
    rstatus = rbhs[3]
    rdlen = (rbhs[5] << 16) | (rbhs[6] << 8) | rbhs[7]
    rpad = (4 - (rdlen % 4)) % 4
    rdata = _recv_exact(sock, rdlen + rpad)[:rdlen] if rdlen else b""
    return rop, rstatus, rdata


class FullEmulationAndVerifierTests(unittest.TestCase):
    def test_full_mbus_dynamic_remap_mpic_doorbell_mvxor_and_qemu_multi_soc_drivers(self) -> None:
        bus = ArmadaXpMmioBus(auto_boot_immortal_pmu=True, sata_bay_count=8, soc_family="armada-xp")
        self.assertEqual(bus.active_regs_base, ARMADA_XP_BOOT_REGS_BASE)
        self.assertEqual(bus.read32(ARMADA_XP_BOOT_REGS_BASE + OFF_SAR_DEVID + 0x04) >> 16, 0x7846)

        # Dynamically remap internal register container 0xD0000000 -> 0xF1000000 via +0x20080!
        bus.write32(ARMADA_XP_BOOT_REGS_BASE + OFF_MBUS + 0x80, ARMADA_XP_LINUX_REGS_BASE)
        self.assertEqual(bus.active_regs_base, ARMADA_XP_LINUX_REGS_BASE)
        self.assertEqual(bus.read32(ARMADA_XP_LINUX_REGS_BASE + OFF_MBUS + 0x80), ARMADA_XP_LINUX_REGS_BASE)

        # Enable MPIC IRQ 43 (UART2), send 'V\r' -> real Tier 1 MSP430 replies -> MPIC IACK == 43!
        bus.write32(ARMADA_XP_LINUX_REGS_BASE + OFF_MPIC_MAIN + 0x30, IRQ_UART2)
        for ch in b"V\r":
            bus.write32(ARMADA_XP_LINUX_REGS_BASE + 0x12200, ch)
        self.assertEqual(bus.read32(ARMADA_XP_LINUX_REGS_BASE + OFF_MPIC_CPU + 0xB4), IRQ_UART2)
        reply = bytearray()
        while bus.read32(ARMADA_XP_LINUX_REGS_BASE + 0x12200 + 0x14) & 0x01:
            reply.append(bus.read32(ARMADA_XP_LINUX_REGS_BASE + 0x12200) & 0xFF)
        self.assertIn(b"1.0.0x307C", bytes(reply))
        self.assertEqual(bus.read32(ARMADA_XP_LINUX_REGS_BASE + OFF_MPIC_CPU + 0xB4), 0x3FF)

        # Test SHMQueue AMP Doorbell (+0x21878 / +0x2187C)
        bus.write32(ARMADA_XP_LINUX_REGS_BASE + OFF_MPIC_CPU + 0x7C, 0x00000004)
        bus.mpic.trigger_doorbell(0x00000004)
        self.assertEqual(bus.read32(ARMADA_XP_LINUX_REGS_BASE + OFF_MPIC_CPU + 0xB4), 1)
        bus.write32(ARMADA_XP_LINUX_REGS_BASE + OFF_MPIC_CPU + 0x78, ~0x00000004)
        self.assertEqual(bus.read32(ARMADA_XP_LINUX_REGS_BASE + OFF_MPIC_CPU + 0x78), 0)

        # Test mvXor (+0x60000 -> IRQ 51) & mvSata (+0xA0000 -> IRQ 55)
        bus.write32(ARMADA_XP_LINUX_REGS_BASE + OFF_MPIC_MAIN + 0x30, IRQ_MVXOR0)
        bus.write32(ARMADA_XP_LINUX_REGS_BASE + OFF_MVXOR + 0x20, 0x1)
        self.assertEqual(bus.read32(ARMADA_XP_LINUX_REGS_BASE + OFF_MPIC_CPU + 0xB4), IRQ_MVXOR0)

        bus.write32(ARMADA_XP_LINUX_REGS_BASE + OFF_MPIC_MAIN + 0x34, IRQ_MVXOR0)
        bus.write32(ARMADA_XP_LINUX_REGS_BASE + OFF_MPIC_MAIN + 0x30, IRQ_MVSATA)
        bus.write32(ARMADA_XP_LINUX_REGS_BASE + OFF_MVSATA + 0x2014, 0x40)
        self.assertEqual(bus.read32(ARMADA_XP_LINUX_REGS_BASE + OFF_MPIC_CPU + 0xB4), IRQ_MVSATA)

        # All 4 SoC families + all 8 QEMU 9.2.0 C drivers present & registered
        self.assertEqual(set(SOC_FAMILY_MAPS.keys()), {"armada-xp", "armada-385", "kirkwood", "octeon-mips64"})
        qdir = REPO_ROOT / "emulation" / "qemu" / "hw" / "arm"
        for fname in (
            "drobo_armada_xp.h",
            "drobo_armada_xp.c",
            "armada_xp_mbus.c",
            "armada_xp_mpic.c",
            "armada_xp_timers.c",
            "armada_xp_twsi.c",
            "armada_xp_gpio_soc.c",
            "armada_xp_mvxor.c",
            "armada_xp_mvsata.c",
        ):
            self.assertTrue((qdir / fname).is_file(), f"Missing QEMU driver {fname}")
        board_c = (qdir / "drobo_armada_xp.c").read_text(encoding="utf-8")
        for mname in ('"drobo-armada-xp"', '"drobo-armada-385"', '"drobo-kirkwood"'):
            self.assertIn(mname, board_c)

    def test_live_iscsi_rfc3720_and_drobo_mode_page_3a_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pool, _ = prepare_virtual_pool(Path(td) / "pool", bay_sizes_mib=(2, 3, 4, 6), redundancy=1)
            try:
                with VirtualDroboServer(
                    pool=pool,
                    model_key="b810i",
                    host="127.0.0.1",
                    notify_port=0,
                    cmd_port=0,
                    discovery_port=-1,
                    iscsi_port=0,
                    enable_pmu_sim=False,
                ) as srv:
                    self.assertGreater(srv.iscsi_port, 0)
                    assert srv.scsi_device is not None

                    with socket.create_connection(("127.0.0.1", srv.iscsi_port), timeout=5.0) as sk:
                        # 1. Login Request -> Login Response
                        rop, _, rdata = _send_iscsi_pdu(
                            sk, ISCSI_OP_LOGIN_REQ, 0x83, 1, 0,
                            data=b"InitiatorName=iqn.2026-12.opendrobo:test\x00SessionType=Discovery\x00AuthMethod=None\x00",
                        )
                        self.assertEqual(rop, ISCSI_OP_LOGIN_RSP)
                        self.assertIn(b"AuthMethod=None", rdata)

                        # 2. SendTargets=All -> returns Drobo B810i IQN
                        rop, _, rdata = _send_iscsi_pdu(sk, ISCSI_OP_TEXT_REQ, 0x80, 2, 1, data=b"SendTargets=All\x00")
                        self.assertEqual(rop, ISCSI_OP_TEXT_RSP)
                        self.assertIn(srv.scsi_device.iqn.encode("ascii"), rdata)

                        # 3. SCSI INQUIRY -> parsed cleanly by drobo_das.parse_inquiry
                        cdb_inq = bytes([0x12, 0x00, 0x00, 0x00, 36, 0x00])
                        rop, rstat, rdata = _send_iscsi_pdu(sk, ISCSI_OP_SCSI_CMD, 0xC1, 3, 2, cdb=cdb_inq)
                        self.assertEqual(rop, ISCSI_OP_DATA_IN)
                        self.assertEqual(rstat, SCSI_STATUS_GOOD)
                        inq = drobo_das.parse_inquiry(rdata)
                        self.assertEqual(inq["vendor"], "TRUSTED")
                        self.assertIn("B810i", inq["product"])

                        # 4. SCSI VPD 0x80 Unit Serial -> matches exact DDService.exe B810i serial (01C)
                        cdb_vpd = bytes([0x12, 0x01, 0x80, 0x00, 64, 0x00])
                        _, _, vpd = _send_iscsi_pdu(sk, ISCSI_OP_SCSI_CMD, 0xC1, 4, 3, cdb=cdb_vpd)
                        self.assertEqual(drobo_das.parse_vpd_serial(vpd), srv.serial)

                        # 5. MODE SENSE(10) Page 0x3A Subpages 0x01/0x02/0x03/0x05/0x08/0x09/0x33 -> drobo_das roundtrip!
                        def _ms3a(sub: int) -> bytes:
                            cdb = struct.pack(">BBBBBBBH B", 0x5A, 0x00, 0x3A, sub, 0, 0, 0, 1024, 0)
                            _, st, d = _send_iscsi_pdu(sk, ISCSI_OP_SCSI_CMD, 0xC1, 10 + sub, 10 + sub, cdb=cdb)
                            self.assertEqual(st, SCSI_STATUS_GOOD)
                            return drobo_das.extract_mode_page_3a(d, sub)

                        self.assertEqual(drobo_das.parse_config_01(_ms3a(0x01))["max_slots"], 8)
                        cap = drobo_das.parse_capacity_02(_ms3a(0x02))
                        self.assertGreater(cap["total"], 0)
                        slots, leds = drobo_das.parse_slots_03(_ms3a(0x03))
                        self.assertEqual(len(slots), 8)
                        self.assertEqual(leds[:4], ["green", "green", "green", "green"])
                        self.assertEqual(drobo_das.parse_settings_05(_ms3a(0x05))["name"], srv.name)
                        self.assertIn("2.0.1", drobo_das.parse_firmware_08(_ms3a(0x08))["version"])
                        self.assertEqual(drobo_das.parse_status_09(_ms3a(0x09))["health"], "Good")
                        self.assertEqual(drobo_das.parse_sys_status_33(_ms3a(0x33))["temperature_c"], 36)

                        # 6. Drobo 0xEA Vendor Unique SYSOP 0x0A -> live VxWorks shell!
                        cdb_vu = bytes([0xEA, 0x10, 0x00, 0x0A, 0, 0, 0, 0, 0, 0])
                        _, st, vu_out = _send_iscsi_pdu(sk, ISCSI_OP_SCSI_CMD, 0xE1, 90, 90, data=b"version\x00", cdb=cdb_vu)
                        self.assertEqual(st, SCSI_STATUS_GOOD)
                        self.assertIn(b"VxWorks", vu_out)

                        # 7. Clean Logout
                        rop, _, _ = _send_iscsi_pdu(sk, ISCSI_OP_LOGOUT_REQ, 0x80, 99, 99)
                        self.assertEqual(rop, ISCSI_OP_LOGOUT_RSP)

                    # Read-only device strictly blocks WRITE(10) with DATA PROTECT!
                    ro_dev = DroboScsiDevice(read_only=True)
                    st, _ = ro_dev.execute_cdb(struct.pack(">BBIHBB", 0x2A, 0, 0, 1, 0, 0), data_out=b"\xAA" * 512)
                    self.assertEqual(st, SCSI_STATUS_CHECK_CONDITION)
                    self.assertEqual(ro_dev.last_sense[2], 0x07)  # DATA PROTECT
            finally:
                pool.close()

    def test_four_tier_firmware_verifier_stock_vs_immortal_and_droboshare(self) -> None:
        immortal_5n = REPO_ROOT / "devices" / "drobo-5n" / "custom-firmware" / "5N-ODP-CF-IMMORTAL_PMU" / "5N-ODP-CF-IMMORTAL_PMU.tdf"
        stock_5n = REPO_ROOT / "devices" / "drobo-5n" / "firmware" / "4.2.1" / "release.Drobo5N.4-2-1.tdf"
        ds_univ = REPO_ROOT / "devices" / "droboshare" / "custom-firmware" / "DS-ODP-CF-SSH+UNIVERSAL_DAS" / "DS-ODP-CF-SSH+UNIVERSAL_DAS.tds"

        r_imm = verify_any_firmware(immortal_5n)
        self.assertTrue(r_imm["all_passed"])
        self.assertEqual(r_imm["pmu"]["fctl3_unlocks"], 0)
        self.assertIn("1.0.0x307C", r_imm["pmu"]["uart_V_reply"])
        self.assertTrue(r_imm["pmu"]["tier4_mpic_irq43_delivered"])
        self.assertTrue(r_imm["rootfs"]["zero_phone_home_hosts"])

        r_stk = verify_any_firmware(stock_5n)
        self.assertTrue(r_stk["all_passed"])
        self.assertGreater(r_stk["pmu"]["fctl3_unlocks"], 0)
        self.assertIn("1.0.0x307A", r_stk["pmu"]["uart_V_reply"])

        r_ds = verify_any_firmware(ds_univ)
        self.assertTrue(r_ds["all_passed"])
        self.assertTrue(r_ds["markers"]["sledd_universal_das"])
        self.assertTrue(r_ds["markers"]["has_hosts_block"])

    def test_all_bay_geometries_4_5_8_12_virtual_disk_bench(self) -> None:
        from emulation.all_models_disk_bench import run_all_geometries

        results = run_all_geometries()
        self.assertEqual(len(results), 4)
        self.assertEqual([r["final_bay_count"] for r in results], [4, 5, 8, 12])
        for r in results:
            self.assertTrue(r["passed"])
            self.assertTrue(r["ddr_two_drive_failure_survived"])
            self.assertGreaterEqual(r["bitrot_scrub_repaired"], 1)

    def test_legacy_pack_synthesizer_4_5_8_12_bays_and_qemu_mvsata_dma(self) -> None:
        from beyondraid.recovery import BeyondRaidPack
        from emulation.legacy_pack_synthesizer import synthesize_legacy_pack, verify_synthesized_pack

        with tempfile.TemporaryDirectory(prefix="odp_synth_test_") as td:
            for key in ("mini", "5n", "b800fs", "b1200i"):
                info = synthesize_legacy_pack(Path(td) / key, profile_key=key)
                res = verify_synthesized_pack(info)
                self.assertTrue(res["healthy_and_parity_ok"])
                self.assertTrue(res["single_disk_drop_ok"])
                self.assertTrue(res["double_disk_rdp_drop_ok"])

            # Mount synthesized 8-bay B800fs Legacy BeyondRAID pack live in VirtualDroboServer (strictly RO!)
            b800_paths = [Path(p) for p in sorted((Path(td) / "b800fs").glob("*.img"))]
            with BeyondRaidPack(b800_paths) as legacy_pack:
                with VirtualDroboServer(
                    legacy_pack=legacy_pack,
                    model_key="b800fs",
                    host="127.0.0.1",
                    notify_port=0,
                    cmd_port=0,
                    discovery_port=-1,
                    enable_pmu_sim=False,
                ) as srv:
                    self.assertTrue(srv.is_legacy_ro)
                    xml = srv._build_esaupdate_xml().decode("utf-8", "replace")
                    self.assertIn("<mSlotCountExp>8</mSlotCountExp>", xml)
                    self.assertIn("DroboB800fs", xml)

        mvsata_c = (REPO_ROOT / "emulation" / "qemu" / "hw" / "arm" / "armada_xp_mvsata.c").read_text(encoding="utf-8")
        for marker in ("axp_mvsata_process_crqb", "dma_memory_read", "dma_memory_write", "blk_pread", "blk_pwrite", "drobo-bay"):
            self.assertIn(marker, mvsata_c)

    def test_unowned_models_experimental_lab_all_17_models_and_28_pair_b800fs_rdp(self) -> None:
        from emulation.unowned_models_lab import run_full_lab

        lab = run_full_lab()
        self.assertEqual([r["pairs_tested"] for r in lab["experiment_a_exhaustive_rdp"]], [6, 10, 28, 6])
        self.assertEqual(len(lab["experiment_b_unowned_protocols"]), 17)
        self.assertTrue(all(r["passed"] for r in lab["experiment_b_unowned_protocols"]))
        self.assertEqual(len(lab["experiment_c_multi_soc_mmio"]), 3)

    def test_all_drobos_automated_disk_experiments_8_of_8_pass(self) -> None:
        from emulation.all_drobos_disk_experiments import run_all_experiments

        report = run_all_experiments()
        self.assertTrue(report["all_pass"])
        self.assertEqual(report["total_experiments"], 8)
        self.assertEqual(report["passed"], 8)
        self.assertEqual(report["experiments"][0]["models_tested"], 21)

    def test_virtual_drobo_full_tmcmd_hardware_parity_and_ro_guards(self) -> None:
        from beyondraid.open_beyondraid import OpenBeyondRaidPool
        from beyondraid.recovery import BeyondRaidPack
        from emulation.legacy_pack_synthesizer import synthesize_legacy_pack

        with tempfile.TemporaryDirectory(prefix="odp_tmcmd_parity_") as td:
            pdir = Path(td) / "obr1"
            pdir.mkdir()
            disks = []
            for i, mb in enumerate((2, 3, 4, 6)):
                p = pdir / f"bay{i}.img"
                with open(p, "wb") as f:
                    f.truncate(mb * 1024 * 1024)
                disks.append(p)
            pool = OpenBeyondRaidPool.create(disks, redundancy=1, fsync=False)
            try:
                srv = VirtualDroboServer(
                    pool=pool,
                    pool_dir=pdir,
                    model_key="5n2",
                    host="127.0.0.1",
                    notify_port=0,
                    cmd_port=0,
                    discovery_port=-1,
                    enable_pmu_sim=False,
                )
                def tm(cid: int, inner: str = "") -> str:
                    xml = f"<TMCmd><CmdID>{cid}</CmdID>{inner}</TMCmd>".encode("utf-8")
                    return srv._handle_tmcmd(xml, "127.0.0.1").decode("utf-8", "replace")

                # SetConfig (CmdID 31, fixed from old 29!) updates shares & name
                self.assertIn("OK", tm(31, "<NasName>Lab-5N2</NasName><Shares><Share><ShareName>Backups</ShareName></Share><Share><ShareName>Media</ShareName></Share></Shares>"))
                self.assertEqual(srv.name, "Lab-5N2")
                shares_xml = tm(81)
                self.assertIn("<ShareName>Backups</ShareName>", shares_xml)
                self.assertIn("<ShareName>Media</ShareName>", shares_xml)

                # DroboDR (CmdIDs 35..41)
                self.assertIn("OK", tm(36, "<Enabled>1</Enabled><Role>Source</Role><TargetHost>192.168.0.50</TargetHost><ScheduleHours>6</ScheduleHours>"))
                self.assertIn("<TargetHost>192.168.0.50</TargetHost>", tm(35))
                self.assertIn("SyncNow OK", tm(40))
                self.assertIn("incremental sync completed", tm(37))

                # DroboApps (77/78), Sensors (62..67), LUNs (2/4/5/3), Repair (16), Diags (29), Events (83/99), Standby (22)
                self.assertIn("OK", tm(78, "<AppName>plex</AppName><Action>install</Action>"))
                self.assertIn("<Name>plex</Name>", tm(77))
                self.assertIn("<VoltageMV>4120</VoltageMV>", tm(67))
                self.assertIn("<RPM>1450</RPM>", tm(63))
                self.assertIn("<LUNID>1</LUNID>", tm(2, "<Name>VMStore</Name>"))
                self.assertIn("Virtual Repair/Scrub OK", tm(16))
                self.assertIn("<Diagnostics>", tm(29))
                self.assertIn("OK", tm(99, "<Message>Bench test event</Message>"))
                self.assertIn("Bench test event", tm(83))
                self.assertIn("Virtual Standby OK", tm(22))
                self.assertTrue(srv.standby_mode)
            finally:
                pool.close()

            # Verify strict Read-Only guards block mutating TMCmds (2, 16, 24, 33, 49, 50) on Legacy BeyondRAID!
            ldir = Path(td) / "legacy"
            ldir.mkdir()
            info = synthesize_legacy_pack(ldir, profile_key="5d")
            with BeyondRaidPack([Path(p) for p in info["disk_paths"]]) as lpack:
                ro_srv = VirtualDroboServer(
                    legacy_pack=lpack,
                    model_key="5n2",
                    host="127.0.0.1",
                    notify_port=0,
                    cmd_port=0,
                    discovery_port=-1,
                    enable_pmu_sim=False,
                )
                for blocked_cid in (2, 16, 24, 33, 49, 50):
                    rep = ro_srv._handle_tmcmd(f"<TMCmd><CmdID>{blocked_cid}</CmdID></TMCmd>".encode(), "127.0.0.1").decode("utf-8", "replace")
                    self.assertIn("ERROR", rep, f"CmdID {blocked_cid} MUST be blocked in legacy RO mode")


if __name__ == "__main__":
    unittest.main()
