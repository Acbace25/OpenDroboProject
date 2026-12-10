# Drobo 5N2 — Stock `4.2.2` + OpenDrobo Immortal PMU (`v124`) `.tdf` Update

> [!IMPORTANT]
> **✅ WORLD-FIRST LIVE-VERIFIED ON 2 PHYSICAL DROBO 5N2 UNITS (`DRA171802300677` & `DRA171402300425`, `FW 4.2.2-13.45.114559`, `2026-12-07`–`2026-12-08`)!**
> Flashed through official **Drobo Dashboard** with zero soldering — cleanly downgraded `5N2 #1` from `4.3.1` → known-good **`4.2.2`**, upgraded `MSP430F2252` in-band to **`App_Immortal_v124` (`writeInfoC` = `RET 0`)**, and booted cleanly back into Drobo Dashboard (~5 minutes total from update reboot to ready!).
> On `2026-12-08`, we also proved that **booting a second 5N2 (`5N2 #2`, `DRA171402300425`) from a DOM already updated with this `.tdf` automatically patches that board's PMU (`v122 → v124`) within ~10 seconds on first boot** — and manual Dashboard flashing also completed cleanly!
>
> *Built strictly from known-good **Drobo 5N2 `4.2.2`** (**NEVER** `4.3.0` / `4.3.1`!). Always back up your data and internal eUSB DOM before flashing. Provided **AS-IS** under GNU GPL-3.0. **Never** interrupt 12 V wall power during the first reboot while the PMU updates!*

![Drobo 5N2 live in official Drobo Dashboard on 4.2.2 after flashing stock_5N2_422_immortal_pmu_v124.tdf](immortal_5n2_422_dashboard.jpg)

---

## 1. File Details

| Field | Value |
|---|---|
| **Patched Firmware File** | [`stock_5N2_422_immortal_pmu_v124.tdf`](stock_5N2_422_immortal_pmu_v124.tdf) (`85,046,701 B`) |
| **SHA-256** | `e7f4c7d81f600a070d95f6c29f9f10c5df223472c1be0c5cb93274bae3859f1c` |
| **Base Official Release** | Known-good stock **Drobo 5N2 `4.2.2`** (`release.Drobo5N2.4-2-2.tdf`) — `runesa.vxe`, `LxImage`, and `60 MiB` `rootfs.jffs2` are **100% stock untouched!** *(Also safely downgrades a bare `4.3.1` test DOM back to known-good `4.2.2`!)* |
| **What Was Patched (`VXI2` `vxWorks` Only)** | 1) `Pmu_DVT_Firmware`: `writeInfoC` (`0xDD78`) → `RET 0` (zero runtime flash writes!), App version `122 → 124` (`0x007C`) in **BOTH** Info D (`0x1000`) AND UART `'V'` (`0xC7C2`), Layer 3 **`stay-off`** (`0xDC98 = 0x0080`), App CRC-16 = **`0xAEBC`**.<br>2) `sendPmuVerCmd()`: bumped `3× mov r3, #0x78` (`0xAFFC0`, `0xB000C`, `0xB0058`) → **`#0x7B` (`123`)**. |
| **PMU Family** | [**Armada XP `TI MSP430F2252`**](../../pmu/armada-xp-msp430f2252/README.md) (`5N` · `5N2` · `5D` · `5D3`) |

---

## 2. Plain-English Tradeoffs — Are There Any Downsides?

**Daily operation is 100% identical to stock `4.2.2`** (BeyondRAID, dual-GbE SMB/AFP, fan speed curves, LED dimming, thermal protection, official Drobo Dashboard, rear power button). The only real tradeoffs are:

1. **Lifetime cycle counters & custom UART PWM tweaks stay in RAM only:** Because the PMU never writes to `Info C` flash again, internal power-cycle counters and custom `FD`/`LD` UART tweaks reset to factory defaults if you completely unplug 12 V. Normal users never notice this.
2. **One-time ~5-second power-stability window on first reboot:** Right after Drobo Dashboard installs this `.tdf` and reboots, `vxWorks` reflashes the MSP430 `App` segment over UART2 (~5 seconds). Keep 12 V power solid (ideally on a UPS!) during that first reboot. After it finishes, it **never flashes itself again** — even if you later flash official stock `4.2.2` back (`124 >= 120` → skipped!).
3. **Layer 1 (`App`) only — stock `Failsafe_v3` remains:** A `.tdf` software update can only update `App` (`0xC000`–`0xE7FF`). That already stops 100% of runtime brownout flash writes (`writeInfoC`), while full Layer 2 `Failsafe_v3` lockdown requires Spy-Bi-Wire (`MSP-FET430UIF`).
4. **Guaranteed Stay-Off on cold 12 V plug-in (configurable):** This pre-built `v124` image patches `0xD9D8..0xD9E3` directly to **`stay-off`** (so after a full wall-power unplug/outage, the 5N2 stays off until you press the rear power button — even if Flash `Info C` was frozen at `0x00`!). Want **`auto`** (auto-boot on AC return)? Rebuild with `patch_tdf_immortal_pmu.py --power-on auto`!
5. **Protects the motherboard, NOT un-flushed HDD writes:** If you removed the aged 18650 battery, this prevents the **motherboard** from bricking — still use an **external UPS** (or clean Dashboard shutdown) to protect your BeyondRAID drives from sudden mid-write power cuts!

---

## 3. How to Install via Official Drobo Dashboard (No Soldering!)

1. **Verify your 5N2 is currently working & plugged into reliable 12 V power** (and ideally remove drives or back up data first while bench-testing!).
2. *(Note: If you ALREADY flashed **Layer 2 `full-lockdown`** onto this board via Spy-Bi-Wire, you do NOT need this `.tdf` — Layer 2 intentionally disables UART2 flashing and is already stronger than Layer 1!)*
3. Open **Drobo Dashboard** → **Tools** → **Manual Update** → select [`stock_5N2_422_immortal_pmu_v124.tdf`](stock_5N2_422_immortal_pmu_v124.tdf).
4. Let the 5N2 install and reboot completely (**allow ~5 minutes total** from update reboot to normal Dashboard online — **do NOT unplug power during reboot!**). On boot, `vxWorks` upgrades the MSP430 (`v120`/`v122` → **`v123`**) and reboots once more cleanly into normal operation.
5. **Verify:** Check UART0 (`JP3`), `showPMUState` (`1.0.0x007b` / `Download Version 123`), or read back via [`msp430_sbw_dump.py`](../../../tools/msp430-pmu/README.md) (`ver=123`, `App CRC=0xAEBC`, `Info C=BLANK`)!

---

## Related Links
- [**Shared Armada XP `MSP430F2252` PMU Hub**](../../pmu/armada-xp-msp430f2252/README.md) · [**4-Layer Immortal PMU Chart**](../../pmu/armada-xp-msp430f2252/immortal-pmu.md) · [**`.tdf` Updater Technical Proof**](../../pmu/armada-xp-msp430f2252/tdf-software-updater.md)
- [**Drobo 5N2 Hardware Recovery Hub**](../hardware-recovery/README.md) · [**Drobo 5N2 Device Hub**](../README.md)
