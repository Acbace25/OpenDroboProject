"""Tests for OpenDrobo VxWorks 6.8 Emulator, All 18 Drobo Models, and Virtual File Share."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from emulation.virtual_drobo import MODEL_PROFILES, VirtualDroboServer, prepare_virtual_pool  # noqa: E402
from emulation.vxworks_emu import VxWorksShellEngine, inspect_tdf_vxworks  # noqa: E402

SAMPLE_5N_TDF = (
    REPO_ROOT
    / "devices"
    / "drobo-5n"
    / "custom-firmware"
    / "5N-ODP-CF-IMMORTAL_PMU"
    / "5N-ODP-CF-IMMORTAL_PMU.tdf"
)


class VxWorksAndAllModelsTests(unittest.TestCase):
    def test_inspect_real_5n_vxi2_vxworks68_and_rtpi_symbols(self) -> None:
        if not SAMPLE_5N_TDF.is_file():
            self.skipTest(f"Sample 5N TDF not present: {SAMPLE_5N_TDF}")
        rep = inspect_tdf_vxworks(SAMPLE_5N_TDF)
        self.assertIn("VXI2", rep["images"])
        self.assertIn("RTPI", rep["images"])
        vxi = rep["images"]["VXI2"]
        self.assertEqual(vxi["entry_point"], "0x01000000")
        self.assertGreater(vxi["symbol_count"], 15000)
        self.assertEqual(vxi["key_symbols"]["sysInit"], "0x01000000")
        self.assertEqual(vxi["key_symbols"]["sysPmuInit"], "0x010AFA80")
        self.assertIn("MV78460", vxi["strings"].get("soc_rev", ""))
        self.assertGreater(rep["images"]["RTPI"]["symbol_count"], 10000)

    def test_vxworks_shell_live_uart2_pmu_watermarks_mmio_and_lkup(self) -> None:
        sh = VxWorksShellEngine()
        self.assertIn("VxWorks", sh.execute("version"))
        self.assertIn("tUsrRoot", sh.execute("i"))
        self.assertIn("sysPmuInit", sh.execute("lkup sysPmu"))
        self.assertIn("0x1a52", sh.execute("InLabMode 1"))
        self.assertIn("yellow=8000 bp, red=9200 bp", sh.execute("setWatermarks 8000 9200"))
        self.assertIn("0x00000060", sh.execute("mmio read 0xF1012214"))
        pmu_out = sh.execute("pmu V")
        self.assertIn("1.0.0x307C", pmu_out)
        self.assertIn("FCTL3_unlocks=0", pmu_out)
        self.assertIn("PCA9555", sh.execute("ledman"))

    def test_all_22_drobo_models_ddservice_hex_ids_and_virtual_file_share_http(self) -> None:
        expected_models = {
            "5n", "5n2", "b810n", "b800fs", "fs", "profs", "8n", "b820n",
            "5d", "5d3", "mini", "5c", "gen3", "8d", "b810i", "b800i", "b1200i",
            "pro", "s", "gen2", "gen1", "droboshare",
        }
        self.assertEqual(set(MODEL_PROFILES.keys()), expected_models)
        # Verify exact DDService.exe 0x004cf0e0 hex product IDs (no mislabeled models!)
        self.assertEqual(MODEL_PROFILES["gen1"]["default_serial"][7:10], "001")
        self.assertEqual(MODEL_PROFILES["5n"]["default_serial"][7:10], "01A")
        self.assertEqual(MODEL_PROFILES["5n2"]["default_serial"][7:10], "023")
        self.assertEqual(MODEL_PROFILES["b810n"]["default_serial"][7:10], "020")
        self.assertEqual(MODEL_PROFILES["8n"]["default_serial"][7:10], "024")
        self.assertEqual(MODEL_PROFILES["5d3"]["default_serial"][7:10], "026")
        self.assertEqual(MODEL_PROFILES["b810i"]["default_serial"][7:10], "01C")
        self.assertEqual(MODEL_PROFILES["5d"]["default_serial"][7:10], "017")
        self.assertEqual(MODEL_PROFILES["mini"]["default_serial"][7:10], "019")
        self.assertEqual(MODEL_PROFILES["8d"]["default_serial"][7:10], "022")
        self.assertEqual(MODEL_PROFILES["b800fs"]["default_serial"][7:10], "00C")
        # Exact 8 NAS models accepted over LAN by DDService.exe DNASAutoDiscoveryThread
        official_lan = {k for k, v in MODEL_PROFILES.items() if v.get("official_lan")}
        self.assertEqual(official_lan, {"5n", "5n2", "b810n", "b800fs", "fs", "profs", "8n", "b820n"})

        self.assertEqual(MODEL_PROFILES["b1200i"]["slot_count"], 12)
        self.assertEqual(MODEL_PROFILES["b1200i"]["arch"], "MIPS64-Octeon")
        self.assertEqual(MODEL_PROFILES["5c"]["pmu_chip"], "msp430f2272")
        self.assertEqual(MODEL_PROFILES["droboshare"]["pmu_chip"], "none")

        # Verify all 6 Tier 4 QEMU C/H Armada XP drivers + Dockerfile + UART2 bridge exist cleanly!
        qemu_dir = REPO_ROOT / "emulation" / "qemu"
        for rel in (
            "Dockerfile",
            "README.md",
            "pmu_uart2_bridge.py",
            "hw/arm/drobo_armada_xp.h",
            "hw/arm/drobo_armada_xp.c",
            "hw/arm/armada_xp_mpic.c",
            "hw/arm/armada_xp_timers.c",
            "hw/arm/armada_xp_twsi.c",
            "hw/arm/armada_xp_gpio_soc.c",
            "hw/arm/armada_xp_mvsata.c",
        ):
            self.assertTrue((qemu_dir / rel).is_file(), f"Missing QEMU driver file: {rel}")
        board_c = (qemu_dir / "hw/arm/drobo_armada_xp.c").read_text(encoding="utf-8")
        self.assertIn('DEFINE_MACHINE("drobo-armada-xp"', board_c)
        self.assertIn("TYPE_ARMADA_XP_MPIC", board_c)
        self.assertIn("TYPE_ARMADA_XP_MVSATA", board_c)

        with tempfile.TemporaryDirectory() as td:
            pdir = Path(td) / "b1200i_pool"
            pool, _ = prepare_virtual_pool(pdir, bay_sizes_mib=(2, 3, 4, 6), redundancy=1, fsync=False)
            try:
                with VirtualDroboServer(
                    pool=pool,
                    pool_dir=pdir,
                    model_key="b1200i",
                    host="127.0.0.1",
                    notify_port=0,
                    cmd_port=0,
                    discovery_port=-1,
                    webdav_port=0,
                    enable_pmu_sim=False,
                ) as srv:
                    self.assertGreater(srv.webdav_port, 0)
                    xml = srv._build_esaupdate_xml().decode("utf-8")
                    self.assertIn("<mModel>Drobo B1200i</mModel>", xml)
                    self.assertIn("<mSlotCountExp>12</mSlotCountExp>", xml)
                    self.assertIn("<n11>", xml)

                    # Verify VxWorks commands routed via VirtualDroboServer.execute_console_command
                    self.assertIn("tUsrRoot", srv.execute_console_command("i"))
                    self.assertIn("SHMQueueSendMsg", srv.execute_console_command("lkup SHMQueue"))
                    self.assertIn("ScrubZone", srv.execute_console_command("scrubZone"))

                    # Verify embedded Virtual File Share serves index + POOL_STATUS.json + VXWORKS_INFO.txt + stripe_0000.bin!
                    base_url = f"http://127.0.0.1:{srv.webdav_port}"
                    with urllib.request.urlopen(base_url + "/", timeout=3) as r:
                        idx_html = r.read().decode("utf-8")
                    self.assertIn("POOL_STATUS.json", idx_html)
                    self.assertIn("stripe_0000.bin", idx_html)

                    with urllib.request.urlopen(base_url + "/POOL_STATUS.json", timeout=3) as r:
                        st_json = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(st_json["mode"], "obr1")

                    with urllib.request.urlopen(base_url + "/VXWORKS_INFO.txt", timeout=3) as r:
                        vx_txt = r.read().decode("utf-8")
                    self.assertIn("VxWorks", vx_txt)
                    self.assertIn("tEsaMain", vx_txt)

                    with urllib.request.urlopen(base_url + "/stripe_0000.bin", timeout=3) as r:
                        s0 = r.read()
                    self.assertEqual(len(s0), 4096)
                    self.assertIn(b"OpenDrobo Virtual Appliance (OBR1)", s0)
            finally:
                pool.close()


if __name__ == "__main__":
    unittest.main()
