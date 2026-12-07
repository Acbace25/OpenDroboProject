"""Offline unit tests for OpenDrobo Immortal PMU builder (`tools/msp430-pmu/build_immortal_pmu.py`)."""

from __future__ import annotations

import importlib.util
import struct
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BUILDER_PATH = REPO_ROOT / "tools" / "msp430-pmu" / "build_immortal_pmu.py"
STOCK_TXT = REPO_ROOT / "devices" / "drobo-5n" / "firmware" / "pmu" / "PMU_Full_v307a.txt"


def _load_builder():
    spec = importlib.util.spec_from_file_location("build_immortal_pmu", BUILDER_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestImmortalPmuBuilder(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = _load_builder()
        cls.stock = cls.mod.parse_ti_txt(STOCK_TXT)

    def test_app_only_stay_off_preserves_stock_failsafe_and_valid_crcs(self) -> None:
        mem, meta = self.mod.build_immortal_memory(
            self.stock, layer="app-only", power_on="stay-off", version=122
        )
        # writeInfoC neutralized at 0xDD78
        self.assertEqual(bytes(mem[0xDD78 + i] for i in range(8)), self.mod.PATCH_WRITE_INFO_C_NOP)
        # Layer 3 stay-off keeps 0xDC98 = 0x0080
        self.assertEqual(struct.unpack("<H", bytes(mem[0xDC98 + i] for i in range(2)))[0], 0x0080)
        # Stock Failsafe completely untouched (CRC stays 0xD5CB!)
        self.assertEqual(meta["failsafe_crc"], 0xD5CB)
        self.assertEqual(bytes(mem[0xF77C + i] for i in range(8)), self.mod.EXPECTED_FS_ERASE)
        # App CRC updated and strictly valid
        recalc_app = self.mod.crc16_pmu(
            bytes(mem[0x1000 + i] for i in range(0x40)) + bytes(mem.get(0xC000 + i, 0xFF) for i in range(0x27FE))
        )
        self.assertEqual(recalc_app, meta["app_crc"])
        self.assertEqual(recalc_app, struct.unpack("<H", bytes(mem[0xE7FE + i] for i in range(2)))[0])
        self.assertNotEqual(recalc_app, 0x76E9)

    def test_full_lockdown_neutralizes_failsafe_erase_write_and_auto_boot_option(self) -> None:
        mem, meta = self.mod.build_immortal_memory(
            self.stock, layer="full-lockdown", power_on="auto", version=123
        )
        # Layer 1 + Layer 2 both applied
        self.assertEqual(bytes(mem[0xDD78 + i] for i in range(8)), self.mod.PATCH_WRITE_INFO_C_NOP)
        self.assertEqual(bytes(mem[0xF77C + i] for i in range(6)), self.mod.PATCH_FS_VOID_NOP)
        self.assertEqual(bytes(mem[0xF800 + i] for i in range(6)), self.mod.PATCH_FS_VOID_NOP)
        # Layer 3 auto-boot sets 0xDC98 = 0x0000
        self.assertEqual(struct.unpack("<H", bytes(mem[0xDC98 + i] for i in range(2)))[0], 0x0000)
        # Version bumped to 123 (0x007B)
        self.assertEqual(struct.unpack("<H", bytes(mem[0x1000 + i] for i in range(2)))[0], 123)
        # Both CRCs strictly valid
        recalc_app = self.mod.crc16_pmu(
            bytes(mem[0x1000 + i] for i in range(0x40)) + bytes(mem.get(0xC000 + i, 0xFF) for i in range(0x27FE))
        )
        recalc_fs = self.mod.crc16_pmu(
            bytes(mem[0x1080 + i] for i in range(0x40))
            + bytes(mem.get(0xE800 + i, 0xFF) for i in range(0x17DE))
            + bytes(mem.get(0xFFE0 + i, 0xFF) for i in range(0x20))
        )
        self.assertEqual(recalc_app, meta["app_crc"])
        self.assertEqual(recalc_fs, meta["failsafe_crc"])
        self.assertNotEqual(recalc_fs, 0xD5CB)

    def test_cli_roundtrip_ti_txt_and_srec_never_emit_info_a_or_c(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_txt = Path(tmp) / "immortal.txt"
            out_srec = Path(tmp) / "immortal.srec"
            rc = self.mod.main(
                [
                    "--layer",
                    "full-lockdown",
                    "--power-on",
                    "stay-off",
                    "--version",
                    "122",
                    "--out-txt",
                    str(out_txt),
                    "--out-srec",
                    str(out_srec),
                ]
            )
            self.assertEqual(rc, 0)
            reparsed = self.mod.parse_ti_txt(out_txt)
            # Info C (0x1040..0x107F) and Info A (0x10C0..0x10FF) MUST be absent!
            for addr in list(range(0x1040, 0x1080)) + list(range(0x10C0, 0x1100)):
                self.assertNotIn(addr, reparsed)
            # S-Record starts with S0 and ends with S903C00438
            srec_lines = out_srec.read_text(encoding="ascii").splitlines()
            self.assertEqual(srec_lines[0], "S0070000436F6D6D6C")
            self.assertEqual(srec_lines[-1], "S903C00438")
            self.assertEqual(len(srec_lines), 636)


if __name__ == "__main__":
    unittest.main()
