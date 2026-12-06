# OpenDroboProject — Complete Tools, Scripts & Passthrough CLI Wiki

This master reference documents **every single script, program, subcommand, flag, environment variable, and passthrough command** built in the OpenDroboProject repository. All Python utilities are **zero-dependency Python 3.10+ (standard library only)**.

---

## Quick Index of All Programs & Scripts

| Program / Script | Primary Role | Detailed Dedicated Guide |
|---|---|---|
| **`python -m beyondraid.recovery`** | Hardware-free read-only BeyondRAID inspector, degraded RAID reconstructor, native `ext4` & `NTFS` extractor, **and Desktop GUI (`gui`)** | [`docs/guides/recovery-cli-reference.md`](../docs/guides/recovery-cli-reference.md) |
| **`tools/dump_drobo_disks.py`** | Read-only parallel Windows raw disk dumper (any bay count + mSATA cache SSD, BeyondRAID LBA 0 `DIS` auto-detect & OS drive safety lock) | [`docs/guides/data-recovery.md`](../docs/guides/data-recovery.md) |
| **`tools/drobo5n-leds/drobo5n_leds.py`** | **Drobo 5N Front-Panel LED Light-Show Controller** (default `apeshit` 6-act show, 14 presets, terminal `--preview`, I²C/GPIO/PMU/`esa`/`TCP 5001` passthrough & 8-byte Lab-Mode `.tdf` builder) | [`tools/drobo5n-leds/README.md`](./drobo5n-leds/README.md) |
| **`tools/tdf_unpack.py`** | Inspect, IEEE CRC-32 verify, and unpack Drobo `.tdf` (`TDIH` 556-byte header) firmware containers | [Section 4 below](#4-toolstdf_unpackpy--drobo-tdf-firmware-inspector--unpacker) |
| **`tools/tdf_pack.py`** | Verify, repack, or patch Drobo `.tdf` firmware images with `imageKey = 0x18812005` + IEEE CRC-32s (with U-Boot safety lock) | [Section 5 below](#5-toolstdf_packpy--drobo-tdf-firmware-verifier-packer--patcher) |
| **`tools/dump_elf_symbols.py`** | Extract ELF32 section tables, demangled C++ hints & JSON symbol databases from unstripped ARM32 firmware (`runesa.vxe`, `vxWorks`) | [Section 6 below](#6-toolsdump_elf_symbolspy--arm32-elf-section--symbol-extractor) |
| **`tools/disasm_arm32.py`** | Zero-dependency ARM32 (A32) function/address disassembler with automatic symbol & string-literal annotations | [Section 7 below](#7-toolsdisasm_arm32py--arm32-firmware-disassembler) |
| **`tools/decrypt-drobo-diags/`** | Official Drobo Inc. Go diagnostic bundle & v2 crashlog decryptor (originally [jasonobroin/decryptDroboDiags](https://github.com/jasonobroin/decryptDroboDiags)) | [`tools/decrypt-drobo-diags/README.md`](./decrypt-drobo-diags/README.md) |
| **`beyondraid/tests/`** | Automated unit tests, synthetic 2–8 drive test-pack generator, live ground-truth pack verifier & `.tdf` round-trip test suite | [Section 9 below](#9-verification--test-suite-scripts) |
| **`dashboard/reference/tsak/drobo_vitals.py`** | Reference community LAN TCP `5000`/`5001` + UDP `5002` vitals reader for Drobo 5N | [`dashboard/reference/tsak/README.md`](../dashboard/reference/tsak/README.md) |

---

## 1. `python -m beyondraid.recovery` — BeyondRAID Read-Only Recovery CLI & Desktop GUI

> See [**`docs/guides/recovery-cli-reference.md`**](../docs/guides/recovery-cli-reference.md) for copy-paste 2-, 3-, 4-, 5-, and 8-drive recipes and degraded-array workflows.

### Common Options (All Subcommands Except `scan` and `gui`)
| Flag | Type / Default | Purpose |
|---|---|---|
| `--drop-ld <N>` | `int` (repeatable) | Simulate a failed Logical Disk ID without removing its `.img` path (pass twice for 2-disk DDR tests) |
| `--lun <N>` | `int` (`0`) | Virtual LUN index to open (multi-LUN DAS/SAN packs can have LUN `0`, `1`, …) |
| `--partition <N>` | `int` (`None` = auto) | GPT/MBR partition index (default automatically selects the first `ext4` or `NTFS` partition, skipping Windows MSR!) |
| `--force-zis-seq <SEQ>` | `int` *(optional)* | Force loading a CRC-valid `ZoneTabl` (`ZIS`) replica with this exact sequence number (mutually exclusive with `--backup-zonetable`) |
| `--backup-zonetable` | flag | Prefer an older/secondary `ZoneTabl` backup replica over the default first choice (mutually exclusive with `--force-zis-seq`) |
| `--rmmd-source <MODE>` | `auto` \| `primary` \| `backup` (`auto`) | Select `RMMD` copy: `auto` picks highest-sequence CRC-valid primary/backup (`RegionManager::ReadRMMD` @ `0x001b51f8`, 5N `4.2.1`); `primary`/`backup` forces one copy |
| `--ddrescue-map <LD=PATH>` | `LD=MAPFILE` (repeatable) | Attach a GNU `ddrescue` full-disk mapfile for Logical Disk `LD` so unreadable ranges reconstruct transparently via mirrors/parity |
| `--tolerate-read-errors` | flag | Zero-fill only genuinely unrecoverable 512 B data sectors (or 4 KiB clusters with unreadable CAT metadata) while keeping Zone 0 metadata strict and logging a stderr summary |
| `--hib-dir <DIR>` | directory *(optional)* | Auto-load `/bd0/hibHdr`, `J2`, `J1TAGS`, and `J1` from an extracted DOM directory (read-only, verifying `hibHdr` IEEE CRC-32s) |
| `--j2 <FILE>` | file *(optional)* | Attach hibernated `/bd0/J2` for read-only physical-disk sector overlay (applied before `RMMD`/`ZoneTabl`/Zone 0/CAT/data reads) |
| `--j2-disk-map <J2=LD>` | `J2_DISK=LD` (repeatable) | Explicitly map `J2diskHeader.diskNum` to Logical Disk `LD` (overrides LBA `512` `B10C` Ident Block auto-matching) |
| `--j1-tags <FILE>` | file *(optional)* | Attach hibernated `/bd0/J1TAGS` for read-only host-LUN write & UNMAP overlay (pre-`TI0Z-MA` host LBA space) |
| `--j1-data <FILE>` | file *(optional)* | Attach hibernated `/bd0/J1` write-back payload buffer (requires `--j1-tags`) |

### All 11 Subcommands
| Subcommand | Specific Flags | Description |
|---|---|---|
| **`gui [disks...]`** | Optional `[disks...]` to pre-load | Launches the zero-dependency **`tkinter` Desktop Recovery GUI** (select `.img` files or a dump folder, inspect pack metadata, toggle simulated failed drives, browse `ext4` / `NTFS` trees, verify SHA-256, and extract files/volumes to local disk). |
| **`scan <disks...>`** | *(none)* | Reads LBA 0 `DIS` + `RMMD` on every file and groups unlabeled disk images by `Pack UUID`, showing `LD #`, `DATA HDD` vs `CACHE SSD`, layout family (`DAS`/`iSCSI`/`NAS`), stride/padding, and CRC health. |
| **`inspect <disks...>`** | *(common flags)* | Prints full pack metadata, model, layout version, region geometry, ZoneTable sequence/source/CRC, Zone 0 `Z0IT`/`CATLooku` CRCs, per-disk CRC health, LUNs, GPT/MBR partitions, and `ext4`/`NTFS` volume summary (`TI0Z-MA` alignment aware). |
| **`zones <disks...>`** | `--all` | Lists active BeyondRAID zones with redundancy mode (`Mirrored`, `Mirrored3`, `HStripe3..9`, `MStripe4`, `DRStripe4..10`), block size, flags, I/O count, and assigned LDs. `--all` includes unallocated slots. |
| **`eventlog <disks...>`** | `--limit <N>` *(default: `50`; `0` = all)* | Decodes Zone 0 `EventLog` binary records with UTC timestamps and message IDs. |
| **`ls <disks...>`** | `-p / --path <PATH>` *(default: `/`)*<br>`-r / --recursive` | Lists directories and files inside `ext4` or `NTFS` volumes natively on Windows/macOS/Linux (zero mounting or FUSE required). |
| **`extract <disks...>`** | `--remote-path <PATH>` *(required)*<br>`-o / --output <DIR>` *(required)* | Strictly read-only streaming extraction of a file or full directory tree from `ext4` or `NTFS` onto local disk, preserving folder structure and sparse holes. |
| **`hash <disks...>`** | `--remote-path <PATH>` *(required)* | Streams file(s) from `ext4` or `NTFS` and prints SHA-256 digests + byte lengths without writing to disk. |
| **`dump-lun <disks...>`** | `--offset <BYTES>` *(default: `0`, hex ok)*<br>`--length <BYTES>` *(required, hex ok)*<br>`-o / --output <FILE>` *(required)* | Exports a raw virtual LUN byte range (unallocated thin clusters return zeros) for external tools (`HFS+`/`APFS`/`exFAT`/SleuthKit/7-Zip). |
| **`verify-parity <disks...>`** | `--zone <N>` *(optional)*<br>`--samples <N>` *(default: `32`)* | Samples mirrors, horizontal `P` XOR, and full `P+Q` Row-Diagonal Parity across active zones (or one `--zone`); reports `[INCONCLUSIVE]` / `[READ-ERR]` and exits `2` if degraded disks or read errors prevent clean verification. |
| **`inspect-journal`** | `--hib-dir <DIR>`, `--hib-hdr <FILE>`, `--j1-tags <FILE>`, `--j1-data <FILE>`, `--j2 <FILE>`, `--include-clean`, `--limit <N>` | Read-only inspector for extracted `/bd0/hibHdr` (with IEEE CRC-32 check), `/bd0/J1TAGS` (writes & UNMAPs), and `/bd0/J2` (disk headers, 64-bit atomic sets, forward-repaired sets, transactions). |

---

## 2. `tools/dump_drobo_disks.py` — Read-Only Parallel Windows Disk Dumper

Run from an **Administrator PowerShell / Command Prompt** (`Windows PhysicalDrive` API; on Linux/macOS use `ddrescue`, see [`docs/guides/data-recovery.md`](../docs/guides/data-recovery.md)).

| Flag | Type / Default | Purpose |
|---|---|---|
| `--list` | flag | Scans `PhysicalDrive0..23` read-only and prints size, model, serial, and BeyondRAID LBA 0 `DIS` detection (`LD #`, `PackUUID`, `DATA HDD` vs `CACHE SSD`). Performs zero writes. |
| `--auto` | flag | Automatically selects all detected BeyondRAID data HDDs (protects your OS drive & non-BeyondRAID disks). Works for any bay count (2–8 drives). |
| `--include-cache` | flag | Used with `--auto` to also dump the detected underside mSATA accelerator cache SSD into `Cache ssd/`. |
| `--drives <N...>` | `int+` | Manually select Windows `PhysicalDrive` indices (e.g. `--drives 1 2 3 4 5`). Still enforces the BeyondRAID `DIS` safety lock unless forced. |
| `--dest <DIR>` | path | Destination root folder (creates `Disk 1 of N\...img`, `Disk 2 of N\...img`, …). Free space must be ≥ total raw capacity of selected drives. |
| `--sha256` | flag | Streams SHA-256 during the dump pass and saves `.img.sha256` alongside every image (zero second read!). |
| `--yes` | flag | Skips the interactive `[y/N]` confirmation prompt. |
| `--force-non-beyondraid` | flag | Bypasses the LBA 0 `DIS` safety stop when using `--drives` (ONLY use if a drive's sector 0 is corrupted and you are 100% certain of its `PhysicalDrive` number!). |

```powershell
python tools/dump_drobo_disks.py --list
python tools/dump_drobo_disks.py --auto --sha256 --dest D:\DroboDump
python tools/dump_drobo_disks.py --drives 1 2 3 --include-cache --sha256 --dest D:\Drobo5D_Dump
```

---

## 3. `tools/drobo5n-leds/` — Drobo 5N Self-Service Menu (`drobo5n_menu.py`) & LED / Custom `.tdf` Controller (`drobo5n_leds.py`)

> Full hardware explanations, physical LED layout, 14-preset visual catalog, `v1`/`v2` `.tdf` flash safety guide, and all `esa vxcmd` / `TCP 5001` / MSP430 / I²C passthrough commands live in [**`tools/drobo5n-leds/README.md`**](./drobo5n-leds/README.md).

- **Self-Service Interactive Menu (`drobo5n_menu.py`):** Prompts for your Drobo 5N IP, auto-probes `v1`/`v2`/Admin SSH, and provides plain-English numbered menus for `apeshit` & all 14 shows, static LED painter, hardware diagnostics, interactive VxWorks console, Linux Admin SSH, and LED restore!
- **Default CLI action (no subcommand):** Runs **`show apeshit`** (6-act multi-color, multi-pattern, brightness-modulated show at smooth `160 ms` non-epileptic cadence; auto-detects `v2` 5-bay LEDs in `--mode net`!).
- **Subcommands (12):** `show` (alias `animate`), `set`, `build-tdf` (`--variant v1` 1-byte `CmdID 51` unlock OR `--variant v2` +5-bay `ledtest bays` + persistent Dropbear Admin SSH + `vxsh`), `test-net`, `vxsh`, `menu`, `esa-seq`, `esa-cmd`, `net-cmd`, `pmu`, `wake-ssh`, `list-presets`.
- **Environment variables:** `DROBO_MODE`, `DROBO_HOST`, `DROBO_SSH`, `DROBO_ESAID`, `DROBO_DEFAULT_DELAY`, `DROBO_PMU_DEV`, `DROBO_PMU_BAUD`, `DROBO_I2C_BLUE_BUS`, `DROBO_I2C_BLUE_ADDR`, `DROBO_I2C_BAY_BUS`, `DROBO_I2C_BAY_ADDR`, `DROBO_GPIO_METHOD`.

```bash
python tools/drobo5n-leds/drobo5n_menu.py
python tools/drobo5n-leds/drobo5n_leds.py --preview --cycles 1
python tools/drobo5n-leds/drobo5n_leds.py test-net --host 192.168.0.112
python tools/drobo5n-leds/drobo5n_leds.py --mode net --host 192.168.0.112 --cycles 0
python tools/drobo5n-leds/drobo5n_leds.py vxsh --host 192.168.0.112
python tools/drobo5n-leds/drobo5n_leds.py build-tdf --variant v2 --base devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf --out custom_5n_421_v2_leds_ssh.tdf
python tools/drobo5n-leds/drobo5n_leds.py esa-cmd --mode net --host 192.168.0.112 showPMUState
python tools/drobo5n-leds/drobo5n_leds.py wake-ssh --host 192.168.0.112
```

---

## 4. `tools/tdf_unpack.py` — Drobo `.tdf` Firmware Inspector & Unpacker

Inspects the 556-byte Big-Endian `TDIH` header, verifies per-segment IEEE CRC-32s, and unpacks all firmware segments (`VXIM`/`VXI2` → `vxWorks`, `RTPI` → `runesa.vxe`, `LXKI` → `LxImage`, `LXFS` → `rootfs.jffs2`, `UBSW`/`UBBB`/`UBWH` → `*.bin`, plus `tdih_header.bin`).

| Subcommand | Arguments & Flags | Description |
|---|---|---|
| **`info <tdf>`** | `tdf` *(path to `.tdf` or 556-byte `hdr`)*<br>`--no-crc` *(skip payload CRC-32 calculation)* | Prints model, TDIH version, `build_tag`, every segment's tag/filename/offset/size/CRC, and checks file length & CRCs (exits `1` on CRC mismatch). |
| **`unpack <tdf>`** | `tdf` *(path to `.tdf`)*<br>`--out <DIR>` *(required output directory)* | Extracts `tdih_header.bin` and every segment file to `--out`, verifying IEEE CRC-32 on each segment. |

```bash
python tools/tdf_unpack.py info devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf
python tools/tdf_unpack.py info devices/drobo-5d/firmware/4.2.3/release.Drobo5D.4-2-3.tdf
python tools/tdf_unpack.py unpack devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf --out /tmp/5n_421
```

---

## 5. `tools/tdf_pack.py` — Drobo `.tdf` Firmware Verifier, Packer & Patcher

Verifies, repacks, or patches Drobo `.tdf` containers using the exact disassembled `flashCheckSignature` formula (`0x18812005 ^ payload_crc ^ payload_size ^ build_tag`) + IEEE CRC-32s — **byte-for-byte SHA-256 round-trip proven** on official 5N (`3.1.1`–`4.3.1`) and 5D (`4.1.3`, `4.2.3`) firmware!

| Subcommand | Arguments & Flags | Description |
|---|---|---|
| **`verify <tdf>`** | `tdf` *(path to `.tdf`)* | Checks TDIH magic, payload length, payload CRC-32, `flashCheckSignature` (`imageKey = 0x18812005`), header CRC-32 (`0x134`), and every segment CRC-32. Exits `0` if 100% valid, `1` otherwise. |
| **`pack`** | `--base <ORIG.tdf>` *(required base 556-byte header)*<br>`--from-dir <DIR>` *(required dir of unpacked segments)*<br>`--out <OUT.tdf>` *(required output path)*<br>`--build-tag <HEX\|INT>` *(optional override)* | Repacks all segments from `--from-dir` into a freshly signed `.tdf` and self-verifies before writing. |
| **`patch`** | `--base <ORIG.tdf>` *(required)*<br>`--replace TAG=PATH` *(required, repeatable! e.g. `RTPI=patched.vxe`, `LXFS=custom.jffs2`)*<br>`--out <OUT.tdf>` *(required)*<br>`--build-tag <HEX\|INT>` *(optional override)*<br>`--allow-uboot` *(⚠️ safety override required to touch `UBSW`/`UBBB`/`UBWH`)* | Replaces one or more segments inside a stock `.tdf`, recalculates all offsets/CRCs/signatures, and refuses U-Boot modifications unless `--allow-uboot` is explicitly passed. |

```bash
python tools/tdf_pack.py verify devices/drobo-5d/firmware/4.2.3/release.Drobo5D.4-2-3.tdf
python tools/tdf_pack.py pack --base devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf --from-dir devices/drobo-5n/firmware/4.2.1/unpacked --out rebuilt.tdf
python tools/tdf_pack.py patch --base devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf --replace LXFS=custom_rootfs.jffs2 --out custom_5n.tdf
```

---

## 6. `tools/dump_elf_symbols.py` — ARM32 ELF Section & Symbol Extractor

Parses unstripped 32-bit little-endian ARM ELF firmware (`runesa.vxe`, `vxWorks`) with lightweight zero-dependency Itanium C++ `Class::Method` demangling hints.

| Argument / Flag | Type / Default | Purpose |
|---|---|---|
| `elf` *(positional)* | path *(required)* | Path to ARM32 ELF binary (e.g. `runesa.vxe` or `vxWorks`) |
| `--sections` | flag | Print the full ELF section table (`index`, `name`, `type`, `vaddr`, `file_offset`, `size`) |
| `--filter <REGEX>` | regex (`None`) | Case-insensitive regex filter matched against both mangled and demangled symbol names |
| `--funcs-only` | flag | Show only `FUNC` symbols (skip `OBJECT`/`NOTYPE`/`SECTION`) |
| `--limit <N>` | `int` (`200`) | Maximum matching symbols to print to stdout |
| `--export-json <FILE>` | path (`None`) | Export the full section table + every symbol (with exact `file_offset`) to JSON for `disasm_arm32.py` |

```bash
python tools/dump_elf_symbols.py devices/drobo-5n/firmware/4.2.1/unpacked/runesa.vxe --sections --filter "LEDMan|InLabMode" --funcs-only
python tools/dump_elf_symbols.py devices/drobo-5d/firmware/4.2.3/unpacked/vxWorks --export-json devices/drobo-5d/firmware/4.2.3/vxworks_symbols.json --limit 20
```

---

## 7. `tools/disasm_arm32.py` — ARM32 Firmware Disassembler

Zero-dependency ARM32 (A32) instruction decoder with automatic `BL` target symbol resolution and PC-relative string-literal annotations (`ldr r1, [pc, #...] ; =0x... -> 'string'`).

| Flag | Type / Default | Purpose |
|---|---|---|
| `--elf <PATH>` | path *(required)* | Path to ARM32 ELF (`runesa.vxe` or `vxWorks`) |
| `--symbols <JSON>` | path *(required)* | Symbol database JSON exported by `tools/dump_elf_symbols.py --export-json` |
| `--search <SUBSTR>` | string (`None`) | List all symbols whose name contains `<SUBSTR>` (address + size + name) |
| `--symbol <EXACT_NAME>` | string (repeatable) | Disassemble the exact named function(s) completely |
| `--addr <HEX\|INT>` | int (`None`) | Disassemble raw virtual address (e.g. `0x00492698`) |
| `--bytes <HEX\|INT>` | int (`256`) | Byte count to disassemble for `--addr` (or fallback cap when a symbol has `size == 0`) |

```bash
python tools/disasm_arm32.py --elf devices/drobo-5n/firmware/4.2.1/unpacked/runesa.vxe --symbols devices/drobo-5n/firmware/4.2.1/runesa_symbols.json --search LEDMan
python tools/disasm_arm32.py --elf devices/drobo-5n/firmware/4.2.1/unpacked/runesa.vxe --symbols devices/drobo-5n/firmware/4.2.1/runesa_symbols.json --symbol InLabMode
python tools/disasm_arm32.py --elf devices/drobo-5n/firmware/4.2.1/unpacked/runesa.vxe --symbols devices/drobo-5n/firmware/4.2.1/runesa_symbols.json --addr 0x00492698 --bytes 512
```

---

## 8. `tools/decrypt-drobo-diags/` — Official Drobo Diagnostic Decryptor (Go)

Originally maintained by Drobo Inc. at **[github.com/jasonobroin/decryptDroboDiags](https://github.com/jasonobroin/decryptDroboDiags)** (see [`tools/decrypt-drobo-diags/README.md`](./decrypt-drobo-diags/README.md) for full options and attribution).

- Decrypts Blowfish-ECB / AES diagnostic bundles (`*.zip`, `*.tar.gz`), `vxLockedDiags`, and v2 crashlogs, and decodes binary `ZoneTable`, `EventLog`, and `PerfLog` records.
- Supports both CLI decryption (`decryptDiags.exe <diag_file>`) and a local web UI viewer (`decryptDiags.exe -web`).

---

## 9. Verification & Test Suite Scripts

Run all automated tests from the repository root (`open-drobo-project/`):

```bash
# 1. Full BeyondRAID core + ext4 + NTFS + degraded SDR/DDR RDP unit test suite:
python -W error -m unittest discover -s beyondraid/tests -v

# 2. Full .tdf TDIH packer, U-Boot guard, official SHA-256 round-trip, and Drobo 5N LED suite:
python -W error -m unittest tools/test_tdf_pack.py -v
```

### Live Dump Ground-Truth Verifier (`beyondraid/tests/verify_live_pack.py`)
Verifies healthy, every 1-disk failure, and (with `--test-double-drop`) every 2-disk failure pair against a known reference folder of original files:

| Flag | Type / Default | Purpose |
|---|---|---|
| `--ground-truth <DIR>` | path *(required)* | Local folder of original reference files copied onto the Drobo |
| `--disks <IMG...>` | paths *(required)* | Raw `.img` clones of all drives in the pack (any order) |
| `--remote-root <PATH>` | string (`"/Shares/Public/Recovery_Test"`) | Corresponding directory path inside the Drobo `ext4` or `NTFS` volume |
| `--lun <N>` | `int` (`0`) | Virtual LUN index |
| `--partition <N>` | `int` (`None` = auto) | Partition index (auto-skips Windows MSR by default) |
| `--test-double-drop` | flag | Exhaustively tests every `(N choose 2)` 2-disk failure combination (for DDR packs!) |

### Synthetic BeyondRAID Test Pack Generator (`beyondraid/tests/generate_test_suite.py`)
Generates compact synthetic BeyondRAID disk packs (`Mirrored`, `Mirrored3`, `HStripe3..9`, `MStripe4`, `DRStripe4..10`) for offline CI testing:
```bash
python beyondraid/tests/generate_test_suite.py --help
```

---

## 10. OpenDrobo Web Dashboard, Android App & Reference CLI (`dashboard/`)

- **Self-Hosted Web Dashboard (`dashboard/web/opendrobo_web.py`):** Zero-dependency local web UI for Windows, macOS, Linux & phone browsers ([`dashboard/web/README.md`](../dashboard/web/README.md)). Double-click `dashboard/web/launch_windows.bat` or run:
  ```powershell
  python dashboard/web/opendrobo_web.py           # Local PC browser (http://127.0.0.1:8085)
  python dashboard/web/opendrobo_web.py --lan     # Also reachable from Android/iOS on your private Wi-Fi!
  ```
- **Standalone Native Android App (`dashboard/android/`):** Kotlin + Jetpack Compose Material 3 app talking directly over Wi-Fi UDP `5002` + TCP `5000`/`5001` ([`dashboard/android/README.md`](../dashboard/android/README.md)).
- **Reference LAN Telemetry Script (`dashboard/reference/tsak/drobo_vitals.py`):** Community reference capture (`github.com/tsak`) implementing the unauthenticated UDP `5002` + TCP `5000` + TCP `5001` Drobo 5N telemetry handshake — see [`dashboard/reference/tsak/README.md`](../dashboard/reference/tsak/README.md) and [`docs/protocols/network-protocol.md`](../docs/protocols/network-protocol.md).
