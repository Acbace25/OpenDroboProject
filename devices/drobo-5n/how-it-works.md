# How the Drobo 5N ("Shockwave") Actually Works

> **Need to recover files from a dead Drobo 5N right now?** Follow our [**Hardware-Free Data Recovery Handbook**](../../docs/guides/data-recovery.md) — **53/53 live 5N runs (1–5 bays, SDR & DDR, `ext4`) verified 100% SHA-256!**
> **Big-picture cross-model architecture:** See [**How Drobo Hardware, Multi-OS CPUs & BeyondRAID Actually Work**](../../docs/beyondraid/how-drobo-and-beyondraid-work.md).

---

## 1. Three CPUs, Two Operating Systems, One Chassis

The Drobo 5N (`Shockwave 1.0`) is a **Dual-OS Asymmetric Multi-Processing (AMP)** computer with a **third independent 16-bit microcontroller** supervising power:

```mermaid
flowchart LR
    HOST["Windows / macOS / Linux PC\n(SMB, AFP, SSH, Dashboard)"] <-- "1 GbE (eth0)" --> LX
    subgraph SOC["Marvell Armada XP MV78460 (Quad-Core ARMv7 @ 1.2 GHz, 2 GiB DDR3)"]
        LX["Cores 1-3: Linux 3.2.96-3\n• mvneta GbE, Samba, AFP, Dropbear\n• nasd (UDP 5002 / TCP 5000-5001)\n• ext4 mounted on /dev/sda\n• DroboApps"]
        SHM["1 MiB SHARED_MEM Ring\n(0x7BFFC000 + MPIC Doorbells)\n• dri_dnas.ko virtual SCSI HBA\n• /bin/esa vxcmd IPC"]
        VX["Core 0: Wind River VxWorks 6.8\n• runesa.vxe (BeyondRAID RTP)\n• mvSata EDMA (5 bays + mSATA)\n• mvXor HW XOR Parity DMA\n• PCA9555 17-LEDs & Fan"]
        LX <--> SHM <--> VX
    end
    VX <-- "UART2 (38400 8N1)" --> PMU["3rd CPU: TI MSP430F2252 (U30)\n• Always-on 16-bit MCU\n• Monitors 18650 Battery & AC\n• Controls Power Button & PWM"]
    VX <--> DRIVES["5x 3.5-inch SATA Bays\n+ Underside mSATA Cache SSD"]
```

### Boot Sequence (Power Button → Green LEDs)
1. **TI `MSP430F2252` PMU (`U30`)** senses the rear toggle switch, enables main power rails, and releases Armada XP reset.
2. **Marvell U-Boot `2009.08` (`UBSW.bin` on SPI NOR)** initializes `2 GiB` DDR3, queries the MSP430 over `UART2` (`"V"` → `"1.0.0x307A"` stock / `"1.0.0x307C"` Immortal PMU `v124`), reads `ENVY.bin` from the internal **~981 MiB Apacer eUSB DOM**, and launches **both OSes simultaneously**:
   - **Core 0** boots **Wind River `VxWorks 6.8` (`VXI2`)** from the DOM, mounts `/bd0` (the FAT16 DOM), and launches **`runesa.vxe` (`RTPI`)** as a VxWorks Real-Time Process.
   - **Cores 1–3** boot **`Linux 3.2.96-3` (`LXKI`)** at physical RAM `0x20000000+` and mount **`rootfs.jffs2` (`LXFS`, `30 MiB`)** from CFI NOR flash (`0xD8000000`).
3. **`runesa.vxe` spins up the 5 front SATA bays** (staggered via `PCA9555` `0x23`), reads `DIS`/`RMMD`/`ZoneTabl`, and exposes a single thin-provisioned **`64 TiB` virtual SCSI disk** over `SHARED_MEM` (`0x7BFFC000`).
4. **Linux `dri_dnas.ko`** sees that virtual disk as `/dev/sda`, mounts the **`ext4`** partition at `/mnt/DroboFS`, starts Samba/AFP/DroboApps, and runs `/sbin/nasd` for Dashboard control.

---

## 2. How BeyondRAID Works Specifically on the Drobo 5N

- **Layout Tag:** **`2 / 18`** (NAS `ext4`, `64 TiB` thin LUN, **no** `TI0Z-MA` LBA shift).
- **Parity Compiled:** Mirrors (`SelfMirrored`, `Mirrored`, `Mirrored3`, `MStripe4`), Horizontal XOR (`HStripe3/4/5`), and Row-Diagonal Parity (`DRStripe4`, `DRStripe5` `12 KiB` with col-0 zero-pad). **Zero `PQStripe` / Reed-Solomon** — 100% pure XOR (`mvXor`).
- **mSATA Accelerator Cache:** Strictly a **read cache (`BFC-rmrh`)** — user files are never stranded on the mSATA SSD ([`msata-bfc-cache.md`](../../docs/beyondraid/msata-bfc-cache.md)).
- **18650 Battery & PMU Quirk:** On AC loss, `tHibernate` flushes DRAM to `/bd0/hibHdr` + `J1`/`J2` in ~45–90s. On stock PMU firmware (`v307a`), a dying battery triggers unguarded flash writes that corrupt `0xF32C = 0x0000` — permanently fixed by our [**Immortal PMU `v124`**](pmu/README.md)!
- **Known Stock Kernel Quirk (Issue #9):** Under sustained multi-TB SMB writes, untuned stock `Linux 3.2.96-3` + `dri_dnas 2.1.0` can saturate the `1 MiB` `SHARED_MEM` ring ([`5n-linux-kernel-dri-dnas-panic-analysis.md`](../../docs/stock-firmware-analysis/5n-linux-kernel-dri-dnas-panic-analysis.md)).

## 3. How Official Software & OpenDrobo Interact With the 5N
- **Official Drobo Dashboard:** Discovers the 5N via `UDP 5002` `DRINETTM` → `294 B` `DRINASD\0` TCP callback → `TCP 5000` (`<ESATMUpdate>`) + `TCP 5001` (`<TMCmd>` XML).
- **OpenDrobo Upgrades:** [OpenDrobo Web & Android Dashboard](../../dashboard/README.md) · [`5N-ODP-CF-*` Hardened Firmwares](custom-firmware/README.md) · [Mainline Debian 13 Kit](custom-linux/opendrobo-debian-kit/README.md) · [Emulation (`--preset 5n-home-sdr` / Tier 4 QEMU `9.2.0` Dual-OS AMP)](../../docs/emulation/cookbook-and-configs.md) · [`OBR1` / `OBR2`](../../beyondraid/open_beyondraid/README.md).
