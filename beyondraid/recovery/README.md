# OpenDrobo BeyondRAID Recovery Engine (`beyondraid/recovery/`)

> ⭐ **New Here With a Dead Drobo?** Start with our step-by-step [**Hardware-Free Data Recovery Handbook (`docs/guides/data-recovery.md`)**](../../docs/guides/data-recovery.md) (decision flowchart, Golden Rules, Windows/macOS/Linux walkthroughs, clone-first `ddrescue`, 7 failure playbooks & FAQ!).

**World-first free, open-source, hardware-free BeyondRAID data recovery & live plug-and-play virtual drive engine** — written in **100% pure Python 3.10+ stdlib** (zero `pip install`, zero proprietary drivers, zero Drobo chassis required!).

> **Why this is a breakthrough (`v1.5+` Headline Feature):** If your Drobo chassis dies (dead power supply, dead MSP430 PMU battery lockup, fried mainboard), you can pull your drives out, plug them into **any regular Windows, Linux, or macOS PC using an external multi-bay USB/SATA caddy** (in **any bay order**, even with **1 drive missing in SDR** or **2 drives missing in DDR**!), and mount your entire **Drobo NAS (`ext4`) OR Drobo DAS (`NTFS`, `HFS+`/`HFSX`, `exFAT`)** array as a **read-only drive letter (`R:\` on Windows File Explorer or `/dev/nbd0` on Linux)** in seconds — **completely free and strictly read-only!**

---

## 1. Choose Your Recovery Method (4 Easy Ways)

| Method | Best For | OS Support | How to Launch |
|---|---|---|---|
| **1. Plug-and-Play External Caddy Launchers** *(Easiest!)* | Dead Drobo chassis — drives plugged directly into a USB/SATA dock or PC SATA ports | **Windows** & **Linux** | Windows: Right-click [`launchers/recover_windows.bat`](launchers/recover_windows.bat) → **Run as administrator**<br>Linux: `sudo bash beyondraid/recovery/launchers/recover_linux.sh` |
| **2. Stage 4A Read-Only Virtual Drive (`mount`)** | Browsing & dragging files straight out of **Windows File Explorer (`R:\`)**, **macOS Finder**, or **Linux `/mnt/opendrobo`** (even reading a Linux `ext4` 5N pack on Windows!) | **Windows**, **Linux**, **macOS** | `python -m beyondraid.recovery mount --live-disks --drive R:` *(or `--folder D:\DroboDump`)* |
| **3. Desktop Recovery GUI (`gui`)** | Visual folder browsing, copying **multi-gigabyte files** (bypasses Windows WebClient's 50 MB limit!), SHA-256 verification, and simulated failed-drive testing | **Windows**, **Linux**, **macOS** | `python -m beyondraid.recovery gui` *(or `python beyondraid/recovery/gui.py` directly!)* |
| **4. Scriptable Recovery CLI** | Headless servers, forensic imaging, `Pack UUID` grouping (`scan`), parity checking, `EventLog` dumps, and raw `dump-lun` exports | **Windows**, **Linux**, **macOS** | `python -m beyondraid.recovery <command> ...` *(or `python beyondraid/recovery/cli.py` directly!)* |

> [!WARNING]
> **CRITICAL SAFETY RULES:**
> 1. **NEVER click "Initialize Disk" or "Format"** if Windows Disk Management or macOS prompts you when plugging in raw Drobo drives — click **Cancel** immediately!
> 2. **If any drive is clicking, slow, or showing S.M.A.R.T. pending/reallocated sectors**, clone all drives read-only to `.img` files first (`python tools/dump_drobo_disks.py --auto --dest D:\DroboDump`) and run recovery strictly on the `.img` copies!
> 3. **100% Strictly Read-Only:** Every module in `beyondraid/recovery/` opens disks `rb` only, rejects NBD `WRITE`/`TRIM`/`WRITE_ZEROES` with `NBD_EPERM`, and rejects WebDAV `PUT`/`DELETE`/`MKCOL`/`MOVE`/`COPY`/`PROPPATCH` with `403 Forbidden`.

---

## 2. Folder Organization & Module Architecture

```text
beyondraid/recovery/
├── README.md                 # This guide — methods, showcase examples & troubleshooting
├── __init__.py               # Public Python API exports
├── __main__.py               # Enables `python -m beyondraid.recovery ...`
│
├── [Core BeyondRAID Engine]
├── crc.py                    # Verified GetCRC (zero-init) & GetGPTCRC (IEEE) checksums
├── models.py                 # Binary decoders: DIS v19 (LBA 0 & 4K LBA 8), RMMD, ZIS, Z0IT, CLT, CATEntry, 30 RAID modes
├── pack.py                   # Order-independent BeyondRaidPack, TI0Z-MA shift, XOR + RDP 2-disk Q solver, 4Kn raw I/O
│
├── [Built-In Read-Only Filesystems]
├── ext4.py                   # Native GPT + ext4 reader (Drobo 5N / 5N2 / FS / B800fs / B810n)
├── ntfs.py                   # Native GPT/MBR + 64 TiB NTFS reader (Drobo 5D / 5C / 5D3 / 8D; 4–128 KiB clusters, MSR skip)
├── hfsplus.py                # Native Apple HFS+ / HFSX reader (Catalog + Extents Overflow B-Trees, UTF-16BE, macOS DAS packs!)
├── exfat.py                  # Native Microsoft exFAT reader (NoFatChain + FAT chains, UTF-16LE, cross-platform DAS packs!)
│
├── [Stage 4A — Live Caddy Discovery & Read-Only Virtual Drives]
├── live_disks.py             # Cross-platform read-only USB/SATA caddy scanner (Win/Linux/macOS, LBA 0 & LBA 8 DIS)
├── nbd.py                    # Pure-Python RFC-compliant Read-Only NBD block server (TCP 10809, NBD_FLAG_READ_ONLY)
├── webdav_mount.py           # Pure-Python RFC 4918 Read-Only WebDAV virtual drive (HTTP 8089, Range 206, Win32 attrs)
├── win_mount.py              # Windows UAC split-token `runas /trustlevel:0x20000` drive mapping & WebClient helpers
│
├── [User Interfaces & Plug-and-Play Launchers]
├── cli.py                    # Full recovery CLI (works via `-m` OR direct `python cli.py`)
├── gui.py                    # Zero-dependency Tkinter Desktop GUI (Live Caddy Scan + 1-Click Virtual Drive Mount!)
└── launchers/
    ├── README.md             # Detailed Windows & Linux external caddy launcher guide
    ├── recover_windows.bat   # 1-click Windows Admin launcher (Scan -> Mount R:\ / GUI / Clone / .img Folder)
    ├── recover_linux.sh      # 1-click Linux sudo launcher (auto /dev/nbd0..15 -> mount -o ro,noload /mnt/opendrobo)
    ├── entry_gui.py          # PyInstaller standalone GUI entry point (used by GitHub Release CI)
    └── entry_cli.py          # PyInstaller standalone CLI entry point (used by GitHub Release CI)
```

---

## 3. Showcase Real-World Examples (Copy & Paste)

### Showcase A: Dead Drobo 5N (`ext4`) Drives Plugged Into a Windows 11 PC Caddy → Native `R:\` Drive!
Even though Windows has **no native `ext4` support**, OpenDrobo mounts your 5N's `ext4` volume straight into Windows File Explorer strictly read-only with **zero drivers**:
```powershell
# 1. Open PowerShell as Administrator & detect your plugged-in Drobo drives:
python -m beyondraid.recovery live-scan

# 2. Mount directly as Read-Only R:\ in Windows File Explorer (+ NBD on TCP 10809):
python -m beyondraid.recovery mount --live-disks --drive R:
```
*(Or simply right-click [`launchers/recover_windows.bat`](launchers/recover_windows.bat) → **Run as administrator** and press `1`!)*

### Showcase B: Mount a Folder of Cloned `.img` Backups as Read-Only `R:\` (No Admin Needed!)
```powershell
# Works as a standard non-admin user on any folder of .img clones (handles spaces in paths!):
python -m beyondraid.recovery mount --folder "D:\DroboDump" --drive R:
```

### Showcase C: Dead Drobo 5D (`NTFS`) or Mac (`HFS+`) Pack on Linux via Read-Only NBD Block Device
```bash
# Automatic 1-command launcher (loads nbd, skips Windows MSR, mounts /mnt/opendrobo strictly ro,noload):
sudo bash beyondraid/recovery/launchers/recover_linux.sh

# Or manually in two terminals:
sudo python3 -m beyondraid.recovery mount --live-disks --mode nbd
sudo modprobe nbd max_part=16
sudo nbd-client 127.0.0.1 10809 /dev/nbd0 -r -N drobo
sudo mount -o ro,noload /dev/nbd0p1 /mnt/opendrobo
```

### Showcase D: Simulate a 2-Disk Failure & Verify SHA-256 Bit-for-Bit Recovery
```powershell
# Drop LD #0 AND LD #2 simultaneously on a DDR pack (exercises DRStripe4/5 RDP Q reconstruction!):
python -m beyondraid.recovery hash --drop-ld 0 --drop-ld 2 --remote-path /Recovery_Test/LargeFiles/large_test_file.bin disk1.img disk2.img disk3.img disk4.img disk5.img
```

### Showcase E: Use as a Python Library in Your Own Tools
```python
from beyondraid.recovery import BeyondRaidPack, NtfsVolume, parse_partitions

with BeyondRaidPack(["disk1.img", "disk2.img", "disk3.img", "disk4.img"]) as pack:
    print(pack.model, pack.pack_uuid.hex(), "ZIS seq:", pack.zone_table.header.sequence)
    part = next(p for p in parse_partitions(pack) if p.first_lba >= 2048)
    vol = NtfsVolume(pack, part.start_byte)
    for path, inode in vol.walk("/"):
        print(f"{'DIR ' if inode.is_dir else 'FILE'} {path} ({inode.size:,} B)")
```

### Showcase F: Recover From Failing / Bad-Sector Drives & Damaged Metadata *(Phase 2.5 — credit `@ricotrevisan`, PR #2)*
If a dying HDD has unreadable sectors (captured via GNU `ddrescue`) or a damaged primary `RMMD` / `ZoneTabl`:
```powershell
# Reconstruct bad sectors automatically from mirrors/parity using GNU ddrescue mapfiles:
python -m beyondraid.recovery extract --ddrescue-map 0=disk0.mapfile --ddrescue-map 2=disk2.mapfile --remote-path /Important -o D:\Recovered disk0.img disk1.img disk2.img disk3.img

# Inspect all RMMD copies & ZoneTabl replicas, or force a backup ZoneTabl / specific ZIS sequence:
python -m beyondraid.recovery inspect --rmmd-source backup disk0.img disk1.img disk2.img
python -m beyondraid.recovery extract --backup-zonetable --remote-path /Important -o D:\Recovered disk0.img disk1.img disk2.img
python -m beyondraid.recovery extract --force-zis-seq 712 --tolerate-read-errors --remote-path /Important -o D:\Recovered disk0.img disk1.img disk2.img
```

---

## 4. Windows Troubleshooting & Pro Tips

- **Why `R:\` didn't appear in Explorer when running as Admin (SOLVED automatically!):** Windows UAC isolates mapped network drives between elevated Admin terminals and the non-elevated Desktop File Explorer. [`win_mount.py`](win_mount.py) automatically maps `R:\` synchronously in the interactive desktop user's session (`/IT` scheduled task with `runas /trustlevel:0x20000` fallback) and broadcasts `SHChangeNotify` so File Explorer refreshes and shows `R:\` immediately!
- **Windows `WebClient` Service Stopped:** `win_mount.py` automatically starts the built-in `WebClient` service when elevated (`sc start WebClient`). If running non-admin and `net use R:` fails, run `sc start WebClient` once from an Admin prompt — or open `http://127.0.0.1:8089/` directly in any web browser!
- **Why VLC / Windows Explorer Fails on Videos or Files Larger Than `50 MB` Over `R:\` (While `http://127.0.0.1:8089/` Streams Smoothly!):**
  Windows' built-in `WebClient` (`mrxdav.sys`) enforces a default **`50 MB` (`50,000,000` byte)** per-file cache cap (`Error 0x800700DF`), so opening a `1.6 GiB` `.mp4` in VLC from `R:\` fails immediately (`Your input can't be opened`) — **this is a Windows `WebClient` limit only** (macOS WebDAV & Linux NBD do not have this limit!). Three instant ways around it:
  1. **Play/Download Directly Over HTTP (`http://127.0.0.1:8089/`):** Open in Chrome/Edge **or** in VLC (`Media → Open Network Stream`) — streams any file size smoothly with HTTP `Range: 206` seeking!
  2. **Copy Large Files via Desktop GUI (`Recover Selected`) or CLI (`extract`):** Zero file-size limit and full disk speed (`120–340 MiB/s`)!
  3. **Raise Windows `WebClient` Limit to `4 GB` (Optional Admin command, max supported by Windows `REG_DWORD`):**
     ```cmd
     reg add HKLM\SYSTEM\CurrentControlSet\Services\WebClient\Parameters /v FileSizeLimitInBytes /t REG_DWORD /d 0xffffffff /f
     net stop WebClient && net start WebClient
     ```
- **Why Browsing the Folder Tree Can Still Work Even When 4 of 5 Drives Are Dropped:**
  In Dual Disk Redundancy (DDR), BeyondRAID stores Zone 0 metadata, the `CAT` map, and the NTFS `$MFT` / directory indexes inside **`Mirrored3`** (3-way mirror) zones, while large user files live in **`DRStripe5`** zones (needing ≥3 surviving drives). If your single surviving drive happens to hold a `Mirrored3` replica of Zone 0 + `$MFT`, OpenDrobo can **still list every filename & size on the array** (and even recover tiny `<700 B` files stored resident inside `$MFT`!), while trying to read or hash a large `DRStripe5` file payload will cleanly report `Cannot recover DRSTRIPE5 zone` once >2 drives are missing!
