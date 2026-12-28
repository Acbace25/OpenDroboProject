# `B800FS-ODP-CF-SSH+HARDENED` (Drobo B800fs / ProFS `FW 2.1.8`)

> [!IMPORTANT]
> **Safety-First `LXFS`-Only Custom Firmware (`Fugitoid` / `MV78200`):**
> - **`LXKI` (`Linux 2.6.22.18`):** **100% bit-for-bit identical** to stock Drobo B800fs `2.1.8` (`SHA-256: 2a33863eddc8c676fffd74df3576406f0f237938ae3130855a76301c1e5e20cc`).
> - **`VXIM` (`VxWorks 6.3` + `MSP430F2132` `MVT 1.009.00192`):** **100% bit-for-bit identical** to stock Drobo B800fs `2.1.8` (`SHA-256: cb929a59bf5f1f2225f925d15a471133b56937d8fb485d9b7e56efe30718909e`). The onboard `MSP430F2132` PMU is **never touched**.
> - **`LXFS` (`21 MiB` JFFS2 rootfs):** Cleanly appends JFFS2 v2 nodes only in the trailing 39 empty cleanmarked Spansion eraseblocks (`EB #129..#167`), leaving all 620 stock files, `/dev/*` device nodes, and permissions untouched.
> - **Verification Status:** ✅ **LIVE-VERIFIED ON REAL B800fs HARDWARE (`2026-12-27`)!** Flashed cleanly on Acbace25's Drobo B800fs (`TDB1421C0321`), booted cleanly into Official Dashboard (`2.1.8 [7.38.12635]`), persistent Dropbear `v0.52` SSH came straight up on first boot (`root` / `root`), `/etc/opendrobo-release` & `opendrobo-status` confirmed live (`OPENDROBO_PMU_TOUCHED=0`, `OPENDROBO_LXKI_STOCK=1`, `OPENDROBO_VXIM_STOCK=1`)! Also passed all 5 automated preflight gates ([`tools/test_firmware_preflight.py`](../../../../tools/test_firmware_preflight.py)) AND live **QEMU `9.2.0` `-M drobo-mv78200`** boot verification. **Always back up your NOR flash first using [`tools/b800fs_dump_nor.py`](../../../../tools/b800fs_dump_nor.py) or [`../../access/README.md`](../../access/README.md)!**

## File & Checksums

| Property | Value |
|---|---|
| **File** | [`B800FS-ODP-CF-SSH+HARDENED.tdf`](B800FS-ODP-CF-SSH+HARDENED.tdf) (`28,510,175 B`) |
| **TDF SHA-256** | `49a3a6290c358af3e3cbbc8ea3ca256900b80b237ce0eb795f9e7ca71815075b` |
| **Base Firmware** | Stock Drobo B800fs / ProFS `2.1.8` (`7.38.78171`, `Fugitoid`) |
| **Reproducible Builder** | [`tools/build_b800fs_custom_tdf.py`](../../../../tools/build_b800fs_custom_tdf.py) |

## What's Inside `LXFS`
1. `/etc/opendrobo-release` — Variant & safety flags (`OPENDROBO_PMU_TOUCHED=0`, `OPENDROBO_LXKI_STOCK=1`, `OPENDROBO_VXIM_STOCK=1`)
2. `/etc/hosts` — Zero Phone-Home sinkhole for defunct `drobo.com` / `datarobotics.com` / `droboports.com` endpoints
3. `/etc/init.d/rcS` — Starts built-in `/etc/init.d/enable_dropbear &` at boot for persistent **Dropbear `v0.52` RSA SSH** (stock password: `root`; connect with `ssh -o KexAlgorithms=+diffie-hellman-group1-sha1 -o HostKeyAlgorithms=+ssh-rsa -o PubkeyAcceptedAlgorithms=+ssh-rsa -o MACs=+hmac-sha1 root@<B800FS_IP>`)
4. `/usr/bin/opendrobo-status` — Zero-dependency POSIX `#!/bin/sh` status helper (`uname`, `uptime`, `/proc/mtd`, active daemons)

## Verify Locally & Test in QEMU `9.2.0` Before Flashing
```bash
python tools/build_b800fs_custom_tdf.py --verify devices/drobo-b800fs/custom-firmware/B800FS-ODP-CF-SSH+HARDENED/B800FS-ODP-CF-SSH+HARDENED.tdf
python emulation/qemu/run_tier4_qemu.py b800fs --os vxworks --tdf devices/drobo-b800fs/custom-firmware/B800FS-ODP-CF-SSH+HARDENED/B800FS-ODP-CF-SSH+HARDENED.tdf
python emulation/qemu/run_tier4_qemu.py b800fs --os linux   --tdf devices/drobo-b800fs/custom-firmware/B800FS-ODP-CF-SSH+HARDENED/B800FS-ODP-CF-SSH+HARDENED.tdf
```
