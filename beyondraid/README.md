# BeyondRAID & OpenBeyondRAID (`beyondraid/`)

Source code cleanly organized across all **three storage specifications**:
1. **Original Legacy BeyondRAID ([`recovery/`](recovery/README.md))** — Strictly read-only, hardware-free data recovery for real Drobo disk packs (**Start here if your Drobo died:** [**Hardware-Free Data Recovery Handbook**](../docs/guides/data-recovery.md) ⭐)
2. **`OpenBeyondRAID v1` / `OBR1` ([`open_beyondraid/`](open_beyondraid/README.md))** — Zero-dependency clean-room Python 3 reference engine (our open-source answer to classic BeyondRAID)
3. **`OpenBeyondRAID v2` / `OBR2` ([`open_beyondraid/OBR2/`](open_beyondraid/OBR2/README.md) → [`rust/`](../rust/README.md))** — Next-generation native Rust multi-gigabit storage engine (`t = 1..=4` QDR, `OBR2MFS2` multi-chunk manifests, strictly-RO 5D daemon & GPUI bench, created by `@ricotrevisan`)

> **Want to understand how Drobo's original hardware, dual-OS CPUs, and BeyondRAID actually work in principle vs. practice — and how `OBR1` & `OBR2` evolve it?** Read [**How Drobo Hardware & BeyondRAID Actually Work**](../docs/beyondraid/how-drobo-and-beyondraid-work.md)!

## Layout

- **`recovery/` ([Full Recovery Guide & Showcase Examples](recovery/README.md))** — **World-first** zero-dependency Python 3 read-only BeyondRAID parser, degraded RAID reconstructor, native **GPT/MBR + `ext4` & `NTFS`** browser/extractor, **Stage 4A Plug-and-Play External Caddy Virtual Drive (`R:\` WebDAV + `/dev/nbd0` NBD)**, CLI, and **Desktop GUI**:
  - [`crc.py`](recovery/crc.py) — Verified `GetCRC` (`crc32_zero`) and `GetGPTCRC` (`crc32_ieee`) implementations.
  - [`models.py`](recovery/models.py) — Exact binary decoders for `DIS v19`, `RMMD`, `ZoneTabl` (`ZIS` + 456 B `ZoneTableEntry`), `Z0IT` (`InfoTabl`), `CATLooku` (`CLT`), 7-byte `CATEntry`, and all 30 `RedundancyType` geometries.
  - [`pack.py`](recovery/pack.py) — `BeyondRaidPack` (order-independent disk discovery, replica fallback, cached CAT lookup, automatic Zone 0 **`TI0Z-MA` (`AlignmentManager`)** LBA shift translation, `Mirrored`/`Mirrored3`/`HStripe*`/`MStripe*`/`M3Stripe*`/`DRStripe*`/`PQStripe*` reading + automatic degraded reconstruction, parity verification, EventLog decoding).
  - [`ext4.py`](recovery/ext4.py) — Built-in read-only GPT + `ext4` volume browser & streaming extractor (Drobo 5N / NAS).
  - [`ntfs.py`](recovery/ntfs.py) — Built-in read-only GPT/MBR + `NTFS` volume browser & streaming extractor (Drobo 5D / DAS; handles 4–128 KiB+ clusters, `$ATTRIBUTE_LIST`, sparse runs, `$INDEX_ALLOCATION` + `$BITMAP`, auto-skips Windows MSR Part 0).
  - [`live_disks.py`](recovery/live_disks.py) — Cross-platform strictly read-only physical caddy scanner (`\\.\PhysicalDriveN` on Windows, `/dev/sd*`/`nvme*` on Linux, `/dev/rdisk*` on macOS) with `LBA 0`/`LBA 8` `DIS` detection & `Pack UUID` grouping.
  - [`nbd.py`](recovery/nbd.py) — **Stage 4A** zero-dependency Read-Only NBD fixed-newstyle virtual block server (`NBD_OPT_GO`, `NBD_FLAG_READ_ONLY`, rejects all writes/trims with `NBD_EPERM`).
  - [`webdav_mount.py`](recovery/webdav_mount.py) & [`win_mount.py`](recovery/win_mount.py) — **Stage 4A** zero-driver Read-Only WebDAV Virtual Drive server (`PROPFIND`, `GET`/`HEAD` + `Range: 206`, Win32 attributes, rejects all writes with `403`) + Windows UAC split-token (`runas /trustlevel:0x20000`) & `WebClient` auto-start helpers so Windows File Explorer mounts `ext4` or `NTFS` directly as `R:\`!
  - [`launchers/`](recovery/launchers/README.md) — Plug-and-play external USB/SATA caddy launchers for Windows ([`recover_windows.bat`](recovery/launchers/recover_windows.bat)) and Linux ([`recover_linux.sh`](recovery/launchers/recover_linux.sh)).
  - [`gui.py`](recovery/gui.py) — Zero-dependency desktop file-browser recovery GUI (`python -m beyondraid.recovery gui`) with **Scan Plugged-In Caddy (Live)** and **Mount Virtual Drive (4A)** built in.
  - [`cli.py`](recovery/cli.py) / [`__main__.py`](recovery/__main__.py) — `python -m beyondraid.recovery` CLI (`live-scan`, `mount`, `gui`, `scan`, `inspect`, `ls`, `extract`, `hash`, `dump-lun`, `verify-parity`).
- **`open_beyondraid/` ([OpenBeyondRAID v1 (`OBR1`) Reference Prototype](open_beyondraid/README.md))** — Clean-room open-source heterogeneous zone-RAID storage engine (A/B CoW superblocks, per-block `CRC32C` checksums, `GF(2^8)` Reed-Solomon `P+Q`, silent bit-rot repair, `TRIM`, and online disk expansion — replaces legacy empty `engine/` placeholder).
- **`tests/`**:
  - [`test_beyondraid_recovery.py`](tests/test_beyondraid_recovery.py) — Offline synthetic multi-disk unit tests (healthy + 1-disk & 2-disk degraded modes across all 104 `DRStripe` pairs + `LBA 8` cache `DIS` fallback).
  - [`test_ntfs.py`](tests/test_ntfs.py) — Offline NTFS (4/64/128 KiB clusters, `$ATTRIBUTE_LIST`, `$BITMAP`), MBR fallback, `TI0Z-MA` alignment boundary, and GUI discovery tests.
  - [`test_virtual_mount.py`](tests/test_virtual_mount.py) — Offline Stage 4A Read-Only NBD protocol, WebDAV virtual drive (`PROPFIND`/`Range`/read-only `403`), live-caddy grouping, and DAS DDR inference unit tests.
  - [`verify_live_pack.py`](tests/verify_live_pack.py) — End-to-end ground-truth SHA-256 verification suite for real Drobo disk dumps (healthy + 1-disk & 2-disk degraded drops).
  - [`generate_test_suite.py`](tests/generate_test_suite.py) — Controlled test-data generator for creating known-good Drobo validation packs.

## Quick GUI & CLI Usage

Run from `open-drobo-project/` using Python 3.10+ (zero external dependencies):

```powershell
# Launch the Desktop File-Browser Recovery GUI (Windows / macOS / Linux — ext4 & NTFS!)
python -m beyondraid.recovery gui
# Auto-identify and group unlabeled disk images by Pack UUID (works even if multiple packs are mixed!)
python -m beyondraid.recovery scan disk1.img disk2.img disk3.img

# Inspect disk pack metadata, CRCs, LUNs, GPT, and ext4 volume (disk order does not matter!)
python -m beyondraid.recovery inspect disk3.img cachessd.img disk1.img disk2.img

# List active zones and degraded status
python -m beyondraid.recovery zones disk1.img disk2.img disk3.img

# Browse files inside the Drobo ext4 volume (even on Windows)
python -m beyondraid.recovery ls -r -p /Shares/Public disk1.img disk2.img disk3.img

# Extract a file or entire folder (read-only!)
python -m beyondraid.recovery extract --remote-path /Shares/Public/MyFolder -o ./recovered disk1.img disk2.img disk3.img

# Simulate a missing disk (--drop-ld 0) to verify degraded XOR/mirror recovery
python -m beyondraid.recovery hash --drop-ld 0 --remote-path /Shares/Public/Recovery_Test/LargeFiles/large_test_file.bin disk1.img disk2.img disk3.img

# Verify mirror & XOR parity consistency across all zones
python -m beyondraid.recovery verify-parity disk1.img disk2.img disk3.img
```

## Running Tests

```powershell
# Offline synthetic unit tests (no Drobo images needed)
python -m unittest discover -s beyondraid/tests -p "test_*.py" -v

# Live Drobo pack SHA-256 verification against your own dumped .img files and original folder
python beyondraid/tests/verify_live_pack.py --ground-truth D:\Recovery_Test --disks D:\DroboDump\disk1.img D:\DroboDump\disk2.img D:\DroboDump\disk3.img
```

## Reference Docs

- [BeyondRAID On-Disk Format (Verified Spec)](../docs/beyondraid/on-disk-format.md)
- [Zone Table Specification](../docs/beyondraid/zone-table-spec.md)
- [BeyondRAID Overview](../docs/beyondraid/overview.md)
- [Data Recovery Guide](../docs/guides/data-recovery.md)
