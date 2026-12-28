# Plug-and-Play External Caddy Recovery Launchers (Windows, macOS & Linux — Stage 4A)

> ⭐ **Full Step-by-Step Guide, Flowchart & Troubleshooting FAQ:** See the [**Hardware-Free Data Recovery Handbook (`docs/guides/data-recovery.md`)**](../../../docs/guides/data-recovery.md)!

If your Drobo chassis died (dead power supply, dead MSP430 PMU, dead board), you can pull your drives out, plug them into any **multi-bay USB/eSATA hard drive caddy or PC SATA ports** (in **any bay order**!), and read your files **strictly read-only** on **Windows**, **macOS (Apple Silicon & Intel)**, or **Linux** — **no working Drobo required!**

> [!WARNING]
> **CRITICAL SAFETY RULES BEFORE PLUGGING IN DROBO DRIVES:**
> 1. **NEVER click "Initialize Disk" or "Format"** if Windows Disk Management or macOS pops up a warning! Close/Cancel that dialog immediately!
> 2. **If any drive is clicking, slow, or suspected failing**, choose **Option 3 (Clone to `.img` files first)** via [`tools/dump_drobo_disks.py`](../../../tools/dump_drobo_disks.py) and recover only from the `.img` copies!
> 3. **All OpenDrobo Stage 4A tools are 100% strictly read-only** — every NBD `WRITE`/`TRIM` command returns `EPERM` and every WebDAV `PUT`/`DELETE`/`MKCOL` returns `403 Forbidden`.

---

## 1. Windows Quick Start (`recover_windows.bat`)

1. Plug all surviving Drobo drives (even with **1 drive missing in SDR** or **2 drives missing in DDR**!) into your external USB/SATA caddy.
2. **Right-click [`recover_windows.bat`](./recover_windows.bat) → Run as administrator** *(required by Windows to read raw `\\.\PhysicalDriveN` devices)*.
3. The launcher automatically runs `python -m beyondraid.recovery live-scan` to detect every BeyondRAID drive (including **Drobo 5D mSATA cache SSDs at `LBA 8`**!) and gives you 4 instant options:
   - **`[1]` Mount as Read-Only Windows Drive Letter (`R:\`) + NBD (Stage 4A):** **LIVE-HARDWARE VERIFIED!** Mounts **BOTH Drobo 5N (`ext4`!) AND Drobo 5D (`NTFS`)** packs directly in **Windows File Explorer** via Windows' built-in zero-driver WebDAV redirector (automatically starting `WebClient` and bridging Windows UAC split-token visibility via `runas /trustlevel:0x20000` so File Explorer sees `R:\` immediately!) — **no Linux VM, no WSL, no third-party ext4 drivers required!** Also opens a raw read-only NBD block server on `127.0.0.1:10809` (compatible with Cloudbase `wnbd-client`).
   - **`[2]` Launch Desktop Recovery GUI (Auto-Load Live Caddy):** Visual file browser with click-to-copy (zero file-size limit!), SHA-256 verify, **"Scan Plugged-In Caddy (Live)"**, and 1-click **"Mount Virtual Drive (4A)"** buttons!
   - **`[3]` Clone Drives to `.img` Copies First:** Runs parallel read-only disk imaging (`tools/dump_drobo_disks.py --auto`).
   - **`[4]` Mount an Existing `.img` Dump Folder (`--folder`):** Drag-and-drop any dump folder (spaces supported!) to mount previously cloned `.img` files as `R:\` read-only!

*Direct CLI equivalents on Windows (Admin PowerShell):*
```powershell
# Auto-detect plugged-in Drobo drives in your caddy (read-only)
python -m beyondraid.recovery live-scan

# Mount plugged-in 5N (ext4) or 5D (NTFS) pack directly as read-only R:\ in File Explorer!
python -m beyondraid.recovery mount --live-disks --drive R:

# Mount a folder of .img backups as read-only R:\ (works without Admin!)
python -m beyondraid.recovery mount --folder "D:\DroboDump" --drive R:
```

---

## 2. Linux Quick Start (`recover_linux.sh`)

1. Plug all surviving Drobo drives into your external USB/SATA caddy or internal SATA/HBA ports — **or** point directly at a folder of cloned `.img` files (recommended golden-rule workflow!).
2. Run:
   ```bash
   sudo bash beyondraid/recovery/launchers/recover_linux.sh
   ```
3. Choose:
   - **`[1]` Automatic Read-Only NBD Block Mount (Live Caddy → `/mnt/opendrobo`):** Loads kernel `nbd`, automatically selects the first free `/dev/nbd0..15` device (skipping busy devices via `/sys/block/nbd*/pid`), waits for the NBD TCP socket to come ready, attaches strictly read-only (`nbd-client 127.0.0.1 10809 /dev/nbdX -r -N drobo`), skips Windows' 16 MiB MSR partition on 5D packs, and mounts strictly `mount -o ro,noload` (with `mount -o ro` fallback for NTFS/HFS+/exFAT) at `/mnt/opendrobo`! Automatically unmounts, detaches, and terminates the NBD server cleanly on ENTER, error, or Ctrl+C (keeping the backing NBD device/server alive if `umount` reports busy).
   - **`[2]` Start Read-Only Virtual Drive Server (NBD + WebDAV):** Leaves both `127.0.0.1:10809` (NBD) and `http://127.0.0.1:8089/` (WebDAV/browser) running for manual mounting.
   - **`[3]` Launch Desktop Recovery GUI:** Visual Tkinter browser & extractor.
   - **`[4]` Scan / Re-Scan Plugged-In Drives:** Runs read-only `live-scan` on attached physical drives.
   - **`[5]` Mount `.img` Dump Folder via Read-Only NBD (Offline Safe Workflow):** Mounts cloned `.img`/`.dd`/`.raw`/`.bin` backups strictly read-only via `/dev/nbdX` without scanning physical drives.

*Direct launcher & CLI equivalents on Linux:*
```bash
# Direct read-only NBD mount of an offline .img dump folder (no physical drives scanned!)
sudo bash beyondraid/recovery/launchers/recover_linux.sh --folder /mnt/backups/drobo_imgs

# Override port / mountpoint via environment variables
sudo NBD_PORT=10810 MNT_DIR=/mnt/drobo_ro bash beyondraid/recovery/launchers/recover_linux.sh --folder /mnt/backups/drobo_imgs

# Auto-detect plugged-in Drobo drives in your caddy (read-only)
sudo python3 -m beyondraid.recovery live-scan

# Start Stage 4A Read-Only NBD + WebDAV server from live plugged-in drives
sudo python3 -m beyondraid.recovery mount --live-disks

# In a second terminal: attach read-only block device & mount ANY filesystem natively!
sudo modprobe nbd max_part=16
sudo nbd-client 127.0.0.1 10809 /dev/nbd0 -r -N drobo
sudo mount -o ro,noload /dev/nbd0p1 /mnt/drobo
```

---

## 3. macOS Quick Start (`recover_macos.command` / `recover_macos.sh`) 🍎

Works natively on **Apple Silicon (M1 / M2 / M3 / M4) AND Intel Macs** — **ZERO kernel extensions, ZERO macFUSE, ZERO third-party drivers!** Mounts **ext4, NTFS, HFS+/HFSX, and exFAT** BeyondRAID packs straight into **macOS Finder** (`/Volumes/OpenDrobo`) via macOS's built-in `mount_webdav -i -o rdonly`!

1. Plug your surviving Drobo drives into a USB/Thunderbolt caddy (**if macOS pops up "The disk you attached was not readable by this computer", ALWAYS click Ignore — NEVER click Initialize!**) — or use a folder of cloned `.img` files (no `sudo` needed!).
2. **Double-click [`recover_macos.command`](./recover_macos.command)** (first time: right-click → **Open**) — or run in Terminal:
   ```bash
   # Interactive menu (live caddy Finder mount, offline .img Finder mount, Desktop GUI, Web Dashboard):
   bash beyondraid/recovery/launchers/recover_macos.sh

   # Direct offline .img folder mount straight into macOS Finder (no sudo needed!):
   bash beyondraid/recovery/launchers/recover_macos.sh --folder ~/DroboDump

   # Direct live USB/SATA caddy scan & Finder mount (Apple Silicon & Intel):
   sudo python3 -m beyondraid.recovery live-scan
   sudo python3 -m beyondraid.recovery mount --live-disks --mode webdav
   ```
3. Press **`Ctrl+C`** when finished — OpenDrobo automatically runs `diskutil unmount` cleanly!

---

## Architecture (Stage 4A Modules)

| Module | Purpose |
|---|---|
| [`../live_disks.py`](../live_disks.py) | Cross-platform strictly read-only physical caddy scanner (`\\.\PhysicalDriveN` on Windows, `/dev/sd*`/`nvme*` on Linux, `diskutil list -plist physical` → `/dev/rdisk*` on macOS) with `LBA 0` & `LBA 8` `DIS` detection and `Pack UUID` grouping. |
| [`../nbd.py`](../nbd.py) | Pure-Python RFC-compliant Read-Only NBD fixed-newstyle server (`NBD_OPT_GO`, `NBD_FLAG_READ_ONLY`, rejects all writes/trims with `NBD_EPERM`). |
| [`../webdav_mount.py`](../webdav_mount.py), [`../win_mount.py`](../win_mount.py) & [`../macos_mount.py`](../macos_mount.py) | Pure-Python RFC 4918 Read-Only WebDAV Virtual Drive server (`ext4`/`NTFS`/`HFS+`/`exFAT`, rejects all write verbs with `403 Forbidden`) + Windows `R:\` (`WebClient`/UAC) & macOS Finder (`/Volumes/OpenDrobo` via `mount_webdav -i -o rdonly`) auto-mount helpers! |
| [`../gui.py`](../gui.py) | Desktop Tkinter GUI with **Scan Plugged-In Caddy (Live)** and **Mount Virtual Drive (4A)** buttons built in! |
