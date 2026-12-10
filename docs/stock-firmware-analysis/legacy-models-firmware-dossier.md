# Legacy Pre-Armada-XP Drobo Firmware Architecture Dossier (`Gen2` through `B1200i`)

Complete binary static analysis of **all 7 legacy (pre-Armada-XP) Drobo firmware families** unpacked directly from the official archived releases — completing **17 / 17 model coverage** across every Drobo firmware ever shipped!

---

## 1. Master Binary Verification Table (All 7 Legacy Families)

| Model & Latest Good FW | Container & TDIH | `imageKey = 0x18812005` | Segments | OS / Kernel Architecture | Embedded PMU S-Records (`VXIM`) | Stock SSH / Analytics |
|---|---|---|---|---|---|---|
| **Drobo Gen2** (`1.4.2`, `'Drobbie'`) | `.tdz` → `.tdf` (`3.33 MB`) | Legacy **`TDIH v4`** (`484 B` hdr) | Legacy `v4` layout | Monolithic VxWorks (ARM) | Legacy supervisor | DAS (No Linux) |
| **Drobo S** (`2.1.5`, `'Drobo3'`) | `.tdf` (`4.27 MB`) | ✅ **`TDIH v5` VERIFIED** | **`FPGA`** (`781 KB`), `VXIM` (`3.49 MB` → `8.41 MB`) | Monolithic **`VxWorks 6.3`** + on-board **FPGA bitstream**! | `702` legacy `S1` records | DAS (No Linux) |
| **DroboPro** (`1.2.3`, `'DroboPro'`) | `.tdf` (`22.28 MB`) | ✅ **`TDIH v5` VERIFIED** | `LXKI` (`2.84 MB`), `LXFS` (`14.68 MB`), `VXIM` (`3.40 MB` → `8.18 MB`) | Marvell `MV78200` AMP: **`Linux 2.6.22.18`** (GCC 4.2.0) + **`VxWorks 6.3`** | `658` legacy `S1` records | `JFFS2-LE`, no Dropbear, **zero GA** |
| **Drobo B800i / Elite** (`2.0.6`, `'Voltron'`) | `.tdz` → `.tdf` (`22.34 MB`) | ✅ **`TDIH v5` VERIFIED** | `LXKI` (`2.84 MB`), `LXFS` (`14.68 MB`), `VXIM` (`3.46 MB` → `8.30 MB`) | Marvell `MV78200` AMP: **`Linux 2.6.22.18`** + **`VxWorks 6.3`** (iSCSI) | `656` legacy `S1` records | `JFFS2-LE`, no Dropbear (`2.0.6` removed GA present in `2.0.5`) |
| **Drobo FS** (`1.2.7`, `'DroboNAS'`) | `.tdz` → `.tdf` (`28.51 MB`) | ✅ **`TDIH v5` VERIFIED** | `LXKI` (`1.60 MB`), `LXFS` (`22.02 MB`), `VXIM` (`3.34 MB` → `8.00 MB`) | Marvell `MV78200` AMP: **`Linux 2.6.22.18`** + **`VxWorks 6.3`** (5-bay NAS) | `702` legacy `S1` records | `JFFS2-LE`, **built-in Dropbear SSH**, has GA strings |
| **Drobo B800fs / ProFS** (`2.1.8`, `'Fugitoid'`) | `.tdz` → `.tdf` (`28.51 MB`) | ✅ **`TDIH v5` VERIFIED** | `LXKI` (`1.63 MB`), `LXFS` (`22.02 MB`), `VXIM` (`3.34 MB` → `8.01 MB`) | Marvell `MV78200` AMP: **`Linux 2.6.22.18`** + **`VxWorks 5.5`** (8-bay NAS) | `657` legacy `S1` records (`0xE000..0xF4F7`) | `JFFS2-LE`, **built-in Dropbear SSH**, `DroboSync` (`rsyncd`), **zero GA!** |
| **Drobo B1200i** (`1.3.7`, `'Drobo B1200i'`) | `.tdf` (`28.31 MB`) | ✅ **`TDIH v5` VERIFIED** | `LXKI` (`6.18 MB`), `LXFS` (`22.02 MB`) *(NO `VXIM`!)* | **Cavium Octeon MIPS64** (Big-Endian **`JFFS2-BE`**, pure Linux — no VxWorks!) | N/A (Linux-managed) | `JFFS2-BE`, no Dropbear, **zero GA** |

---

## 2. Key Cross-Generation Architectural Insights

1. **Universal `imageKey = 0x18812005` Unsigned Container Continuity:**
   - Every single `TDIH v5` firmware from **Drobo S (`2010`)**, **DroboPro**, **DroboFS**, **B800i**, **B800fs**, and even the **MIPS64 `B1200i`**, all the way through **5N / 5N2 / 5D / 5D3 / 8D / B810n / B810i**, uses the exact same unsigned `556`-byte `TDIH v5` XOR signature verified by [`tools/tdf_pack.py`](../../tools/tdf_pack.py)!
2. **Legacy MSP430 PMU Lineage (`0xE000..0xF4F7`) vs. Modern Armada XP (`MSP430F2252`/`F2272`):**
   - Even pre-Armada-XP models (`Drobo S`, `DroboPro`, `DroboFS`, `B800i`, `B800fs`) already embedded earlier-generation TI MSP430 S-Records (`656–702` `S1` lines) inside their gzipped `uImage` `VXIM` payloads!
   - **CRITICAL:** Their memory map (`0xE000..0xF4F7`) is completely different from modern Armada XP Family A (`0xC000..0xE7FE`) and Family B (`0x8000..0xDFFE`). **Never** flash `PMU_Full_v307a.txt` or `patch_tdf_immortal_pmu.py` to any pre-Armada-XP model!
3. **Drobo `B1200i` Is the Only Pure-Linux Big-Endian MIPS64 Unit:**
   - Unlike every other Drobo (which uses ARM32 VxWorks for BeyondRAID), the 12-bay enterprise **`B1200i`** runs **Cavium Octeon MIPS64 Linux** with a **Big-Endian JFFS2 (`0x1985` BE)** rootfs and zero `VXIM` segment.
4. **Why `B800fs` & `DroboFS` Are Easy Future OpenDrobo Targets:**
   - Both `B800fs` (`2.1.8`) and `DroboFS` (`1.2.7`) already ship `JFFS2-LE` (`LXFS`), built-in `/sbin/dropbear` SSH (`/etc/init.d/enable_dropbear`), and unsigned `TDIH v5` `.tdf` containers — see [`devices/drobo-b800fs/README.md`](../../devices/drobo-b800fs/README.md) for the complete `B800fs` breakdown!
