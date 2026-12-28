# How the Drobo 5D ("Bumblebee") Actually Works

> **Need to recover files from a dead Drobo 5D right now?** Follow our [**Hardware-Free Data Recovery Handbook**](../../docs/guides/data-recovery.md) — **40/40 live 5D runs (3–5 mixed bays + mSATA, SDR & DDR, `NTFS` + `TI0Z-MA`, battery flush & dirty AC pull) verified 100% SHA-256!**
> **Big-picture cross-model architecture:** See [**How Drobo Hardware, Multi-OS CPUs & BeyondRAID Actually Work**](../../docs/beyondraid/how-drobo-and-beyondraid-work.md).

---

## 1. Single-OS Bare-Metal VxWorks (Zero Linux!) + 2nd CPU PMU

Unlike the Drobo 5N/5N2 NAS models, the **Drobo 5D (`BumbleBee 1.0`)** runs **NO Linux at all** — the entire Marvell Armada XP SoC is dedicated 100% to **Wind River `VxWorks 6.8`** and **`runesa.vxe`**! That eliminates the Linux `SHARED_MEM` + Samba bottleneck and lets the 5D push **~250–300 MB/s** straight over USB 3.0 or Thunderbolt:

```mermaid
flowchart LR
    PC["Windows / macOS / Linux Host\n(Host owns NTFS / HFS+ / exFAT / APFS\n+ SCSI Mode Page 0x3A/0x35 & 0xEA)"] <-- "USB 3.0 (PLX USB3380)\nor Dual Thunderbolt (Intel DSL3510L)" --> VX
    subgraph SOC["Marvell Armada XP (1 GiB SK Hynix DDR3, NO Linux!)"]
        VX["Monolithic Wind River VxWorks 6.8 (VXIM)\n• Embedded /romfs/runesa.vxe (relocated to 0xCF101000)\n• Direct PCIe -> USB3380 / DSL3510L Target SCSI\n• mvSata EDMA (5 bays + underside mSATA)\n• mvXor HW XOR Parity + PCA9555 17-LEDs"]
    end
    VX <-- "UART2 (38400 8N1)" --> PMU["2nd CPU: TI MSP430F2252 (U30)\n• 100.000% identical PMU FW to 5N & 5N2!\n• 18650 Battery (45-90s tHibernate flush)\n• Power Button, Fan & LED PWM"]
    VX <--> DRIVES["5x 3.5-inch SATA Bays (BP V4.0)\n+ Underside mSATA Cache SSD"]
```

### Boot Sequence & Storage Layout
1. **TI `MSP430F2252` (`U30`)** powers up the `200-00038-005` mainboard.
2. **U-Boot (`UBBB`)** loads the single monolithic **`VXIM` (`vxWorks` 6.8, ~20 MiB)** image from the removable **`982 MiB` Apacer eUSB DOM (`J4`)**.
3. `vxWorks` extracts **`/romfs/runesa.vxe`** into RTP virtual address **`0xCF101000`** (which is why any code patch in 5D `runesa.vxe` MUST be 100% PC-relative with `0` `.rela.text` hazards — see [`tools/build_5d_custom_tdf.py`](../../tools/build_5d_custom_tdf.py)!).
4. BeyondRAID presents a raw **`64 TiB` SCSI block device** over `PLX USB3380` (USB 3.0) or the removable `Intel DSL3510L` Thunderbolt daughterboard. Your PC's OS formats and owns the filesystem (`NTFS`, `HFS+`, `exFAT`, or `APFS`).

---

## 2. How BeyondRAID Differs on the Drobo 5D vs. Drobo 5N

- **Layout Tag:** **`0 / 34`** (DAS — host-owned filesystem, `64 TiB` thin LUN).
- **`TI0Z-MA` (+8-Sector / `4 KiB` Alignment Shift):** Because Windows GPT puts Partition 1 at LBA `32768` (or MSR at LBA `34`), Drobo 5D injects an Alignment Manager (`"AM-ODS"` v2) shifting host LBAs by `+6` or `+8` sectors so host 4 KiB clusters align cleanly with BeyondRAID's 4 KiB `CATEntry` clusters. `beyondraid.recovery` decodes `TI0Z-MA` automatically!
- **Underside mSATA Cache SSD (`LBA 8` `DIS`):** On 5D, BeyondRAID leaves sector `0` untouched and places the mSATA SSD's `DIS` header at 4K-aligned **`LBA 8` (`0x1000`)** (`flags=0x02000000`, `pad=64`). Like 5N, `BFC-rmrh` is strictly a read cache — user data is never stranded on the mSATA SSD!
- **Parity Compiled:** `99.65%` identical C++ core to Drobo 5N (`Mirrored`/`Mirrored3`/`MStripe4`, `HStripe3/4/5`, `DRStripe4/5`, **zero `PQStripe`**).
- **18650 Battery `tHibernate` Flush (Live-Proven):** In our live mid-copy AC pull (`dom/README.md`), the 14-year-old 18650 held `4.214 V → 3.929 V` for 46–90 seconds while `bspScuttle` cut HDD power and flushed DRAM + `hibHdr`/`J1`/`J2` cleanly to `/bd0`!
- **Management Protocol:** No Ethernet! Official Drobo Dashboard & OpenDrobo Web Dashboard (`dashboard/web/drobo_das.py` + `rust/opendrobo-daemon`) talk via **SCSI `MODE SENSE(10)` Page `0x3A`** (24 subpages, including **Subpage `0x35`** for live SMART temp °C, SSD wear %, and `RPM / 200`!) and **Vendor `0xEA` SysOps** (`0x06` Blink, `0x08` Night Mode, `0x0A` Console).
- **Emulation & Custom Firmware:** [`5D-ODP-CF-*`](custom-firmware/README.md) · [`teardown-guide.md`](teardown-guide.md) · `python emulation/virtual_drobo.py --preset 5d-usb-msata --with-web-dashboard` · QEMU `run_tier4_qemu.py vxworks --model 5d`.
