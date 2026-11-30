# Drobo 5D ("Bumblebee") — Active (Firmware & Architecture Verified)

5-Bay **Direct-Attached Storage (DAS)** unit (**USB 3.0 + dual Thunderbolt + underside mSATA Accelerator Cache slot**), owned by **Acbace25**.

---

## Current Status

- ✅ **Firmware Archive Organized & Verified (`3.2.2` – `4.2.3`):** All 6 official `.tdf` packages + 9 official release-note PDFs archived in [`firmware/`](firmware/README.md). All `6/6` pass [`tools/tdf_pack.py`](../../tools/tdf_pack.py) verification (`imageKey = 0x18812005`, zero RSA), and `4.1.3` & `4.2.3` are **100% byte-for-byte SHA-256 round-trip verified**.
- ✅ **Unstripped Symbols Extracted:** All **29,564 symbols** exported from `4.2.3` `vxWorks` ([`firmware/4.2.3/vxworks_symbols.json`](firmware/4.2.3/vxworks_symbols.json)), plus ROMFS-embedded `runesa.vxe` (`10,611` symbols at offset `0x00303278`) diffed against Drobo 5N `4.2.1`.
- ✅ **5D vs. 5N Hardware & Disk-Pack Compatibility Proven:** See [**`hardware-and-5n-comparison.md`**](hardware-and-5n-comparison.md) for the complete machine-code proof of why 5N (`2/18` NAS) and 5D (`0/34` DAS) reject each other's disk packs despite sharing **`99.65%` identical BeyondRAID C++ code** and byte-identical LED/I²C/PMU hardware!
- ⏳ **Next Milestones (Physical Unit):**
  1. High-resolution teardown & PCB photography (`photos/` — see checklist below).
  2. Internal eUSB DOM backup + serial UART header verification.
  3. Live 5D disk-pack dumps & recovery validation (NTFS / HFS+ / exFAT virtual LUN extraction, multi-LUN thin volumes, and mixed-drive-size validation!).

---

## Documentation Map

- [**Firmware Archive (`firmware/`)**](firmware/README.md) — All 6 verified `.tdf` packages (`3.2.2`–`4.2.3`), `UBBB`/`UBWH` U-Boot segments, `4.2.3` unstripped symbols, and 9 release-note PDFs.
- [**Hardware & 5N Comparison (`hardware-and-5n-comparison.md`)**](hardware-and-5n-comparison.md) — Exact differences vs. Drobo 5N (`PLX USB3380`, dual Thunderbolt, monolithic VxWorks + ROMFS `runesa.vxe`, `PMU_DiskTempDelta_5D`) and `DiskPackManager::understandLayout()` machine-code proof.

---

## Teardown & High-Resolution Photo Checklist (`photos/` — Planned)

High-resolution, sharp, well-lit photos (`1–3 MB` `.jpg`/`.webp` each, avoiding raw `20 MB` files) are **invaluable** for hardware preservation, component identification, and helping owners repair dead boards or locate UART/JTAG headers:

1. **Mainboard Top & Bottom (Full Overview)** — straight-down, even lighting so silkscreen labels (`JP*`, `J*`, `U*`, board rev) are readable.
2. **Primary Silicon Close-Ups** (readable laser markings on chip packages):
   - Marvell **Armada XP** SoC (and DRAM chips)
   - **PLX `USB3380`** PCIe-to-USB 3.0 target controller
   - **Intel Thunderbolt** controller IC + power/retimer ICs
   - **SPI Flash** (`SPANSION S25FL128` or equivalent) & **AT24C64 SEEPROM**
3. **Power & Debug Headers:**
   - **TI MSP430F1611 PMU** area + Spy-Bi-Wire / JTAG pads
   - **UART0 serial header** (`JP3` / `J3` equivalent) and any unpopulated jumper pads
   - **Internal eUSB DOM** connector & module label, plus the **internal rechargeable backup battery**
4. **SATA Backplane & Front-Panel Board:**
   - Backplane PCB revision string (`Bumblebee & Shockwave BP V4.0`?) and **PCA9555** I²C expanders (`0x20`/`0x23`/`0x21`)
   - Underside **mSATA Accelerator Cache** bay
