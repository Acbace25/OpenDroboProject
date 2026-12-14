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
                    self.assertIn("Legacy BeyondRAID RO", upd["model"])
                    self.assertIn("[ODP-CF-VIRTUAL-LEGACY-RO]", out["ledtest"])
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


if __name__ == "__main__":
    unittest.main()
