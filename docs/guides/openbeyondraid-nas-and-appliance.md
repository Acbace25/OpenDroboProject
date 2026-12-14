# Running `OpenBeyondRAID v1` & Virtual Drobo on Modern NAS Platforms & PCs

Can you run a "Drobo / BeyondRAID app" on a modern NAS (TrueNAS SCALE, Unraid, OpenMediaVault, Proxmox, Debian/Ubuntu) or as a standalone `.exe` / `.app` on Windows, macOS, or Linux?

**Short answer: Yes — through `OpenBeyondRAID v1` (`OBR1`) and our Virtual Drobo Appliance (`tools/virtual_drobo.py`)**, as long as you keep the four layers of OpenDroboProject clearly separated!

---

## 1. The 4 Layers of OpenDroboProject (Keep These Distinct!)

| Layer | Component | Purpose & Safety Model | Runs On |
|---|---|---|---|
| **1. Legacy BeyondRAID Recovery** | `python -m beyondraid.recovery` ([`beyondraid/recovery/`](../../beyondraid/recovery/README.md)) | **Strictly READ-ONLY** hardware-free recovery of original Data Robotics BeyondRAID disk packs (`5N`, `5N2`, `5D`, `B800fs`, etc.). Never writes to legacy packs. | Windows, macOS, Linux (any USB/SATA caddy) |
| **2. `OpenBeyondRAID v1` (`OBR1`)** | `python -m beyondraid.open_beyondraid` ([`beyondraid/open_beyondraid/`](../../beyondraid/open_beyondraid/README.md)) | **Clean-room, patent-clean Read/Write storage engine** inspired by BeyondRAID (mixed-size drives, SDR/DDR, bay-order independence, A/B CoW superblocks `OBR1SB01`, `CRC32C` bit-rot self-healing, `TRIM`, live `SDR ↔ DDR` relayout, R/W NBD). | Any Linux NAS / Proxmox / WSL2 (via `/dev/nbd0`), plus Windows & macOS user-space |
| **3. Physical Device Firmware / PMU / Dashboard** | `devices/*`, `tools/msp430-pmu/`, [`dashboard/web/`](../../dashboard/web/README.md), [`dashboard/android/`](../../dashboard/android/README.md) | Keeps physical Drobo `5N`, `5N2`, `5D`, and `DroboShare` hardware alive (Immortal PMU `v124`, SuperCompatible cross-chassis loader, hardened `.tdf`/`.tds`, LAN/USB dashboards). | Physical Drobo hardware + LAN/USB hosts |
| **4. Emulation & Virtual Drobo Appliance** | [`tools/msp430-pmu/msp430_sim.py`](../../tools/msp430-pmu/msp430_sim.py) & [`tools/virtual_drobo.py`](../../tools/virtual_drobo.py) | **Tier 1 `MSP430F2252` PMU CPU emulator** (runs real TI silicon machine code) + **Software-Defined Virtual Drobo 5N** combining `OBR1` storage, emulated Immortal PMU, and authentic Drobo 5N TCP `5000`/`5001` LAN protocol! | Windows, macOS, Linux (zero deps; packable to `.exe` / `.app`) |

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
| **Windows / macOS PC** | Run `tools/virtual_drobo.py` + **OpenDrobo Web Dashboard** (`dashboard/web/`) | Full zero-dependency mixed-drive Virtual Drobo appliance, live `scrub` & `SDR ↔ DDR` relayout, and (on Windows via WSL2) mountable R/W `/dev/nbd0`! |

### Current `OBR1` v1 Production Caveats (Be Honest!)

- **Durability & Safety:** Hardened with `OBR1SB01` header+payload `CRC32C`, alternating A/B CoW superblocks, exclusive cross-process member locking (`flock` / `msvcrt.locking`), `PoolFencedError`, atomic single-generation `SDR ↔ DDR` relayout, and a **250-cycle sudden power-cut chaos test suite** (`137+` tests passing across Windows/Linux/macOS).
- **Throughput & Metadata Scale:** The current pure-Python v1 implementation uses a single 64 KiB JSON superblock slot and Python userspace NBD — ideal for **homelab testing, education, Virtual Drobo appliances, and small-to-medium pools**, **not yet** a drop-in multi-gigabit replacement for ZFS on 100 TB production arrays. Multi-gigabit throughput and multi-terabyte metadata scaling are planned under the optional **Rust / Linux `ublk` backend** on [`ROADMAP.md`](../../ROADMAP.md).

---

## 3. Running the Software-Defined Virtual Drobo 5N (`tools/virtual_drobo.py`)

Want a **Virtual Drobo** running right on your Windows, macOS, or Linux machine that you can connect to from **OpenDrobo Web Dashboard** or the **Android App** — with **real `OpenBeyondRAID v1` storage** AND a **real emulated TI `MSP430F2252` Immortal PMU CPU**?

### Launch in 2 Terminals (Zero External Dependencies)

```bash
# Terminal 1: Start Virtual Drobo 5N (auto-creates a 4-bay mixed-size 2+3+4+6 MiB OBR1 pool)
python tools/virtual_drobo.py --dir ./my_virtual_drobo --nbd-port 10810

# Terminal 2: Launch OpenDrobo Web Dashboard (opens http://127.0.0.1:8085)
python dashboard/web/opendrobo_web.py
```

Then in OpenDrobo Web Dashboard, type **`127.0.0.1`** in the top bar and click **Connect**!

What works live inside the Virtual Drobo:
- **Live `ESATMUpdate` (TCP `5000`):** Shows real `OBR1` mixed-drive usable capacity, 4 populated bays + 1 empty bay, temperatures, and health.
- **Full `TMCmd` Control (TCP `5001`):** `CmdID 61` (SysInfo), `30` (Network), `77` (DroboApps), `81` (Shares), `26` (Identify), `8` (Dim), `76` (Night Mode), and **`CmdID 51` Console**:
  - `listSlots` / `capacity` / `partitions` — live `OBR1` geometry & per-disk chunk usage
  - `scrub` — runs live `OBR1` `CRC32C` verification & automatic bit-rot self-healing!
  - `relayout 2` / `relayout 1` — runs live crash-safe `SDR ↔ DDR` redundancy conversion!
  - `pmu V` / `pmu S` — sends real ASCII bytes over virtual `USCI_A0` UART into the **live Tier 1 `MSP430F2252` CPU emulator** running `App_Immortal_v124` (`1.0.0x307C`, `FCTL3 unlocks=0`)!
- **Simultaneous R/W NBD (`--nbd-port 10810`):** Mount the exact same pool as `/dev/nbd0` on Linux/WSL2 while watching capacity & scrubs update live in the Web Dashboard!

---

## 4. Packaging `Virtual Drobo` as a Standalone `.exe` / `.app`

Because `tools/virtual_drobo.py` uses **only the Python standard library**, you can bundle it into a standalone executable on Windows, macOS, or Linux with PyInstaller:

```bash
pip install pyinstaller

# Windows (.exe) — bundles virtual_drobo.py + OpenBeyondRAID + MSP430 Tier 1 simulator
pyinstaller --onefile --name OpenDrobo-Virtual-5N \
    --paths . --paths tools/msp430-pmu \
    --add-data "devices/drobo-5n/firmware/pmu/PMU_Full_v307a.txt;devices/drobo-5n/firmware/pmu" \
    tools/virtual_drobo.py
```

*(On macOS/Linux, replace `;` with `:` in `--add-data`.)*
