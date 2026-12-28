# TI `MSP430F2252` Spy-Bi-Wire Recovery & OpenDrobo "Immortal PMU" Toolkit (`tools/msp430-pmu/`)

Zero-dependency Python 3 toolkit for dumping, flashing (hands-free!), building brownout-proof **"Immortal PMU"** images, and patching known-good stock `4.2.x` `.tdf` firmwares for the **Armada XP `TI MSP430F2252` PMU family** (**Drobo 5N, Drobo 5N2, Drobo 5D, Drobo 5D3**).

> **Canonical PMU Family Hub:** [**`devices/pmu/armada-xp-msp430f2252/`**](../../devices/pmu/armada-xp-msp430f2252/README.md) 🛡️
> - [**4-Layer Immortal PMU Options**](../../devices/pmu/armada-xp-msp430f2252/immortal-pmu.md) · [**No-Solder Stock `.tdf` Software Updater (`5N 4.2.1` / `5N2 4.2.2` / `5D 4.2.3`)**](../../devices/pmu/armada-xp-msp430f2252/tdf-software-updater.md)

---

## 1. `msp430_sbw_dump.py` — Strictly Read-Only Flash Dumper & Forensic Analyzer

Dumps Info Flash (`0x1000`–`0x10FF`, preserving Info A factory DCO calibration!) and Main Flash via TI UniFlash's `MSP430.dll` (`ctypes`) — supports **`--mcu f2252`** (default, `5N`/`5N2`/`5D`/`5D3`, `16 KiB` @ `0xC000..0xFFFF`), **`--mcu f2132`** (`B800fs`/`DroboPro`, `8 KiB` @ `0xE000..0xFFFF`), and **`--mcu f2272`** (`5C`/`Gen3`/`8D`/`B810*`, `32 KiB` @ `0x8000..0xFFFF`) — and prints an instant forensic health report (App/Failsafe CRCs, Info C brownout abort, Info A DCO cal, `0xF32C`).

```powershell
# Live strictly read-only dump (Blue Isolation Jumper REMOVED, 12 V brick plugged in):
python tools/msp430-pmu/msp430_sbw_dump.py --prefix 5D_board1 --out-dir dumps

# Offline forensic check on saved dumps:
python tools/msp430-pmu/msp430_sbw_dump.py --analyze-only dumps/5D_board1_info.bin dumps/5D_board1_main.bin
```

---

## 2. `msp430_sbw_flash.py` — Hands-Free Countdown Flasher & Full Verifier

Built for holding Spy-Bi-Wire probes manually onto `U30` with both hands (e.g., lifted pads on Drobo 5D!):
- **Configurable countdown (`--delay 10`) + audible beeps** at `3, 2, 1, GO!` and a 3-note chime when verified 100%!
- **Automatic `AUTOMATIC_IF` + `SPYBIWIRE_IF` speed cycling (`SLOW`/`MEDIUM`/`FAST`)** with retry loop (`--retries 10`).
- **Triple Info A Protection:** refuses any image touching `0x10C0`–`0x10FF` or `0x1040`–`0x107F`, sets `LOCKED_FLASH_ACCESS=0`, erases ONLY Info D/C/B + Main (`NEVER ERASE_ALL`), and byte-verifies 100% of flash + confirms Info A is 100% unchanged before releasing reset!

```powershell
# Dry-run image safety validation:
python tools/msp430-pmu/msp430_sbw_flash.py --image devices/drobo-5n/firmware/pmu/PMU_Full_v307a.txt --dry-run

# Live hands-free flash (10-second countdown, saves pre-flash Info A backup):
python tools/msp430-pmu/msp430_sbw_flash.py --image devices/drobo-5n/firmware/pmu/PMU_Full_v307a.txt --delay 10 --backup-dir dumps
```

---

## 3. `build_immortal_pmu.py` — Customizable 4-Layer "Immortal PMU" Builder

```powershell
# Layer 1 + Layer 2 Full Lockdown + Layer 3 Stay Off (TI-TXT for UniFlash / msp430_sbw_flash.py):
python tools/msp430-pmu/build_immortal_pmu.py --layer full-lockdown --power-on stay-off --version 122 --out-txt PMU_Immortal_Full_v122_StayOff.txt

# Layer 1 App-Only v123 + Stay Off (TI-TXT + 636-line S-Record):
python tools/msp430-pmu/build_immortal_pmu.py --layer app-only --power-on stay-off --version 123 --out-txt PMU_Immortal_App_v123.txt --out-srec App_Immortal_v124.srec
```

---

## 4. `patch_tdf_immortal_pmu.py` — Stock `4.2.x` `.tdf` Immortal PMU Patcher (`5N`, `5N2`, `5D`)

Patches known-good stock **`5N 4.2.1`**, **`5N2 4.2.2`**, or **`5D 4.2.3`** `.tdf` firmware in-place (`Pmu_DVT_Firmware` + `sendPmuVerCmd` `0x78`/`0x7A` → `0x7C` `v123`, permanently blocking `4.3.0`/`4.3.1`!). See [**`tdf-software-updater.md`**](../../devices/pmu/armada-xp-msp430f2252/tdf-software-updater.md).

```powershell
python tools/msp430-pmu/patch_tdf_immortal_pmu.py --base devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf --power-on stay-off --out stock_5N_421_immortal_pmu_v124.tdf
```

Automated offline unit tests: `python -m unittest tools/test_immortal_pmu.py` (`5/5` PASS).
