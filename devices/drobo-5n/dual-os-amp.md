# Drobo 5N Dual-OS AMP Architecture

Unlike conventional NAS appliances that run a single SMP Linux kernel, the **Drobo 5N** runs **Asymmetric Multiprocessing (AMP)** across its 4-core Marvell Armada XP MV78460 SoC: **two completely separate operating systems share physical RAM and peripherals simultaneously.**

*(Note: Direct-attached USB/Thunderbolt models such as the Drobo 5D and 5D3 run **VxWorks SMP only** across all cores with no Linux side.)*

---

## 1. Core & Peripheral Partitioning (`amp_enable=yes`)

When U-Boot executes `amp_boot`, it splits the MV78460 into two isolated OS domains:

| Domain | CPU Cores | Operating System | Memory / Boot Address | Owned Peripherals & Responsibilities |
|---|---|---|---|---|
| **Storage Core ("Brain")** | **CPU 0** (1 core) | **VxWorks 6.8** (`vxWorks`) + RTP **`runesa.vxe`** | Entry `0x01000000` (loaded via `bootvx` from eUSB `/bd0/vxWorks`) | `uart0` (`JP3`), `uart2` (PMU), `pex1`, `pex2` (88SE9122 SATA), `sata` (`sata_mv`), `usb0` (internal eUSB SSD), `i2c0`, `i2c1` (backplane LEDs/bays), `gpio`, `xor0`, `eth1`. Runs **BeyondRAID (`runesa.vxe`)**, disk management, bay power, LEDs, fan/PMU control, and hibernation. |
| **NAS Front-End** | **CPUs 1–3** (3 cores) | **Linux 3.2.96-3** (`LxImage` + NOR `rfs0`/`rfs1`) | Load/Entry `0x20008000` (~1.5 GB RAM; `mv_sh_mem=0x80000000:0x100000 mv_ipc=0`) | `uart1` (`JP2`), `eth0` (1 Gbps LAN), `xor1`, `spi`, `mstr`. Mounts the BeyondRAID block device exposed by VxWorks, formats/serves **ext4**, runs `nasd` (TCP 5000/5001, UDP 5002), Samba (SMB), Netatalk (AFP), Avahi, NTP, DroboApps, and recovery listener (UDP 4999). |

---

## 2. Inter-OS & Intra-OS IPC Architecture

### A. VxWorks ↔ Linux Inter-Core Bridge (`SHMQueue`)
*Verified directly from unstripped `vxWorks` symbols and strings (`SHMQueueInit`, `SHMQueueCreate`, `SHMQueueSendMsg`, `SHMQueueRecvMsg`):*

- CPU 0 (VxWorks) and CPU 1 (Linux) synchronize at boot (`SHMQueueInit: CPU0: Ready to wait for CPU1 to come online`) over a dedicated shared-memory region (`mv_sh_mem=0x80000000:0x100000`).
- Communication uses **bidirectional shared-memory slot ring queues**:
  - **`VxToLx`** (VxWorks → Linux)
  - **`LxToVx`** (Linux → VxWorks)
- Each queue slot carries a **per-slot CRC**, signaled across cores via **Marvell hardware doorbell interrupts**.
- *(Correction from legacy archive: Wind River `ipcom_*` symbols in `vxWorks` are the standard VxWorks TCP/IP stack — NOT the VxWorks↔Linux AMP bridge!)*

### B. VxWorks Kernel ↔ `runesa.vxe` RTP IPC (`msgQ`)
- BeyondRAID runs as a VxWorks **Real-Time Process (RTP)** (`runesa.vxe`), separate from the VxWorks kernel (`vxWorks`).
- Kernel drivers and `runesa.vxe` communicate over VxWorks message queues (`msgQSend`/`msgQReceive`), including:
  - `RtpKernelNativeRequestQueue`
  - `RtpKernelNativeResponseQueue`
  - `DiskIOCompleteQ`
- Both also share large pinned **Shared Memory Arenas** (`SM_ID_*`) so storage metadata and write journals survive RTP restarts and can be hibernated cleanly to eUSB on power loss.

---

## 3. Verified VxWorks Shared-Memory Arenas (`SM_ID_*`)

Observed directly in `vxWorks` symbols and `Serial_LOG3.txt` boot telemetry (sizes shown from 2 GB 5D3 boot; 5N AMP scales these for its ~512 MB VxWorks RAM slice):

| Arena Symbol | Purpose | Observed Size (5D3) |
|---|---|---:|
| `SM_ID_J1` | Primary write journal (hibernated to `/bd0/J1` on power loss) | 512 MB |
| `SM_ID_HLBAT` | Host LBA Translation Table (virtual-to-BeyondRAID map cache) | 322 MB |
| `SM_ID_ZMDT` | Zone Meta Data Tracker memory | 128 MB |
| `SM_ID_J2` | Secondary / metadata journal (hibernated to `/bd0/J2`) | 100 MB |
| `SM_ID_SBFC` | Smoothing Buffer / Flash Cache (`SBF_C`) | 64 MB |
| `SM_ID_CRO` | Cluster / Cache / Read-Only arena | 50 MB |
| `SM_ID_CACHED` | Cached metadata / blocks | 30 MB |
| `SM_ID_DP` / `DBV` / `DS` | DiskPack / Disk Block / Disk State arenas | 10 MB each |
| `SM_ID_AMIT` | Vx Kernel Automated Memory Integrity Test (`/bd0/AMIT`) | 8 MB |
| `SM_ID_NV_DRAM_SIM` / `J1TAGS` | Non-volatile DRAM simulation & J1 tags (`/bd0/J1TAGS`) | 1 MB |
| `SM_ID_SHMQ` / `SHLX` / `SHVX` | Inter-OS shared-memory queues & sync descriptors | — |
| `SM_ID_IC_SGL` / `ALLOC` / `MGMTPOOL` / `LX_PANIC` | Scatter-Gather Lists, allocator pool, management pool, Linux panic buffer | — |

---

## 4. Stock Linux Rootfs & Services (`LXFS` / NOR Chip 0)

- **NOR Flash Chip 0 (64 MB at `0xD8000000`)** holds A/B rootfs slots (`rfs0` and `rfs1`, 30 MB JFFS2 each), plus `nor_hdr` (1 MB) and `var` (3 MB RW JFFS2).
- At runtime, root is mounted **read-only** with `aufs` overlays on `tmpfs` for `/bin` and `/etc`.
- **Network daemon (`nasd`)** runs exclusively on the Linux side — confirmed by verifying that `DRINETTM`, `DRINASD`, and `ESATMUpdate` strings are **absent from both `vxWorks` and `runesa.vxe`**.
- **No SSH daemon is shipped in stock firmware** — Dropbear SSH is installed separately as a DroboApp onto the user disk pack.

---

## 5. Power-Loss Hibernation & Failure Cascades

- On AC power loss (or critical PMU fault), the internal Li-ion battery keeps RAM powered long enough for VxWorks to execute `bspScuttle`, flush `J1`, `J2`, `J1TAGS`, and `AMIT` to the internal eUSB stick (`/bd0/`), write `hibHdr` and a crashlog, and instruct the PMU to cut power.
- **Split-brain hazard:** Because both OSes monitor each other over `SHMQueue`, halting only the Linux side in U-Boot (or a failed partial flash) causes VxWorks to time out after ~30 seconds and panic/reset the system.

---

## 6. Open Research Items (Phase 2 & Phase 5)

- [ ] Unpack `LXFS` from `.tdf` and extract the exact Linux-side `mv_ipc` / `SHMQueue` kernel module and `nasd` binary.
- [ ] Document exact `SHMQueue` packet structs from `vxWorks` DWARF (`.debug_info`).
- [ ] Confirm exact 5N AMP RAM split addresses (`vxWorks` vs `LxImage`) from live 5N crashlogs & U-Boot env.
