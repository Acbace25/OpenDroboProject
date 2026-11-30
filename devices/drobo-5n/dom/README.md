# Drobo 5N Internal USB Disk-on-Module (`devices/drobo-5n/dom/`)

The Drobo 5N boots its dual-OS software stack from an **internal ~981 MB Apacer USB 2.0 Disk-on-Module (`1005:b155`)** plugged into a 2.0 mm-pitch header on the mainboard (mounted inside VxWorks as **`/bd0`**).

> **Do Not Confuse With the Underside Cache SSD:** This internal USB Disk-on-Module holds the Drobo 5N's operating systems (`vxWorks`, `runesa.vxe`, `LxImage`), bootloader backup (`UBSW.bin`), headers, logs, and power-loss hibernation buffers. It is **not** part of any BeyondRAID user disk pack.

---

## 1. Partition & Image Layout (`live-files/`)

Extracted directly from our working test Drobo 5N (Serial `DRB134201A01182`, Firmware `4.2.1-8.123.114095`):

- **Raw Image:** Standard MBR + single **FAT16** partition starting at LBA `8064` (`internal-drive-dump.img`, `980.00 MiB`, SHA-256 prefix `BDCFB7764AEDA4BE` — kept outside Git due to GitHub's 100 MB file limit; **every individual file** from inside that FAT16 filesystem is archived here in `live-files/`!).

---

## 2. Complete Byte-Verified File Reference

Every binary and state file on `/bd0` has been reverse-engineered and verified against unstripped Drobo 5N `4.2.1` [`vxWorks`](../firmware/4.2.1/README.md) (`27,921` symbols):

### A. A/B OS Binaries & Bootloader (`TDIH` 556-Byte Headers)

| File(s) | Size | Format & Role |
|---|---:|---|
| `vxWorks` / `vxWorks_prev` | ~7.7 MB | Active / rollback **VxWorks 6.8 ARM32 kernel** (CPU 0, unstripped ELF with DWARF `.debug_info`). |
| `hdr` / `hdr_prev` | `556 B` | `TDIH` header (`0x22C` B, CRC-32 + `imageKey = 0x18812005` signature; see [`firmware/containers.md`](../firmware/containers.md)) describing `vxWorks`. |
| `runesa.vxe` / `runesa_prev.vxe` | ~11.2 MB | Active / rollback **BeyondRAID Real-Time Process** (CPU 0, unstripped ELF with `10,573` C++ symbols). |
| `rtphdr` / `rtphdr_prev` | `556 B` | `TDIH` header describing `runesa.vxe`. |
| `LxImage` / `LxImage_prev` | ~3.2 MB | Active / rollback **Linux 3.2.96 `uImage`** (CPUs 1–3, Samba/AFP/DroboApps). |
| `LxHdr` / `LxHdr_prev` | `556 B` | `TDIH` header describing `LxImage`. |
| `UBSW.bin` + `UBSW.hdr` | `801,356 B` + `556 B` | Marvell `kwbimage v1` U-Boot bootloader backup + its `TDIH` header (`build_tag = 0x003e23dd`). |
| `ENVY.bin` *(optional)* | variable | Headless U-Boot environment patch file processed on boot by stock U-Boot (see [`serial-and-uboot.md`](../serial-and-uboot.md)). |

### B. Undocumented Binary State & Telemetry Files (100% Decoded!)

| File | Size | Exact Binary Format & `vxWorks` Handlers |
|---|---:|---|
| **`bootCount`** | `4 B` | Little-Endian `uint32` cumulative boot counter (live dump: `0x0000007C` = **`124` boots**). Incremented every boot by `doBootCount` (`0x0107f354`); cleared by `flClearBootCount` (`0x01289a88`). |
| **`RebootReason`** | `256 B` | Null-padded ASCII string (`YYYYMMDD HH:MM <reason>`, e.g. `"20261111 15:31 System shutdown request completed"`). Copied between VxWorks Persistent Memory region `"RBRES"` and `/bd0/RebootReason` by `saveRebootReason` (`0x01081550`) & `restoreRebootReason` (`0x0108169c`). |
| **`NoCrashMsg`** | `224 B` | Static ASCII template written when no crash dump has occurred yet (`"---- CRASH LOG FLASH FILE START ----\n(Inital crash log file. No crash recorded.)..."`). |
| **`amitLog`** | `1 B / boot` (max `4,000 B`) | **AMIT (Automatic Memory Integrity Test) rolling per-boot ASCII log** — **1 character per boot** (live dump = **`124` bytes**, matching `bootCount = 124`!). Tracks whether battery-backed DDR3 self-refresh preserved DRAM across power loss (see exact legend below). Managed by `amitHistoryRead` (`0x010a9258`), `amitHistoryWrite` (`0x010a93b0`), `amitHistoryDisplay` (`0x010a96bc`). |
| **`hibHdr`** | `512 B` | **4-Region Binary RAM-Hibernation Descriptor Table** written on AC power loss while running on the internal Li-ion battery (`hibHdrInitialize` `0x0107f998`, `hibHdrWrite` `0x01080b64`, `bspHibernateRecordUpdate` `0x01080ed8`). See full byte layout below! |
| **`hibLog`** | variable | Text trace of hibernation / battery stash events. |
| **`eventLog`** | `1,024,004 B` | **Internal DOM mirror of BeyondRAID Zone 0 `EventLog`:** `4-byte LE uint32` write-index header (`0x1864` = `6,244`) followed by **`8,000 × 128-byte` circular records** (`8,000 × 128 + 4 = 1,024,004 B` exact). Each record: `[u32 unix_ts, u32 msg_id, char[120] text]`. Contains unit history back to **Dec 25, 2013** (firmware `3.1.0`)! |
| **`userEventLog`** | `1,024,004 B` | **Internal DOM mirror of Zone 0 `UELog` (User Event Log):** identical `4-byte LE uint32` index (`0x07CB` = `1,995`) + **`8,000 × 128-byte`** circular ring buffer. |
| **`Crashlogs/`** | 15 files | Historical VxWorks / `runesa.vxe` crash dumps & encrypted diagnostic snapshots (2021–2026). |

---

## 3. Exact `hibHdr` (`512 B`) Binary Structure & DRAM Hibernation Map

When AC power fails, the internal Li-ion battery keeps the 5N alive long enough for `bspHibernateRecordUpdate` (`0x01080ed8`) to stream up to **`225 MiB`** of in-flight BeyondRAID write-journal RAM in `256 KiB` (`0x40000`) chunks onto the FAT16 DOM (`/bd0/J1`, `/bd0/J2`, `/bd0/J1TAGS`, `/bd0/AMIT`) and save `/bd0/hibHdr` with per-region CRC-32s. On the next clean boot, `hibCopyBack` restores any dirty regions and `hibFilesCleanUp` removes the large temporary dump files, leaving the 512-byte `hibHdr` descriptor behind.

- **Header (`0x000..0x00B`, `12 B`):**
  - `+0x00`: `uint32 version` (`2`)
  - `+0x04`: `uint32 flags` (`1` = populated/valid, `0` = cleared)
  - `+0x08`: `uint32 num_regions` (`4`)
- **4 Region Descriptors × `52 bytes` (`0x34 B`) each (`0x00C..0x0DB`; `0x0DC..0x1FF` zero-padded):**
  - `+0x00` (`10 B`): `char name[10]` (null-terminated)
  - `+0x0A` (`22 B`): `char path[22]` (DOM file path, e.g. `"/bd0/J1"`)
  - `+0x20` (`4 B` LE): `uint32 dram_addr` (VxWorks virtual/physical RAM base)
  - `+0x24` (`4 B` LE): `uint32 size` (bytes)
  - `+0x28` (`4 B` LE): `uint32 dirty` (`1` = needs stash on AC loss, `0` = clean)
  - `+0x2C` (`4 B` LE): `uint32 saved_or_ro` (`0` = not stashed / writable)
  - `+0x30` (`4 B` LE): `uint32 crc32` (last stashed region CRC-32)

### Verified Live `hibHdr` Regions (Test Drobo 5N `4.2.1`)

| # | Name | DOM Dump Path | DRAM Base | Size | Role |
|---:|---|---|---:|---:|---|
| 0 | `J2` | `/bd0/J2` | `0xD0100000` | `10 MiB` (`0x00A00000`) | BeyondRAID secondary journal buffer |
| 1 | `J1` | `/bd0/J1` | `0xB6000000` | **`206 MiB`** (`0x0CE00000`) | BeyondRAID primary write-back journal cache in DDR3 RAM |
| 2 | `J1TAGS` | `/bd0/J1TAGS` | `0xF410A000` | `1 MiB` (`0x00100000`) | `J1` journal block metadata tags |
| 3 | `AMIT` | `/bd0/AMIT` | `0xFE700000` | `8 MiB` (`0x00800000`) | DRAM self-refresh memory integrity test pattern |

---

## 4. Exact `amitLog` Character Legend (`amitHistoryDisplay` @ `0x010a96bc`)

Every single character in `/bd0/amitLog` records one boot's battery-backed DRAM preservation result (up to 4,000 boots, newest at the end):

| Char | VxWorks Label | Meaning |
|---|---|---|
| `.` | `AllPass` | Good AMIT headers and test pattern (internal battery preserved DDR3 across reboot/outage) |
| `o` | `DRAM-Invalid` | PMU reports DRAM was **not** preserved (normal cold power-on after full shutdown or dead battery) |
| `_` | `NoHdr` | Both AMIT headers invalid (initial boot / cleared AMIT region) |
| `=` | `EqualBadHdr` | Both headers match but are invalid |
| `@` | `InequalGoodHdr` | Both headers valid but mismatched |
| `*` | `CorruptHdr` | One header invalid, the other good |
| `0`–`9` | `BitFade` | Valid header, pattern had bit-fade errors (count) |
| `X` | `CorruptPattern` | Valid header, pattern had many errors |

---

## 5. Undocumented Runtime Config Override: `/bd0/FlashConfigData`

Discovered on a live Drobo 5N2 DOM (`leddimminglevel 7`) and **byte-verified inside Drobo 5N (`4.2.1`), Drobo 5N2 (`4.3.1`), AND Drobo 5D (`4.2.3`) `runesa.vxe`** (`39` references; VxWorks shell command `flash [dump | set | get | list] <name> <val>`):

Drobo's stock `runesa.vxe` reads plain-text `key value` lines from **`/bd0/FlashConfigData`** on the FAT16 internal eUSB DOM at startup — enabling powerful **zero-firmware-patch** data-recovery and debugging overrides:

| Key | Value | Effect (Verified in `runesa.vxe`) |
|---|---|---|
| **`readonly`** | `0` or `1` | **Prevents ALL writes to the disk pack** (hardware-enforced read-only recovery mode!) |
| **`hreadonly`** | `0` or `1` | Discards all host writes |
| **`noscavenging`** | `0` or `1` | Disables `ClusterScavenger` free-space garbage collection |
| **`nobgthreads`** | `0` or `1` | Suspends all background threads (`ClusterScavenger`, `DiskScrubber`, `LayoutManager` relayouts) at startup |
| **`encryptdiag`** | `0` or `1` | Toggles diagnostic encryption (`0` = **plaintext diagnostics!**) |
| **`allowhostcommand`** | `0` or `1` | Allows host debug commands over USB |
| **`leddimminglevel`** | `1` – `200` | Sets front-panel LED brightness directly |
| **`maxlunsize`** | integer (TiB) | Overrides maximum exported thin-provisioned LUN size |

*(Additional supported flags in `runesa.vxe`: `displayelm`, `nohost`, `esxcert`, `demomode`, `scalefactor`, `regionscalefactor`, `cleardisk`, `disabledrive0..3`, `netclearconfig`, `activationmode`, `ddrmode`, `ignoreresetbutton`, `netconfigusedefault`, `netconfigipaddr0/1`, `netconfigsubnet0/1`, `netconfiggateway0/1`, `netconfigmtu0/1`.)*

---

## 6. Drobo 5N2 ("Baymax 1.0") Internal eUSB DOM Deltas vs. 5N

Comparing a complete live **Drobo 5N2** internal eUSB DOM (`984.00 MiB`, FAT16 at LBA `8064`, FW `4.3.1-13.48.117497`) against our Drobo 5N (`980.00 MiB`, FW `4.2.1`):

- **Hardware Codename & Clock Speed (`Crashlogs/` boot banner):** **`Baymax 1.0`** (`DRDS5A`), Marvell **`MV88F7846 Rev 2`** clocked at **`1600 MHz`** (`L2Clk = 800 MHz`, `sysClk = 800 MHz`, `tClk = 250 MHz`) — 33% faster CPU/L2 than Drobo 5N (`1200 / 600 MHz`), with `BRIDGING_SUPPORT = Enabled` for dual GbE.
- **2× Larger Linux Rootfs (`LXFS`):** `TDIH` header (`model = "5N2"`, `build_tag = 0x0030CAF9`, `imageKey = 0x18812005`) allocates **`60 MiB` (`62,914,560 B`)** for `LXFS` (vs. `30 MiB` on 5N), while still running `Linux-3.2.96-3` (`LxImage` load/entry `0x20008000`).
- **Identical Hibernation Layout (`hibHdr`):** Same v2 4-region DRAM table (`J2` 10 MiB @ `0xD0100000`, `J1` 206 MiB @ `0xB6000000`, `J1TAGS` 1 MiB @ `0xF410A000`, `AMIT` 8 MiB @ `0xFE700000`), same `60 Hz` VxWorks sysTick (`PMU Shutdown Timer`), and same `1,024,004 B` circular `eventLog` / `userEventLog` format.
- **Disk-Pack Metadata Progression:** Early 5N2 `4.0.2` packs used `DIS v19` layout **`2/16`**, upgraded to **`2/19`** on `4.3.1` (still accepting 5N `2/18` upward migrations).
