# OpenDrobo Modern Protocol Upgrade Kit (DroboShare · Drobo FS · Drobo B800fs / ProFS)

> **Problem Solved:** Legacy Marvell Orion / MV78xx0 Drobo NAS devices ship **2006–2009 network daemons**:
> - **DroboShare (`Linux 2.6.12.6-arm1`):** `Dropbear 0.48` (SHA-1/CBC/RSA-only SSH) + **Samba 3.0.x (SMBv1 ONLY)**
> - **Drobo FS (`1.2.7`) & B800fs (`2.1.8`, `Linux 2.6.22.18`):** `Dropbear 0.52` (legacy RSA/SHA-1) + **Samba 3.0/3.2 (SMBv1 ONLY)**
>
> Modern **Windows 11 24H2+** and **macOS Sequoia** disable SMBv1 by default and reject legacy `ssh-rsa` / `diffie-hellman-group1-sha1` handshakes. This kit provides **two clean, zero-brick paths** to bring modern Ed25519 SSH, SFTP, and SMB3/WebDAV file access back to legacy Drobo hardware.

---

## Path 1 — Static Modern Dropbear (`Ed25519` + `ChaCha20-Poly1305` + `SFTP`) On-Device

Run [`build_modern_dropbear_arm.sh`](build_modern_dropbear_arm.sh) on any Linux / WSL x86_64 host with `arm-linux-musleabi-gcc` (or Docker `messense/rust-musl-cross` / `muslcc`) to produce a **single static ARMv5TE EABI/OABI-compatible `dropbearmulti`** binary (`~420 KiB` stripped) targeting `Linux 2.6.x`:

```bash
bash tools/modern-protocol-kit/build_modern_dropbear_arm.sh --arch armv5te --out ./dist/dropbearmulti
```

### Deploying to Drobo B800fs (`B800FS-ODP-CF-SSH+HARDENED`) or Drobo FS (`FS-ODP-CF-SSH+HARDENED`)
1. Copy `dropbearmulti` onto the Drobo's persistent `/mnt/DroboFS/Shares/DroboApps/opendrobo-modern-ssh/bin/` directory (never risks NOR flash!).
2. Start on an alternate modern port (e.g. `2222`) first to confirm connectivity before retiring stock Dropbear `0.52` on port `22`:
   ```sh
   mkdir -p /etc/dropbear
   ./dropbearmulti dropbearkey -t ed25519 -f /etc/dropbear/dropbear_ed25519_host_key
   ./dropbearmulti dropbear -r /etc/dropbear/dropbear_ed25519_host_key -p 2222 -E
   ```
3. Connect from Windows 11 / macOS / Linux with **zero legacy `-o` flags**:
   ```bash
   ssh -p 2222 root@<DROBO_IP>
   ```

> **DroboShare (`Linux 2.6.12.6-arm1`) ABI Note:** Stock DroboShare `v1.1.2` runs an **ARM OABI (`CONFIG_AEABI=n`)** `2.6.12.6` kernel (`ARM926EJ-S`). EABI `musl` binaries require an EABI kernel (`2.6.16+`), so on stock DroboShare use **uClibc OABI** (`arm-unknown-linux-uclibc`) OR use **Path 2 (Zero-Touch Host/Pi SMB3 & WebDAV Gateway)** below, which requires **zero on-device binaries**!

---

## Path 2 — Zero-Touch Modern SMB3 / WebDAV Gateway (Works With Stock DroboShare, FS & B800fs!)

If you want Windows 11 24H2 or macOS Sequoia to mount a legacy DroboShare / FS / B800fs **without re-enabling insecure SMBv1 on your workstation**, place a tiny Linux box / Raspberry Pi / WSL container on your LAN as a **protocol translator**:

### Option A — Modern Samba 4 (`SMB 3.1.1`) Re-Export Proxy (`smb.conf`)
Mount the legacy Drobo strictly on an isolated LAN segment (`vers=1.0,sec=ntlm` on the Linux bridge only), then re-export via modern encrypted `SMB 3.1.1`:

```bash
# On the Linux / Raspberry Pi gateway:
sudo mkdir -p /mnt/legacy-drobo
sudo mount -t cifs //192.168.0.15/Drobo /mnt/legacy-drobo \
  -o vers=1.0,sec=ntlm,username=guest,password=,iocharset=utf8,uid=1000,gid=1000
```

Add to `/etc/samba/smb.conf`:
```ini
[global]
   server min protocol = SMB2_10
   smb encrypt = desired

[DroboModern]
   path = /mnt/legacy-drobo
   browseable = yes
   read only = no
   valid users = @users
```

### Option B — Pure-Python HTTP/WebDAV Modern Bridge (`opendrobo_webdav_bridge.py`)
Zero external packages — exposes any mounted legacy Drobo directory (or read-only recovery mount) as an RFC-4918 WebDAV endpoint (`http://127.0.0.1:8088` or `--bind 0.0.0.0 --token ...`) that Windows Explorer (`Map Network Drive`), macOS Finder (`Cmd+K`), and Linux `davfs2` mount natively over HTTP/1.1 with `Range:` streaming:

```bash
python tools/modern-protocol-kit/opendrobo_webdav_bridge.py --root /mnt/legacy-drobo --port 8088 --read-only
```

---

## Related Docs
- [**DroboShare Custom Firmware (`devices/droboshare/custom-firmware/README.md`)**](../../devices/droboshare/custom-firmware/README.md)
- [**Drobo B800fs Custom Firmware (`devices/drobo-b800fs/custom-firmware/README.md`)**](../../devices/drobo-b800fs/custom-firmware/README.md)
- [**`tools/build_b800fs_custom_tdf.py`**](../build_b800fs_custom_tdf.py) *(supports both `--model b800fs` and `--model fs`!)*
