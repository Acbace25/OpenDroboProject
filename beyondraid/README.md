# BeyondRAID (`beyondraid/`)

Source code for **Priority 1 (BeyondRAID Data Recovery)** and **Priority 2 (Clean-Room Open-Source BeyondRAID Engine)**.

## Layout

- **`recovery/`** — **Working** zero-dependency Python 3 read-only BeyondRAID parser, degraded RAID reconstructor, native **GPT/MBR + `ext4` & `NTFS`** browser/extractor, CLI, and **Desktop GUI**:
  - [`crc.py`](recovery/crc.py) — Verified `GetCRC` (`crc32_zero`) and `GetGPTCRC` (`crc32_ieee`) implementations.
  - [`models.py`](recovery/models.py) — Exact binary decoders for `DIS v19`, `RMMD`, `ZoneTabl` (`ZIS` + 456 B `ZoneTableEntry`), `Z0IT` (`InfoTabl`), `CATLooku` (`CLT`), 7-byte `CATEntry`, and all 30 `RedundancyType` geometries.
  - [`pack.py`](recovery/pack.py) — `BeyondRaidPack` (order-independent disk discovery, replica fallback, cached CAT lookup, automatic Zone 0 **`TI0Z-MA` (`AlignmentManager`)** LBA shift translation, `Mirrored`/`Mirrored3`/`HStripe*`/`MStripe*`/`M3Stripe*`/`DRStripe*`/`PQStripe*` reading + automatic degraded reconstruction, parity verification, EventLog decoding).
  - [`ext4.py`](recovery/ext4.py) — Built-in read-only GPT + `ext4` volume browser & streaming extractor (Drobo 5N / NAS).
  - [`ntfs.py`](recovery/ntfs.py) — Built-in read-only GPT/MBR + `NTFS` volume browser & streaming extractor (Drobo 5D / DAS; handles 4–128 KiB+ clusters, `$ATTRIBUTE_LIST`, sparse runs, `$INDEX_ALLOCATION` + `$BITMAP`, auto-skips Windows MSR Part 0).
  - [`gui.py`](recovery/gui.py) — Zero-dependency desktop file-browser recovery GUI (`python -m beyondraid.recovery gui`, built with Python's stdlib `tkinter`/`ttk`).
  - [`cli.py`](recovery/cli.py) / [`__main__.py`](recovery/__main__.py) — `python -m beyondraid.recovery` CLI.
- **`engine/`** — Clean-room open-source heterogeneous zone-RAID storage engine (Phase 4).
- **`tests/`**:
  - [`test_beyondraid_recovery.py`](tests/test_beyondraid_recovery.py) — Offline synthetic multi-disk unit tests (healthy + 1-disk & 2-disk degraded modes across all 104 `DRStripe` pairs).
  - [`test_ntfs.py`](tests/test_ntfs.py) — Offline NTFS (4/64/128 KiB clusters, `$ATTRIBUTE_LIST`, `$BITMAP`), MBR fallback, `TI0Z-MA` alignment boundary, and GUI discovery tests.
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
