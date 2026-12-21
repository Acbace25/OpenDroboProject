"""Unit tests for OpenDrobo Enhanced Mainline Debian 13 Kit (`devices/drobo-5n/custom-linux/opendrobo-debian-kit/`)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
KIT_DIR = REPO_ROOT / "devices" / "drobo-5n" / "custom-linux" / "opendrobo-debian-kit"
if str(KIT_DIR) not in sys.path:
    sys.path.insert(0, str(KIT_DIR))

import generate_solderless_envy as envy  # noqa: E402


class TestOpenDroboDebianKit(unittest.TestCase):
    def test_standard_5n_envy_includes_amp_disable_and_early_pmu_k(self) -> None:
        lines = envy.build_debian_envy_lines(model="5n", bootdelay=3, early_pmu_awake=True)
        joined = "\n".join(lines)
        self.assertIn("set amp_enable no", lines)
        self.assertIn("set autostart no", lines)
        self.assertIn("set bootdelay 3", lines)
        self.assertIn("set bootcmd 'run dbsel'", lines)
        self.assertIn("pmu K", joined)
        self.assertTrue(all(line.startswith("set ") for line in lines))

    def test_msata_and_rescue_button_modes_and_restore_stock(self) -> None:
        lines = envy.build_debian_envy_lines(
            model="5n2", msata_boot=True, rescue_button=True, early_pmu_awake=True
        )
        joined = "\n".join(lines)
        self.assertIn("mw.l d0018180 5; mw.l d0018184 2; ide reset", joined)
        self.assertIn("itest.l *d0018190 == 0", joined)
        self.assertIn("ext2load $dbdev 3f00000 /boot/drobo/drobo5n.dtb", joined)

        revert = envy.build_debian_envy_lines(restore_stock=True)
        self.assertIn("set amp_enable yes", revert)
        self.assertIn("set bootcmd amp_boot", revert)

    def test_5n2_dual_gbe_dtsi_and_cli_writes_lf_only_envy(self) -> None:
        dtsi = envy.render_5n2_fixups_dtsi(
            eth0_mac="00:1A:62:11:22:33",
            eth1_mac="00:1A:62:11:22:34",
        )
        self.assertIn("Drobo 5N2 (Baymax 1.0)", dtsi)
        self.assertIn("&{/soc/internal-regs/ethernet@70000}", dtsi)
        self.assertIn("&{/soc/internal-regs/ethernet@74000}", dtsi)
        self.assertIn("local-mac-address = [00 1a 62 11 22 33];", dtsi)
        self.assertIn("local-mac-address = [00 1a 62 11 22 34];", dtsi)
        self.assertIn("/delete-node/ &{/soc/internal-regs/mdio@72004/ethernet-phy@2};", dtsi)
        self.assertNotIn("/delete-node/ &{/soc/internal-regs/mdio@72004/ethernet-phy@1};", dtsi)

        with tempfile.TemporaryDirectory() as td:
            out_envy = Path(td) / "ENVY.bin"
            out_dtsi = Path(td) / "drobo5n2-fixups.dtsi"
            rc = envy.main([
                "--model", "5n2",
                "--msata-boot",
                "--rescue-button",
                "--eth0-mac", "00:1a:62:aa:bb:cc",
                "--eth1-mac", "00:1a:62:aa:bb:cd",
                "--out", str(out_envy),
                "--dtsi-out", str(out_dtsi),
            ])
            self.assertEqual(rc, 0)
            raw = out_envy.read_bytes()
            self.assertNotIn(b"\r", raw)  # Strict LF required by UBSW.bin ENVY.bin parser
            self.assertIn(b"set amp_enable no\n", raw)
            self.assertTrue(out_dtsi.is_file())


if __name__ == "__main__":
    unittest.main()
