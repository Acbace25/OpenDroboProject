# Drobo B800fs / ProFS Custom Firmware (`B800FS-ODP-CF-SSH+HARDENED`)

> [!IMPORTANT]
> **Safety-First `LXFS`-Only Design (`2.1.8` / `Fugitoid` Base):**
> - **`LXKI` (`Linux 2.6.22.18` kernel):** **100% bit-for-bit identical** to stock B800fs `2.1.8`.
> - **`VXIM` (`VxWorks 6.3` + `MSP430F2132` `MVT 1.009.00192`):** **100% bit-for-bit identical** to stock B800fs `2.1.8`. The onboard `MSP430F2132` PMU is **never touched** until the `Failsafe_v2` bootloader (`0xF600..0xFFFF`) is physically dumped and verified over Spy-Bi-Wire (`J13`).
> - **`LXFS` (`21 MiB` JFFS2 rootfs):** Appends valid JFFS2 v2 log-structured nodes exclusively into the trailing **39 empty cleanmarked 128 KiB Spansion eraseblocks (`EB #129..#167`, `0x01020000+`)**, leaving all 620 stock files, `/dev/*` device nodes, symlinks, and permissions untouched.
> - **Dual-Bank NOR Fallback:** Stock B800fs U-Boot `1.1.4` maintains two full firmware banks on the `64 MiB` Spansion `S29GL512P` NOR flash (`Image #1 @ 0xF8100000`, `Image #2 @ 0xF9DC0000`) and automatically falls back if `bootFailureCount` trips.
> - **Ready-to-Verify Build Included:** [`B800FS-ODP-CF-SSH+HARDENED/B800FS-ODP-CF-SSH+HARDENED.tdf`](B800FS-ODP-CF-SSH+HARDENED/README.md) (`28,510,175 B`, SHA-256 `49a3a6290c358af3e3cbbc8ea3ca256900b80b237ce0eb795f9e7ca71815075b`).
> - **Status:** ✅ **LIVE-VERIFIED ON REAL B800fs HARDWARE (`2026-12-27`)!** Booted cleanly on Acbace25's `TDB1421C0321` with persistent Dropbear `v0.52` SSH (`root` / `root`, `-o MACs=+hmac-sha1`), `/etc/opendrobo-release`, and `opendrobo-status` confirmed live! Also passed `TDIH v5` CRC/signature, JFFS2 round-trip, Preflight Ship-Gate (`tools/test_firmware_preflight.py`), and live QEMU `9.2.0` `-M drobo-mv78200` `VxWorks 6.3` + `Linux 2.6.22.18` verification.

---

## What It Adds

| Path in `LXFS` | Purpose |
|---|---|
| `/etc/opendrobo-release` | OpenDrobo variant & safety flags (`OPENDROBO_HARDENED_NO_PHONE_HOME=1`, `OPENDROBO_SSH_PERSISTENT=1`, `OPENDROBO_PMU_TOUCHED=0`) |
| `/etc/hosts` | Zero Phone-Home sinkhole for defunct `drobo.com`, `datarobotics.com`, `droboports.com`, `updates.drobo.com`, and `analytics.drobo.com` |
| `/etc/init.d/rcS` | Appends `/etc/init.d/enable_dropbear &` at boot so built-in **Dropbear `v0.52` RSA SSH** starts automatically without requiring DroboApps |
| `/usr/bin/opendrobo-status` | Zero-dependency POSIX `#!/bin/sh` status helper showing kernel, uptime, `/proc/mtd`, and `dropbear`/`nasd-fugi`/`smbd` PIDs |

---

## How to Build & Verify (Zero External Dependencies — Windows / macOS / Linux)

```bash
# Build deterministically from an official Drobo B800fs 2.1.8 .zip, .tdz, or .tdf:
python tools/build_b800fs_custom_tdf.py \
  --base Drobo-B800fs-ProFS-firmware-2.1.8.zip \
  --out B800FS-ODP-CF-SSH+HARDENED.tdf

# Verify all TDIH v5 segment/payload/header CRCs, imageKey 0x18812005 signature, and LXFS nodes:
python tools/build_b800fs_custom_tdf.py --verify B800FS-ODP-CF-SSH+HARDENED.tdf
```

### Flash-Aligned Segment Layout (Preserved Byte-for-Byte)

Unlike Armada XP (`5N`/`5N2`) where segments pack tightly, B800fs U-Boot `1.1.4` expects exact `Spansion S29GL512P` MTD offsets inside `release.Fugitoid.tdf`:

| Segment | Relative Offset | Size | Alignment Note |
|---|---|---|---|
| `LXKI` | `0x00000000` | `1,630,088 B` | `0xFF`-padded to `0x00300000` (`3 MiB` `mtd0` kernel partition) |
| `LXFS` | `0x00300000` | `22,020,096 B` | Exact `21 MiB` (`168 × 128 KiB` Spansion eraseblocks, `mtd1` `root_fs`) |
| `VXIM` | `0x01800000` | `3,343,795 B` | Compressed VxWorks `6.3` (`Fugitoid.release.bin`) + embedded `MSP430F2132` S-Record |

---

## Related Documentation

- [B800fs Serial, U-Boot & 64 MiB NOR Dump Guide](../serial-and-uboot.md)
- [B800fs MSP430F2132 PMU Analysis & Tier 1 Simulation](../pmu/README.md)
- [B800fs Hardware Teardown Guide](../hardware-teardown/README.md)
- [Tier 4 QEMU `-M drobo-mv78200` Live Bring-Up](../../../emulation/qemu/README.md)
