# Hardware-Free BeyondRAID Data Recovery & Safe Disk Imaging Guide

This guide explains the **mandatory two-step recovery workflow** when your Drobo hardware has died or failed — **ALWAYS dump your physical drives to read-only `.img` clones first, then run recovery ONLY against the `.img` copies** so your original drives are never at risk.

---

## 1. Golden Rules Before Touching Any Real Drobo Drives

> **WARNING — READ BEFORE CONNECTING OR POWERING ON DRIVES WITH IMPORTANT DATA**
>
> 1. **Never put drives needing recovery back into a live Drobo (or leave them running after accidental delete/format):** BeyondRAID's background `ClusterScavenger` peeks directly into host filesystem metadata (ext4/NTFS/HFS+) and asynchronously unmaps freed blocks from its **in-place logical Block Map**. Even brief runtime can permanently destroy recovery chances.
> 2. **Always work on `.img` clones, NEVER directly on original drives:** Connect your drives to a PC via direct SATA or an external multi-bay USB/SATA drive caddy, dump every drive read-only into `.img` files first, disconnect your original drives safely, and run `beyondraid.recovery` **strictly against the `.img` copies**.
> 3. **Never initialize or format drives when Windows Disk Management pops up!** Windows does not understand BeyondRAID and may prompt you to initialize/format a newly attached drive — always click **Cancel**!
> 4. **Include the underside mSATA Accelerator Cache SSD (if installed):** On the Drobo 5N/5D, the mSATA cache SSD is registered as a BeyondRAID Logical Disk and may hold dirty cached blocks after an unexpected failure. Clone it alongside the 3.5" drives if possible.
> 5. **Bay order does not matter:** Logical Disk IDs (`LD #0, #1, #2, ...`) and Pack UUIDs are stored inside each drive's LBA 0 `DIS` sector. You can attach drives in any order — `scan` and `inspect` identify and group them automatically.

---

## 2. Step 1 — Dump Every Physical Drive Read-Only to `.img` Files

### Option A — Windows (Ready-Made Multi-Bay Parallel Dumper Included!)
Use [`tools/dump_drobo_disks.py`](../../tools/dump_drobo_disks.py) from an **Administrator PowerShell / Command Prompt** (works for **any** bay count: 2-bay, 3-bay, 4-bay, 5-bay, 8-bay, plus optional mSATA cache SSD!):

```powershell
# 1. Safely list all attached PhysicalDrives and auto-identify which ones are BeyondRAID disks (no writes!)
python tools/dump_drobo_disks.py --list

# 2. Auto-detect all attached BeyondRAID HDDs and dump them in parallel to D:\DroboDump
#    (creates "Disk 1 of N", "Disk 2 of N", ... and refuses to touch your Windows OS drive!)
python tools/dump_drobo_disks.py --auto --dest D:\DroboDump

#    Add --include-cache if you also connected the underside mSATA cache SSD,
#    and --sha256 to save SHA-256 checksums alongside every .img:
python tools/dump_drobo_disks.py --auto --include-cache --sha256 --dest D:\DroboDump

# 3. Or specify explicit Windows PhysicalDrive numbers (e.g., 4-bay caddy on PhysicalDrive 3..6):
python tools/dump_drobo_disks.py --drives 3 4 5 6 --dest D:\DroboDump
```

### Option B — Linux / macOS (`ddrescue` — Recommended for Failing / Weak Drives)
If any drive has bad sectors, `gnu ddrescue` on Linux is ideal because it skips bad sectors on the first pass and retries them afterward:

```bash
# Identify devices (DO NOT mount any partitions!)
lsblk -o NAME,SIZE,MODEL,SERIAL

# Image each drive read-only with a resume mapfile
sudo ddrescue -d -r3 /dev/sdb /mnt/backup/drobo_disk1.img /mnt/backup/drobo_disk1.map
sudo ddrescue -d -r3 /dev/sdc /mnt/backup/drobo_disk2.img /mnt/backup/drobo_disk2.map
sudo ddrescue -d -r3 /dev/sdd /mnt/backup/drobo_disk3.img /mnt/backup/drobo_disk3.map
```

Once your `.img` clones are finished, **power down and disconnect your original Drobo drives** so they stay completely untouched.

---

## 3. Step 2 — Recover Files From Your `.img` Copies (`beyondraid/recovery/`)

OpenDroboProject's zero-dependency Python 3 recovery tool ([`beyondraid/recovery/`](../../beyondraid/recovery/)) reads your `.img` clones strictly read-only — supporting **both Drobo 5N (`ext4`) AND Drobo 5D (`NTFS`, including `TI0Z-MA` alignment & mixed drive sizes)**, SDR & DDR, and degraded 1-disk & 2-disk parity reconstruction!

### Option A — Desktop File-Browser GUI (Zero Dependencies — Windows / macOS / Linux!)
Want a point-and-click window to pick your `.img` dumps in File Explorer, browse folders visually, verify SHA-256, and extract files straight to local disk? Launch the built-in desktop GUI:

```powershell
python -m beyondraid.recovery gui
```

### Option B — Command-Line Interface (CLI)

```powershell
# 1. Unsure which .img files belong to the same pack? Scan & auto-group by Pack UUID:
python -m beyondraid.recovery scan disk1.img disk2.img disk3.img disk4.img

# 2. Inspect pack metadata, CRCs, disks, LUNs, TI0Z-MA alignment, partitions, and ext4/NTFS label:
python -m beyondraid.recovery inspect disk1.img disk2.img disk3.img disk4.img

# 3. Browse files inside the ext4 or NTFS volume directly (auto-skips Windows MSR Part 0!):
python -m beyondraid.recovery ls -r -p / disk1.img disk2.img disk3.img

# 4. Extract your files safely to a destination folder:
python -m beyondraid.recovery extract --remote-path /Shares/Public -o D:\Recovered disk1.img disk2.img disk3.img

# 5. Or export a raw LUN byte range for external HFS+/APFS/exFAT tools:
python -m beyondraid.recovery dump-lun --offset 0x100000 --length 0x40000000 -o part_slice.img disk1.img disk2.img disk3.img
```

*(Bonus: If your Drobo chassis still boots and you need to pull data safely from the unit itself, see Drobo's hidden **`Ctrl+Alt+Shift+R`** Read-Only hotkey and `/bd0/FlashConfigData` in [`cross-chassis-and-migration.md`](../beyondraid/cross-chassis-and-migration.md#path-1--stock-hardware-read-only-lock-ctrlaltshiftr-or-bd0flashconfigdata-zero-firmware-patching).)*

See the full [**Compatibility Matrix**](../beyondraid/compatibility-matrix.md) for verified models, firmware versions, and disk-pack configurations, and the [**Complete Recovery CLI & Dumper Command Reference**](recovery-cli-reference.md) for copy-pasteable 2-, 3-, 4-, 5-, and 8-bay commands plus every supported flag and option.

---

## 4. Optional — Decrypting Drobo Diagnostics (If the Drobo Still Boots)

If a Drobo 5N is still reachable over LAN (or you copied crashlogs from its internal USB Disk-on-Module):
- Use the archived official Go diagnostic decryptor right inside [`tools/decrypt-drobo-diags/`](../../tools/decrypt-drobo-diags/README.md) to decrypt `*_d.zip` bundles or `Crashlogs/crashlog-*` files.
- Decrypted `ZoneTable.txt`, `EventLog.txt`, and `vxLockedDiags.txt` provide an extra ground-truth map of active zones and redundancy modes (see [`diagnostics-format.md`](../beyondraid/diagnostics-format.md) and [`zone-table-spec.md`](../beyondraid/zone-table-spec.md)).
