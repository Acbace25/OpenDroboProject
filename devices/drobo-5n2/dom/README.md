# Drobo 5N2 ("Baymax") — Internal eUSB Disk-on-Module (DOM) Layout & Reference

The **Drobo 5N2** uses an internal **2.0 mm-pitch removable Apacer eUSB Disk-on-Module (DOM)** (`~982 MiB` FAT16, mounted inside VxWorks as `/bd0/`) — electrically and physically identical to the Drobo 5N and Drobo 5D eUSB DOM, except that its Linux rootfs partition (`LxFs` / `LXFS`) is **60 MiB** (double the 5N's 30 MiB!).

---

## 1. Byte-Verified File Inventory (Real Drobo 5N2 Stock `4.2.2` DOM Dump)

Inspected strictly read-only from our archived stock Drobo 5N2 eUSB DOM (`bootCount = 54`):

| DOM File (`/bd0/...`) | Observed Size | Purpose |
|---|---:|---|
| `hdr` / `hdr_prev` | `556 B` | Active & fallback `TDIH v5` headers for `vxWorks` (`model="5N2"`) |
| `vxWorks` / `vxWorks_prev` | `7,700,187 B` | Active & fallback VxWorks 6.8 ARMv7 kernel (`VXI2`, includes embedded `MSP430F2252` PMU `v122` S-Records) |
| `rtphdr` / `rtphdr_prev` | `556 B` | Active & fallback `TDIH v5` headers for `runesa.vxe` |
| `runesa.vxe` / `runesa_prev.vxe` | `11,262,284 B` | Active & fallback VxWorks RTP BeyondRAID + management engine (`RTPI`) |
| `LxHdr` / `LxHdr_prev` | `556 B` | Active & fallback `TDIH v5` headers for `LxImage` (`Linux 3.2.96-3`) |
| `LxImage` / `LxImage_prev` | `3,188,312 B` | Active & fallback Linux ARMv7 `uImage` (`LXKI`) |
| `bootCount` | `4 B` | Little-endian `uint32` lifetime boot counter (observed: `54`) |
| `amitLog` | `54 B` | 1-byte-per-boot history trail (`o` = normal boot, `.` = clean standby/poweroff, `=` = crash-reboot, `_` = PMU/AC event) |
| `FlashConfigData` | `18 B` | Persistent ASCII chassis preferences (e.g. `leddimminglevel 7\n`) |
| `hibHdr` / `hibLog` | `512 B` / `224 B` | Dual-journal hibernation header (`ver=2`, `/bd0/J2`) & journal recovery diagnostics (`HIB: ERROR: J2 is DIRTY but not COMPLETE. Wiping J2`) |
| `eventLog` / `userEventLog` | `1,024,004 B` | Circular binary system & user event rings (`1 MiB + 4 B` write pointer) |
| `RebootReason` / `NoCrashMsg` | `256 B` / `224 B` | Last reboot cause banner & default clean-boot marker |
| `Crashlogs/` | `10` files (`168 KiB`–`1.5 MiB`) | Timestamped VxWorks task/stack/log captures (`crashlog-YYYYMMDD-HHMM`) |

---

## 2. How to Back Up or Restore a Drobo 5N2 eUSB DOM Safely

1. Power off and unplug AC + the internal 18650 battery pack.
2. Gently pull the Apacer eUSB DOM straight off its 2.0 mm-pitch 9-pin motherboard header.
3. Attach to a PC using a standard **2.0 mm-pitch 9-pin-to-USB-A adapter** (verify `+5 V / D- / D+ / GND` pin orientation before plugging in!).
4. Take a full raw image backup **first** (`dd if=/dev/sdX of=5n2_dom_backup.img bs=1M status=progress` on Linux/macOS, or Win32DiskImager / `dd` on Windows).
5. **CRITICAL:** If your 5N2 is stuck with **full-speed fan + dark front LEDs**, restoring the DOM alone will **NOT** revive it — the brick lives in `U30` (`MSP430F2252` `0xF32C = 0x0000`). Reflash `U30` first using [**`../hardware-recovery/README.md`**](../hardware-recovery/README.md), then install [**`5N2-ODP-CF-IMMORTAL_PMU`**](../custom-firmware/README.md)!

---

## Related Guides
- [**Drobo 5N2 Hub (`../README.md`)**](../README.md) · [**How Drobo 5N2 Works (`../how-it-works.md`)**](../how-it-works.md)
- [**Drobo 5N2 Hardware Recovery (`../hardware-recovery/README.md`)**](../hardware-recovery/README.md)
- [**Drobo BeyondRAID Journals, `AMIT` & Hibernation (`../../../docs/beyondraid/journals-and-hibernation.md`)**](../../../docs/beyondraid/journals-and-hibernation.md)
