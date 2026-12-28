# Running `OpenBeyondRAID v1` & Virtual Drobo on Modern NAS Platforms & PCs

Can you run a "Drobo / BeyondRAID app" on a modern NAS (TrueNAS SCALE, Unraid, OpenMediaVault, Proxmox, Debian/Ubuntu) or as a standalone `.exe` / `.app` on Windows, macOS, or Linux?

**Short answer: Yes — through `OpenBeyondRAID v1` (`OBR1`), our Turnkey Universal Linux NAS Appliance ([`emulation/linux-nas-appliance/`](../../emulation/linux-nas-appliance/README.md) — ready for Netgear ReadyNAS OS 6 ARMv7/x86_64, Synology, QNAP, OMV, Debian & Raspberry Pi!), and our All-21-Model Virtual Drobo Appliance (`emulation/virtual_drobo.py`)**, as long as you keep the four layers of OpenDroboProject clearly separated!

---

## 1. The 4 Layers of OpenDroboProject (Keep These Distinct!)

| Layer | Component | Purpose & Safety Model | Runs On |
|---|---|---|---|
| **1. Legacy BeyondRAID Recovery** | `python -m beyondraid.recovery` ([`beyondraid/recovery/`](../../beyondraid/recovery/README.md)) | **Strictly READ-ONLY** hardware-free recovery of original Data Robotics BeyondRAID disk packs (`5N`, `5N2`, `5D`, `B800fs`, etc.). Never writes to legacy packs. | Windows, macOS, Linux (any USB/SATA caddy) |
| **2. `OpenBeyondRAID v1` (`OBR1`)** | `python -m beyondraid.open_beyondraid` ([`beyondraid/open_beyondraid/`](../../beyondraid/open_beyondraid/README.md)) | **Clean-room, patent-clean Read/Write storage engine** inspired by BeyondRAID (mixed-size drives, SDR/DDR, bay-order independence, A/B CoW superblocks `OBR1SB01`, `CRC32C` bit-rot self-healing, `TRIM`, live `SDR ↔ DDR` relayout, R/W NBD). | Any Linux NAS / Proxmox / WSL2 (via `/dev/nbd0`), plus Windows & macOS user-space |
| **3. Physical Device Firmware / PMU / Dashboard** | `devices/*`, `tools/msp430-pmu/`, [`dashboard/web/`](../../dashboard/web/README.md), [`dashboard/android/`](../../dashboard/android/README.md) | Keeps physical Drobo `5N`, `5N2`, `5D`, and `DroboShare` hardware alive (Immortal PMU `v124`, SuperCompatible cross-chassis loader, hardened `.tdf`/`.tds`, LAN/USB dashboards). | Physical Drobo hardware + LAN/USB hosts |
| **4. Emulation & Virtual Drobo Appliance** | [`emulation/msp430_sim.py`](../../emulation/msp430_sim.py) & [`emulation/virtual_drobo.py`](../../emulation/virtual_drobo.py) | **Tier 1 `MSP430F2252`/`F2272` PMU CPU emulator** (runs real TI silicon machine code) + **Software-Defined Virtual Drobo (all 21 models)** combining `OBR1` storage, emulated Immortal PMU, authentic Drobo TCP `5000`/`5001` LAN protocol, and native SCSI `0x3A` / RFC 3720 iSCSI (`TCP 3260`)! | Windows, macOS, Linux (zero deps; standalone `.exe` / `.app` / Linux / Docker) |

> **Important engineering reality:** `OpenBeyondRAID v1` (`OBR1`) is a **clean-room successor format** — it is **not** a binary-compatible replacement for Data Robotics' proprietary 2012 VxWorks `runesa.vxe` blob on arbitrary NAS hardware. If you have **existing legacy BeyondRAID drives**, use **Layer 1 (`beyondraid.recovery`)** strictly read-only to copy your data out, and then (if desired) move your drives into a fresh **`OBR1` pool** or native ZFS/Btrfs/Unraid pool.

---

## 2. How `OpenBeyondRAID v1` Works on Modern Linux NAS Platforms

On any Linux-based NAS (**TrueNAS SCALE**, **OpenMediaVault**, **Unraid**, **Proxmox VE**, **Debian / Ubuntu Server**, or **WSL2**), `OpenBeyondRAID v1` exposes a mixed-drive-size pool as a standard kernel block device (`/dev/nbd0`) over localhost using its built-in zero-dependency **Read/Write NBD server** ([`nbd_rw.py`](../../beyondraid/open_beyondraid/nbd_rw.py)).

Once `/dev/nbd0` is attached, the host NAS OS treats it like any normal disk: format it with `ext4` or `xfs`, mount it, and share it over **SMB / NFS / Docker volumes**!

### Step-by-Step Recipe (Debian / Ubuntu / Proxmox / OpenMediaVault / WSL2)

```bash
# 1. Create a mixed-drive-size OBR1 pool (works with .img files OR whole unused disks/partitions!)
#    WARNING: Only pass dedicated empty files or spare disks -- create overwrites disk headers!
python3 -m beyondraid.open_beyondraid create --redundancy 1 \
    /srv/obr1/disk0.img /srv/obr1/disk1.img /srv/obr1/disk2.img /srv/obr1/disk3.img

# 2. Start the hardened Read/Write NBD server on localhost TCP 10810
python3 -m beyondraid.open_beyondraid serve-nbd --host 127.0.0.1 --port 10810 \
    /srv/obr1/disk0.img /srv/obr1/disk1.img /srv/obr1/disk2.img /srv/obr1/disk3.img &

# 3. Attach /dev/nbd0 in the Linux kernel, format once, and mount!
sudo modprobe nbd max_part=8
sudo nbd-client 127.0.0.1 10810 /dev/nbd0 -N obr1
sudo mkfs.ext4 /dev/nbd0        # first time only!
sudo mkdir -p /mnt/openbeyondraid
sudo mount -o discard /dev/nbd0 /mnt/openbeyondraid
```

### Platform-Specific Notes

| Modern NAS / Host Platform | How `OpenBeyondRAID v1` Fits | Practical Notes |
|---|---|---|
| **Debian / Ubuntu / OpenMediaVault / Proxmox** | Native `python3` + `nbd-client` systemd service (or inside a privileged LXC/VM) | Easiest path today! Attach `/dev/nbd0`, mount to `/mnt/openbeyondraid`, and export via OMV/Samba/NFS. |
| **Unraid** | User Script / Docker container (`--device /dev/nbd0` + `--cap-add SYS_ADMIN`) or VM | Can run alongside Unraid's native array for mixed-size testing or Virtual Drobo lab experiments. |
| **TrueNAS SCALE** | Inside a **TrueNAS VM** (recommended) or custom app container | TrueNAS SCALE's appliance rootfs restricts modifying host kernel modules directly; a lightweight Debian VM inside TrueNAS gives full `nbd` + SMB/NFS access cleanly. |
| **Windows / macOS PC** | Run `emulation/virtual_drobo.py` (or `emulation/virtual_drobo_gui.py`) + **OpenDrobo Web Dashboard** (`dashboard/web/`) | Full zero-dependency mixed-drive Virtual Drobo appliance, live `scrub` & `SDR ↔ DDR` relayout, and (on Windows via WSL2) mountable R/W `/dev/nbd0`! |

### Current `OBR1` v1 Production Caveats (Be Honest!)

- **Durability & Safety:** Hardened with `OBR1SB01` header+payload `CRC32C`, alternating A/B CoW superblocks, exclusive cross-process member locking (`flock` / `msvcrt.locking`), `PoolFencedError`, atomic single-generation `SDR ↔ DDR` relayout, and a **250-cycle sudden power-cut chaos test suite** (`137+` tests passing across Windows/Linux/macOS).
- **Throughput & Metadata Scale:** The current pure-Python v1 implementation uses a single 64 KiB JSON superblock slot and Python userspace NBD — ideal for **homelab testing, education, Virtual Drobo appliances, and small-to-medium pools**, **not yet** a drop-in multi-gigabit replacement for ZFS on 100 TB production arrays. Multi-gigabit throughput and multi-terabyte metadata scaling are planned under the optional **Rust / Linux `ublk` backend** on [`ROADMAP.md`](../../ROADMAP.md).

---

## 3. Running the Software-Defined Virtual Drobo (`emulation/virtual_drobo.py`)

`emulation/virtual_drobo.py` supports **TWO strictly separated modes** across **all 21 Drobo models** — speaking the real Drobo LAN wire protocol (`TCP 5000` `DRINASD\0` + `TCP 5001` `<TMCmd>` + `UDP 5002`) so **Official Drobo Dashboard `3.5.0`**, **OpenDrobo Web Dashboard** (`127.0.0.1`), and the **Android App (`v2.3`)** connect to it just like a physical Drobo:

### Mode A — `OpenBeyondRAID v1` (`OBR1`) R/W Appliance & Live Playground

```bash
# Terminal 1: Start Virtual Drobo 5N (auto-creates a 4-bay mixed-size 2+3+4+6 MiB OBR1 pool)
python emulation/virtual_drobo.py --dir ./my_virtual_drobo --nbd-port 10810

# Terminal 2: Launch OpenDrobo Web Dashboard (opens http://127.0.0.1:8085)
python dashboard/web/opendrobo_web.py
```

Connect to **`127.0.0.1`** and open the **Virtual / OBR1 Playground** tab to interactively click:
- **Inject 1-Byte Bit-Rot** → **Scrub & Self-Heal (CRC32C)** (watch `OBR1` detect & heal silent corruption live!)
- **+ Add Mixed Virtual Bay (4 MiB)** (online expansion via `pool.add_disk()`)
- **Simulate Pull Bay** → **Rebuild Degraded** → **Reinsert Bay** (live degraded survival & rebuild!)
- **Switch to DDR (2-Disk)** / **Switch to SDR (1-Disk)** (crash-safe atomic `relayout_redundancy()`)
- **Query Live MSP430 PMU (`'V'`)** (sends real UART bytes into the Tier 1 `MSP430F2252` CPU emulator -> `1.0.0x307C`, `FCTL3 unlocks=0`!)

### Mode B — Dead-Chassis Legacy BeyondRAID Auto-Detect Mode (STRICTLY READ-ONLY!)

Physical Drobo chassis died? Pull your original BeyondRAID drives out, plug them into any USB/SATA caddy on Windows, macOS, or Linux (or point at `.img` dumps), and bring your dead Drobo straight back into **Official & OpenDrobo Web Dashboards**:

```bash
# Auto-detect plugged-in physical Legacy BeyondRAID disks (run as Administrator / sudo):
python emulation/virtual_drobo.py --legacy-auto --nbd-port 10809

# Or from .img clones (no admin privileges needed):
python emulation/virtual_drobo.py --legacy-disks disk0.img disk1.img disk2.img --nbd-port 10809
```

- **Strictly Read-Only Safety Lock:** Opens legacy drives exclusively through `beyondraid.recovery.BeyondRaidPack` (zero writes possible; all Playground write/scrub/relayout buttons are locked OFF both in the server and in the Web Dashboard UI, and `--nbd-port` serves a **strictly read-only** NBD export via `beyondraid.recovery.nbd.ReadOnlyNbdServer`!).
- Shows your dead Drobo's real model, Pack UUID, `DIS` layout (`2/18`, `0/34`, etc.), bay capacities, slot health, and zone redundancy breakdown right inside OpenDrobo Web Dashboard!

---

## 4. Turnkey Docker Appliance & Standalone `.exe` / `.app` / Linux Binaries

### Option 1 — Turnkey Docker Compose Appliance (Linux NAS / Proxmox / OMV / Unraid / TrueNAS VM)

Spins up **Virtual Drobo (`OBR1` + Tier 1 MSP430 PMU + R/W NBD)** AND **OpenDrobo Web Dashboard** together in one command using [`emulation/docker/Dockerfile`](../../emulation/docker/Dockerfile) + [`emulation/docker/docker-compose.yml`](../../emulation/docker/docker-compose.yml):

```bash
docker compose -f emulation/docker/docker-compose.yml up -d --build
# Open http://<YOUR_NAS_IP>:8085 and connect to `virtual-drobo`!
```

### Option 2 — Standalone `.exe` / `.app` / Linux Executables

GitHub Releases automatically build **`OpenDrobo-Virtual-5N-win64.exe`**, **`OpenDrobo-Emulator-GUI-win64.exe`**, **`OpenDrobo-Virtual-5N-macos.zip`**, **`OpenDrobo-Emulator-GUI-macos.zip`**, **`opendrobo-virtual-5n-linux-x64`**, **`opendrobo-emulator-gui-linux-x64`**, **`opendrobo-web-dashboard-linux-x64`**, and **`OpenDrobo-Dashboard-android.apk`** via [`.github/workflows/release.yml`](../../.github/workflows/release.yml). To build locally with PyInstaller:

```bash
pip install pyinstaller

# Windows (.exe) — bundles virtual_drobo.py + OpenBeyondRAID + Legacy Recovery + MSP430 Tier 1 simulator
pyinstaller --onefile --name OpenDrobo-Virtual-5N-win64 \
    --paths . --paths emulation --paths tools --paths tools/msp430-pmu \
    --add-data "devices/drobo-5n/firmware/pmu/PMU_Full_v307a.txt;devices/drobo-5n/firmware/pmu" \
    emulation/virtual_drobo.py
```

*(On macOS/Linux, replace `;` with `:` in `--add-data`.)*
