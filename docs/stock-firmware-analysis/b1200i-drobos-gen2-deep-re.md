# Drobo B1200i (`Gort`), Drobo S (`Drobo3`), and Drobo Gen2 (`Drobbie`) Deep Binary Reverse Engineering

> **Status:** Deep static & **Ghidra `12.2` C decompilation** across three previously under-documented Drobo hardware architectures:
> 1. **Drobo B1200i (`Gort`, FW `1.3.7`)** — Cavium Octeon MIPS64/MIPS32 **Big-Endian** (`12`-bay iSCSI SAN)
> 2. **Drobo S (`Drobo3`, FW `2.1.5`)** — Marvell `MV78x00` ARM32 LE (`5`-bay USB 3.0 / eSATA / FireWire 800 DAS + Xilinx FPGA)
> 3. **Drobo Gen2 (`Drobbie`, FW `1.4.2`)** — Marvell Orion `MV88F5181/5281` ARM32 LE (`4`-bay USB 2.0 / FireWire 800 DAS)

---

## 1. WORLD-FIRST DISCOVERY: Drobo B1200i (`Gort`) Is the ONLY Drobo with Hardware Galois-Field Reed-Solomon `PQStripe` RAID-6!

Previously, OpenDrobo proved across **every ARM-based Drobo model** (`5N`, `5N2`, `5D`, `5D3`, `5C`, `Gen3`, `8D`, `B800fs`, `B810n`, `B810i`, `Mini`, `FS`, `S`, `Gen2`) that `runesa.vxe` contains **zero Galois-field / Reed-Solomon `PQStripe` code** — ARM Drobos use **exclusively XOR** (`HStripe` for SDR, diagonal XOR `DRStripe` for DDR).

Extracting and decompiling **Drobo B1200i (`1.3.7`)** from its **Big-Endian JFFS2 (`0x1985` BE)** rootfs — now natively supported by [`tools/emulation/tier2_rootfs_harness.py`](../../tools/emulation/tier2_rootfs_harness.py) — uncovers a **major architectural exception**:

| Artifact Inside B1200i Big-Endian JFFS2 | Size | Architecture | Symbol Count | Key Finding |
|---|---:|---|---:|---|
| `/vxWorks` | `24,511,839 B` | `MIPS:BE:64:64-32addr` (Cavium Octeon) | **`16,992`** | Full Cavium Octeon hardware **GF($2^8$) RAID-6 offload** (`cvmrc_raid6_*`, `cvmx_raid_*`, `OcteonRaid.c`) + `ControlGortSesLED.c` SES backplane LEDs |
| Embedded `runesa.vxe` (inside `/vxWorks` romfs @ `0x248b39`) | `~18 MiB` | `MIPS:BE:64:64-32addr` | **`82,480`** | **LIVE `PQStripe4`..`PQStripe10` (`RedundancyType 0x19..0x1D`)** (`ZoneManager::RecoverPQStripeBlockDual @ 0x615670`) + Layout Major **`3`** (`3/1`, `3/2`)! |
| `/usr/bin/iSCSITgt.out` | `3,396,467 B` | `MIPS:BE:64:64-32addr` | **`3,363`** | Complete iSCSI target stack (`iscsiTgtChapLib.c`, `iscsiTgtLoginLib.cpp`, `md5c.c`) |

### 1.1 Ghidra `12.2` Proof: `ZoneManager::RecoverPQStripeBlockDual` (`0x615670` in `b1200i_runesa_vxe.elf`)

Ghidra `12.2` C decompilation of `_ZNK11ZoneManager24RecoverPQStripeBlockDualER10DataWindowS1_jRN9ZoneTable14ZoneTableEntryEmjjR9IOTracker` (`0x615670`, `2,184 B`) confirms the exact `PQStripe` contract:

- **Enum Range Enforcement:** Asserts `RedundancyType >= 0x19` (`25` = `PQStripe4`) and `<= 0x1D` (`29` = `PQStripe10`).
- **Allowed Stripe Widths (`param_5`):** Strictly **`4, 5, 6, 8, 10`** (where `k = width - 2` data blocks + `P` XOR parity + `Q` Reed-Solomon Galois parity).
- **Recovery Pipeline:**
  1. Allocates `DataWindow` buffers for all `width - 2` surviving blocks + `P` + `Q`.
  2. Reads surviving stripes via `RegionManager::ReadData(...)` with stride `uStack_74 = 0x18 / (width - 2)` across the 24-slot zone map.
  3. Invokes **`pqWindows(DataWindow **blocks, DataWindow &P, DataWindow &Q, uint fail1, uint fail2, uint k)`** (`_Z9pqWindowsPP10DataWindowRS_S2_jjj`), which calls into the VxWorks kernel Cavium Octeon RAID-6 offload engine!

### 1.2 Ghidra `12.2` Proof: Cavium Octeon Hardware GF($2^8$) RAID-6 (`cvmrc_raid6_recover_2datablocks @ 0xc1895d84`)

Decompiling `b1200i_vxWorks.elf` proves **exactly how B1200i performs dual-disk Reed-Solomon recovery in hardware**:

```c
// Reconstructed from Ghidra 12.2 decompilation of b1200i_vxWorks.elf @ 0xc1895d84
// Recovers 2 failed data blocks (x = min(fail1, fail2), y = max(fail1, fail2)) in one Octeon RAID-6 op!
int cvmrc_raid6_recover_2datablocks(
    uint num_data, uint len, void **ptrs, uint fail1, uint fail2,
    void *P_buf, void *Q_buf, void *wqe, uint flags)
{
    uint y = (fail1 > fail2) ? fail1 : fail2;
    uint x = (fail1 > fail2) ? fail2 : fail1;
    if (x == y || x >= 32 || y >= 32) return -1;

    // Vandermonde 2x2 inverse over GF(2^8):
    //   A = (g^(y - x) + 1)^(-1)
    //   B = A * g^(-y)
    uint8_t A = cvmrc_A[y - x];
    uint8_t B = cvmrc_gf_multiply(A, cvmrc_gf_inv_pow[y]);

    void   *in_bufs[32];
    uint8_t q_mults[40];
    int n = 0;
    for (uint i = 0; i < num_data; i++) {
        if (i != x && i != y) {
            in_bufs[n] = ptrs[i];
            // Combined GF multiplier for surviving block i:
            q_mults[n] = cvmrc_gf_multiply(B, cvmrc_gfmult[i]) ^ A;
            n++;
        }
    }
    in_bufs[n]     = P_buf;  q_mults[n]     = A;
    in_bufs[n + 1] = Q_buf;  q_mults[n + 1] = B;

    // Submit single hardware descriptor to Cavium Octeon RAID Engine (cvmx_raid_submit):
    // Simultaneously writes recovered D_x (via Q-pipe) and D_y (via P-pipe)!
    uint p_mask = (1u << (num_data - 1)) - 1;
    uint q_mask = (num_data == 32) ? 0xFFFFFFFFu : ((1u << num_data) - 1);
    return cvmrc_raid_offload_generic(
        num_data, len, in_bufs, ptrs[y], ptrs[x], wqe, flags, p_mask, q_mask, q_mults, 1, 0);
}
```

### 1.3 Ghidra `12.2` Proof: B1200i `DiskPackManager::understandLayout()` (`0xa6260`)

Decompiling `_ZNK15DiskPackManager16understandLayoutEv` (`0xa6260`, `644 B`) reveals B1200i's disk-pack layout gate:
```c
bool DiskPackManager::understandLayout() const {
    uint32_t ver = *(uint32_t *)(this + 0xec); // Big-Endian (major << 16) | minor
    bool ok = (ver == 0x00030001) || (ver == 0x00030002); // Accepts ONLY Layout 3/1 and 3/2!
    if (!ok) {
        EventLogManager::PostEvent("DPM::understandLayout: layout ... not understood");
        *(uint32_t *)(this + 0x248) = 2; // Mark pack rejected
    }
    return ok;
}
```
- **Why this matters:** B1200i uses **Layout Major `3`** (`3/1`, `3/2`), whereas ARM NAS models use Major `2` (`2/18`, `2/19`, `2/21`), ARM iSCSI SAN models use Major `1` (`1/13`, `1/30`), and ARM DAS models use Major `0` (`0/24`, `0/34..38`).
- **Why `Gort` SES LEDs are unique:** `ControlGortSesLED.c` (`gortSesLEDInit @ 0xc1a50a58`, `bspSetDriveLEDColor @ 0xc1860178`, `bspSetExpCylonLED @ 0xc185ff9c`, `expCycleDrivePower @ 0xc1a523d0`) drives all 12 bays through a SAS Expander SES-2 backplane rather than I²C PCA9555 expanders — AND even has a built-in hardware Cylon LED command (`expEnableCylonLED @ 0xc1a51970`)!

---

## 2. Drobo S (`Drobo3`, FW `2.1.5`) Deep Binary RE (`8,405,280 B` Decompressed ARM32)

Unpacking Drobo S `2.1.5`'s `VXIM` (`3,488,183 B` gzip-compressed U-Boot `uImage`, load address `0x00010000`) yields **`8,405,280 B`** of raw ARM32 Little-Endian VxWorks 6.3 (`GCC: Wind River VxWorks G++ 4.1-82`, `4.1.2`):

| Subsystem | Verified Evidence from Decompressed `VXIM` (`8.40 MiB`) |
|---|---|
| **SoC & BSP** | Marvell Discovery Innovation **`MV78x00`** (`../../VxWorks/bsps/TD78x00-D3/vxwSataIAL.c`), VxWorks `6.3`, internal codename **`Drobo3`** (`Drobo   Drobo3          3.00`, `Drobo3NasStuff`) |
| **BeyondRAID Parity** | **`HStripe3`, `HStripe4`, `HStripe5`, `HStripe7`, `HStripe9`** + **`DRStripe4..DRStripe10`** (`RecoverDRStripeBlockSecondary`, padding `DRStripe5 → 6`, `DRStripe10 → 12`) — **ZERO `PQStripe` / Galois-field code!** |
| **Disk-Pack Layout Gate** | `DiskPackManager::understandLayout` (`_ZNK15DiskPackManager16understandLayoutEv`), `J1Manager` + `J2Manager` journaling |
| **Xilinx FPGA Bridge** | Dedicated semaphore-guarded FPGA MMIO registers: `FPGA_CTRL_REG`, `FPGA_STATUS_REG`, `FPGA Interrupts / Interval / Bad Int`, with hardware interrupt-storm protection (`"Possible FPGA interrupt storm, disabling interrupts"`). Matches the Xilinx FPGA JTAG ID `0x02A56093` found in the companion `.tdf` segment! |
| **Host Transports** | **Triple-interface DAS:** `USB3` bridge (`"USB3 Host has Fully Recognized this Drobo as a Mass Storage Device"`), **`eSATA`**, and **FireWire 800 (`IEEE 1394`)** (`../sys1394Info.c`, `ifn1394AllocateAddressRange`, `IFN1394_*` — `340` string hits!) |
| **PMU & Battery** | Full PMU syscall interface (`showPMUState`, `Get PMU temps`, `PMU reports the DRAM data was %sVALID at bootup`, `Accumulated/Latest/Longest battery backup time`) |

---

## 3. Drobo Gen2 (`Drobbie`, FW `1.4.2`) Deep Binary RE (`8,043,344 B` Decompressed ARM32)

Unpacking Drobo Gen2 `1.4.2` (`TDIH v4` 484-byte header `"TrustedData Firmware"`, codename **`Drobbie`**, `3,333,656 B` gzipped U-Boot `uImage`, load address `0x00100000`) yields **`8,043,344 B`** of raw ARM32 Little-Endian VxWorks:

| Subsystem | Verified Evidence from Decompressed `1.4.2` (`8.04 MiB`) |
|---|---|
| **SoC & BSP** | Marvell Orion **`MV88F5181` / `MV88F5281`** (`BuildCreationDir_DROBBIE_1.2.0-Stream/.../VxWorks/bsps/TDRaptorM/VxBsp/mrvlSata/vxwSataIAL.c`), variants `"Drobbie + GBE"`, `"Drobbie no GBE"`, `"Drobbie with Async PSRAM"` |
| **BeyondRAID Parity** | **`HStripe3..9`** (`RecoverHStripeBlock`) + **`DRStripe4, 5, 6, 8, 10`** (`RecoverDRStripeBlock`) — **ZERO `PQStripe` / Galois-field code!** |
| **Disk-Pack & Journals** | `DiskPackManager::understandLayout`, `J1Manager`, `J2Manager` (`cleanseJournalette`, `spillWorkerShim: j2spill`) |
| **FireWire 800 (`1394b`) Stack** | **`SedNet 1394 LLA v3.3.2 (May 18 2012)`** OHCI driver (`t1394ohci`, `Installing 1394-OHCI adapter %d (GUID: ...)`, `phy is 1394a/1394b compliant`, `Idma1394ErrorISR` — `346` string hits!) |
| **PMU** | No MSP430F2252 UART2 PMU (earlier board-level power controller) — **immune to the 5N/5N2/5D MSP430 flash-lock brick!** |

---

## 4. Complete Parity Architecture Across ALL 18 Drobo Models (Updated Definitive Proof)

| Model Architecture | Parity Engines Present in Binary | Reed-Solomon GF($2^8$) `PQStripe`? | Max Fault Tolerance |
|---|---|---:|---:|
| **All ARM Drobos (`Gen2`, `S`, `Pro`, `FS`, `Mini`, `5D`, `5N`, `5N2`, `5D3`, `5C`, `Gen3`, `8D`, `B800fs`, `B800i`, `B810n`, `B810i`)** | `Mirror2/3`, `HStripe3/4/5/7/9` (XOR), `DRStripe4/5/6/8/10` (Diagonal XOR) | **NO (`0` symbols)** | **2 drives (`DDR`)** |
| **Drobo B1200i (`Gort`, Cavium Octeon MIPS BE)** | `Mirror2/3`, `HStripe3..9` (XOR), `DRStripe4..10` (Diagonal XOR), **AND `PQStripe4..10` (Hardware GF($2^8$) Reed-Solomon!)** | **YES (`RecoverPQStripeBlockDual @ 0x615670` + `cvmrc_raid6_*`)** | **2 drives (`DDR`)** |
