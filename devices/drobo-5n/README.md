# Drobo 5N ("Shockwave")

> - 🧠 **[How the Drobo 5N Actually Works (`how-it-works.md`)](how-it-works.md)** 🆕 — Dual-OS AMP (`VxWorks 6.8` + `Linux 3.2.96-3`), `SHARED_MEM`, `MSP430F2252` PMU & BeyondRAID `2/18` architecture!
> - 🚨 **Dead Drobo 5N?** Follow our [**Hardware-Free Data Recovery Handbook**](../../docs/guides/data-recovery.md) (`53/53` live 5N runs verified 100% SHA-256!).

5-Bay Gigabit Ethernet NAS based on the **Marvell Armada XP MV78460** (quad-core ARMv7 @ 1.2 GHz, 2 GB DDR3) running a dual-OS AMP stack (**VxWorks 6.8** on Core 0 running `runesa.vxe` BeyondRAID + **Linux 3.2.96** on Cores 1–3 running Samba/AFP/DroboApps) supervised by a **TI MSP430F2252** Power Management Unit (PMU).

**Primary Test Unit:** Serial `DRB134201A01182`, Firmware **`4.2.1-8.123.114095`**, 3 × 500 GB HDDs + 250 GB underside mSATA Accelerator Cache SSD.

---

## Storage Tiers on the Drobo 5N (Three Distinct Subsystems)

1. **5 × Front Drive Bays (3.5" SATA):** User data BeyondRAID array (`RMMD` padding = `8` sectors).
2. **1 × Underside Accelerator Cache Slot (mSATA):** Hot Data Cache SSD (`LD` cache flag `0x02000000`, `RMMD` padding = `64` sectors, `BFC-rmrh` cache metadata).
3. **1 × Internal USB Disk-on-Module (`dom/`):** ~981 MB Apacer internal eUSB DOM on the mainboard storing firmware/OS images (`vxWorks`, `runesa.vxe`, `LxImage`, `UBSW.bin`, `ENVY.bin`, crashlogs) — **not** part of BeyondRAID disk packs.

---

## Folder Contents

### OpenDrobo Custom Firmwares & PMU Protection (Start Here!)
- [**OpenDrobo Custom Firmware Hub (`custom-firmware/`)**](custom-firmware/README.md) ⭐ — Clear side-by-side comparison of **ALL OpenDrobo 5N (`4.2.1`) custom `.tdf` releases** (each tier in its own folder with **Immortal PMU `v124` + SuperCompatible** included!):
  - **[`v3/` Hardened + Boot Cylon + UPS + 17-LED + SSH](custom-firmware/5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md) ⭐** — ✅ **LIVE-VERIFIED (`2026-12-08`)!** Includes `drobo_5n_421_v3_hardened_immortal_supercompat.tdf` (confirmed booting Cylon + SSH + loading a Drobo 5D pack to solid GREEN!) alongside classic `v3`.
  - **[`v2/` 17-LED + Dropbear SSH + `vxsh`](custom-firmware/5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/README.md)** · **[`v1/` 1-Byte `CmdID 51` Unlock](custom-firmware/5N-ODP-CF-IMMORTAL_PMU/README.md)** · **[`stock/` Stock `4.2.1` + Immortal PMU + SuperCompatible](custom-firmware/5N-ODP-CF-IMMORTAL_PMU/README.md)** — each folder contains its matching Immortal + SuperCompatible `.tdf`!
  - **[`pmu/` Stock `4.2.1` + Immortal PMU `v124` Only](pmu/README.md) 🛡️** — ✅ **LIVE-VERIFIED!** Pure stock `4.2.1` + Layer 1 `App_Immortal_v124` only (no other changes).
  - **[`supercompatible/` Technical Guide](supercompatible/README.md) 🧪** — Exact ARM32 patch offsets, NAS/DAS compatibility matrix & custom CLI builder flags (`--preserve-dis` / `--allow-migrate`).

### Hardware, OS, Lifetime Stats & Recovery Docs
- [**Drobo Lifetime Biography & Heirloom Stats Extractor (`tools/drobo_lifetime_stats.py`)**](../../tools/drobo_lifetime_stats.py) 🆕 — **100% stock & strictly read-only!** Pulls 10+ years of power-on hours, longest uptime streak, every drive ever installed, failed drives/rebuilds, total data scrubbed, capacity growth, PMU battery cycles, and SMART odometers from a 1-click Drobo Dashboard Diagnostics `.zip`, backed-up DOM folder, or live LAN snapshot — zero firmware flashing required!
- [**Hardware Map**](hardware.md) — Armada XP SoC, DDR3 `<16 MB` write hang quirk, `0xD0000000` registers, SPI/NOR/DOM storage, SATA controllers, PCA9555 I²C expanders (`TWSI0 0x21`/`0x50`, `TWSI1 0x20`/`0x23`), GPIOs & UARTs.
- [**Front-Panel LEDs, I²C Map & Power-Off ("North Star")**](leds-and-i2c.md) — Complete byte-verified bit maps for all 5 bay Red/Green LEDs (`i2c-1 0x20`, active-LOW), all 10 Blue capacity-gauge LEDs (`i2c-0 0x21`, active-HIGH), Power/Activity LEDs (`GPIO 26/28/35`), buttons (`GPIO 40/65`), and mainline Linux PMU power-off (`S\n`).
- [**Dual-OS AMP Architecture**](dual-os-amp.md) — Core 0 VxWorks + Cores 1–3 Linux split, `SHMQueue` (`VxToLx`/`LxToVx`) IPC, shared-memory arenas, and NOR flash rootfs slots.
- [**MSP430 PMU UART2 Protocol**](pmu-msp430-protocol.md) — Complete 38400 8N1 ASCII commands (`V`, `Y`, `B`, `D`, `R`, `S`, `K`, `A`, `T`, `FD`/`FT`/`FA`, `LD`/`LT`/`LA`) and decoded variable tokens (`a`, `v`, `Cd/Cc/Cp`, `Sd/Sc/Sp`, `Td/Tc/Tp`, `w`, `X`, `s`, `L`).
- [**Serial Console & U-Boot Guide**](serial-and-uboot.md) — `JP3`/`JP2` wiring, `J3` jumper requirement, headless `ENVY.bin`, and U-Boot brick traps (`flinfo`, `tdsetup`).
- [**PMU Battery Logic & "Dead Drobo" Brick Analysis**](pmu-battery-and-death-analysis.md) — Full MSP430F22xx (`App_v122` + `Failsafe_v3`) + `vxWorks` disassembly proving why AC masks dead Li-ion cells (`"unknown, probably <= "`), how zero-`SVSCTL` brownout flash writes corrupt Info Flash, and the exact constant-fan + dim/rapid blinking `P4.6` rear LED Failsafe trap.
- [**Hardware Recovery Hub (`hardware-recovery/`)**](hardware-recovery/README.md) 🔥 — Continuity-verified **1×4 `MSP430F2252` Spy-Bi-Wire header + Blue Isolation Jumper**, `MSP-FET430UIF` wiring, `JP3` UART0, and internal eUSB DOM recovery.
- [**PMU Failure & MSP430 Reflash Guide**](pmu-recovery.md) — Diagnosing `pmuCmd: "V" --> ""` loops and reflashing with `PMU_Full_v307a.txt` (preserving Info Segment A `0x10FC`–`0x10FF`!).
- [**Testing & Dump Tracker (`devices/testing-tracker.md`)**](../testing-tracker.md#1-drobo-5n-shockwave--5-bay-nas) — All 8 completed 1–5 bay SDR/DDR dump campaigns (`53/53` verified runs) plus planned **Drobo 5N teardown guide & high-res PCB photography (`photos/`)**!
- [**Custom Firmware Feasibility (`.tdf` Pipeline, Signing & Lab-Mode Study)**](custom-firmware-feasibility.md) — Proof of `flashCheckSignature` (`imageKey = 0x18812005`, zero RSA), full `nasd` → `fwDUpgrade` → `/bd0` update chain, ready-to-build 1-byte `CmdID 51` custom `.tdf` patch ([`tools/drobo5n-leds/`](../../tools/drobo5n-leds/README.md)), built-in UDP `4999` Dropbear SSH hook, and Samba hardening.
- [**Pre-Built & Live-QEMU-Verified Kernel Modules (`kernel-modules/`: `fuse.ko`, `ntfs.ko`, `hfsplus.ko`)**](kernel-modules/README.md) 🆕 — Cross-compiled matching exact `vermagic=3.2.96-3 SMP mod_unload ARMv7 ` and live-verified via `insmod` inside unmodified stock Drobo 5N `LXKI.zImage` in QEMU `9.2.0` (`0` errors) for native on-box mounting of foreign 5D NTFS/HFS+ packs!
- [**Selectable Boot Light-Show Presets (`custom-firmware/opendrobo-boot-show.sh`)**](custom-firmware/opendrobo-boot-show.sh) 🆕 — Zero-resident-RAM boot animation runner (`cylon`/`knight`/`pulse`/`solid`/`off`) driven by `/var/opendrobo/boot_show.conf` (configurable via Web Dashboard `POST /api/nas/tune`!).
- [**Custom Mainline Linux (Debian 13)**](custom-linux/README.md) — Boot trampoline, `george-debian-drobo-5n` baseline, solderless `ENVY.bin`, LED brightness (`LT00`–`LT31`), and [`drobo-debian-health.sh`](custom-linux/opendrobo-debian-kit/drobo-debian-health.sh).

### Firmware Releases & Internal DOM OS
- [**Firmware Archive & Unpacked Binaries (`firmware/`)**](firmware/README.md) — All 5 Drobo 5N `.tdf` releases (`3.1.1`, `4.1.2`, `4.2.1`, `4.3.0`, `4.3.1`), IEEE CRC-32 verified unpacked segments (`vxWorks`, `runesa.vxe`, `LxImage`, `rootfs.jffs2`), exported `runesa.vxe` symbol tables (`4.2.1` & `4.3.1`), TDIH container spec ([`firmware/containers.md`](firmware/containers.md)), and MSP430 PMU firmware ([`firmware/pmu/`](firmware/pmu/README.md)).
- [**Internal USB Disk-on-Module (`dom/`)**](dom/README.md) — Complete extracted FAT16 filesystem from our live working Drobo 5N DOM (`live-files/`).
