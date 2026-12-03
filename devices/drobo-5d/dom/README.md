# Drobo 5D Internal eUSB Disk-on-Module (`/bd0`) — Verified Specification & Hibernation Proof

The Drobo 5D ("Bumblebee") boots its monolithic **VxWorks 6.8 + ROMFS `runesa.vxe`** firmware from a removable, **unencrypted FAT16** Apacer internal USB 2.0 Disk-on-Module (DOM) mounted on mainboard header `J4` (see [**`teardown-guide.md`**](../teardown-guide.md#step-15--remove--back-up-the-internal-apacer-eusb-dom-zero-encryption)).

> [!TIP]
> **Why Backing Up Your 5D DOM First Is Golden:** Because the DOM is standard unencrypted FAT16 on a removable 2.0 mm-pitch USB 2.0 header, keeping a raw `.img` backup (`982 MiB`) lets you recover a bricked 5D firmware flash in minutes — and safely unlocks **Drobo 5D Custom `.tdf` Firmware** development!

---

## 1. Physical Hardware & Partition Geometry (Verified on Live `4.2.3` Unit)

| Property | Verified Value |
|---|---|
| **Module Label** | **Apacer `AP-UM001GR31CG-2MSNRT`** (`P/N: 8D.U9923.1A12C`) |
| **USB VID:PID** | **`1005:b155`** (standard USB Mass Storage — zero encryption!) |
| **Connector** | 2.0 mm-pitch 10-pin (`2×5`) internal USB 2.0 motherboard header (`J4`) |
| **Raw Image Size** | **`1,029,701,632` bytes (`982.00 MiB`)** |
| **Partition Table** | Standard MBR (`0x55AA`) — Partition 0: bootable (`0x80`), **FAT16 (`type 0x06`)**, `start_lba = 8064`, `2,003,072` sectors (`978.06 MiB`) |
| **VxWorks Mount Path** | **`/bd0`** |

---

## 2. Complete Live File Inventory (`FW 4.2.3`, Unit `DRB163401701003`)

| File on `/bd0` | Size (Bytes) | Role & Verified Contents |
|---|---:|---|
| **`vxWorks`** | `20,187,920` | Active monolithic VxWorks 6.8 + ROMFS `runesa.vxe` image (**exact SHA-256 `5a2dd1200f53adaf...`**, byte-for-byte identical to `vxWorks_prev` and official `4.2.3` `VXIM`!). |
| **`vxWorks_prev`** | `20,187,920` | Automatic A/B rollback copy of `vxWorks` (same SHA-256 after clean update). |
| **`hdr`** / **`hdr_prev`** | `556` each | Active & rollback **`TDIH v5`** firmware headers (`model = "5D/Mini"`, `Data Robotics Firmware`, `imageKey = 0x18812005`). |
| **`hibHdr`** | `512` | 4-region battery-backed DRAM hibernation table pointing to **`/bd0/J2`**, **`/bd0/J1`**, **`/bd0/J1TAGS`**, and **`/bd0/AMIT`** (identical layout to Drobo 5N!). |
| **`hibLog`** | `0` | Hibernation status log (truncated/cleared after clean replay). |
| **`bootCount`** | `4` | Little-Endian `u32` boot counter (`0x13000000` → **`19`** boots since factory/reset). |
| **`amitLog`** | `19` | Rolling 1-byte-per-boot battery/AMIT history (`o...o.ooooooooooo.o` — exact `19`-byte match to `bootCount`!). |
| **`RebootReason`** | `48` | ASCII timestamp + last clean shutdown/reboot reason (`20261203 20:53 System shutdown request completed`). |
| **`eventLog`** / **`userEventLog`** | `1,024,004` each | `4`-byte ring index + `8,000 × 128 B` system & user event log ring buffers (same format as 5N!). |
| **`NoCrashMsg`** | `224` | Factory placeholder banner (`Log Generated: MON AUG 29 13:16:08 2016`). |
| **`Crashlogs/crashlog-*`** | `48 KB – 1.54 MB` | Full VxWorks console & ISR/hibernation logs written on panics or AC-loss hibernation (`crashlog-20160828-2207`, `20160828-2230`, `20260420-1844`, `20261202-2132`). |

### Key Differences vs. Drobo 5N Internal DOM (`devices/drobo-5n/dom/`)

- **Single-OS Simplicity:** Unlike the Drobo 5N DOM (which stores `vxWorks`, `runesa.vxe`, `LxImage`, `UBSW.bin`, `ENVY.bin`, plus `_prev` pairs), the **Drobo 5D DOM only stores `vxWorks` + `vxWorks_prev` and `hdr` + `hdr_prev`** — there is **no Linux kernel (`LxImage`)** and **no separate `runesa.vxe` file** (it is embedded inside `vxWorks` ROMFS at `0x00303278`)!
- **Shared Core Infrastructure:** The physical Apacer `982 MiB` FAT16 DOM, `hibHdr` 4-region hibernation table, `bootCount`, `amitLog`, `RebootReason`, and `1,024,004 B` `eventLog`/`userEventLog` ring buffers are **100% identical in binary format** between Drobo 5D and Drobo 5N!

---

## 3. Live Forensic Proof: How Drobo's 18650 Battery Saves Your Data on AC Power Loss!

Captured directly from **`Crashlogs/crashlog-20261202-2132`** during our live 5-bay mid-copy AC power-cut test (where the 5D's 14-year-old internal 18650 cell kept the chassis running with all 10 blue LEDs ON and all 5 bay LEDs RED):

```text
[tHibernate] 2026-12-02 21:31:47: AClossHib: TRUE, Flag: 0x01, bringDownReason: 0, hibHdr.clean: FALSE
[tHibernate] 2026-12-02 21:31:48: USB: LUN 0 successful LOGOUT
[tHibernate] 2026-12-02 21:31:48: Bringing down RTP...
[tHibernate] 2026-12-02 21:31:48: Hibernation has stopped RTP
[tHibernate] 2026-12-02 21:31:48: bspScuttle: Disabling power to drives
[tHibernate] 2026-12-02 21:31:48: bspScuttle: POWER_MNG_CTRL_REG changed from 0xF7FFF239 to 0x81040000
[tHibernate] 2026-12-02 21:31:48: bspScuttle: Spawned tWFI1 on CPU 1
[tHibernate] 2026-12-02 21:31:48: PMU Shutdown Timer: 59.47 seconds (3568 sysTicks) Remaining
[tHibernate] 2026-12-02 21:31:48: HIB: hibernate header is marked DIRTY
[tHibernate] 2026-12-02 21:31:50: Copy to eUSB - Done (CPU temp: 60; battery:  4.214V)
[tHibernate] 2026-12-02 21:32:32: Copy to eUSB - Done (CPU temp: 62; battery:  3.938V)
[tHibernate] 2026-12-02 21:32:32: Copy to eUSB - Done (CPU temp: 62; battery:  3.929V)
[tHibernate] 2026-12-02 21:32:34: Copy to eUSB - Done (CPU temp: 62; battery:  3.929V)
[tHibernate] 2026-12-02 21:32:34: Hibernation Record Update Completes...
```

**What this proves for BeyondRAID engineering:**
1. Drobo does **NOT** try to keep 5 spinning hard drives alive on a tiny single 18650 cell! Within **1 second** of AC loss, `bspScuttle` **cuts 12V/5V power to all 5 HDDs**, halts CPU 1 (`wfiTask`), and parks `runesa.vxe`.
2. Using the **TI `MSP430F2252` PMU's 60-second shutdown timer**, Core 0 copies all 4 uncommitted DRAM write-cache/journal regions (`J2`, `J1`, `J1TAGS`, `AMIT`) straight onto the internal **Apacer eUSB DOM (`/bd0`)** in **46 seconds** (`4.214 V → 3.929 V` under load!).
3. On the next AC power-on, VxWorks reads `/bd0/hibHdr`, replays the hibernated DRAM journals cleanly onto the HDDs, clears `hibHdr`, and resumes with **zero BeyondRAID metadata corruption**!
4. **Why a dead battery breaks this:** If the 18650 cell drops out mid-copy (or isn't present), `tHibernate` cannot complete the 46-second eUSB dump — leaving uncommitted writes lost and forcing an unclean `J1` (`0x4A315201`) journal state on the next boot!
