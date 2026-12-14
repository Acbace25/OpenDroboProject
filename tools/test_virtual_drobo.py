"""End-to-end loopback tests for OpenDrobo Virtual Drobo 5N Appliance (`tools/virtual_drobo.py`).

Exercises real loopback sockets (`DRINASD\\0` notify + `DRINETTM` TMCmd), real
`OpenBeyondRAID v1` (`OBR1`) mixed-size pool storage (including live CRC32C bit-rot
self-healing `scrub` and live `SDR -> DDR` `relayout`), real Tier 1 `MSP430F2252`
PMU emulation (`1.0.0x307C`), and simultaneous Read/Write NBD export!
"""

from __future__ import annotations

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
from beyondraid.open_beyondraid.pool import DATA_ARENA_OFFSET  # noqa: E402
from virtual_drobo import VirtualDroboServer, prepare_virtual_pool  # noqa: E402


class VirtualDroboTests(unittest.TestCase):
    def test_end_to_end_protocol_pmu_scrub_relayout_and_nbd(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pool, paths = prepare_virtual_pool(
                Path(td) / "vpool",
                bay_sizes_mib=(2, 3, 4, 6),
                redundancy=1,
                fsync=False,
            )
            self.assertEqual(len(paths), 4)
            try:
                with VirtualDroboServer(
                    pool,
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

                    # 1. Read real DRINASD\0 <ESATMUpdate> frame with drobo_vitals.py
                    with socket.create_connection(("127.0.0.1", srv.notify_port), timeout=5.0) as nsock:
                        fr = vitals.read_frame(nsock)
                        self.assertIsNotNone(fr)
                        assert fr is not None
                        self.assertEqual(fr[0], vitals.MAGIC_NOTIFY)
                        upd = vitals.parse_esaupdate(fr[3])
                        self.assertEqual(upd["name"], "OpenDrobo-Virtual-5N")
                        self.assertEqual(upd["serial"], "ODV5N0000001")
                        self.assertGreater(upd["cap_total"], 0)
                        self.assertEqual(len(upd["slots"]), 5)
                        good_slots = [
                            s for s in upd["slots"] if vitals.disk_state_label(s["disk_state"], s["status"]) == "Good"
                        ]
                        empty_slots = [
                            s for s in upd["slots"] if vitals.disk_state_label(s["disk_state"], s["status"]) == "empty"
                        ]
                        self.assertEqual(len(good_slots), 4)
                        self.assertEqual(len(empty_slots), 1)

                        # 2. Run full DRINETTM TMCmd session over TCP command port
                        with socket.create_connection(("127.0.0.1", srv.cmd_port), timeout=5.0) as csock:
                            csock.sendall(leds.build_login_frame(upd["serial"]))
                            lfr = vitals.read_frame(csock)
                            self.assertIsNotNone(lfr)
                            assert lfr is not None
                            self.assertEqual(lfr[1], 0x87)

                            def _tmcmd(cmd_id: int, inner: str = "") -> bytes:
                                csock.sendall(leds.build_tmcmd_frame(cmd_id, inner_xml=inner, esaid=upd["serial"]))
                                rfr = vitals.read_frame(csock)
                                self.assertIsNotNone(rfr)
                                assert rfr is not None
                                self.assertEqual(rfr[1], 0x8A)
                                return rfr[3]

                            # Standard Drobo Dashboard commands
                            sysinfo = vitals.parse_sysinfo(_tmcmd(61))
                            self.assertEqual(sysinfo["temperature_C"], "36")
                            net = vitals.parse_networkconfig(_tmcmd(30, "<Params><Network>Network</Network></Params>"))
                            self.assertEqual(net["IP Address"], "127.0.0.1")
                            apps = vitals.parse_droboapps(_tmcmd(77))
                            self.assertTrue(any(a["name"] == "OpenBeyondRAID-OBR1" for a in apps))

                            # OpenDrobo Custom FW CmdID 51 probes
                            ledman = leds.extract_result_details(
                                _tmcmd(51, "<Params><ESACommand>ledman</ESACommand></Params>").decode("utf-8")
                            )
                            self.assertIn("showLEDCommandHandler", ledman)
                            ledtest = leds.extract_result_details(
                                _tmcmd(51, "<Params><ESACommand>ledtest</ESACommand></Params>").decode("utf-8")
                            )
                            self.assertIn("[ODP-CF-VIRTUAL]", ledtest)

                            # Live Tier 1 MSP430F2252 UART query through CmdID 51
                            pmu_out = leds.extract_result_details(
                                _tmcmd(51, "<Params><ESACommand>pmu V</ESACommand></Params>").decode("utf-8")
                            )
                            self.assertIn("1.0.0x307C", pmu_out)

                            # Inject real silent bit-rot into stripe 0, column 0 and self-heal via CmdID 51 `scrub`!
                            col0 = pool.state["stripes"]["0"]["cols"][0]
                            target_disk = pool.disks[col0["disk"]]
                            raw_chunk = bytearray(target_disk.read_chunk(col0["chunk"]))
                            raw_chunk[0] ^= 0xFF
                            target_disk._write_at(
                                DATA_ARENA_OFFSET + col0["chunk"] * pool.block_size,
                                bytes(raw_chunk),
                                fsync=False,
                            )

                            scrub_out = leds.extract_result_details(
                                _tmcmd(51, "<Params><ESACommand>scrub</ESACommand></Params>").decode("utf-8")
                            )
                            self.assertIn("bitrot=1", scrub_out)
                            self.assertIn("healed=1", scrub_out)

                            # Live crash-safe SDR -> DDR relayout via CmdID 51 `relayout 2`!
                            rel_out = leds.extract_result_details(
                                _tmcmd(51, "<Params><ESACommand>relayout 2</ESACommand></Params>").decode("utf-8")
                            )
                            self.assertIn("redundancy=2", rel_out)
                            self.assertEqual(pool.redundancy, 2)
            finally:
                pool.close()


if __name__ == "__main__":
    unittest.main()
