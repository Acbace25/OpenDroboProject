# Drobo 5D — Stock `4.2.3` + OpenDrobo Immortal PMU (`v124`) `.tdf` Update

> [!IMPORTANT]
> **✅ WORLD-FIRST LIVE-VERIFIED ON PHYSICAL DROBO 5D (`DRB163401701003`, `FW 4.2.3 [7.199.116068]`, `2026-12-07`)!**
> Live-verified on Acbace25's physical Drobo 5D — upgraded `MSP430F2252` in-band over UART2 to **`App_Immortal_v124` (`writeInfoC` = `RET 0`, zero runtime flash writes!)** and booted cleanly into official Drobo Dashboard over USB (~5 minutes total from update reboot to ready!).
>
> *Always back up your data and internal eUSB DOM before flashing any firmware. Provided **AS-IS** under GNU GPL-3.0. **Never** interrupt 12 V wall power during the first reboot while the PMU updates!*

![Drobo 5D live in official Drobo Dashboard on 4.2.3 after installing Immortal PMU v124](immortal_5d_423_dashboard.jpg)

---

## 1. File Details

| Field | Value |
|---|---|
| **Patched Firmware File** | [`stock_5D_423_immortal_pmu_v124.tdf`](stock_5D_423_immortal_pmu_v124.tdf) (`20,188,476 B`) |
| **SHA-256** | `4a3cfd777ab8fd4e7f9651fb225879b7e064dd767aba8501a2101241c0c49573` |
| **Base Official Release** | Known-good stock **Drobo 5D `4.2.3`** (`release.Drobo5D.4-2-3.tdf`) — ROMFS `runesa.vxe`, BeyondRAID, USB 3.0 & Thunderbolt code are **100% stock untouched!** *(Zero RTP relocation changes — only 4 fixed-length ASCII S-Records + 3 `mov r3` immediates in kernel `vxWorks`!)* |
| **What Was Patched (`VXIM` `vxWorks` Only)** | 1) `Pmu_DVT_Firmware`: `writeInfoC` (`0xDD78`) → `RET 0` (zero runtime flash writes!), App version `122 → 124` (`0x007C`) in **BOTH** Info D (`0x1000`) AND UART `'V'` (`0xC7C2`), Layer 3 **`stay-off`** (`0xDC98 = 0x0080`), App CRC-16 = **`0xAEBC`**.<br>2) `sendPmuVerCmd()`: bumped `3× mov r3, #0x7A` (`0xAFB84`, `0xAFBD0`, `0xAFC1C`) → **`#0x7B` (`123`)**. |
| **PMU Family** | [**Armada XP `TI MSP430F2252`**](../../pmu/armada-xp-msp430f2252/README.md) (`5N` · `5N2` · `5D` · `5D3`) |

---

## 2. Plain-English Tradeoffs — Are There Any Downsides?

**Daily operation is 100% identical to stock `4.2.3`** (BeyondRAID, USB 3.0 & Thunderbolt speeds, fan curves, LED dimming, thermal alerts, official Drobo Dashboard, rear power button). The only real tradeoffs are:

1. **Lifetime cycle counters & custom UART PWM tweaks stay in RAM only:** Because the PMU never writes to `Info C` flash again, internal power-cycle counters and custom `FD`/`LD` UART tweaks reset to factory defaults if you completely unplug 12 V. Normal users never notice this.
2. **One-time ~5-second power-stability window on first reboot:** Right after Drobo Dashboard installs this `.tdf` and reboots, `vxWorks` reflashes the MSP430 `App` segment over UART2 (~5 seconds). Keep 12 V power solid (ideally on a UPS!) during that first reboot. After it finishes, it **never flashes itself again** — even if you later flash official stock `4.2.3` back (`124 >= 122` → skipped!).
3. **Layer 1 (`App`) only — stock `Failsafe_v3` remains:** A `.tdf` software update can only update `App` (`0xC000`–`0xE7FF`). That already stops 100% of runtime brownout flash writes (`writeInfoC`), while full Layer 2 `Failsafe_v3` lockdown requires Spy-Bi-Wire (`MSP-FET430UIF`).
4. **Guaranteed Stay-Off on cold 12 V plug-in (configurable):** This pre-built `v124` image patches `0xD9D8..0xD9E3` directly to **`stay-off`** (so after a full wall-power unplug/outage, the 5D stays off until you press the rear power button — even if Flash `Info C` was frozen at `0x00`!). Want **`auto`** (auto-boot on AC return)? Rebuild in 2 seconds:
   ```powershell
   python tools/msp430-pmu/patch_tdf_immortal_pmu.py --base devices/drobo-5d/firmware/4.2.3/release.Drobo5D.4-2-3.tdf --power-on auto --out stock_5D_423_immortal_pmu_v124_auto.tdf
   ```
5. **Protects the motherboard, NOT un-flushed HDD writes:** If you removed the aged 18650 battery, this prevents the **motherboard** from bricking — still use an **external UPS** (or clean Dashboard shutdown / safe eject) to protect your BeyondRAID drives from sudden mid-write power cuts!

---

## 3. How to Install via Official Drobo Dashboard (No Soldering!)

1. **Important check for freshly Spy-Bi-Wire-revived boards:**
   - If you revived this 5D with **stock `PMU_Full_v307a.txt`** (`v122` + stock `Failsafe_v3`), proceed right to Step 2 — this `.tdf` will upgrade your PMU from **`v122` → `v124` (`App_Immortal_v124`)** automatically on first reboot!
   - If you ALREADY flashed **Layer 2 `full-lockdown` (`PMU_Immortal_Full_v122_StayOff.txt`)** via `msp430_sbw_flash.py`, **STOP — you do NOT need this `.tdf`!** Layer 2 intentionally disabled `Failsafe_v3`'s UART2 flash writes so your board is already even MORE protected than Layer 1!
2. Connect the Drobo 5D to your PC over **USB 3.0** (or Thunderbolt) with **reliable 12 V power** (diskless is ideal for first verification!).
3. Open **Drobo Dashboard** → **Tools** → **Manual Update** → select [`stock_5D_423_immortal_pmu_v124.tdf`](stock_5D_423_immortal_pmu_v124.tdf).
4. Let the 5D install and reboot completely (**allow ~5 minutes total** from update reboot to normal Dashboard online — **do NOT unplug power during reboot!**). On boot, `vxWorks` upgrades the MSP430 (`v122` → **`v123`**) and reboots once more cleanly into normal operation (green power LED + bay 1 red "Add a drive"!).
5. **Emergency Direct-to-DOM Recovery Tip (Zero Soldering!):** If you ever need the raw `hdr` + `vxWorks` files directly for a removable Apacer eUSB DOM (FAT16), unpack them in 1 second from the `.tdf`:
   ```powershell
   python tools/tdf_unpack.py unpack devices/drobo-5d/pmu/stock_5D_423_immortal_pmu_v124.tdf --out 5D_dom_files
   # Copy `5D_dom_files/tdih_header.bin` (renamed to `hdr`) and `5D_dom_files/vxWorks` onto the DOM!
   ```
6. **Verify:** Check a crashlog / UART0 (`PMU Version: 1.0.0x007b, Download Version 123`) or read back via [`msp430_sbw_dump.py`](../../../tools/msp430-pmu/README.md) (`ver=123`, `App CRC=0xAEBC`, `Info C=BLANK`)!

---

## Related Links
- [**Shared Armada XP `MSP430F2252` PMU Hub**](../../pmu/armada-xp-msp430f2252/README.md) · [**4-Layer Immortal PMU Chart**](../../pmu/armada-xp-msp430f2252/immortal-pmu.md) · [**`.tdf` Updater Technical Proof**](../../pmu/armada-xp-msp430f2252/tdf-software-updater.md)
- [**Drobo 5D Hardware Recovery Hub**](../hardware-recovery/README.md) · [**Drobo 5D Device Hub**](../README.md)
