# Changelog

All notable releases of **OpenDroboProject (`Acbace25/OpenDroboProject`)** are documented here.

---

## `v1.1` — Firmware Repacking (`.tdf`), Project "North Star" LED/I²C/PMU Hardware Map, Complete DOM Specs & Full CLI Reference

### Highlights & New Capabilities
1. **Verified `.tdf` Firmware Packer & Signing Cracked ([`tools/tdf_pack.py`](tools/tdf_pack.py), [`devices/drobo-5n/custom-firmware-feasibility.md`](devices/drobo-5n/custom-firmware-feasibility.md)):**
   - Disassembled `flashCheckHeader` (`0x01289bfc`) and `flashCheckSignature` (`0x01289dfc`) in unstripped Drobo 5N `4.2.1` `vxWorks` (`27,921` symbols), proving **zero RSA / ECDSA / secure boot** — `.tdf` validation is pure IEEE CRC-32 + XOR with hardcoded `imageKey = 0x18812005` (`0x013b1e24`).
   - Built zero-dependency **`tools/tdf_pack.py`** (`verify`, `pack`, `patch`) with **5/5 byte-for-byte SHA-256 round-trip verification** across official Drobo 5N releases `3.1.1`, `4.1.2`, `4.2.1`, `4.3.0`, and `4.3.1`, plus safety guard blocking `UBSW` (U-Boot) patches unless `--allow-uboot` is explicitly passed.
   - Inspected `4.2.1` and `4.3.1` `rootfs.jffs2` (`240 × 128 KiB` LE JFFS2 = `30 MiB`), documenting built-in `dropbear` SSH (commented out in `/etc/init.d/rcS`), hidden UDP `4999` debug hook, Samba `4.4.16` / `4.10.6` SMB2+ hardening, and dual-OS root access paths.
   - Added offline + round-trip test suite [`tools/test_tdf_pack.py`](tools/test_tdf_pack.py) (`4/4` PASS).

2. **Project "North Star" — Complete Drobo 5N Front-Panel LED, I²C, GPIO & Hardware Power-Off Map ([`devices/drobo-5n/leds-and-i2c.md`](devices/drobo-5n/leds-and-i2c.md)):**
   - **Solved mystery `TWSI0 0x21`:** PCA9555 (`i2c-0 @ 0x21`) driving **all 10 Blue Capacity-Gauge LEDs** (**active-HIGH**) via `bspBlueLedMap = [0, 4, 1, 5, 2, 6, 3, 7, 8, 9]` (`mvBoardBlueLedTwsiAddrGet`, `bspBlueLedI2CInit`, `bspSetCapacityLEDs`).
   - **Solved mystery `TWSI0 0x50`:** 8 KiB (`0x2000`) **2-byte-addressed** AT24C64-class board config SEEPROM (`seepromInstalledList`, explaining why 1-byte Linux `i2cdump` reads `0xFF`). Confirmed `TWSI0 0x6E` has zero `mvTwsi*` callers in `vxWorks`.
   - **Cracked 5 Drive-Bay Bi-Color LEDs (`TWSI1 0x20`):** Confirmed **active-LOW (`0 = ON`)** across `vxWorks` (`bspSetDriveLEDColor`), `runesa.vxe` (`SystemPolicy::SetLED`), and power-on register dumps (`0xFF` / `0x03`): even bit = Green_n, odd bit = Red_n (`0 = Yellow/Amber`, `1 = Red`, `2 = Green`, `3 = Off`).
   - **Mapped All Front-Panel & Chassis SoC GPIOs:** `GPIO 26` Activity LED (active-LOW), `GPIO 28`/`35` Power LED Green_n/Red_n (active-LOW), `GPIO 40` Front Power Button / `PMU PowerDownReq` (active-HIGH), `GPIO 56` mSATA SSD Present Detect (active-LOW), `GPIO 65` Rear Pinhole Reset (active-LOW), `GPIO 66` mSATA Power Enable (active-HIGH).
   - Included copy-pasteable Linux `i2cset` commands and step-by-step mainline Debian 13 power-button + real hardware power-off flow.

3. **Complete TI MSP430 PMU UART2 Protocol Decoded ([`devices/drobo-5n/pmu-msp430-protocol.md`](devices/drobo-5n/pmu-msp430-protocol.md)):**
   - Decoded all UART2 (`/dev/ttyS2`, `38400 8N1`) ASCII commands (`V`, `Y`, `B`, `D`, `R`, **`S` → `'s'` graceful hardware power-off**, `K`, `A`, `T`, `FD`/`FT`/`FA` fan PWM, `LD`/`LT`/`LA` master LED brightness PWM `0–31`, default `25`) and every previously unmapped variable token (`a`, `v`, `Cd`/`Cc`/`Cp`, `Sd`/`Sc`/`Sp`, `Td`/`Tc`/`Tp`, `w`, `X`, `s`, `L`).
   - Confirmed the 636-line `Pmu_DVT_Firmware` S-Record table embedded inside `4.2.1` `vxWorks` (`0x013a4078`) is byte-identical to `App_v122.srec` (`0x007A`).

4. **Every Internal eUSB DOM File Fully Reverse-Engineered ([`devices/drobo-5n/dom/README.md`](devices/drobo-5n/dom/README.md)):**
   - Byte-verified specifications for `bootCount` (LE `u32`), `amitLog` (rolling 1-char/boot battery DRAM preservation log with all 8 codes from `amitHistoryDisplay`), `hibHdr` (512-byte 4-region `J1`/`J2`/`J1TAGS`/`AMIT` DRAM hibernation table covering `225 MiB` of journal RAM), `eventLog`/`userEventLog` (`4 B` index + `8,000 × 128 B` ring buffers), `RebootReason`, `NoCrashMsg`, `UBSW.hdr`/`UBSW.bin`, and A/B OS headers.

5. **New Complete Recovery CLI & Dumper Reference + Documentation Polish:**
   - Added **[`docs/guides/recovery-cli-reference.md`](docs/guides/recovery-cli-reference.md)** with ready-to-run **1-, 2-, 3-, 4-, 5-, and 8-bay** recovery commands and every CLI subcommand/flag/option for `beyondraid.recovery`, `tools/dump_drobo_disks.py`, and `verify_live_pack.py`.
   - Added explicit upstream GitHub credits for [jasonobroin/decryptDroboDiags](https://github.com/jasonobroin/decryptDroboDiags) and [georgestephanis/drobo-5n](https://github.com/georgestephanis/drobo-5n), polished relative links in `tools/README.md`, and verified **248/248** internal markdown links cleanly.

---

## `v0.1` — Initial Public Release (Full 1–5 Bay Drobo 5N BeyondRAID Data Recovery)

- Hardware-free, read-only, zero-dependency Python 3 BeyondRAID recovery engine (`beyondraid/recovery/`) + cross-platform Windows raw disk dumper (`tools/dump_drobo_disks.py`).
- **100% SHA-256 hardware-verified** across every Drobo 5N drive count (**1, 2, 3, 4, and 5 HDDs**) in **both Single Disk Redundancy (SDR) and Dual Disk Redundancy (DDR)** — including `Mirrored`, `SelfMirrored`, `Mirrored3`, `HStripe3/4/5`, `MStripe4`, `DRStripe4` (all 6 double-disk failures), and `DRStripe5` `12 KiB` (all 10 double-disk failures) Row-Diagonal Parity (`P+Q`) recovery.
- Complete byte-verified BeyondRAID on-disk specification (`DIS v19`, `RMMD`, `ZoneTabl`, `Z0IT`, `CATLooku`, 7-byte `CATEntry`, CRC-32 proofs) and Drobo 5N firmware archive (`3.1.1`–`4.3.1` + MSP430 PMU firmware + internal DOM dump).
