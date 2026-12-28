# `5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS` (Drobo 5D `FW 4.2.3`)

> [!IMPORTANT]
> **Clean Live-Verified Drobo 5D `4.2.3` Build (Immortal PMU `v124` + SuperCompatible `--preserve-dis` + `SYSOP 0x0A` USB/TB Console & Telemetry — Stock LEDs Preserved):**
> - **Layer 1 — Immortal PMU (`App_Immortal_v124`):** Permanently neutralizes `MSP430F2252` runtime flash writes (`0` `FCTL3` unlocks) and enforces guaranteed stay-off on AC connect — live-verified on real 5D hardware and in Tier 1 MSP430 CPU simulation (`1.0.0x307C`, `stay-off`, `0` unlocks).
> - **Layer 2 — SuperCompatible (`--preserve-dis`):** Unlocks cross-model BeyondRAID packs (e.g., loading a Drobo 5N or 5N2 pack in a Drobo 5D over USB 3.0 / Thunderbolt without overwriting `DIS` headers).
> - **Layer 3 — 1-Byte `SYSOP 0x0A` (`RunEsaCommand`) Unlock (`0x00139A90`):** **LIVE-VERIFIED ON REAL DROBO 5D SILICON (`2026-12-27`)!** Patches `BNE +0x40` (`0x1A00000E`) → `B +0x40` (`0xEA00000E`) — 100% position-independent (`0` `.rela.text` conflicts). Unlocks:
>   - Live USB 3.0 / Thunderbolt VxWorks console (all 276 commands: `help`, `ledman`, `SmartStatus`, `listSlots`, etc.)
>   - Live MSP430 PMU & 18650 battery telemetry (`showBattState`, `showPMUTemps`) directly in OpenDrobo Web Dashboard (`das://\\.\PhysicalDriveX`)
>   - Hardware Read-Only Mode (`readonly on` / `readonly off`)
> - **NO Custom Lighting / NO Boot Animation (Stock 5D LEDs 100% Untouched):** Following live bench testing on `2026-12-27`, experimental `tODShow` boot lighting and rapid multi-frame 5D USB LED Studio shows have been **parked offline for R&D** (see [`../5D-ODP-CF-LED_SHOW_PAUSED/README.md`](../5D-ODP-CF-LED_SHOW_PAUSED/README.md)). `LEDMan::Initialize()` is left 100% stock so normal BeyondRAID drive-bay and capacity LEDs behave identically to official `4.2.3`.
> - **Verification Status:** ✅ **LIVE-VERIFIED ON REAL DROBO 5D SILICON (`2026-12-27`)!** Verified on Acbace25's Drobo 5D (`DRB163401701003`) over USB 3.0 (`help`, `ledman`, `showBattState`, `showPMUTemps`, `SmartStatus` live in OpenDrobo Web Dashboard + Official Dashboard `4.2.3 [7.199.116068]`), plus all 5 automated preflight gates ([`tools/test_firmware_preflight.py`](../../../../tools/test_firmware_preflight.py)) and `tools/build_5d_custom_tdf.py --verify`.

## File & Checksums

| Property | Value |
|---|---|
| **File** | [`5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf`](5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf) (`20,188,476 B`, exact stock `4.2.3` length!) |
| **TDF SHA-256** | `9fa78aaae1bb6d667c18b783c55ab229a13be2943d79ffa980a3d9e820859153` |
| **Base Firmware** | Stacked cleanly on [`5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE.tdf`](../5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/README.md) (`4.2.3-8.130.114174`) — single-byte `SYSOP 0x0A` diff! |
| **Reproducible Builder** | [`tools/build_5d_custom_tdf.py`](../../../../tools/build_5d_custom_tdf.py) (default: `--sysop` only, stock LEDs untouched) |

## Verify Locally & Test in QEMU `9.2.0` Before Flashing
```bash
python tools/build_5d_custom_tdf.py --verify devices/drobo-5d/custom-firmware/5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf
python -W error -m unittest tools/test_5d_custom_tdf.py tools/test_firmware_preflight.py -v
python emulation/qemu/run_tier4_qemu.py vxworks --model 5d --tdf devices/drobo-5d/custom-firmware/5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf
```
