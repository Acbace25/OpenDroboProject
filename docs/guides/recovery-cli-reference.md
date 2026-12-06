# BeyondRAID Recovery CLI & Disk Dumper — Complete Command Reference

This page lists **every command, flag, option, and ready-to-run recipe** for:
1. **`tools/dump_drobo_disks.py`** — safe read-only parallel Windows disk dumper (any bay count)
2. **`python -m beyondraid.recovery`** — hardware-free read-only BeyondRAID inspector, degraded RAID reconstructor, native **GPT/MBR + `ext4` AND `NTFS`** extractor (`TI0Z-MA` alignment aware), and built-in **Desktop GUI (`python -m beyondraid.recovery gui`)**
3. **`beyondraid/tests/verify_live_pack.py`** — end-to-end SHA-256 verification suite

> **Prefer a point-and-click window?** Run `python -m beyondraid.recovery gui` (zero dependencies — uses built-in Python `tkinter`) to select `.img` files or a dump folder via File Explorer, browse `ext4` or `NTFS` folders visually, simulate failed drives, verify SHA-256 hashes, and extract files straight to local disk!

> **Golden Rule:** Always dump your physical Drobo drives to `.img` files first, disconnect your original drives, and run `beyondraid.recovery` **strictly against the `.img` copies**. See the [Data Recovery & Safe Imaging Guide](data-recovery.md) for full safety rules.

---

## 1. Ready-Made Recipes by Drive Count (1, 2, 3, 4, 5, and 8 Bays)

Bay order **never matters** — every drive's LBA 0 `DIS` header identifies its `Pack UUID` and `Logical Disk (LD)` ID automatically. You can pass `.img` files in any order.

### Step A — Dump Physical Drives Read-Only to `.img` (Windows Administrator PowerShell)

```powershell
# Always list drives first to verify which PhysicalDrive numbers are BeyondRAID disks (0 writes!):
python tools/dump_drobo_disks.py --list

# EASIEST (Works for ANY bay count — 2, 3, 4, 5, or 8 drives automatically!):
python tools/dump_drobo_disks.py --auto --dest D:\DroboDump

# Same, plus underside mSATA cache SSD AND saved .sha256 verification files:
python tools/dump_drobo_disks.py --auto --include-cache --sha256 --dest D:\DroboDump
```

**Explicit `--drives` examples by bay count** *(replace the drive numbers with those shown by `--list`; never include your Windows OS drive, usually `0`)*:

| Array Size | Explicit Windows Parallel Dump Command |
|---|---|
| **2-Bay** | `python tools/dump_drobo_disks.py --drives 1 2 --dest D:\DroboDump` |
| **3-Bay** | `python tools/dump_drobo_disks.py --drives 1 2 3 --dest D:\DroboDump` |
| **4-Bay** | `python tools/dump_drobo_disks.py --drives 1 2 3 4 --dest D:\DroboDump` |
| **5-Bay (Drobo 5N / 5D)** | `python tools/dump_drobo_disks.py --drives 1 2 3 4 5 --dest D:\DroboDump` |
| **5-Bay + mSATA Cache SSD** | `python tools/dump_drobo_disks.py --drives 1 2 3 4 5 6 --dest D:\DroboDump` |
| **8-Bay (DroboPro / B800)** | `python tools/dump_drobo_disks.py --drives 1 2 3 4 5 6 7 8 --dest D:\DroboDump` |

---

### Step B — Inspect, Browse & Recover by Drive Count (`python -m beyondraid.recovery`)

Run all commands below from inside `open-drobo-project/` using Python 3.10+ (zero external dependencies):

#### 2-Drive Array (`Mirrored` SDR)
```powershell
# Inspect pack metadata, CRCs, GPT & ext4 volume
python -m beyondraid.recovery inspect disk1.img disk2.img

# Browse files inside the Drobo share
python -m beyondraid.recovery ls -r -p /Shares/Public disk1.img disk2.img

# Extract an entire share to D:\Recovered
python -m beyondraid.recovery extract --remote-path /Shares/Public -o D:\Recovered disk1.img disk2.img

# Degraded 1-disk failure (just pass the 1 surviving disk!)
python -m beyondraid.recovery extract --remote-path /Shares/Public -o D:\Recovered disk1.img
```

#### 3-Drive Array (`Mirrored` / `HStripe3` SDR, or `Mirrored3` DDR)
```powershell
# Inspect
python -m beyondraid.recovery inspect disk1.img disk2.img disk3.img

# Browse
python -m beyondraid.recovery ls -r -p /Shares/Public disk1.img disk2.img disk3.img

# Extract
python -m beyondraid.recovery extract --remote-path /Shares/Public -o D:\Recovered disk1.img disk2.img disk3.img

# Degraded 1-disk failure (pass the 2 surviving disks — XOR / mirror recovery is automatic!)
python -m beyondraid.recovery extract --remote-path /Shares/Public -o D:\Recovered disk1.img disk2.img

# Degraded 2-disk failure on 3-drive DDR (Mirrored3 — pass even 1 single surviving disk!)
python -m beyondraid.recovery extract --remote-path /Shares/Public -o D:\Recovered disk1.img
```

#### 4-Drive Array (`MStripe4` / `HStripe4` SDR, or `DRStripe4` / `Mirrored3` DDR)
```powershell
# Inspect
python -m beyondraid.recovery inspect disk1.img disk2.img disk3.img disk4.img

# Browse
python -m beyondraid.recovery ls -r -p /Shares/Public disk1.img disk2.img disk3.img disk4.img

# Extract
python -m beyondraid.recovery extract --remote-path /Shares/Public -o D:\Recovered disk1.img disk2.img disk3.img disk4.img

# Degraded 1-disk failure (pass any 3 surviving disks — P XOR / MStripe4 mirror is automatic!)
python -m beyondraid.recovery extract --remote-path /Shares/Public -o D:\Recovered disk1.img disk2.img disk3.img

# Degraded 2-disk failure on 4-drive DDR (DRStripe4 RDP P+Q — pass ANY 2 surviving disks!)
python -m beyondraid.recovery extract --remote-path /Shares/Public -o D:\Recovered disk3.img disk4.img
```

#### 5-Drive Array — Full Drobo 5N (`HStripe5` SDR, or `DRStripe5` `12 KiB` DDR, or Mixed Zones)
```powershell
# Inspect all 5 drives (add cachessd.img too if dumped)
python -m beyondraid.recovery inspect disk1.img disk2.img disk3.img disk4.img disk5.img

# List all active BeyondRAID zones & redundancy modes (HStripe5, DRStripe5, Mirrored3, etc.)
python -m beyondraid.recovery zones disk1.img disk2.img disk3.img disk4.img disk5.img

# Browse files inside /Shares/Public
python -m beyondraid.recovery ls -r -p /Shares/Public disk1.img disk2.img disk3.img disk4.img disk5.img

# Extract an entire folder safely to D:\Recovered
python -m beyondraid.recovery extract --remote-path /Shares/Public -o D:\Recovered disk1.img disk2.img disk3.img disk4.img disk5.img

# Degraded 1-disk failure (pass any 4 surviving disks — automatic HStripe5 / DRStripe5 P XOR!)
python -m beyondraid.recovery extract --remote-path /Shares/Public -o D:\Recovered disk1.img disk2.img disk3.img disk4.img

# Degraded 2-disk failure on 5-drive DDR (pass ANY 3 surviving disks — automatic DRStripe5 12 KiB RDP Q!)
python -m beyondraid.recovery extract --remote-path /Shares/Public -o D:\Recovered disk1.img disk3.img disk5.img
```

#### 8-Drive Array (DroboPro / B800 — `HStripe7/9`, `DRStripe8/10`)
```powershell
# Scan & inspect all 8 drives (in any order)
python -m beyondraid.recovery scan d1.img d2.img d3.img d4.img d5.img d6.img d7.img d8.img
python -m beyondraid.recovery inspect d1.img d2.img d3.img d4.img d5.img d6.img d7.img d8.img

# Export raw virtual LUN slice for NTFS / HFS+ / external filesystem tools
python -m beyondraid.recovery dump-lun --offset 0x100000 --length 0x40000000 -o lun_slice.img d1.img d2.img d3.img d4.img d5.img d6.img d7.img d8.img
```

> **PowerShell Tip (Wildcards):** If all your `.img` files live in `D:\DroboDump\Disk * of 5\*.img`, you don't have to type every path manually:
> ```powershell
> $imgs = (Get-ChildItem "D:\DroboDump\Disk * of 5\*.img").FullName
> python -m beyondraid.recovery inspect $imgs
> python -m beyondraid.recovery extract --remote-path /Shares/Public -o D:\Recovered $imgs
> ```

---

## 2. All Subcommands & Flags (`python -m beyondraid.recovery`)

### Common Options (Accepted by Every Subcommand Except `scan` and `gui`)

| Flag | Type / Default | Purpose |
|---|---|---|
| `--drop-ld <N>` | `int` (repeatable) | Simulate a missing Logical Disk ID without removing its `.img` from the command line! Pass twice (`--drop-ld 1 --drop-ld 2`) to test 2-disk DDR recovery. |
| `--lun <N>` | `int` (default: `0`) | Virtual LUN index to read (multi-LUN packs such as DroboPro / 5D can have LUN 0, 1, ...). |
| `--partition <N>` | `int` (default: auto) | GPT/MBR partition index for `ext4`/`NTFS` commands (`ls`, `extract`, `hash`). Defaults to auto-detecting the first `ext4` or `NTFS` partition (automatically skipping Windows MSR Part 0 on 5D/DAS packs!). |
| `--force-zis-seq <SEQ>` | `int` (optional) | Force loading a CRC-valid `ZoneTabl` (`ZIS`) replica with this exact sequence number (use `inspect` to list all discovered ZIS replicas & sequences). Mutually exclusive with `--backup-zonetable`. |
| `--backup-zonetable` | flag | Prefer an older/secondary `ZoneTabl` backup replica over the default first choice (falling back to the default only if all backup replicas fail Zone 0 validation). Mutually exclusive with `--force-zis-seq`. |
| `--rmmd-source <MODE>` | `auto` \| `primary` \| `backup` (default: `auto`) | Control `RMMD` selection: `auto` probes both primary & backup and picks the highest-sequence CRC-valid copy (matching `RegionManager::ReadRMMD` @ `0x001b51f8` with backup-newer log at `0x001b5c58`/`0x001b5e74` in Drobo 5N `4.2.1` `runesa.vxe`), refusing disks with no CRC-valid RMMD unless forced; `primary` or `backup` forces a specific copy. |
| `--ddrescue-map <LD=PATH>` | `LD=MAPFILE` (repeatable) | Attach a GNU `ddrescue` mapfile (from a full-disk clone with zero input offset, recommended before reading failing drives) for Logical Disk `LD`. Unreadable ranges (`-`, `/`, `*`, `?`) raise `DiskReadError` so BeyondRAID transparently reconstructs those sectors via mirrors / `P` XOR / `DRStripe` `P+Q` RDP instead of reading stale zeros. |
| `--tolerate-read-errors` | flag | After exhausting all mirror copies and parity reconstruction, zero-fill only genuinely unrecoverable 512 B data sectors (or 4 KiB LUN clusters whose CAT sector is unreadable on all mirrors) while keeping Zone 0 metadata strict and logging a stderr summary instead of aborting. |
| `--hib-dir <DIR>` | directory (optional) | Point to an extracted `/bd0` internal eUSB DOM directory (`hibHdr`, `J2`, `J1TAGS`, `J1`) to automatically verify `hibHdr` IEEE CRC-32s and attach read-only in-memory `J2` physical-disk + `J1` host-LUN replay overlays (explicit `--j2`/`--j1-tags`/`--j1-data` override individual files). |
| `--j2 <FILE>` | file (optional) | Attach a hibernated `/bd0/J2` physical-disk atomic journal for strictly read-only in-memory overlay (applied before `RMMD`, `ZoneTabl`, Zone 0, CAT, and zone reads, matching drives via LBA `512` `B10C` Ident Block and performing `J2Manager::Initialize` cross-disk forward-repair). |
| `--j2-disk-map <J2=LD>` | `J2_DISK=LD` (repeatable) | Explicitly bind `J2diskHeader.diskNum` to BeyondRAID Logical Disk `LD`, overriding automatic LBA `512` `B10C` Ident Block matching. |
| `--j1-tags <FILE>` | file (optional) | Attach a hibernated `/bd0/J1TAGS` metadata tag table for strictly read-only in-memory host-LUN write & UNMAP replay (applied on top of `read_lun()` in pre-`TI0Z-MA` host LBA space; requires `--j1-data` when non-UNMAP write tags are present). |
| `--j1-data <FILE>` | file (optional) | Attach a hibernated `/bd0/J1` write-back payload buffer (requires `--j1-tags`). |

### Subcommand Reference

| Subcommand | Specific Flags | Description |
|---|---|---|
| **`gui [disks...]`** | Optional `[disks...]` to pre-load | Launches the built-in zero-dependency **Desktop Recovery GUI** (`tkinter`) — select `.img` files or a dump folder, view pack metadata, toggle simulated failed drives, browse `ext4` or `NTFS` directories, verify SHA-256 hashes, and extract files/volumes to local disk. |
| **`scan <disks...>`** | *(none)* | Reads LBA 0 `DIS` + `RMMD` on every file and **groups unlabeled disks by `Pack UUID`**, showing `LD #`, `DATA HDD` vs `CACHE SSD`, layout family (`DAS`/`iSCSI`/`NAS`), stride/padding, CRCs, and expunge status. Safe even when disks from multiple packs or resets are mixed together. |
| **`inspect <disks...>`** | *(common flags)* | Prints full pack summary: Model, Pack Layout (`0/34` DAS vs `2/18` NAS), Unit ID, `Pack UUID`, region geometry, ZoneTable sequence/source/CRC, active redundancy counts, per-disk CRC health, Zone 0 `InfoTabl` & `CATLooku` CRCs, virtual LUNs, GPT/MBR partitions, and `ext4`/`NTFS` volume summary (`TI0Z-MA` alignment aware). |
| **`zones <disks...>`** | `--all` | Lists active BeyondRAID zones with redundancy mode, block size, flags, I/O count, and assigned disk LDs. Add `--all` to also print unallocated empty zone slots. |
| **`eventlog <disks...>`** | `--limit <N>` *(default: `50`; `0` = all)* | Decodes Zone 0 `EventLog` binary records (`[UTC timestamp | msg_id] message`). |
| **`ls <disks...>`** | `-p / --path <PATH>` *(default: `/`)*<br>`-r / --recursive` | Lists files, sizes, and permissions inside `ext4` or `NTFS` partitions directly — works natively on Windows, macOS, and Linux without FUSE or mounting. |
| **`extract <disks...>`** | `--remote-path <PATH>` *(required)*<br>`-o / --output <DIR>` *(required)* | Strictly read-only streaming extraction of a single file or an entire directory tree out of `ext4` or `NTFS` onto local storage, preserving sparse holes and relative folder structure. |
| **`hash <disks...>`** | `--remote-path <PATH>` *(required)* | Streams one file or an entire folder from `ext4` or `NTFS` and prints SHA-256 digests + byte sizes — ideal for proving byte-for-byte integrity under `--drop-ld` degraded mode without writing anything to disk. |
| **`dump-lun <disks...>`** | `--offset <BYTES>` *(default: `0`, accepts `0x...` hex)*<br>`--length <BYTES>` *(required, accepts `0x...` hex)*<br>`-o / --output <FILE>` *(required)* | Exports a raw virtual LUN byte range (thin unallocated clusters return zeros) for external tools (`7-Zip`, `SleuthKit`, Linux loop mount, HFS+/APFS/exFAT recovery). |
| **`verify-parity <disks...>`** | `--zone <N>` *(optional)*<br>`--samples <N>` *(default: `32`)* | Samples mirrors, horizontal `P` XOR (`HStripe*`), and full `P+Q` Row-Diagonal Parity (`DRStripe*`) across all active zones (or one specific `--zone`). Reports `[INCONCLUSIVE]` / `[READ-ERR]` and exits `2` when degraded disks or read errors prevent clean verification. Note: unwritten regions in lazily allocated tail/metadata zones normally show mismatches while fully written data zones pass 100%. |
| **`inspect-journal`** | `--hib-dir <DIR>` *(optional)*<br>`--hib-hdr <FILE>` *(optional)*<br>`--j1-tags <FILE>` *(optional)*<br>`--j1-data <FILE>` *(optional)*<br>`--j2 <FILE>` *(optional)*<br>`--include-clean`<br>`--limit <N>` *(default: `50`; `0` = all)* | Strictly read-only inspector for extracted `/bd0/hibHdr` (with IEEE CRC-32 verification against sibling or explicit dump files), `/bd0/J1TAGS` (replayable writes & UNMAPs sorted by `order`), and `/bd0/J2` (per-disk headers, 64-bit `atomicSetId`, forward-repaired cross-disk sets, and physical sector transactions). See [`journals-and-hibernation.md`](../beyondraid/journals-and-hibernation.md). |

---

## 3. All Options for `tools/dump_drobo_disks.py` (Windows Disk Dumper)

Run from an **Administrator** PowerShell / Command Prompt:

| Flag | Type / Default | Purpose |
|---|---|---|
| `--list` | flag | Read-only scan of all attached Windows `PhysicalDrive0..23`; prints size, model, serial, and highlights BeyondRAID drives (`LD #`, `PackUUID`, `DATA HDD` vs `CACHE SSD`). Never writes or dumps. |
| `--auto` | flag | Automatically selects all detected BeyondRAID data HDDs (safely skips your Windows OS drive and non-BeyondRAID disks). |
| `--include-cache` | flag | Used with `--auto` to also dump the detected BeyondRAID underside mSATA accelerator cache SSD into `Cache ssd/`. |
| `--drives <N...>` | `int+` | Manually specify Windows `PhysicalDrive` numbers (e.g., `--drives 1 2 3 4 5`). Still checks for a BeyondRAID LBA 0 `DIS` header and refuses non-BeyondRAID drives unless forced. |
| `--dest <DIR>` | path | Destination folder where `Disk 1 of N\...img` subdirectories are written. Make sure destination free space ≥ total raw capacity of all selected drives! |
| `--sha256` | flag | Computes and writes a `.sha256` checksum file alongside every `.img` during the dump pass (no second disk read required). |
| `--yes` | flag | Skips the interactive `[y/N]` confirmation prompt (for unattended scripts). |
| `--force-non-beyondraid` | flag | Overrides the LBA 0 `DIS` safety stop when using `--drives` (ONLY use if a drive's LBA 0 header is damaged and you are 100% sure of its `PhysicalDrive` number!). |

---

## 4. End-to-End Ground-Truth Verification Script (`verify_live_pack.py`)

If you are testing your own Drobo disk dumps against a known folder of original files:

```powershell
# Healthy + all single-disk drops:
python beyondraid/tests/verify_live_pack.py `
  --ground-truth D:\Recovery_Test `
  --remote-root /Shares/Public/Recovery_Test `
  --disks D:\DroboDump\disk1.img D:\DroboDump\disk2.img D:\DroboDump\disk3.img D:\DroboDump\disk4.img D:\DroboDump\disk5.img

# Add --test-double-drop on Dual Disk Redundancy (DDR) packs to test EVERY 2-disk failure pair:
python beyondraid/tests/verify_live_pack.py `
  --ground-truth D:\Recovery_Test `
  --test-double-drop `
  --disks D:\DroboDump\disk1.img D:\DroboDump\disk2.img D:\DroboDump\disk3.img D:\DroboDump\disk4.img D:\DroboDump\disk5.img
```

---

## 5. Related Documentation

- [**Complete Tools CLI & Passthrough Wiki (`tools/CLI-REFERENCE.md`)**](../../tools/CLI-REFERENCE.md) — Every flag, variable, and passthrough command for ALL scripts in `tools/`
- [**Data Recovery & Safe Disk Imaging Guide**](data-recovery.md) — Golden rules & step-by-step walkthrough
- [**BeyondRAID Compatibility Matrix**](../beyondraid/compatibility-matrix.md) — Verified devices, firmware versions, drive counts & redundancy modes
- [**BeyondRAID On-Disk Format (Verified Spec)**](../beyondraid/on-disk-format.md) — Complete binary format & RDP `P+Q` math
