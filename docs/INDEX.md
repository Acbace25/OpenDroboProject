# OpenDroboProject Documentation Index

Master map of all verified technical documentation across **BeyondRAID (device-independent)**, **Drobo device models & firmware releases**, **shared tools**, and **practical recovery guides**. Any unverified or pending areas are explicitly marked **TBD**.

---

## 1. BeyondRAID — Device-Independent Core (`docs/beyondraid/` & `beyondraid/`)

- [**Compatibility & Validation Matrix**](beyondraid/compatibility-matrix.md) — Exact verified status across **Device Model × Firmware × Drive Count × Redundancy Mode** (SDR / DDR / mixed-size / blind tests / ext4 & NTFS).
- [**BeyondRAID Algorithms, Data Structures & Complete Math**](beyondraid/algorithms-and-math.md) — Full mathematical encyclopedia: mixed-drive-size tier algebra, `TI0Z-MA` alignment, 7-byte `CATEntry`, all 30 zone geometries, Horizontal XOR, Row-Diagonal Parity (`DRStripe4/5/6/8/10`) peeling solver, CRC-32s, and `TDIH` signing.
- [**Drobo & BeyondRAID Engineering FAQ**](beyondraid/architecture-faq.md) — Real-world deep dives: why 5D hits 300 MB/s vs. 5N 60–120 MB/s, why VxWorks can't split-tunnel SMB, why 5D prompts to format, why DDR toggles feel instant, `Ctrl+Alt+Shift+R` Read-Only mode, and mixed-size zone placement.
- [**Cross-Chassis Migration Charts & Universal Recovery Study**](beyondraid/cross-chassis-and-migration.md) — Official Drobo DAS/NAS/iSCSI migration charts, exact `understandLayout()` whitelists across all 8 modern ARM32 models, `/bd0/FlashConfigData` read-only mode, and 3 safe ways to read a dead Drobo's pack on any working chassis!
- [**BeyondRAID On-Disk Format (Verified Spec)**](beyondraid/on-disk-format.md) — Complete byte-verified specification of `DIS v19`, `RMMD`, `ZoneTabl` (`ZIS` + 456 B `ZoneTableEntry[]`), Zone 0 `InfoTabl`, `TI0Z-MA`, `CATLooku`, 7-byte `CATEntry`, all striping & parity formulas, and both CRC-32 algorithms (`GetCRC` & `GetGPTCRC`).
- [**Write Journals (`J1`/`J2`) & Hibernation (`hibHdr`)**](beyondraid/journals-and-hibernation.md) — Byte-verified `vxWorks` / `runesa.vxe` (5N `4.2.1` + 5D `4.2.3`) layouts and read-only replay rules for `/bd0/hibHdr` (IEEE CRC-32), `/bd0/J1` + `/bd0/J1TAGS` (writes, UNMAPs & `TI0Z-MA` host-LBA semantics), and `/bd0/J2` double-buffered journalettes + cross-disk forward-repair + LBA `512` Ident Block (`B10C`).
- [**Reverse-Engineering Methodology & Proof Ledger**](beyondraid/reverse-engineering-methodology.md) — Complete reproducible Python-stdlib workflow, exact `runesa.vxe` (4.2.1) symbol/address proofs, non-obvious discoveries, and pre-release validation matrix.
- [**Zone Table Specification**](beyondraid/zone-table-spec.md) — Exact 456-byte `ZoneTableEntry` struct (`zoneTable.go`), all 30 `RedundancyType` layouts, flags bitfield, and real 5N zone stats.
- [**BeyondRAID Overview**](beyondraid/overview.md) — High-level architecture, all 55 internal firmware subsystems, thin provisioning, `ClusterScavenger` risks, and Accelerator Cache SSD behavior.
- [**Diagnostics & Log Formats**](beyondraid/diagnostics-format.md) — Official v2 diagnostic decryption (LCG PRNG), 112-byte `BinaryHdr`, `EventLog` (128-byte records), `PerfLog`, and `vxLockedDiags`.
- [**Recovery Tool & Library (`beyondraid/`)**](../beyondraid/README.md) — Zero-dependency hardware-free Python 3 BeyondRAID recovery CLI, library, and test suite.

---

## 2. By Device Model & Firmware Version (`devices/`)

- [**Current & Upcoming Devices & Dump Verification Tracker (`devices/testing-tracker.md`)**](../devices/testing-tracker.md) — Every disk-pack dump verified across Drobo 5N & 5D (what it confirmed & why), pre-teardown checklists, DroboPro plan, and community model targets.
- [**Active Roadmap (`ROADMAP.md`)**](../ROADMAP.md) & [**Completed Roadmap Archive (`ROADMAP-COMPLETED.md`)**](../ROADMAP-COMPLETED.md) — Upcoming milestones vs. completed phases.
- [**All Drobo Devices Overview**](../devices/README.md) — Model comparison across Acbace25's 3 owned working test units (**Drobo 5N**, **Drobo 5D**, **Drobo B800fs**) & 17/17 `imageKey` summary.
- [**Complete 17-Model Hardware, OS & Firmware Matrix**](../devices/all-models-hardware-matrix.md) — Board IDs (`01A`–`02D`), codenames, SoC/OS/DOM-vs-flash architecture, I²C/LED/thermal deltas (`5N`, `5D`, `Mini`, `Gen3/5C`, `5D3`, `8D`, `B810n/i`, `B1200i` MIPS64), 13-release 5N timeline, and DroboShare `.tds` (`DSIH` v1) spec.
- [**Drobo 5N Hub (5-Bay NAS — Active & Verified)**](../devices/drobo-5n/README.md):
  - [**Hardware Map**](../devices/drobo-5n/hardware.md) — Marvell Armada XP MV78460 SoC, DDR3 `<16 MB` hang quirk, `0xD0000000` registers, SPI/NOR/DOM storage, SATA bays, PCA9555 I²C expanders (`TWSI0 0x21`/`0x50`, `TWSI1 0x20`/`0x23`), GPIOs & UARTs.
  - [**Front-Panel LEDs, I²C Map & Power-Off ("North Star")**](../devices/drobo-5n/leds-and-i2c.md) — Complete byte-verified bit tables for all 5 bay Red/Green LEDs (`i2c-1 0x20`), all 10 Blue capacity-gauge LEDs (`i2c-0 0x21`), Power/Activity LEDs (`GPIO 26/28/35`), buttons (`GPIO 40/65`), stock `esa vxcmd ledtest`/`ledseq`, and mainline Linux PMU power-off (`S\n`).
  - [**Dual-OS AMP Architecture**](../devices/drobo-5n/dual-os-amp.md) — Core 0 VxWorks 6.8 + Cores 1–3 Linux 3.2.96, `SHMQueue` (`VxToLx`/`LxToVx`) IPC, shared-memory arenas, and NOR rootfs slots.
  - [**Firmware Archive (`3.1.1` – `4.3.1` + PMU)**](../devices/drobo-5n/firmware/README.md) — All 5 `.tdf` releases, IEEE CRC-32 verified unpacked binaries (`vxWorks`, `runesa.vxe`, `LxImage`, `rootfs.jffs2`), exported `runesa.vxe` symbols (`4.2.1` & `4.3.1`), [TDIH container spec](../devices/drobo-5n/firmware/containers.md), and [MSP430 PMU firmware](../devices/drobo-5n/firmware/pmu/README.md).
  - [**Internal USB Disk-on-Module (`dom/`)**](../devices/drobo-5n/dom/README.md) — Complete byte-verified spec & extracted files (`bootCount`, `RebootReason`, `hibHdr` 4-region DRAM hibernation table, `amitLog` legend, `eventLog`/`userEventLog`, `UBSW.bin`, A/B OS pairs, crashlogs).
  - [**MSP430F2252 PMU Battery Logic & "Dead Drobo" Brick Analysis (5N & 5D Verified!)**](../devices/drobo-5n/pmu-battery-and-death-analysis.md) 🔥 — Full MSP430F2252 (`App_v122` + `Failsafe_v3`) + `vxWorks` proof (`0/10,304` byte-identical on 5N & 5D!), why removing the 18650 does NOT prevent PMU Failsafe death, and our active 4-board `TI MSP-FET430UIF` rescue!
  - [**MSP430 PMU UART2 Protocol**](../devices/drobo-5n/pmu-msp430-protocol.md) — Complete decoded 38400 8N1 ASCII commands (`V`, `Y`, `B`, `D`, `R`, `S`, `K`, `A`, `T`, `FD`/`FT`/`FA`, `LD`/`LT`/`LA`) and PMU variable tokens (`a`, `v`, `Cd/Cc/Cp`, `Sd/Sc/Sp`, `Td/Tc/Tp`, `w`, `X`, `s`, `L`).
  - [**Serial Console & U-Boot Guide**](../devices/drobo-5n/serial-and-uboot.md) — `JP3`/`JP2` wiring, `J3` jumper requirement, headless `ENVY.bin`, and U-Boot brick traps.
  - [**PMU Failure & MSP430F2252 Reflash Guide (`TI MSP-FET430UIF` + `J18`)**](../devices/drobo-5n/pmu-recovery.md) 🔥 — Active 4-board (`5D + 5N + 2× 5N2`) dead-motherboard rescue workflow (`MSP-FET430UIF` + `MSP-TS430DA38`, preserving Info Segment A `0x10C0`–`0x10FF`) & upcoming brownout-proof "Immortal PMU" patch!
  - [**Custom Firmware Releases (`custom-firmware/`)**](../devices/drobo-5n/custom-firmware/README.md) — ✅ **Confirmed working live on our physical Drobo 5N (`4.2.1`):** [`v1`](../devices/drobo-5n/custom-firmware/v1/README.md) (1-byte `CmdID 51` unlock), [`v2`](../devices/drobo-5n/custom-firmware/v2/README.md) (all 17 LEDs + Dropbear Admin SSH + `vxsh`), and **[`v3 Hardened`](../devices/drobo-5n/custom-firmware/v3/README.md) ⭐** (60s boot Speed-5 Cylon, zero phone-home hardening, built-in UPS shutdown & `[v3]` LAN tag)!
  - [**Custom Firmware Feasibility (`.tdf` Pipeline, Signing & Lab-Mode Study)**](../devices/drobo-5n/custom-firmware-feasibility.md) — Proof of `.tdf` `imageKey = 0x18812005` (no RSA), complete `nasd` → `fwDUpgrade` update trace, 1-byte `CmdID 51` custom `.tdf` patch ([`tools/drobo5n-leds/`](../tools/drobo5n-leds/README.md)), stock Dropbear SSH, and Samba hardening.
  - [**Custom Mainline Linux (Debian 13)**](../devices/drobo-5n/custom-linux/README.md) — Boot trampoline, `george-debian-drobo-5n` baseline, and Phase 5 LED/PMU roadmap.
- [**Drobo 5D Hub (5-Bay DAS — Full 5/5-Bay Recovery, 34-Photo Teardown, DOM & Active PMU Rescue)**](../devices/drobo-5d/README.md):
  - [**Drobo 5D Custom Firmware `v3` — ⏸️ PAUSED Post-Mortem (`custom-firmware/v3/README.md`)**](../devices/drobo-5d/custom-firmware/v3/README.md) — Transparent forensic crashlog report (`0xCF4BFFDC` RTP relocation bug), battery-removed MSP430 Failsafe proof, safety gate, and upcoming PC-relative rewrite over UART0!
  - [**Complete Step-by-Step Teardown, Battery Removal & Silicon Guide (`teardown-guide.md`)**](../devices/drobo-5d/teardown-guide.md) — 28 numbered disassembly photos + 6 macro close-ups physically confirming **TI `MSP430F2252` PMU**, `PLX USB3380`, **Intel `DSL3510L`** Thunderbolt card, `1 GB` SK Hynix DDR3, and shared `Bumblebee & Shockwave BP V4.0` backplane!
  - [**Internal eUSB Disk-on-Module (`dom/README.md`)**](../devices/drobo-5d/dom/README.md) — `982 MiB` Apacer (`1005:b155`) unencrypted FAT16 DOM inventory & live `crashlog-20261202-2132` 46-second 18650 `tHibernate` DRAM-to-eUSB proof!
  - [**Firmware Archive (`3.2.2` – `4.2.3` + 9 Release-Note PDFs)**](../devices/drobo-5d/firmware/README.md) — All 6 `.tdf` packages (`imageKey = 0x18812005` verified), `UBBB`/`UBWH` U-Boot binaries, unpacked `4.1.3`/`4.2.3` `vxWorks`, and `29,564` exported symbols.
  - [**Hardware & 5N Comparison (Why 5N ↔ 5D Packs Reject Each Other)**](../devices/drobo-5d/hardware-and-5n-comparison.md) — Machine-code proof of `DiskPackManager::understandLayout()` (`2/18` NAS vs `0/34` DAS despite `99.65%` identical BeyondRAID C++ code) plus `PLX USB3380`, Thunderbolt, and shared I²C/PMU tables.
- [**Drobo B800fs / ProFS Hub (8-Bay NAS — Owned, Queued After 5N & 5D)**](../devices/drobo-b800fs/README.md)
- [**DroboPro Hub (8-Bay — Community / Future Target)**](../devices/drobo-pro/README.md)

---

## 3. Shared Guides, Protocols, Tools & Legal

- [**Recovery Engine, Methods & Showcase Guide (`beyondraid/recovery/`)**](../beyondraid/recovery/README.md) — **World-first** plug-and-play Windows/Linux caddy virtual drive (`R:\` WebDAV & `/dev/nbd0` NBD), Desktop GUI, CLI, and Python API examples.
- [**Hardware-Free Data Recovery & Safe Imaging Guide**](guides/data-recovery.md) — Mandatory cloning rules, CLI walkthrough for dead Drobos, and our verified testbed catalog.
- [**Plug-and-Play External Caddy Launchers (Windows & Linux — Stage 4A)**](../beyondraid/recovery/launchers/README.md) — Plug dead-Drobo drives into a USB/SATA caddy to auto-scan and mount strictly read-only (`R:\` WebDAV virtual drive or `/dev/nbd0` block device).
- [**Complete Recovery CLI & Dumper Command Reference**](guides/recovery-cli-reference.md) — Copy-pasteable 2-, 3-, 4-, 5-, and 8-bay commands plus every subcommand, option, and flag for `beyondraid.recovery` and `dump_drobo_disks.py`.
- [**LAN Management Protocol**](protocols/network-protocol.md) — UDP 5002 discovery (`DRINETTM`), TCP 5000 notify (`DRINASD\0`), and TCP 5001 `<TMCmd>` XML framing.
- [**DroboApps (52 Apps) & Dashboard Protocol Catalog (`DDService 3.5.0`)**](protocols/droboapps-and-dashboard-catalog.md) — Full 52-app `DroboApps.zip` catalog, UDP `4999` built-in SSH trigger, all 104 `<CmdID>` values (`0..103`), all 21 SCSI Mode Page `0x3A` subpages, all 29 `ESA_SYSOPID` ops, and `Ctrl+Alt+Shift+R` Read-Only wire proof.
- [**OpenDrobo Dashboard Apps (`dashboard/`)**](../dashboard/README.md) — Zero-dependency self-hosted [**Web Dashboard (`dashboard/web/`)**](../dashboard/web/README.md) (1-click Windows launch + `--lan` phone mode) and standalone native Kotlin/Compose [**Android App (`dashboard/android/`)**](../dashboard/android/README.md)!
- [**Shared RE Tools (`tools/`)**](../tools/README.md) & [**Complete Tools CLI & Passthrough Wiki (`tools/CLI-REFERENCE.md`)**](../tools/CLI-REFERENCE.md) — `dump_drobo_disks.py`, [`drobo5n-leds/`](../tools/drobo5n-leds/README.md) (default `apeshit` light show + Lab-Mode `.tdf` builder), `tdf_unpack.py`, `tdf_pack.py`, `dump_elf_symbols.py`, `disasm_arm32.py`, and `decrypt-drobo-diags/`.
- [**IP, Patents & StorCentric Bankruptcy**](legal/ip-and-patents.md) — Core BeyondRAID patents, StorCentric Chapter 11 sale records, and vendor outreach history.
