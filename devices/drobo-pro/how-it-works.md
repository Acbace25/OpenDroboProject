# How the DroboPro (`DRPR1-A`) & B800i Actually Work

> **Need to recover files from a dead DroboPro / B800i right now?** Follow our [**Hardware-Free Data Recovery Handbook**](../../docs/guides/data-recovery.md) — `beyondraid.recovery` supports multi-LUN (`--lun`), `NTFS`/`HFS+`/`exFAT`, and 6–8 bay `HStripe`/`DRStripe` stripes!
> **Big-picture cross-model architecture:** See [**How Drobo Hardware, Multi-OS CPUs & BeyondRAID Actually Work**](../../docs/beyondraid/how-drobo-and-beyondraid-work.md).

---

## 1. Shared `DroboPro MB V3.1` Dual-OS AMP Motherboard

Surprisingly, even though the **DroboPro (`DRPR1-A`)** and **Drobo B800i (`Voltron`)** are Direct-Attached / iSCSI SAN devices (NOT SMB NAS boxes!), they still run **TWO operating systems** on the **exact same Marvell `MV78200` motherboard** (`DroboPro MB V3.1` + `BP V3.1`) as the **Drobo B800fs / ProFS**:

```mermaid
flowchart LR
    HOST["Windows / macOS / VMware Host\n(iSCSI TCP 3260, FireWire 800, or USB 2.0)"] <--> SOC
    subgraph SOC["Marvell MV78200 (2x ARMv5TE @ 1.2 GHz, 512 MiB DDR2, 64 MiB NOR)"]
        LX["CPU 1: Linux 2.6.22.18\n• Runs /usr/bin/iscsiTgt (iSCSI Target!)\n• Manages 1 GbE NIC & Management Stack\n• No Samba / No ext4 filesystem"]
        SHM["SHARED_MEM Ring + HW Semaphores\n(Inter-Core Block & Control Bridge)"]
        VX["CPU 0: Wind River VxWorks 6.3\n• runesa.vxe (BeyondRAID Engine)\n• 2x Marvell 88SX7042 (8 Native SATA-II)\n• USB 2.0 / FireWire 800 & LEDs"]
        LX <--> SHM <--> VX
    end
    VX <-- "PMU UART" --> PMU["3rd CPU: TI MSP430F2132 (U47)\n+ 55-002011-01 3-cell 7500 mAh Battery"]
```

### How It Differs From the Sibling Drobo B800fs / ProFS
- **Same Core Silicon:** Marvell `MV78200`, `512 MiB` DDR2, dual-bank `64 MiB` Spansion `S29GL512P` NOR (`flashboot 1`/`2`), `2× Marvell 88SX7042` (8 native SATA-II lanes), `2× PCA9555` + `2× LM95234` backplane, `FSP180-1H01` `180 W` internal PSU, **`55-002011-01` `7500 mAh` 3-cell Li-ion hold-up pack (`CON5`) + separate `CR2032` RTC coin cell**, and **`U47 = TI MSP430F2132`** PMU!
- **Different Linux Role:** Instead of formatting `ext4` and running Samba/AFP (`nasd-fugi`), CPU 1 Linux runs **`/usr/bin/iscsiTgt`** to serve raw BeyondRAID block LUNs over Gigabit Ethernet iSCSI (while CPU 0 VxWorks directly serves USB 2.0 / FireWire 800!).
- **Different BeyondRAID Layout Families:**
  - **DroboPro (`FW 1.2.3`):** Layout **`0 / 24`** (DAS / single-initiator iSCSI, host-formatted `NTFS`/`HFS+`/`VMFS`, `16 TiB` LUNs).
  - **Drobo B800i / Elite (`FW 2.0.6`):** Layout Major **`1`** (multi-LUN iSCSI SAN with CHAP authentication and multi-initiator clustering).
  - **Parity:** Both compile Mirrors + `HStripe3..9` + `DRStripe4..8` RDP — **zero `PQStripe`**!
- **Emulation:** Both `pro` and `b800i` are built into [`emulation/virtual_drobo.py`](../../emulation/virtual_drobo.py) with live RFC 3720 iSCSI (`--iscsi-port 3260`) + SCSI Mode Page `0x3A` and QEMU `-M drobo-mv78200`!
