# OpenDrobo Universal Linux NAS Appliance (`emulation/linux-nas-appliance/`)

**Yes — you CAN install OpenDrobo directly onto a rooted Linux NAS (such as a Netgear ReadyNAS OS 6, Synology, QNAP, OpenMediaVault, Proxmox, Debian/Ubuntu Server, or Raspberry Pi)!**

This zero-dependency Python 3 appliance requires **ZERO Drobo motherboard silicon** (no `PCA9555` I²C or `MSP430` UART) and runs cleanly on **`x86_64`, `ARM64` (`aarch64`), AND 32-bit `ARMv7` (`armv7l`)** — turning your Linux NAS into:
1. **`--mode obr1` (Mixed-Size `OpenBeyondRAID v1` Drobo Appliance — Read/Write):** Pools any mix of spare drives/partitions or `.img` files with SDR/DDR protection, CoW crash-safe superblocks, CRC32C silent bit-rot self-healing, R/W NBD (`/dev/nbd0` → `ext4` → Samba/NFS), optional RFC 3720 iSCSI (`TCP 3260`), **AND appears natively inside Official Drobo Dashboard `3.5.0` & OpenDrobo Web/Android Dashboards!**
2. **`--mode legacy-ro` (Dead-Chassis Classic BeyondRAID Pack Host — STRICTLY READ-ONLY):** Pull original drives out of a dead physical Drobo (`5N`, `5N2`, `5D`, `B800fs`, `Pro`, etc.), plug them into your Netgear ReadyNAS / Linux bays or USB dock, and automatically expose the real BeyondRAID pack read-only over NBD / SMB / Official & OpenDrobo Dashboards with **every write path locked OFF!**
3. **`--mode obr2` (Optional High-Speed Native Rust `OBR2` Engine):** If you compile/copy the native Rust [`obr`](../../rust/openbeyondraid/README.md) binary onto the NAS (`x86_64` or `ARM64`), unlocks multi-GB/s throughput, **up to 4-drive redundancy (`QDR`)**, **Max Speed / Balanced / Max Protection profiles**, and **live multi-disk array shrinking!**

---

## Installing on a Netgear ReadyNAS (OS 6 — ARMv7 & x86_64)

> [!CAUTION]
> **NETGEAR READYNAS OS 6 `md0` OS-PARTITION SAFETY RULE:**
> Netgear ReadyNAS OS 6 (`RN102`/`RN104`/`RN202`/`RN204`/`RN212`/`RN214` ARMv7 and `RN312`/`RN314`/`RN316`/`RN516`/`RN626X` x86_64) runs **Debian** and mirrors its own OS root filesystem across **Partition 1 (`/dev/md0`)** of the internal SATA drives!
> - Our built-in `check_disk_safety()` guard inspects `/proc/mounts` and `/proc/mdstat` and **AUTOMATICALLY REFUSES** to format any drive belonging to `md0` or mounted on `/`!
> - **Safe ways to allocate storage on a Netgear ReadyNAS:**
>   1. **USB 3.0 / eSATA external drives** attached to the ReadyNAS, OR
>   2. **Dedicated spare partitions** (NOT `md0`!) / **sparse `.img` containers on `/data/`**, OR
>   3. **Plugged-in dead-Drobo drives in `--mode legacy-ro`** (100% read-only; make sure ReadyNAS Flex-RAID/X-RAID does not auto-format foreign drives before inserting!).

### Step-by-Step Installation (Netgear ReadyNAS OS 6 / Debian / OMV / Raspberry Pi)

```bash
# 1. Enable Root SSH on your ReadyNAS (Admin UI -> System -> Settings -> Services -> SSH)
ssh root@<YOUR_NAS_IP>

# 2. Clone (or copy) OpenDroboProject and run the non-destructive host doctor FIRST!
git clone https://github.com/Acbace25/OpenDroboProject.git /opt/opendrobo
python3 /opt/opendrobo/emulation/linux-nas-appliance/opendrobo_nas_appliance.py doctor

# 3. Install & start the appliance service (starts safely with a starter OBR1 pool — NEVER wipes real disks!)
sudo bash /opt/opendrobo/emulation/linux-nas-appliance/install_linux_nas.sh obr1 5n
```

### What If My Netgear ReadyNAS Kernel Doesn't Include `nbd.ko`?

Some stock vendor NAS kernels omit the Linux `nbd.ko` kernel module (`doctor` tells you immediately via `"nbd_kernel_available"`):
- **If `"nbd_kernel_available": true`:** Attach `/dev/nbd0` locally, format `ext4`, mount `/mnt/opendrobo`, and share over Samba/NFS:
  ```bash
  modprobe nbd max_part=8
  nbd-client 127.0.0.1 10810 /dev/nbd0 -N obr1
  mkfs.ext4 /dev/nbd0     # first time only!
  mount -o discard /dev/nbd0 /mnt/opendrobo
  python3 /opt/opendrobo/emulation/linux-nas-appliance/opendrobo_nas_appliance.py emit-smb-conf >> /etc/samba/smb.conf
  ```
- **If `"nbd_kernel_available": false` (no `nbd.ko` in stock vendor kernel):** Zero kernel modules needed! You STILL get:
  1. **Official Drobo Dashboard `3.5.0` & OpenDrobo Web/Android Dashboard management** (`UDP 5002` + `TCP 5000`/`5001`),
  2. **RFC 3720 iSCSI Target (`--iscsi-port 3260`)** — Windows/macOS/Linux clients mount the NAS pool natively over Gigabit Ethernet as a raw block disk with ZERO kernel modules on the NAS!
  3. **Built-in HTTP / Virtual Share (`--webdav-port 8088`)** and **one-shot Legacy BeyondRAID extraction** (`python3 -m beyondraid.recovery extract ...`)!

---

## Quick CLI Reference

```bash
# 1. Check host capabilities (nbd, Samba, ReadyNAS md0 arrays, Rust obr binary)
python3 emulation/linux-nas-appliance/opendrobo_nas_appliance.py doctor

# 2. Read-only probe of plugged-in drives (detects Legacy BeyondRAID, OBR1, or OBR2)
python3 emulation/linux-nas-appliance/opendrobo_nas_appliance.py detect /dev/sdb /dev/sdc /dev/sdd

# 3. Safely create an OBR1 mixed-drive pool on spare drives (blocks mounted/md0 disks!)
python3 emulation/linux-nas-appliance/opendrobo_nas_appliance.py init \
    --disks /dev/sdb1 /dev/sdc1 /dev/sdd1 --redundancy 1 --model 5n \
    --confirm-format --config /etc/opendrobo/appliance.json

# 4. Run in OBR1 R/W mode (with optional embedded OpenDrobo Web Dashboard on :8085 & iSCSI on :3260)
python3 emulation/linux-nas-appliance/opendrobo_nas_appliance.py run \
    --config /etc/opendrobo/appliance.json --web-port 8085 --iscsi-port 3260

# 5. Host a dead physical Drobo's drives STRICTLY READ-ONLY on your Linux NAS
python3 emulation/linux-nas-appliance/opendrobo_nas_appliance.py run \
    --mode legacy-ro --disks /dev/sdb /dev/sdc /dev/sdd --nbd-port 10809
```

---

## See Also
- [**Running `OpenBeyondRAID` & Virtual Drobo on Modern NAS Platforms (`docs/guides/openbeyondraid-nas-and-appliance.md`)**](../../docs/guides/openbeyondraid-nas-and-appliance.md)
- [**Emulator #1 — Classic Drobo Service for Mainline Debian 13 on Real Drobo 5N/5N2 (`emulation/drobo-service/`)**](../drobo-service/README.md)
- [**`OpenBeyondRAID v2` (`OBR2`) Formal Spec — Max Speed / Balanced / Max Protection & Live Array Shrink**](../../docs/beyondraid/open-beyondraid-v2-spec.md)
