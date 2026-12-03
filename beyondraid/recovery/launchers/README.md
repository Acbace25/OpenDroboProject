# Plug-and-Play External Caddy Recovery Launchers (Windows & Linux — Stage 4A)

If your Drobo chassis died (dead power supply, dead MSP430 PMU, dead board), you can pull your drives out, plug them into any **multi-bay USB/eSATA hard drive caddy or PC SATA ports** (in **any bay order**!), and read your files **strictly read-only** on **Windows** or **Linux** — **no working Drobo required!**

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

1. Plug all surviving Drobo drives into your external USB/SATA caddy or internal SATA/HBA ports.
2. Run:
   ```bash
   chmod +x beyondraid/recovery/launchers/recover_linux.sh
   sudo beyondraid/recovery/launchers/recover_linux.sh
   ```
3. Choose:
   - **`[1]` Automatic Read-Only NBD Block Mount (`/dev/nbd0` → `/mnt/opendrobo`):** Loads kernel `nbd`, attaches the BeyondRAID virtual LUN strictly read-only (`nbd-client 127.0.0.1 10809 /dev/nbd0 -r -N drobo`), automatically skips Windows' 16 MiB MSR partition on 5D packs, and mounts the volume strictly `mount -o ro,noload` at `/mnt/opendrobo`! Supports **`ext4`, `NTFS`, `HFS+`, `exFAT`**, and standard forensic tools (`TestDisk`, `ddrescue`, `SleuthKit`)!
   - **`[2]` Start Read-Only Virtual Drive Server (NBD + WebDAV):** Leaves both `127.0.0.1:10809` (NBD) and `http://127.0.0.1:8089/` (WebDAV/browser) running for manual mounting.
   - **`[3]` Launch Desktop Recovery GUI:** Visual Tkinter browser & extractor.

*Direct CLI equivalents on Linux:*
```bash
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

## Architecture (Stage 4A Modules)

| Module | Purpose |
|---|---|
| [`../live_disks.py`](../live_disks.py) | Cross-platform strictly read-only physical caddy scanner (`\\.\PhysicalDriveN` on Windows, `/dev/sd*`/`nvme*` on Linux, `/dev/rdisk*` on macOS) with `LBA 0` & `LBA 8` `DIS` detection and `Pack UUID` grouping. |
| [`../nbd.py`](../nbd.py) | Pure-Python RFC-compliant Read-Only NBD fixed-newstyle server (`NBD_OPT_GO`, `NBD_FLAG_READ_ONLY`, rejects all writes/trims with `NBD_EPERM`). |
| [`../webdav_mount.py`](../webdav_mount.py) & [`../win_mount.py`](../win_mount.py) | Pure-Python RFC 4918 Read-Only WebDAV Virtual Drive server (`PROPFIND`, `OPTIONS`, `GET`/`HEAD` with `Range: 206`, Win32 attributes, rejects all write verbs with `403 Forbidden`) + Windows UAC split-token `runas /trustlevel:0x20000` & `WebClient` auto-start helpers for zero-driver Windows `R:\` / macOS / browser access. |
| [`../gui.py`](../gui.py) | Desktop Tkinter GUI with **Scan Plugged-In Caddy (Live)** and **Mount Virtual Drive (4A)** buttons built in! |
