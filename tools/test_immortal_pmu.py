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
        # Layer 3 stay-off patches BOTH initInfoCDefaults (0xDC98=0x0080) AND cold-boot check (0xD9D8)
        self.assertEqual(struct.unpack("<H", bytes(mem[0xDC98 + i] for i in range(2)))[0], 0x0080)
        self.assertEqual(bytes(mem[0xD9D8 + i] for i in range(12)), self.mod.PATCH_COLD_BOOT_STAY_OFF)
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
            self.stock, layer="full-lockdown", power_on="auto", version=124
        )
        # Layer 1 + Layer 2 both applied
        self.assertEqual(bytes(mem[0xDD78 + i] for i in range(8)), self.mod.PATCH_WRITE_INFO_C_NOP)
        self.assertEqual(bytes(mem[0xF77C + i] for i in range(6)), self.mod.PATCH_FS_VOID_NOP)
        self.assertEqual(bytes(mem[0xF800 + i] for i in range(6)), self.mod.PATCH_FS_VOID_NOP)
        # Layer 3 auto-boot patches BOTH initInfoCDefaults (0xDC98=0x0000) AND cold-boot check (0xD9D8)
        self.assertEqual(struct.unpack("<H", bytes(mem[0xDC98 + i] for i in range(2)))[0], 0x0000)
        self.assertEqual(bytes(mem[0xD9D8 + i] for i in range(12)), self.mod.PATCH_COLD_BOOT_AUTO_ON)
        # Version bumped to 124 (0x007C) in BOTH Info D (0x1000) AND UART 'V' cmd (0xC7C2)!
        self.assertEqual(struct.unpack("<H", bytes(mem[0x1000 + i] for i in range(2)))[0], 124)
        self.assertEqual(struct.unpack("<H", bytes(mem[0xC7C2 + i] for i in range(2)))[0], 124)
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

    def test_flasher_dry_run_and_info_a_c_safety_guards(self) -> None:
        flash_path = REPO_ROOT / "tools" / "msp430-pmu" / "msp430_sbw_flash.py"
        spec = importlib.util.spec_from_file_location("msp430_sbw_flash", flash_path)
        assert spec and spec.loader
        fmod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fmod)

        # Dry-run on stock PMU_Full_v307a.txt succeeds cleanly
        self.assertEqual(fmod.main(["--image", str(STOCK_TXT), "--dry-run"]), 0)
        # Rejects any image containing Info A (0x10C0..0x10FF) or Info C (0x1040..0x107F)
        with self.assertRaises(ValueError):
            fmod.validate_image_safety({0x10FC: 0x5E})
        with self.assertRaises(ValueError):
            fmod.validate_image_safety({0x1040: 0x00})

    def test_tdf_patcher_5n_421_and_5d_423_and_blocks_43x(self) -> None:
        patch_path = REPO_ROOT / "tools" / "msp430-pmu" / "patch_tdf_immortal_pmu.py"
        spec = importlib.util.spec_from_file_location("patch_tdf_immortal_pmu", patch_path)
        assert spec and spec.loader
        pmod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pmod)

        # Permanently blocks 4.3.0 / 4.3.1!
        tdf_431 = REPO_ROOT / "devices" / "drobo-5n" / "firmware" / "4.3.1" / "release.Drobo5N.4-3-1.tdf"
        with tempfile.TemporaryDirectory() as tmp:
            if tdf_431.is_file():
                with self.assertRaises(ValueError):
                    pmod.patch_tdf_file(tdf_431, Path(tmp) / "blocked.tdf")

            # Verify real round-trip patching on archived stock 5N 4.2.1 AND 5D 4.2.3 .tdf!
            for rel, expected_model, expected_old_ver in [
                ("devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf", "5N", 0x78),
                ("devices/drobo-5d/firmware/4.2.3/release.Drobo5D.4-2-3.tdf", "5D/Mini", 0x7A),
            ]:
                base = REPO_ROOT / rel
                self.assertTrue(base.is_file(), f"Missing archived test TDF: {base}")
                out = Path(tmp) / f"immortal_{base.name}"
                res = pmod.patch_tdf_file(base, out, power_on="stay-off")
                self.assertEqual(res["model"], expected_model)
                self.assertEqual(res["pmu"]["version"], 124)
                self.assertEqual(res["out_size"], base.stat().st_size)
                self.assertEqual(len(res["patched_movs"]), 3)
                self.assertTrue(all(old_v == expected_old_ver for _, old_v in res["patched_movs"]))
                out_bytes = out.read_bytes()
                # Verify UART 'V' command S-Record was ALSO patched to 7C00 (v124) so vxWorks never loops!
                self.assertIn(b"S113C7C03DD07C007C400E002F4800123050B2F95E\x00", out_bytes)
                # Verify cold-boot check @ 0xD9D8..0xD9E3 was patched to guaranteed STAY-OFF (0343 + 03430343)!
                self.assertIn(b"S113D9D030502C075E42D2024E9303437ED08000", out_bytes)
                self.assertIn(b"S113D9E0034303435EB303289253F4026EC3C24E", out_bytes)

    def test_tdf_patcher_synthetic_family_b_msp430f2272_preserves_family_byte(self) -> None:
        patch_path = REPO_ROOT / "tools" / "msp430-pmu" / "patch_tdf_immortal_pmu.py"
        spec = importlib.util.spec_from_file_location("patch_tdf_immortal_pmu", patch_path)
        assert spec and spec.loader
        pmod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pmod)

        # Build a minimal valid 32-bit LE ELF containing sendPmuVerCmd + Family B (hdr=4, v111=0x6F, fam=0x04) S1 records!
        app_start = 0x8000
        crc_ptr = 0x805E
        info_d = bytearray(b"\xff" * 64)
        struct.pack_into("<HHHHHH", info_d, 0, 111, 4, 0x8000, app_start, crc_ptr, crc_ptr)
        app = bytearray(b"\xff" * (crc_ptr - app_start))
        # Place UART 'V' prefix + 0x046F (fam=0x04, ver=111) at 0x8000
        app[0:8] = pmod.SIG_UART_V_PREFIX + struct.pack("<H", 0x046F)
        # Place Layer 3 default at 0x8010
        app[0x10 : 0x10 + len(pmod.SIG_LAYER3_DEFAULT)] = pmod.SIG_LAYER3_DEFAULT
        # Place writeInfoC signature at 0x8020
        app[0x20 : 0x20 + len(pmod.SIG_WRITE_INFO_C)] = pmod.SIG_WRITE_INFO_C
        # Place cold-boot power-on check signature at 0x8040
        app[0x40 : 0x40 + len(pmod.SIG_COLD_BOOT_CHECK)] = pmod.SIG_COLD_BOOT_CHECK
        stock_crc = pmod.crc16_pmu(bytes(info_d) + bytes(app))
        app_full = bytes(app) + struct.pack("<H", stock_crc)

        srecs = bytearray()
        for off in range(0, 64, 16):
            srecs.extend(pmod._format_s1_line(0x1000 + off, bytes(info_d[off : off + 16])))
        for off in range(0, len(app_full), 16):
            srecs.extend(pmod._format_s1_line(app_start + off, app_full[off : off + 16]))

        # Minimal ARM32 sendPmuVerCmd function matching real B810n 4.2.2 / B810i 2.0.1:
        # 1x `mov r3, #0x6F` (0xE3A0306F) + 2x `mov r2, #0x6F` (0xE3A0206F)!
        fn_code = struct.pack("<IIII", 0xE3A0306F, 0xE3A0206F, 0xE3A0206F, 0xE12FFF1E)
        strtab = b"\x00sendPmuVerCmd\x00"
        text_off = 52
        data_off = text_off + len(fn_code)
        strtab_off = data_off + len(srecs)
        symtab_off = (strtab_off + len(strtab) + 3) & ~3
        symtab = b"\x00" * 16 + struct.pack("<IIIBBH", 1, 0x1000, len(fn_code), 0x12, 0, 1)
        shoff = symtab_off + len(symtab)
        # Section headers: 0=NULL, 1=.text, 2=.strtab, 3=.symtab
        shdrs = b"".join(
            [
                struct.pack("<IIIIIIIIII", 0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
                struct.pack("<IIIIIIIIII", 0, 1, 6, 0x1000, text_off, len(fn_code), 0, 0, 4, 0),
                struct.pack("<IIIIIIIIII", 0, 3, 0, 0, strtab_off, len(strtab), 0, 0, 1, 0),
                struct.pack("<IIIIIIIIII", 0, 2, 0, 0, symtab_off, len(symtab), 2, 1, 4, 16),
            ]
        )
        ehdr = b"\x7fELF\x01\x01\x01" + b"\x00" * 9 + struct.pack("<HHIIIIIHHHHHH", 2, 40, 1, 0x1000, 0, shoff, 0, 52, 0, 0, 40, 4, 0)
        elf = ehdr + fn_code + bytes(srecs) + strtab + b"\x00" * (symtab_off - (strtab_off + len(strtab))) + symtab + shdrs

        patched_elf, info = pmod.patch_vxworks_immortal_pmu(elf, power_on="auto")
        pmu = info["pmu"]
        self.assertEqual(pmu["hdr_type"], 4)
        self.assertEqual(pmu["stock_version"], 111)
        self.assertEqual(pmu["version"], 112)
        self.assertEqual(pmu["uart_v_imm"], 0x0470)  # Family high byte 0x04 PRESERVED, version 0x6F -> 0x70!
        self.assertEqual(len(info["patched_movs"]), 3)
        self.assertEqual(struct.unpack_from("<I", patched_elf, text_off)[0], 0xE3A03070)
        self.assertEqual(struct.unpack_from("<I", patched_elf, text_off + 4)[0], 0xE3A02070)
        self.assertEqual(struct.unpack_from("<I", patched_elf, text_off + 8)[0], 0xE3A02070)
        self.assertEqual(len(patched_elf), len(elf))


if __name__ == "__main__":
    unittest.main()
