# Legacy `MV78200` Dual-OS AMP (`Drobo FS`, `DroboPro`, `B800i`) & `Drobo S` / `Gen2` Complete Binary & PMU Reverse-Engineering Dossier

Direct firmware unpacking and binary analysis of the final five legacy Drobo firmware releases from the community-preserved `DroboApps_Full` archive (**Dhomas1**): **Drobo FS `1.2.7`**, **Drobo B800i / Elite `2.0.6`**, **DroboPro `1.2.3`**, **Drobo S `2.1.5`**, and **Drobo Gen2 `1.4.2`**.

---

## 1. Major Architectural Correction: `DroboPro` & `B800i` Are Dual-OS `MV78200` AMP (NOT Single-OS VxWorks!)

Unpacking `release.Drobo_pro1.tdf` (`DroboPro 1.2.3`) and `release.Drobo_elite1.tdf` (`B800i 2.0.6`) proves that **all four `MV78200` models** share the **exact same Dual-OS AMP architecture** (Core 0: `VxWorks 6.3 WIND 2.9` + BeyondRAID; Core 1: embedded Linux `2.6.22.18` booted from `LXKI` + `LXFS` JFFS2):

| Model & Firmware | TDF Segments (`LXKI` / `LXFS` / `VXIM`) | Core 1 Linux Userspace | Root `/etc/passwd` Hash | Embedded `MSP430F2132` PMU S-Records (`0xE000`) | BeyondRAID Stripe Classes |
|---|---|---|---|---|---|
| **Drobo FS `1.2.7`** (`release.DroboNAS.tdf`) | `LXKI` `1.60 MB` · `LXFS` `21 MiB` (`608` entries) · `VXIM` `3.34 MB` (`8.00 MB` uncomp) | `/usr/bin/nasd` (`1.64 MB`, **binary `SledCommandThread`** — zero `<TMCmd>`, zero `DroboSync`), Samba, Netatalk, Dropbear | `root:$1$$oCLuEVgI1iAqOA8pwkzAg1` (`root`) | **2 images (`705` lines):** `0xE000..0xF600` (`5,632 B`) & `0xE000..0xF5FE` (`5,630 B`) — **`2` `FCTL3` unlocks each!** | `HStripe3..9` + `DRStripe4..10` (**ZERO `PQStripe`!**) |
| **Drobo B800fs `2.1.8`** (`release.Fugitoid.tdf`) | `LXKI` `1.63 MB` · `LXFS` `21 MiB` (`620` entries) · `VXIM` `3.34 MB` | `/usr/bin/nasd-fugi` (`1.73 MB`, **36-opcode binary `SledCommandThread`** + `DroboSync`!), Samba, Netatalk, Dropbear `v0.52` | `root:$1$$oCLuEVgI1iAqOA8pwkzAg1` (`root`) | **1 image (`338` lines):** `MVT 1.009.00192` (`2` `FCTL3` unlocks, `Info B` write bug live-proven!) | `HStripe3..9` + `DRStripe4..10` (**ZERO `PQStripe`!**) |
| **DroboPro `1.2.3`** (`release.Drobo_pro1.tdf`) | `LXKI` `2.84 MB` · `LXFS` `14 MiB` (`1,963` entries) · `VXIM` `3.40 MB` (`8.18 MB` uncomp) | `/usr/bin/mmap_init` (`7.6 KB`) + **`/usr/bin/iscsiTgt` (`1.67 MB`)** + `netplugd` (Core 1 is a dedicated Linux iSCSI Target!) | `root:$1$$oCLuEVgI1iAqOA8pwkzAg1` (`root`) | **2 images (`661` lines):** `0xE000..0xF3F4` (`5,108 B`) & `0xE010..0xF526` (`5,398 B`) — **`2` `FCTL3` unlocks each!** | `HStripe3..9` + `DRStripe4..10` (**ZERO `PQStripe`!**) |
| **Drobo B800i `2.0.6`** (`release.Drobo_elite1.tdf`) | `LXKI` `2.84 MB` · `LXFS` `14 MiB` (`1,965` entries) · `VXIM` `3.46 MB` (`8.30 MB` uncomp) | `/usr/bin/mmap_init` (`7.6 KB`) + **`/usr/bin/iscsiTgt` (`1.82 MB`)** (`eth0` `169.254.3.0`, `eth1` `169.254.2.0`, hidden `/developer` flag in `rcS`!) | `root:$1$$oCLuEVgI1iAqOA8pwkzAg1` (`root`) | **2 images (`659` lines):** `0xE000..0xF3F4` (`5,108 B`) & `0xE010..0xF51C` (`5,388 B`) — **`2` `FCTL3` unlocks each!** | `HStripe3..9` + `DRStripe4..10` (**ZERO `PQStripe`!**) |
| **Drobo S `2.1.5`** (`release.Drobo3_rev3.tdf`) | Single-OS `VXIM` `4.27 MB` (`8.41 MB` uncomp) + `781 KB` Xilinx Virtex-5 `XC5VLX20T` FPGA | None (`VxWorks 5.5` ARM926EJ-S) | N/A | **`705` S-Record lines** (same `MSP430F2132` `0xE000` family as Drobo FS!) | `HStripe` + `DRStripe` (**ZERO `PQStripe`!**) |
| **Drobo Gen2 `1.4.2`** (`Drobo_Firmware_1-4-2.tdz`) | Single-OS `VXIM` `3.33 MB` (`8.04 MB` uncomp) | None (`VxWorks 5.5` ARM926EJ-S + `SedNet 1394`) | N/A | **ZERO (`0` S-Records, zero PMU strings)** — immune to MSP430 brownout bricking! | `HStripe` / `Mirrored` (**ZERO `PQStripe`!**) |

---

## 2. Notable Binary Findings Across All Five Models

1. **Complete 17/17 Model PMU Silicon Closure:**
   - **Zero MSP430 PMU (100% Immune):** `Drobo Gen1`, `Drobo Gen2` (`1.4.2`), `DroboShare` (`1.1.2`).
   - **`TI MSP430F2132` (`0xE000..0xF5FE`, `2` `FCTL3` unlocks → `Info B` write hazard):** `Drobo S` (`2.1.5`), `Drobo FS` (`1.2.7`), `DroboPro` (`1.2.3`), `Drobo B800i` (`2.0.6`), `Drobo B800fs` (`2.1.8`).
   - **`TI MSP430F2252` Family A (`0xC000..0xE7FF`, `0xF32C` brownout hazard — Immortal `v124` live-verified!):** `5N`, `5N2`, `5D`, `5D3`, `Mini`.
   - **`TI MSP430F2272` Family B (`0xC000..0xE7FF`, `0xF32C` brownout hazard — Immortal `v124` Tier-1 verified!):** `5C`, `Gen3`, `8D`, `B810n`, `B810i`.
   - **Cavium Octeon MIPS64 BE (`B1200i`):** Dual hot-swap PSU power controller (no MSP430F2252/F2132).
2. **`B800i` `iscsiTgt` Hardcoded CHAP Usernames & `/developer` Flag:**
   - `/usr/bin/iscsiTgt` (`1,821,969 B`) contains explicit fallback strings: `"Accepting 'Drobo' as CHAP username for target: %s"` and `"Accepting 'DroboElite' as CHAP usernane for target: %s"` (original vendor typo `"usernane"`).
   - Both `DroboPro 1.2.3` and `B800i 2.0.6` `/etc/init.d/rcS` comment out `/etc/init.d/enable_var` with the verbatim vendor note: `# For now we will turn this off. This may be causing us some problems with kernel crashes`.
   - `B800i 2.0.6` `/etc/init.d/rcS` checks `if [ ! -f /developer ]; then /sbin/ifconfig eth0 169.254.3.0 ...` so engineers could preserve U-Boot static IPs during lab testing.
3. **Drobo FS `1.2.7` Uses the Exact Same Binary `SledCommandThread` Protocol as B800fs `2.1.8`:**
   - OpenDrobo Web Dashboard's new native binary `DRINETTM` (`0x03`/`0x04`) dispatcher automatically supports **both Drobo B800fs and Drobo FS** (Blink Identify, Standby, Safe Shutdown, Safe Reboot, LED Dimming, Clock Sync, Network, Shares & DroboApps)!

---

## Related Documentation
- [**Drobo B800fs / FS Complete 36-Opcode Binary `DRINETTM` Protocol RE (`devices/drobo-b800fs/protocol-and-nasd-re.md`)**](../../devices/drobo-b800fs/protocol-and-nasd-re.md)
- [**How Drobo Hardware & BeyondRAID Actually Work (`docs/beyondraid/how-drobo-and-beyondraid-work.md`)**](../beyondraid/how-drobo-and-beyondraid-work.md)
- [**B1200i (`PQStripe` RAID-6), Drobo S & Gen2 Deep RE (`b1200i-drobos-gen2-deep-re.md`)**](b1200i-drobos-gen2-deep-re.md)
