# Drobo 5N Firmware Containers & Binary Inventory

Verified byte-level specification of Drobo 5N `.tdf` update packages and internal eUSB SSD firmware binaries.

---

## 1. `.tdf` Container & `*hdr` Header Format (`TDIH` — 556 Bytes)

Every Drobo 5N `.tdf` firmware package — as well as the standalone header files on the internal eUSB SSD (`hdr`, `hdr_prev`, `LxHdr`, `LxHdr_prev`, `rtphdr`, `rtphdr_prev`, `UBSW.hdr`) — starts with an identical **556-byte (`0x0000022C`) Big-Endian `TDIH` ("Target Drobo Image Header")** structure.

### Verified Header Fields (`release.Drobo5N.4-2-1.tdf` & `hdr`)

| Offset | Size | Value (4.2.1) | Meaning |
|---:|---:|---|---|
| `0x000` | 4 B | `00 00 02 2c` | Header length = **556 bytes** (`0x22C`, Big-Endian `uint32`) |
| `0x004` | 4 B | `00 00 00 05` | Header format version = `5` |
| `0x008` | 4 B | `54 44 49 48` | ASCII Magic **`"TDIH"`** |
| `0x00C` | 4 B | `00 7b bd af` | Firmware build tag (repeated in every 24-byte segment entry at `+0x10`) |
| `0x010` | 16 B | `"5N\0..."` | Target model identifier |
| `0x02C` | 4 B | `03 31 b3 d9` | Total payload size in bytes (`file_size - 0x22C`, Big-Endian `uint32`) |
| `0x030` | 4 B | `a7 f8 f4 16` | Total payload IEEE CRC-32 (`zlib.crc32(raw[0x22C:])`) |
| `0x034` | ~32 B | `"Data Robotics Firmware\0..."` | Firmware vendor/type string |
| `0x134` | 4 B | `07 a2 32 89` | **Header IEEE CRC-32** = `zlib.crc32(hdr[:0x22C] with [0x134:0x138] zeroed)` *(verified 5/5 releases in `flashCheckHeader` @ `0x01289bfc`)* |
| `0x138` | 4 B | `bc 33 da 65` | **Header "Signature"** = `0x18812005 ^ payload_crc ^ payload_size ^ build_tag` *(verified 5/5 releases in `flashCheckSignature` @ `0x01289dfc`; `imageKey = 0x18812005` @ `0x013b1e24` — **NO RSA/ECDSA cryptographic signature!**)* |
| `0x168` | 4 B | `00 00 00 04` | **Segment count = `4`** (Big-Endian `uint32`) |
| `0x16C` | 4 × 24 B | *(Segment Table)* | 4 segment descriptors (24 B each: `tag[4]`, `rel_offset`, `size`, `flags=0`, `build_tag`, **standard IEEE `crc32`**; payload starts at `0x22C`) |

### Verified 4-Segment Table (`release.Drobo5N.4-2-1.tdf`, payload base = `0x22C`, All 4 IEEE CRC-32 Verified)

| # | Table Offset | Tag | Payload Offset | Exact Size (Bytes) | Verified IEEE CRC-32 | Extracted Binary |
|---:|---:|---|---:|---:|---|---|
| 0 | `0x16C` | **`VXI2`** *(3.1.1 uses `VXIM` + `UBSW`)* | `0x00000000` (`0x22C` in `.tdf`) | `0x007570F9` (**7,696,633**) | `0xECF43AE6` | `vxWorks` (ARM32 ELF32 LE kernel) |
| 1 | `0x184` | **`RTPI`** | `0x007570F9` (`0x757325` in `.tdf`) | `0x00AB7050` (**11,235,408**) | `0x1FA5E901` | `runesa.vxe` (ARM32 ELF32 LE BeyondRAID RTP) |
| 2 | `0x19C` | **`LXKI`** | `0x0120E149` (`0x120E375` in `.tdf`) | `0x0030D290` (**3,199,632**) | `0xD1AD3771` | `LxImage` (U-Boot `uImage`, Linux `3.2.96-3`) |
| 3 | `0x1B4` | **`LXFS`** | `0x0151B3D9` (`0x151B605` in `.tdf`) | `0x01E00000` (**31,457,280**) | `0x4EEF3221` | Linux JFFS2 rootfs (30 MiB — contains BusyBox, `nasd`, scripts) |

*Sum check:* `556 + 7,696,633 + 11,235,408 + 3,199,632 + 31,457,280 = 53,589,509 bytes` — **matches `release.Drobo5N.4-2-1.tdf` down to the exact byte!**

*(Note: `hdr`, `LxHdr`, and `rtphdr` on the internal eUSB SSD are identical 556-byte copies of the `.tdf` `TDIH` header. `UBSW.hdr` is a separate 556-byte `TDIH` header describing `UBSW.bin`.)*

---

## 2. Internal eUSB SSD Binaries (Byte-Verified)

### `vxWorks` (7,696,633 B on 5N 4.2.1; 7,700,187 B on 5N2)
- **Format:** Standard 32-bit Little-Endian ARM ELF (`7f 45 4c 46 01 01 01 61`, `e_machine = 0x28` ARM, OSABI `0x61`, `e_entry = 0x01000000`).
- **Sections (23 total — COMPLETELY UNSTRIPPED WITH DWARF DEBUG INFO):**
  - `.text`: `addr 0x01000000`, `size 3,778,696 B`
  - `.data`: `addr 0x0139AC80`, `size 1,365,360 B`
  - `.bss`: `addr 0x014E8200`, `size 1,415,472 B`
  - **`.debug_info`**: **1,291,672 B** (full C/C++ struct layouts, member offsets, types!)
  - **`.debug_line`**: **158,362 B** (original source paths & line numbers, e.g., `Alcatraz/journal/writejournal/WriteBuffer.c`, `TDFeatureLib/`)
  - **`.debug_pubnames`** (60,799 B), **`.debug_frame`** (133,924 B), **`.debug_loc`** (102,732 B), **`.debug_abbrev`** (31,663 B)
  - **`.symtab`**: **447,056 B (~27,941 symbols)** + **`.strtab`**: **308,505 B**

### `runesa.vxe` (11,235,408 B on 5N 4.2.1; 11,262,284 B on 5N2)
- **Format:** Standard 32-bit Little-Endian ARM ELF VxWorks RTP (`e_machine = 0x28`, OSABI `0x61`, `e_entry = 0x000002B4`).
- **Role:** **"Run ESA" (Embedded Storage Appliance) — the actual BeyondRAID engine.** Confirmed to contain `ZMDT`, `ZoneTable`, `DumpPoolInfo`, and all 55 BeyondRAID storage modules.
- **Sections (26 total — COMPLETELY UNSTRIPPED WITH FULL SYMBOL TABLE & RELOCATIONS):**
  - `.text`: `addr 0x00000080`, `size 5,917,360 B` (`5,929,180 B` on 5N2)
  - `.rela.text`: **2,955,924 B** (exact relocation table!)
  - `.rodata`: `addr 0x005A4B40`, `size 646,056 B` (+ `.rela.rodata` `117,024 B`)
  - **`.symtab`**: **169,376 B (10,586 named C++ symbols)** (`169,856 B` on 5N2)
  - **`.strtab`**: **493,930 B** of mangled C++ class & method names (`495,793 B` on 5N2)

### `LxImage` (3,199,632 B on 5N 4.2.1; 3,188,312 B on 5N2)
- **Format:** Standard U-Boot `uImage` (`27 05 19 56`), ARM Linux Kernel, gzip/zImage payload `0x0030D250` (3,199,568 B) + 64-byte uImage header = exact file size.
- **Image Name:** `"Linux-3.2.96-3"`, load & entry address `0x20008000`.

### `UBSW.bin` (801,356 B, present in [`../dom/live-files/`](../dom/README.md))
- **Format:** Marvell Armada XP **`kwbimage v1`** (`5a 00 00 00 6c 3e 0b 00 ...`, boot ID `0x5A`, load/exec `0x00600000`, image size `0x000B3E6C`).
- **Role:** **U-Boot Software (`shockwave-uboot-2.18`)**, including ARM Thumb-2 DDR3 training binary extension at `0x300`.

---

## 3. Available Firmware Release Inventory

| Version | Build | File Size (B) | SHA-256 (Prefix) | Location | Notes |
|---|---|---:|---|---|---|
| **3.1.1** | — | 50,099,923 | `92D20CF26D8A0940` | [`3.1.1/release.Drobo5N.3-1-1.tdf`](3.1.1/README.md) | Early 5N release (`VXI2` uses `VXIM` + `UBSW`) |
| **4.1.2** | — | 53,367,689 | `7B7EE2D5970C1001` | [`4.1.2/release.Drobo5N.4-1-2.tdf`](4.1.2/README.md) | SMBv1 still default; spin-down fixes |
| **4.2.1** | `8.123.114095` | 53,589,509 | `38C283A47A41E275` *(matches official release notes!)* | [`4.2.1/release.Drobo5N.4-2-1.tdf`](4.2.1/README.md) | Recommended stable release (Apr 2020); matches live 5N DOM binaries & primary RE baseline |
| **4.3.0** | — | 53,607,723 | `288857B27AA565FC` | [`4.3.0/release.Drobo5N.4-3-0.tdf`](4.3.0/README.md) | Samba 4.10.6, Time Machine over SMB, CVE-2021-44142 |
| **4.3.1** | `8.126.117497` | 53,607,723 | `8866889454FF0097` | [`4.3.1/release.Drobo5N.4-3-1.tdf`](4.3.1/README.md) | May 2022 AFP mount fix *(later pulled by Drobo in favor of 4.2.1; exact same byte size as 4.3.0 — ideal minimal diff target!)* |

---

## 4. Open Research Items (Phase 2 & Phase 5)

- [x] Confirm exact CRC32 polynomial and byte ranges for `TDIH` header CRC (`0x134`), payload CRC (`0x030`), and "signature" (`0x138`) — **PROVEN 5/5 on 5N** (`flashCheckHeader` @ `0x01289bfc`, `flashCheckSignature` @ `0x01289dfc`, `imageKey = 0x18812005` @ `0x013b1e24`; **no cryptographic signature exists** — see [`../custom-firmware-feasibility.md`](../custom-firmware-feasibility.md)). Also cross-model verified with exact `imageKey = 0x18812005` across **Drobo 5D/Mini (`3.2.2`–`4.2.3`)**, **Drobo 5D3 (`4.2.3`)**, **Drobo 5N2 (`4.3.1`)**, and **DroboPro (`1.2.3`)** (see [`devices/README.md`](../../README.md)).
- [x] Inspect `LXFS` (`rootfs.jffs2`) contents (Little-Endian JFFS2, `128 KiB` eraseblocks = `240 × 0x20000 = 30 MiB`, Samba `4.4.16` on `4.2.1` / `4.10.6` on `4.3.1`, built-in `dropbear` SSH commented out in `/etc/init.d/rcS`).
- [x] Build [`tools/tdf_pack.py`](../../../tools/tdf_pack.py) — **byte-for-byte SHA-256 round-trip verified** across all 5 Drobo 5N releases (`3.1.1`–`4.3.1`) plus Drobo 5D (`4.1.3` & `4.2.3`, guarding `UBSW`/`UBBB`/`UBWH` U-Boot segments behind `--allow-uboot`).
- [x] **Built & live-verified hardened custom `LXFS` firmwares** (in-place JFFS2 `EB #239` patching across both `5N 4.2.1` and `5N2 4.2.2`, zero phone-home hardening, UDP `4999` backdoor removal, optional persistent Dropbear SSH + `vxsh` + UPS watchdog, 60s Boot Cylon, and Immortal PMU `v124`!) — see [`../custom-firmware/README.md`](../custom-firmware/README.md).
