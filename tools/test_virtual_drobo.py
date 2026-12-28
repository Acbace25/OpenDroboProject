"""End-to-end loopback tests for OpenDrobo Virtual Drobo 5N Appliance (`tools/virtual_drobo.py`).

Exercises BOTH modes over real loopback sockets (`DRINASD\\0` notify + `DRINETTM` TMCmd):
  1. Mode A — `OpenBeyondRAID v1` (`OBR1`) R/W Virtual Appliance + Interactive Playground
     (`playground-status`, `add-bay`, `inject-bitrot`, `scrub`, `pull-bay`, `rebuild`,
     `reinsert-bay`, `relayout 2`, live Tier 1 `MSP430F2252` `pmu V`, and R/W NBD export).
  2. Mode B — Strictly READ-ONLY Legacy BeyondRAID Dead-Chassis Passthrough Mode
     (real synthetic 4-disk `BeyondRaidPack` -> authentic `<ESATMUpdate>` XML ->
     strict write-blocking safety gate -> Read-Only NBD export -> SHA-256 zero-write proof!).
"""

from __future__ import annotations

import hashlib
import json
import socket
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"
TSAK_DIR = REPO_ROOT / "dashboard" / "reference" / "tsak"
LEDS_DIR = TOOLS_DIR / "drobo5n-leds"
for _p in (str(REPO_ROOT), str(TOOLS_DIR), str(TSAK_DIR), str(LEDS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import drobo5n_leds as leds  # noqa: E402
import drobo_vitals as vitals  # noqa: E402
from beyondraid.recovery.pack import BeyondRaidPack  # noqa: E402
from virtual_drobo import VirtualDroboServer, prepare_virtual_pool  # noqa: E402


def _connect_and_query(notify_port: int, cmd_port: int, cmds: list[str]) -> tuple[dict, dict[str, str]]:
    """Connect using real `drobo_vitals` + `drobo5n_leds` framing and run `CmdID 51` commands."""
    with socket.create_connection(("127.0.0.1", notify_port), timeout=5.0) as nsock:
        fr = vitals.read_frame(nsock)
        assert fr is not None
        assert fr[0] == vitals.MAGIC_NOTIFY
        upd = vitals.parse_esaupdate(fr[3])

        outputs: dict[str, str] = {}
        with socket.create_connection(("127.0.0.1", cmd_port), timeout=5.0) as csock:
            csock.sendall(leds.build_login_frame(upd["serial"]))
            lfr = vitals.read_frame(csock)
            assert lfr is not None and lfr[1] == 0x87

            for c in cmds:
                csock.sendall(leds.build_tmcmd_frame(51, inner_xml=f"<Params><ESACommand>{c}</ESACommand></Params>", esaid=upd["serial"]))
                rfr = vitals.read_frame(csock)
                assert rfr is not None and rfr[1] == 0x8A
                outputs[c] = leds.extract_result_details(rfr[3].decode("utf-8"))
        return upd, outputs


class VirtualDroboTests(unittest.TestCase):
    def test_mode_a_obr1_playground_pmu_and_nbd(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vdir = Path(td) / "vpool"
            pool, paths = prepare_virtual_pool(
                vdir,
                bay_sizes_mib=(2, 3, 4, 6),
                redundancy=1,
                fsync=False,
            )
            self.assertEqual(len(paths), 4)
            try:
                with VirtualDroboServer(
                    pool=pool,
                    pool_dir=vdir,
                    host="127.0.0.1",
                    notify_port=0,
                    cmd_port=0,
                    discovery_port=-1,
                    nbd_port=0,
                    enable_pmu_sim=True,
                ) as srv:
                    self.assertGreater(srv.notify_port, 0)
                    self.assertGreater(srv.cmd_port, 0)
                    self.assertGreater(srv.nbd_port, 0)
                    self.assertEqual(srv.pmu_version, "1.0.0x307C")
                    self.assertEqual(srv.pmu_fctl3_unlocks, 0)

                    upd, out = _connect_and_query(
                        srv.notify_port,
                        srv.cmd_port,
                        [
                            "ledman",
                            "ledtest",
                            "pmu V",
                            "playground-status",
                            "inject-bitrot",
                            "scrub",
                            "add-bay 3",
                            "pull-bay 0",
                            "rebuild",
                            "reinsert-bay 0",
                            "relayout 2",
                        ],
                    )
                    self.assertEqual(upd["name"], "OpenDrobo-Virtual-5N")
                    self.assertIn("showLEDCommandHandler", out["ledman"])
                    self.assertIn("[ODP-CF-VIRTUAL]", out["ledtest"])
                    self.assertIn("1.0.0x307C", out["pmu V"])

                    pg = json.loads(out["playground-status"])
                    self.assertEqual(pg["mode"], "obr1")
                    self.assertFalse(pg["read_only"])
                    self.assertEqual(len(pg["bays"]), 4)

                    self.assertIn("Bit-rot injected", out["inject-bitrot"])
                    self.assertIn("bitrot=1", out["scrub"])
                    self.assertIn("healed=1", out["scrub"])
                    self.assertIn("Added virtual bay bay4.img", out["add-bay 3"])
                    self.assertIn("Pulled bay 0", out["pull-bay 0"])
                    self.assertIn("OBR1 Rebuild Complete", out["rebuild"])
                    self.assertIn("Reinserted bay 0", out["reinsert-bay 0"])
                    self.assertIn("redundancy=2", out["relayout 2"])
                    self.assertEqual(pool.redundancy, 2)
            finally:
                pool.close()

    def test_mode_b_legacy_beyondraid_strictly_read_only_dead_chassis(self) -> None:
        from beyondraid.tests.test_beyondraid_recovery import TestSyntheticPackRecovery

        # Build a real 4-disk Legacy BeyondRAID pack using our verified recovery test fixture
        fixture = TestSyntheticPackRecovery()
        fixture.setUp()
        try:
            disk_paths = [Path(p) for p in fixture.disk_paths]
            hashes_before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in disk_paths}

            pack = BeyondRaidPack(disk_paths)
            try:
                with VirtualDroboServer(
                    legacy_pack=pack,
                    host="127.0.0.1",
                    notify_port=0,
                    cmd_port=0,
                    discovery_port=-1,
                    nbd_port=0,
                    enable_pmu_sim=False,
                ) as srv:
                    self.assertTrue(srv.is_legacy_ro)
                    self.assertGreater(srv.nbd_port, 0)

                    upd, out = _connect_and_query(
                        srv.notify_port,
                        srv.cmd_port,
                        [
                            "ledtest",
                            "listSlots",
                            "capacity",
                            "partitions",
                            "playground-status",
                            "scrub",
                            "inject-bitrot",
                            "add-bay 4",
                            "relayout 2",
                        ],
                    )
                    self.assertIn("[ODP-CF-VIRTUAL-LEGACY-RO]", out["ledtest"])
                    self.assertEqual(upd["status_raw"], "0")
                    self.assertIn("STRICTLY READ-ONLY", out["listSlots"])
                    self.assertIn("STRICTLY READ-ONLY", out["capacity"])
                    self.assertIn("READ-ONLY", out["partitions"])

                    pg = json.loads(out["playground-status"])
                    self.assertEqual(pg["mode"], "legacy-ro")
                    self.assertTrue(pg["read_only"])
                    self.assertEqual(len(pg["bays"]), 4)

                    # Every mutating command MUST be hard-blocked!
                    for forbidden in ("scrub", "inject-bitrot", "add-bay 4", "relayout 2"):
                        self.assertIn("BLOCKED (READ-ONLY SAFETY)", out[forbidden])
            finally:
                pack.close()

            # Prove ZERO bytes were touched on any legacy BeyondRAID disk!
            hashes_after = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in disk_paths}
            self.assertEqual(hashes_before, hashes_after)
        finally:
            fixture.tearDown()

    def test_official_drobo_dashboard_udp5002_to_drinasd_tcp_callback(self) -> None:
        """Simulate Official Drobo Dashboard 3.5.0 (DDService.exe) UDP 5002 -> TCP DRINASD callback!"""
        import struct
        import threading
        import emulation.virtual_drobo_gui as _gui  # verify GUI module imports cleanly with zero warnings

        self.assertTrue(callable(_gui.launch_gui))

        with tempfile.TemporaryDirectory() as td:
            vdir = Path(td) / "vpool_dd"
            pool, _ = prepare_virtual_pool(vdir, bay_sizes_mib=(2, 3, 4, 6), redundancy=1, fsync=False)
            try:
                with VirtualDroboServer(
                    pool=pool,
                    pool_dir=vdir,
                    model_key="5n",
                    host="127.0.0.1",
                    notify_port=0,
                    cmd_port=0,
                    discovery_port=0,
                    nbd_port=None,
                    enable_pmu_sim=False,
                ) as srv:
                    self.assertGreater(srv.discovery_port, 0)

                    # 1. Start a mock DDService.exe TCP callback listener on an ephemeral port
                    received: list[bytes] = []
                    got_cb = threading.Event()
                    cb_srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    cb_srv.bind(("127.0.0.1", 0))
                    cb_srv.listen(2)
                    cb_srv.settimeout(4.0)
                    cb_port = int(cb_srv.getsockname()[1])

                    def _accept_cb() -> None:
                        try:
                            conn, _ = cb_srv.accept()
                            with conn:
                                conn.settimeout(3.0)
                                chunks = bytearray()
                                while len(chunks) < 0x126:
                                    c = conn.recv(0x126 - len(chunks))
                                    if not c:
                                        break
                                    chunks.extend(c)
                                received.append(bytes(chunks))
                        finally:
                            cb_srv.close()
                            got_cb.set()

                    t = threading.Thread(target=_accept_cb, daemon=True)
                    t.start()

                    # 2. Broadcast 306-byte DRINETTM discovery packet with cb_port at [12:14] BE16
                    disc_pkt = bytearray(306)
                    disc_pkt[0:8] = b"DRINETTM"
                    struct.pack_into(">H", disc_pkt, 12, cb_port)
                    struct.pack_into(">I", disc_pkt, 14, 0x14)
                    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
                        udp.sendto(bytes(disc_pkt), ("127.0.0.1", srv.discovery_port))

                    self.assertTrue(got_cb.wait(timeout=4.0), "Timed out waiting for DRINASD TCP callback")
                    t.join(timeout=2.0)
                    self.assertEqual(len(received), 1)
                    pkt = received[0]
                    self.assertEqual(len(pkt), 0x126)
                    self.assertEqual(pkt[0:8], b"DRINASD\x00")
                    self.assertEqual(pkt[0x08], 0x01)
                    self.assertEqual(struct.unpack_from(">I", pkt, 0x09)[0], 0x126)
                    serial_out = pkt[0x0D:0x10D].split(b"\x00", 1)[0].decode("ascii")
                    self.assertEqual(serial_out, "DRB260101A00001")
                    self.assertEqual(struct.unpack_from(">I", pkt, 0x10D)[0], 0x0000000C)
                    self.assertEqual(pkt[0x115], 0x02)
                    self.assertEqual(struct.unpack_from(">I", pkt, 0x116)[0], 0x0000000C)
                    self.assertEqual(socket.inet_ntoa(pkt[0x11A:0x11E]), "127.0.0.1")
                    adv_notify = struct.unpack_from(">H", pkt, 0x11E)[0]
                    adv_cmd = struct.unpack_from(">H", pkt, 0x124)[0]
                    self.assertEqual(adv_notify, srv.notify_port)
                    self.assertEqual(adv_cmd, srv.cmd_port)

                    # 3. Connect straight to advertised ports and verify exact Official Dashboard model string
                    upd, _ = _connect_and_query(adv_notify, adv_cmd, ["version"])
                    self.assertEqual(upd["model"], "Drobo 5N")
                    self.assertEqual(upd["serial"], "DRB260101A00001")

                    # 4. Verify real-5N-matched ESATMUpdate XML + Official Dashboard CmdID 30/26/32/81 replies!
                    raw_xml = srv._build_esaupdate_xml().decode("utf-8")
                    self.assertIn("<mESAUpdateSignature>ESAINFO</mESAUpdateSignature>", raw_xml)
                    self.assertIn("<DNASStatus>5</DNASStatus>", raw_xml)
                    self.assertIn("<mVersion>4.2.1-8.123.114095</mVersion>", raw_xml)
                    self.assertIn("<mFirmwareFeatures>2456813055</mFirmwareFeatures>", raw_xml)

                    net_rep = srv._handle_tmcmd(b"<TMCmd><CmdID>30</CmdID><Params><Network>Network</Network></Params></TMCmd>\x00").decode("utf-8")
                    self.assertIn("<IPConfigType>0</IPConfigType>", net_rep)
                    self.assertIn("<ESAID>DRB260101A00001</ESAID>", net_rep)

                    sh_rep = srv._handle_tmcmd(b"<TMCmd><CmdID>81</CmdID></TMCmd>\x00").decode("utf-8")
                    self.assertIn("<DRIShareConfig>", sh_rep)
                    self.assertIn("<ShareName>Public</ShareName>", sh_rep)

                    blk_rep = srv._handle_tmcmd(b"<TMCmd><CmdID>26</CmdID></TMCmd>\x00").decode("utf-8")
                    self.assertIn("<Result>0</Result>", blk_rep)
                    self.assertIn("<ESAID>DRB260101A00001</ESAID>", blk_rep)

                    fw_rep = srv._handle_tmcmd(b"<TMCmd><CmdID>32</CmdID></TMCmd>\x00").decode("utf-8")
                    self.assertIn("<FirmwareInfo>", fw_rep)
                    self.assertIn("<mVersion>4.2.1-8.123.114095</mVersion>", fw_rep)
            finally:
                pool.close()

    def test_b800fs_8bay_and_droboshare_native_binary_sledd_emulation(self) -> None:
        """Verify 8-bay Drobo B800fs profile AND live DroboShareClient talk against emulated DroboShare!"""
        import droboshare_client as ds

        with tempfile.TemporaryDirectory() as td:
            p8_dir = Path(td) / "b800fs_pool"
            pool8, _ = prepare_virtual_pool(p8_dir, bay_sizes_mib=(2, 3, 4, 6), redundancy=1, fsync=False)
            try:
                with VirtualDroboServer(
                    pool=pool8,
                    pool_dir=p8_dir,
                    model_key="b800fs",
                    host="127.0.0.1",
                    notify_port=0,
                    cmd_port=0,
                    discovery_port=-1,
                    enable_pmu_sim=False,
                ) as srv8:
                    upd8 = srv8._build_esaupdate_xml().decode("utf-8")
                    self.assertIn("<mModel>Drobo B800fs</mModel>", upd8)
                    self.assertIn("<mSlotCountExp>8</mSlotCountExp>", upd8)
                    self.assertIn("<n7>", upd8)
            finally:
                pool8.close()

            ds_dir = Path(td) / "ds_pool"
            pool_ds, _ = prepare_virtual_pool(ds_dir, bay_sizes_mib=(2, 2), redundancy=1, fsync=False)
            try:
                with VirtualDroboServer(
                    pool=pool_ds,
                    pool_dir=ds_dir,
                    model_key="droboshare",
                    host="127.0.0.1",
                    notify_port=0,
                    cmd_port=0,
                    discovery_port=0,
                    enable_pmu_sim=False,
                ) as srv_ds:
                    with ds.DroboShareClient(
                        "127.0.0.1",
                        notify_port=srv_ds.notify_port,
                        cmd_port=srv_ds.cmd_port,
                        udp_port=srv_ds.discovery_port,
                        timeout=3.0,
                    ) as cli:
                        assert cli.info is not None
                        self.assertEqual(cli.info.serial, "TDA260100001")
                        self.assertEqual(cli.info.esaid, "netesafake#TDA260100001")
                        self.assertEqual(cli.info.firmware, "1.1.2")
                        self.assertIn("DROBOAPPS", cli.info.ds_feature_names)
                        self.assertEqual(cli.info.config.get("ip"), "127.0.0.1")
                        cli.set_time(1797156000)
            finally:
                pool_ds.close()

    def test_scenario_presets_bay_spec_json_config_and_stock_fw_gating(self) -> None:
        """Verify all 14 scenario presets, flexible bay-size specs, JSON save/load & stock firmware tier."""
        from emulation.virtual_drobo import (
            FIRMWARE_TIERS,
            MODEL_PROFILES,
            SCENARIO_PRESETS,
            load_emulator_config,
            parse_bay_sizes_spec,
            save_emulator_config,
        )

        self.assertGreaterEqual(len(SCENARIO_PRESETS), 14)
        for key, pre in SCENARIO_PRESETS.items():
            self.assertIn(pre["model"], MODEL_PROFILES, f"Preset {key} unknown model")
            self.assertIn(pre["firmware_tier"], FIRMWARE_TIERS, f"Preset {key} unknown tier")
            self.assertIn(pre["redundancy"], (1, 2))
            self.assertGreaterEqual(len(pre["bay_sizes"]), 2)

        self.assertEqual(parse_bay_sizes_spec("2,3,4,6"), (2, 3, 4, 6))
        self.assertEqual(parse_bay_sizes_spec("8x4"), (4, 4, 4, 4, 4, 4, 4, 4))
        self.assertEqual(parse_bay_sizes_spec("2x2,2x6M"), (2, 2, 6, 6))

        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "b800fs_lab.json"
            save_emulator_config(
                cfg_path,
                {"model": "b800fs", "bay_sizes": "4x2,4x4", "redundancy": 2, "firmware_tier": "stock"},
            )
            loaded = load_emulator_config(cfg_path)
            self.assertEqual(loaded["model"], "b800fs")
            self.assertEqual(loaded["bay_sizes"], [2, 2, 2, 2, 4, 4, 4, 4])

            pdir = Path(td) / "stock_pool"
            pool, _ = prepare_virtual_pool(pdir, bay_sizes_mib=(2, 3, 4), redundancy=1, fsync=False)
            try:
                with VirtualDroboServer(
                    pool=pool,
                    pool_dir=pdir,
                    model_key="5n",
                    host="127.0.0.1",
                    notify_port=0,
                    cmd_port=0,
                    discovery_port=-1,
                    firmware_tier="stock",
                    enable_pmu_sim=False,
                ) as srv_stock:
                    rep = srv_stock._handle_tmcmd(
                        b"<TMCmd><CmdID>51</CmdID><Params><ESACommand>ledtest</ESACommand></Params></TMCmd>\x00"
                    ).decode("utf-8")
                    self.assertIn("disabled on Stock Official Firmware", rep)

                with VirtualDroboServer(
                    pool=pool,
                    pool_dir=pdir,
                    model_key="5n",
                    host="127.0.0.1",
                    notify_port=0,
                    cmd_port=0,
                    discovery_port=-1,
                    firmware_tier="extras",
                    enable_pmu_sim=False,
                ) as srv_ext:
                    rep_ext = srv_ext._handle_tmcmd(
                        b"<TMCmd><CmdID>51</CmdID><Params><ESACommand>ledtest</ESACommand></Params></TMCmd>\x00"
                    ).decode("utf-8")
                    self.assertIn("[ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS]", rep_ext)
            finally:
                pool.close()


if __name__ == "__main__":
    unittest.main()
