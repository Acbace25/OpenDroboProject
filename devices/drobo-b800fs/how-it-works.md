# How the Drobo B800fs / ProFS ("Fugitoid") Actually Works

> **Need to recover files from a dead Drobo B800fs / ProFS right now?** Follow our [**Hardware-Free Data Recovery Handbook**](../../docs/guides/data-recovery.md) — static binary RE proved B800fs compiles **zero `PQStripe`** (only `HStripe` + `DRStripe` RDP, verified across all 6–9 bay combinations in [`test_b800fs_8bay_packs.py`](../../beyondraid/tests/test_b800fs_8bay_packs.py))!
> **Big-picture cross-model architecture:** See [**How Drobo Hardware, Multi-OS CPUs & BeyondRAID Actually Work**](../../docs/beyondraid/how-drobo-and-beyondraid-work.md).

---

## 1. Dual-Core `MV78200` AMP + 8 Native SATA Lanes + `MSP430F2132`

Built on the rack-grade **`DroboPro MB V3.1` / `BP V3.1`** PCB, the **Drobo B800fs (`Fugitoid`)** is an 8-bay **Dual-OS AMP** NAS that predates the Armada XP 5N/5N2 — and boots entirely from a **`64 MiB` Spansion parallel CFI NOR flash (`U5`)** with **no internal eUSB DOM**:

```mermaid
flowchart LR
    NET["LAN Clients\n(2x 1 GbE via Marvell 88E1121R\nLinux bond0 Link Aggregation)"] <-- "eth0 + eth1" --> LX
    subgraph SOC["Marvell MV78200 Discovery Innovation (2x ARMv5TE @ 1.2 GHz, 512 MiB DDR2)"]
        LX["CPU 1: Linux 2.6.22.18 (J3 UART1)\n• U-Boot 1.1.4 -> 21 MiB JFFS2 rootfs\n• Samba, AFP, Dropbear v0.52, DroboApps\n• nasd-fugi & DroboSync (rsyncd 873)\n• Mounts up to 2x 16 TiB ext4 volumes"]
        SHM["SHARED_MEM (0xA0800000)\n+ 8x HW Semaphores (0xF1020500)\n• shared_mem.ko IPC & virtual SCSI"]
        VX["CPU 0: Wind River VxWorks 6.3 (J2 UART0)\n• /romfs/runesa.vxe (7,108 syms)\n• 2x Marvell 88SX7042 (8 NATIVE SATA-II!)\n• 2x PCA9555 LEDs/Power & 2x LM95234"]
        LX <--> SHM <--> VX
    end
    VX <-- "PMU UART" --> PMU["3rd CPU: TI MSP430F2132 (U47, 8 KiB)\n• 55-002011-01 3-cell 7500 mAh Battery\n• FSP180-1H01 180W Internal PSU\n• 10-sensor thermal & fan control"]
    VX <--> DRIVES["8x 3.5-inch SATA Bays\n(Zero Port Multipliers!)"]
```

### Live-Verified Flash & Dual-CPU Boot Architecture (From Our Full `64 MiB` NOR Dump)
1. **Single `64 MiB` Spansion `S29GL512P11TFI01` NOR (`0xF8000000`–`0xFBFFFFFF`, 512 × 128 KiB sectors)** holds EVERYTHING:
   - **`U-Boot 1.1.4` (`DRI v0.55`)** @ `0xFBF80000` (with factory `0xBEEFCAFE` MAC/serial tokens @ `0xF80C0000`).
   - **Dual A/B Redundant Firmware Banks:** Bank #1 @ `0xF8100000` and Bank #2 @ `0xF9DC0000` — U-Boot automatically checks `bootFailureCount` and falls back to the healthy bank if an update fails!
   - **Persistent `TFFS`** (`0xFB900000`, `2 MiB` VxWorks crashlogs/config) and **`/var`** (`0xFBB00000`, `2 MiB` Linux config).
2. **CPU 1 (`J3` UART1)** runs U-Boot `1.1.4` → boots **`Linux 2.6.22.18`** (`mtdparts=cfi_flash_0:3m@1m(kernel),21m@4m(root_fs),2m@59m(var)`), mounting `LXFS` on `/dev/mtdblock1`!
3. **CPU 0 (`J2` UART0)** runs **`VxWorks 6.3` (`WIND 2.9`)** (`Fugitoid.release.bin`), arbitrates shared NOR flash access via **MV78200 Hardware Semaphore #0 (`0xF1020500`)**, initializes both **`88SX7042`** 4-port PCIe SATA-II controllers (8 direct lanes with zero port multipliers!), and brings up BeyondRAID!

---

## 2. How BeyondRAID & Silicon Differ on the B800fs

- **Layout Tag:** NAS **Major `2`** (`ext4`), supporting up to **two `16 TiB` volumes** (`/mnt/DroboFS` & `/mnt/DroboFS1`) — no `TI0Z-MA` shift.
- **8-Bay Parity Proof:** Static RE proved `Fugitoid` compiles **ONLY `HStripe` (up to `HStripe7`/`HStripe9`) + `DRStripe` (`XOR2DWindow` RDP: `DRStripe4/5/6/8`) + `MStripe8` — ZERO `PQStripe` / Reed-Solomon!**
- **Cleanest Stock NAS Rootfs:** Zero Google Analytics, zero phone-home beacons, zero UDP `4999` backdoor; ships built-in Dropbear `v0.52` (RSA-only) and `DroboSync` (`rsync` TCP `873`, predecessor of `DroboDR`).
- **Live-Caught `MSP430F2132` `Info B` Bug:** Unlike 5N/5D's `MSP430F2252`, B800fs uses an `8 KiB` **`MSP430F2132` (`U47`, `MVT 1.009.00192`)** — and our live `J2` dump caught brownout corruption of `Info B (0x1080)` (`65535 Failed cycles` / `7158278h`, [`pmu/README.md`](pmu/README.md))!
- **Two Separate Internal Batteries:** `DroboPro MB V3.1` carries **both** the rechargeable `3.7 V 7500 mAh` 3-cell Li-ion hold-up pack (`55-002011-01` on `CON5`, powering `tHibernate` DRAM flushes on AC loss) **and** a completely separate non-rechargeable **`3.0 V` `CR2032` coin cell** in a vertical holder beside `CON5` that powers **only the hardware RTC** (`The current hardware RTC time is: ...` on `J2`; dead coin cell never bricks the unit).
- **Emulation & Custom FW:** Live-boots BOTH `VxWorks 6.3` (`WIND 2.9`) AND `Linux 2.6.22.18` + our patched `21 MiB` `LXFS.jffs2` in QEMU `9.2.0` `-M drobo-mv78200` ([`custom-firmware/`](custom-firmware/README.md), [`serial-and-uboot.md`](serial-and-uboot.md)) and runs as an 8-bay Official-Dashboard-compatible Virtual Drobo via `--preset b800fs-8bay-ddr`!
