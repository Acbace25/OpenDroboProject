# Hardware-Free BeyondRAID Data Recovery & Safe Imaging Handbook

> **Take a breath — if your Drobo chassis died (dead power supply, blinking green/red lights, stuck fan, or dead motherboard), your data on the hard drives is almost certainly still intact.**
>
> You do **NOT** need to buy an overpriced used Drobo chassis or pay commercial data-recovery fees. OpenDroboProject reads your surviving drives **strictly read-only** on any Windows, macOS, or Linux PC — in **any bay order**, across **mixed drive sizes**, even with **1 or 2 failed drives** — using zero external Python dependencies (`Python 3.10+`) or our standalone GitHub Release executables!

- **1-Click Caddy Launchers:** [`beyondraid/recovery/launchers/README.md`](../../beyondraid/recovery/launchers/README.md)
- **Full Recovery Engine Showcase:** [`beyondraid/recovery/README.md`](../../beyondraid/recovery/README.md)
- **Every CLI Flag & Multi-Bay Command:** [`recovery-cli-reference.md`](recovery-cli-reference.md)
- **Verified Models & Drive-Count Matrix (`91/91` Live Hardware SHA-256 Match):** [`../beyondraid/compatibility-matrix.md`](../beyondraid/compatibility-matrix.md)

---

## Quick Decision Flowchart — What Should I Do Right Now?

```mermaid
flowchart TD
    START["My Drobo died or won't mount"] --> Q1{"Are any drives clicking,\nthrowing I/O errors,\nor 8+ years old?"}
    Q1 -- "YES (be extra safe!)" --> CLONE["Path A: Clone-First Workflow\nDump drives read-only to .img files\n(Windows: dump_drobo_disks.py\nLinux/macOS: gnu ddrescue)"]
    Q1 -- "NO (healthy drives,\nchassis/PSU/PMU died)" --> Q2{"Do you have a DIFFERENT\nworking Drobo 5N/5N2/5D?"}
    CLONE --> RECOVER["Run Recovery Strictly on .img Clones\n(Desktop GUI, R:\\ / Finder / NBD, or CLI)"]
    Q2 -- "YES (optional shortcut)" --> SUPER["Path B: SuperCompatible Cross-Chassis\nFlash ODP-CF+SUPERCOMPATIBLE & browse\nvia tools/drobo_5n_remote_mount.py"]
    Q2 -- "NO (standard PC / USB caddy)" --> Q3{"Which OS is your PC?"}
    Q3 -- "Windows 10/11" --> WIN["1-Click: recover_windows.bat (Admin)\nMounts read-only R:\\ drive in Explorer\n(or launch Desktop GUI)"]
    Q3 -- "macOS (Apple Silicon / Intel)" --> MAC["1-Click: recover_macos.command\nMounts read-only in Finder (zero drivers!)\n(or launch Desktop GUI)"]
    Q3 -- "Linux" --> LIN["1-Click: sudo bash recover_linux.sh\nExposes strictly read-only /dev/nbd0\n(mount ext4 / NTFS / HFS+ / exFAT / APFS)"]
```

---

## 1. Six Golden Safety Rules (Read Before Plugging Anything In!)

> [!CAUTION]
> Follow these six rules and you will never make a bad situation worse:
>
> 1. **NEVER click "Initialize" or "Format Disk" when Windows / macOS pops up!** Your PC's OS does not understand raw BeyondRAID drives and will offer to initialize/format them the instant you plug them in. **Always click Cancel / Ignore!**
> 2. **NEVER put drives back into a working Drobo after an accidental delete or format:** BeyondRAID's background `ClusterScavenger` reads your filesystem's free-space bitmap and permanently unmaps freed blocks in place. Keep drives out of live Drobos and work strictly read-only on a PC.
> 3. **Bay order does NOT matter:** Every drive stores its own `Pack UUID` and Logical Disk ID (`LD #0, #1, #2, ...`) inside LBA `0` (`DIS`). You can plug drives into your PC or USB caddy in any physical slot order — `scan` and `live-scan` sort everything automatically.
> 4. **What about the underside mSATA Accelerator Cache SSD (`5N` / `5N2` / `5D` / `Mini`)?** Good news: our reverse engineering of `1,777` `BFC-rmrh` cache symbols ([`msata-bfc-cache.md`](../beyondraid/msata-bfc-cache.md)) proved the mSATA SSD is a **read cache** — user files are **never stranded exclusively on the mSATA SSD**. You can recover 100% of your files from the spinning HDDs alone (and if you DO connect the mSATA SSD too, our recovery engine recognizes its `LBA 8` `DIS` signature and handles it safely).
> 5. **If ANY drive is clicking, slow, or has SMART bad sectors, clone to `.img` first!** Disconnect the physical drives once cloned and run recovery strictly on the `.img` copies — and keep your GNU `ddrescue` `.map` files so OpenDroboProject can automatically reconstruct unreadable sectors from BeyondRAID parity!
> 6. **Everything in `beyondraid.recovery` is strictly READ-ONLY:** Files and raw disks are opened read-only (`O_RDONLY` / `rb`), and our unit tests include automated SHA-256 zero-write assertions proving not a single byte on your drives is modified.

---

## 2. Choose Your Recovery Method (At a Glance)

| Method | Best For | Filesystems Supported | Needs Admin / `sudo`? |
|---|---|---|---|
| **1. 1-Click Virtual Drive Launcher** (`recover_windows.bat` / `recover_macos.command` / `recover_linux.sh`) | Fastest path — browse and drag-drop recovered files in **Explorer (`R:\`)**, **Finder**, or Linux `/mnt` | Native `ext4`, `NTFS`, `HFS+/HFSX`, `exFAT` *(+ `APFS` via Linux `/dev/nbd0`!)* | Only for live raw disks (not needed for `.img` files) |
| **2. Point-and-Click Desktop GUI** (`python -m beyondraid.recovery gui` or `.exe`/`.app` release) | Visual folder tree, single-click file/folder extraction, SHA-256 check, testing missing bays | Native `ext4`, `NTFS`, `HFS+/HFSX`, `exFAT` | Only for live raw disks |
| **3. Clone-First + CLI / `ddrescue`** (`dump_drobo_disks.py` or `ddrescue` + `beyondraid.recovery`) | **Failing, clicking, or irreplaceable drives** — clone once, then recover safely offline forever | All above + `--ddrescue-map` bad-sector parity healing | Yes (for raw imaging) |
| **4. Dead-Chassis Virtual Drobo (RO)** (`emulation/virtual_drobo.py --legacy-auto`) | See your dead Drobo's drives, capacity & health live inside **Official or OpenDrobo Dashboard** strictly read-only + RO NBD! | Exposes raw LUN via Read-Only NBD (`10809`) | Only for live raw disks |
| **5. SuperCompatible Cross-Chassis Bridge** ([`supercompatible-cross-model-guide.md`](supercompatible-cross-model-guide.md)) | You own a *different* working Drobo (e.g. dead 5D pack → working 5N/5N2, or dead 5N pack → working 5D) | Mounts foreign `NTFS`/`ext4`/`HFS+`/`exFAT` right to Explorer `R:\`! | Only for `--das-auto` |

---

## 3. What Hardware Do You Need to Connect the Drives?

You need a way to attach at least **`N - 1`** drives (for Single Disk Redundancy / SDR) or **`N - 2`** drives (for Dual Disk Redundancy / DDR) at once — **OR** even a **single-bay USB-to-SATA dock** if you clone each drive one by one to `.img` files on a large backup disk!

- **Best option (5-bay or 8-bay arrays):** Direct motherboard SATA ports OR a **non-RAID ("JBOD / Individual Disks") multi-bay USB 3.0 / eSATA enclosure** (e.g., 4-bay or 5-bay Sabrent / Terramaster / Mediasonic JBOD dock).
- **Avoid:** Hardware-RAID enclosures set to RAID-0/5/JBOD-span (they overwrite or hide sector 0!), and unpowered USB hubs. Each drive must appear to your OS as its own separate disk (`PhysicalDrive1`, `PhysicalDrive2`, … or `/dev/sdb`, `/dev/sdc`, …).
- **Single-bay dock trick (Zero multi-bay dock required!):** Plug in Drive 1 → dump to `disk1.img` → unplug → plug in Drive 2 → dump to `disk2.img` → repeat for all drives → run `beyondraid.recovery` against your `.img` folder!

---

## 4. Step-by-Step Recovery Walkthroughs (Windows, macOS & Linux)

### Option 1 — Windows 10 / 11 (Zero Drivers, Mounts as `R:\` in File Explorer!)

1. Plug your surviving Drobo drives into your PC / USB-SATA dock. **Click Cancel if Windows asks to Initialize or Format any disk!**
2. **Easiest (1-click):** Right-click [`beyondraid/recovery/launchers/recover_windows.bat`](../../beyondraid/recovery/launchers/recover_windows.bat) → **Run as administrator**.
   - Auto-scans every `PhysicalDrive` strictly read-only, groups drives by `Pack UUID`, and mounts your files as **`R:\`** in Windows File Explorer (plus a built-in local browser download page at **`http://127.0.0.1:8089/`** for files larger than Windows WebClient's 50 MB limit!).
3. **Or use the Desktop GUI** (or download `OpenDrobo-Recovery-GUI-win64.exe` from GitHub Releases):
   ```powershell
   # Run in an Administrator PowerShell for live disks (standard PowerShell for .img files):
   python -m beyondraid.recovery gui
   ```
4. **Or direct CLI mount / extraction:**
   ```powershell
   # Scan live attached drives (strictly read-only):
   python -m beyondraid.recovery live-scan

   # Mount directly as R:\ (read-only) OR extract straight to D:\Recovered:
   python -m beyondraid.recovery mount --live-disks --drive R:
   python -m beyondraid.recovery extract --live-disks --remote-path / -o D:\Recovered
   ```

### Option 2 — macOS (Apple Silicon & Intel — Zero Kernel Extensions!)

1. Plug your Drobo drives into your Mac via a JBOD USB-C / Thunderbolt dock. **Click Ignore if macOS says "The disk you attached was not readable by this computer"!**
2. **Easiest (1-click):** Double-click [`beyondraid/recovery/launchers/recover_macos.command`](../../beyondraid/recovery/launchers/recover_macos.command) *(first time: right-click → Open)*, OR run in Terminal:
   ```bash
   bash beyondraid/recovery/launchers/recover_macos.sh
   ```
   - Uses native `diskutil list -plist physical` to discover BeyondRAID disks and mounts your volume strictly read-only straight into **Finder** via built-in `mount_webdav -i -o rdonly` (supports `ext4`, `NTFS`, `HFS+/HFSX`, and `exFAT` with zero third-party FUSE drivers!).
3. **Or Desktop GUI / CLI:**
   ```bash
   sudo python3 -m beyondraid.recovery gui
   sudo python3 -m beyondraid.recovery live-scan
   sudo python3 -m beyondraid.recovery extract --live-disks --remote-path / -o ~/RecoveredDrobo
   ```

### Option 3 — Linux (Full Block-Level `/dev/nbd0` Mount — Including `APFS`, `ext4`, `NTFS`, `HFS+`, `exFAT`!)

1. Plug your drives in (`lsblk -o NAME,SIZE,MODEL,SERIAL` — do **not** mount raw disks!).
2. **Easiest (1-click):**
   ```bash
   sudo bash beyondraid/recovery/launchers/recover_linux.sh
   ```
   - Exposes your reconstructed virtual Drobo LUN strictly read-only at **`/dev/nbd0`** (enforcing `blockdev --setro` and read-only mount flags) so Linux's own kernel filesystem drivers (`ext4`, `ntfs3`/`ntfs-3g`, `hfsplus`, `exfat`, or `apfs-fuse`) mount your volume natively!
3. **Or zero-NBD native Python CLI / GUI (works even in containers without `nbd.ko`):**
   ```bash
   sudo python3 -m beyondraid.recovery live-scan
   sudo python3 -m beyondraid.recovery ls -r -p / --live-disks
   sudo python3 -m beyondraid.recovery extract --live-disks --remote-path /Shares/Public -o /mnt/backup/recovered
   ```

---

## 5. Clone-First Safe Disk Imaging (Recommended for Aging or Failing Drives!)

If your drives are old, clicking, throwing read errors, or hold irreplaceable family/business data, **always image every drive to `.img` files first**, disconnect the physical drives safely, and recover only from the clones.

### Windows — Built-In Parallel Raw Disk Dumper (`tools/dump_drobo_disks.py`)
Run from an **Administrator PowerShell / Command Prompt** (works for 2-, 3-, 4-, 5-, and 8-bay arrays, refuses to touch your Windows OS drive, and automatically skips non-BeyondRAID disks!):

```powershell
# 1. Safely list all PhysicalDrives and highlight detected BeyondRAID disks (zero writes!):
python tools/dump_drobo_disks.py --list

# 2. Auto-detect all BeyondRAID HDDs and dump them in parallel to D:\DroboDump:
python tools/dump_drobo_disks.py --auto --sha256 --dest D:\DroboDump

#    Optional: add --include-cache if you also attached the underside mSATA SSD:
python tools/dump_drobo_disks.py --auto --include-cache --sha256 --dest D:\DroboDump

# 3. Or specify explicit PhysicalDrive numbers (e.g., 4-bay dock on PhysicalDrive 3..6):
python tools/dump_drobo_disks.py --drives 3 4 5 6 --sha256 --dest D:\DroboDump
```

### Linux / macOS — GNU `ddrescue` (Gold Standard for Bad Sectors!)
`ddrescue` skips bad sectors on the first fast pass and retries them afterward, recording exact unreadable byte ranges in a `.map` file that **OpenDroboProject reads directly (`--ddrescue-map`) to heal bad sectors using BeyondRAID parity!**

```bash
# 1. Identify devices (DO NOT mount any partitions!):
lsblk -o NAME,SIZE,MODEL,SERIAL

# 2. Clone each drive read-only with a persistent mapfile (re-runnable if interrupted!):
sudo ddrescue -d -r3 /dev/sdb /mnt/backup/drobo_disk0.img /mnt/backup/drobo_disk0.map
sudo ddrescue -d -r3 /dev/sdc /mnt/backup/drobo_disk1.img /mnt/backup/drobo_disk1.map
sudo ddrescue -d -r3 /dev/sdd /mnt/backup/drobo_disk2.img /mnt/backup/drobo_disk2.map
```

Once cloning finishes, power down and unplug the original physical drives, then run recovery on your `.img` folder:
```bash
python3 -m beyondraid.recovery mount --folder /mnt/backup --drive R:   # Windows
python3 -m beyondraid.recovery gui /mnt/backup/drobo_disk*.img         # Win / macOS / Linux GUI
```

---

## 6. Real-World Failure Playbooks (Copy-Paste Recipes)

### Playbook A — Healthy Drives From a Dead Chassis (2 to 8 Bays, Mixed Sizes)
```bash
# 1. Inspect pack health, LUN size, TI0Z-MA alignment & detected filesystem:
python -m beyondraid.recovery inspect disk0.img disk1.img disk2.img disk3.img

# 2. List all files recursively:
python -m beyondraid.recovery ls -r -p / disk0.img disk1.img disk2.img disk3.img

# 3. Extract everything cleanly:
python -m beyondraid.recovery extract --remote-path / -o D:\Recovered disk0.img disk1.img disk2.img disk3.img
```

### Playbook B — 1 Failed Drive (SDR or DDR) OR 2 Failed Drives (DDR)
Simply pass the **surviving** drives! BeyondRAID's `ZoneTabl` tells our engine which Logical Disk IDs (`LD #`) are missing, and our engine automatically reconstructs missing blocks via Mirrors (`Mirrored`/`Mirrored3`/`MStripe4`/`MStripe8`), Horizontal XOR (`HStripe3..9`), or Row-Diagonal Parity `P+Q` (`DRStripe4/5/6/8/10`):
```bash
# Example: 5-bay Drobo 5N / 5D in DDR mode with TWO completely dead drives (only 3 survivors left!):
python -m beyondraid.recovery inspect survivor1.img survivor2.img survivor3.img
python -m beyondraid.recovery extract --remote-path / -o D:\Recovered survivor1.img survivor2.img survivor3.img

# Want to prove a single- or double-drive failure survives before trusting a backup? Simulate drops:
python -m beyondraid.recovery hash --drop-ld 0 --drop-ld 2 --remote-path /Important.zip disk*.img
```

### Playbook C — Drive With Bad Sectors (GNU `ddrescue` Mapfile Parity Healing!)
First run `scan` to see which `LD #` corresponds to the damaged `.img`, then attach its `.map` file so unreadable sectors are healed seamlessly from mirrors/parity:
```bash
python -m beyondraid.recovery scan disk0.img disk1.img disk2.img disk3.img
# Suppose disk2.img is LD #2:
python -m beyondraid.recovery extract \
  --ddrescue-map 2=disk2.map \
  --remote-path / -o D:\Recovered \
  disk0.img disk1.img disk2.img disk3.img

# If two overlapping disks have bad sectors in the exact same stripe, add --tolerate-read-errors
# to zero-fill ONLY the genuinely unrecoverable 512 B sectors and still recover all other files:
python -m beyondraid.recovery extract \
  --ddrescue-map 2=disk2.map --tolerate-read-errors \
  --remote-path / -o D:\Recovered \
  disk0.img disk1.img disk2.img disk3.img
```

### Playbook D — Dirty Power Cut / Damaged Metadata (`hibHdr`, `J1`/`J2`, Backup `RMMD`/`ZoneTabl`)
- **If a drive's primary LBA 1152 `RMMD` or newest `ZoneTabl` was torn:** `beyondraid.recovery` automatically checks backup `RMMD` replicas and all 3 `ZoneTabl` copies (`--rmmd-source auto`). You can also override explicitly with `--rmmd-source backup` or `--backup-zonetable` / `--force-zis-seq <SEQ>`.
- **If you also backed up the Drobo's internal eUSB DOM (`/bd0/hibHdr`, `J1`, `J1TAGS`, `J2`):** Pass `--hib-dir` to replay pending write-journal blocks strictly read-only in memory:
  ```bash
  python -m beyondraid.recovery inspect-journal --hib-dir D:\DroboDOM
  python -m beyondraid.recovery extract --hib-dir D:\DroboDOM --remote-path / -o D:\Recovered disk*.img
  ```

### Playbook E — Unlabeled / Mixed Drives From Multiple Drobos (or After a Reset)
Never guess which drives belong together — `scan` groups drives by exact 16-byte `Pack UUID` and flags `DATA HDD` vs `CACHE SSD`:
```bash
python -m beyondraid.recovery scan D:\MysteryDrives\*.img
```

### Playbook F — Filesystem Support Matrix (`ext4`, `NTFS`, `HFS+/HFSX`, `exFAT`, `APFS`)

| Drobo / Host Filesystem | Native Python GUI / CLI / `R:\` / Finder? | Notes |
|---|:---:|---|
| **`ext4`** (Drobo `5N`, `5N2`, `B800fs`, `B810n`, `FS`) | ✅ **Built-in Native** | Zero drivers on Windows, macOS & Linux (`53/53` live 5N SHA-256 verified) |
| **`NTFS`** (Drobo `5D`, `5D3`, `5C`, `Mini`, `Gen3`, `8D`, `S`, `Gen2` on Windows) | ✅ **Built-in Native** | Automatically handles `TI0Z-MA` (+8-sector DAS shift), `64 TiB` thin LUNs & skips Windows MSR Part 0 (`40/40` live 5D SHA-256 verified) |
| **`HFS+` / `HFSX`** (Drobo DAS formatted on macOS) | ✅ **Built-in Native** | Supports case-sensitive `HFSX`, Extents Overflow B-Trees, and partial leaf recovery |
| **`exFAT`** (Cross-platform Drobo DAS) | ✅ **Built-in Native** | Supports `ActiveFat`, `ValidDataLength` zero-fill, and UTF-16LE supplementary-plane filenames |
| **`APFS`** (Modern macOS DAS) | ✅ Via Linux `/dev/nbd0` (`recover_linux.sh`) or `dump-lun` | Mount `/dev/nbd0` read-only with `apfs-fuse`, or export partition slice with `dump-lun` |

### Playbook G — Your Drobo Still Boots (Grabbing Data Safely & Decrypting Diagnostics)
- **Hidden Read-Only Lock (`Ctrl+Alt+Shift+R`):** If your Drobo still powers on and you want to copy files off without `ClusterScavenger` touching the pack, see Drobo's stock Read-Only hotkey & `/bd0/FlashConfigData` in [`cross-chassis-and-migration.md`](../beyondraid/cross-chassis-and-migration.md#path-1--stock-hardware-read-only-lock-ctrlaltshiftr-or-bd0flashconfigdata-zero-firmware-patching).
- **Decrypting Diagnostics / Crashlogs:** Use [`tools/decrypt-drobo-diags/`](../../tools/decrypt-drobo-diags/README.md) on `*_d.zip` bundles or DOM `crashlog-*` files to inspect `ZoneTable.txt` and `EventLog.txt` ([`diagnostics-format.md`](../beyondraid/diagnostics-format.md)).
- **Dead Motherboard (`0xF32C = 0x0000`, constant fan + blinking rear LED)?** You can often revive the chassis itself after recovering your data! See [`devices/pmu/armada-xp-msp430f2252/README.md`](../../devices/pmu/armada-xp-msp430f2252/README.md).

---

## 7. Troubleshooting & FAQ

| Problem / Symptom | Cause & Instant Fix |
|---|---|
| **Windows Explorer says `"File size exceeds the limit"` copying files `> 50 MB` from `R:\`** | Windows WebClient service caps WebDAV downloads at 50 MB by default. **Fix:** Either open **`http://127.0.0.1:8089/`** in your web browser (shown in the launcher window — unlimited file sizes at full speed!), OR use `beyondraid.recovery extract` / `gui`! |
| **`PermissionError` / `"Access is denied"` on Windows live disks** | Windows blocks raw `\\.\PhysicalDriveN` reads unless elevated. **Fix:** Right-click `recover_windows.bat` or PowerShell → **Run as administrator**. |
| **USB multi-bay dock only shows 1 drive or shows wrong capacity** | Some RAID-capable enclosures default to hardware RAID or hide drives behind a non-JBOD mode. **Fix:** Flip the dock's switch to **Individual / JBOD / PM** mode (never press "Format/Reset"!) or plug drives directly into motherboard SATA ports. |
| **Pack has multiple partitions or multiple LUNs (DroboPro / B800i / B810i / B1200i / >16 TB DAS)** | Pass `--lun <N>` (default `0`) and/or `--partition <N>` (shown in `inspect`) to browse additional volumes. |
| **`inspect` warns about a `CACHE SSD` with `DIS` at `LBA 8`** | Completely normal for Drobo 5D / 5N mSATA SSDs! Our engine automatically skips the cache SSD for data recovery and reconstructs everything from the HDDs. |
| **Want to verify every single recovered file is bit-for-bit intact?** | Run `python -m beyondraid.recovery verify-parity disk*.img` (checks mirrors, `P` XOR, and `P+Q` RDP parity across zones) and `python -m beyondraid.recovery hash --remote-path /path/to/file disk*.img` to compare SHA-256 digests! |
