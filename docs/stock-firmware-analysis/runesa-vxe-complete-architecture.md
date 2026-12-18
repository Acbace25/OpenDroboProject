# Complete Reverse-Engineering & Clean-Room Architecture of `runesa.vxe` (Drobo BeyondRAID Core)

The world's first open-source architectural blueprint of Drobo's proprietary BeyondRAID storage engine (**`runesa.vxe`**, ARM32 VxWorks `6.8` RTP ELF32 — `11,235,408 B`, `7,127` functions, `10,464` symbols) and its paired kernel storage driver (**`VXI2` `mvSata` EDMA**), compiled from automated symbol indexing and **Ghidra `12.2` Headless C Decompilation** for digital preservation, hardware-free data recovery, and full QEMU emulation.

---

## 1. End-to-End `runesa.vxe` C++ Subsystem Architecture (`7,127` Functions)

```mermaid
flowchart TB
    HOST["Host Transports<br/>USB3 / TB3 / iSCSI / Linux SHMQueue (nasd)"]
    HA["HAManager (60) + TopEnd (35)<br/>SCSI Mode Page 0x3A, 0xEA SYSOP, Thin LUNs"]
    SYS["SystemManager (62) + SystemPolicy (34)<br/>DiskUtilizationDaemon (26), ErrorPolicy (25), EventLog (39)"]
    BFC["BFC (603) + BFCPack (97) + CacheRangeTracker (62)<br/>BeyondRAID Flash Cache (mSATA Hot Data Cache)"]
    CAT["CATManager (46) + CATLookupTable (43) + HostLbaTracker (49)<br/>7-Byte 18-Bit LBA -> (Zone, Cluster) Translation"]
    ZM["ZoneManager (107) + ZoneTable (36) + ZoneMetaDataTracker (24)<br/>HStripe, MStripe, Mirrored3, DRStripe (XOR2DWindow RDP)"]
    BG["BgSched (41) + LayoutManager (47) + Defragmenter (25) + DataScrubber (20)<br/>Background Relayout, Self-Healing Scrub, Defrag"]
    JRN["J2Manager (39) + J1Tag (26) + BitmapBlockUpdatesMonitor (76)<br/>Dual-Journal (J1/J2) Crash Recovery & Atomic Writes"]
    RM["RegionManager (60) + DiskPackManager (40) + DiskManager (54)<br/>DIS, RMMD (2x Mirror), Region Map, understandLayout Gate"]
    VXI["VxWorks 6.8 Kernel (VXI2, 12,243 funcs)<br/>mvSata EDMA (CRQB/ePRD/CRPB), PMP 5-Bay Switch, MPIC, UART2 PMU"]

    HOST <--> HA
    HA <--> SYS
    HA <--> BFC
    BFC <--> CAT
    CAT <--> ZM
    BG --> ZM
    ZM <--> JRN
    ZM <--> RM
    RM <--> VXI
```

### Top C++ Classes Extracted From `runesa.vxe` Symbol Table (`5N 4.2.1`)

| Subsystem | Core C++ Classes (Method Counts) | Role in BeyondRAID |
|---|---|---|
| **mSATA Hot Data Cache** | `BFC` (`603`), `BFCPack` (`97`), `CacheRangeTracker` (`62`), `HostLbaTracker` (`49`) | Manages underside mSATA SSD read/write cache (`BFC-rmrh` metadata header & virtual-to-physical translator). |
| **Zone & Parity Engine** | `ZoneManager` (`107`), `ZoneTable` (`36`), `DataWindow` (`46`), `ZoneMetaDataTracker` (`24`) | Allocates 24-region zones, runs `SelectRegionsWithArray`, computes `XORWindow` (`HStripe`) & `XOR2DWindow` (`DRStripe` RDP). |
| **LBA Mapping (Thin Provisioning)** | `CATManager` (`46`), `CATLookupTable` (`43`), `ClusterManager` (`65`), `PartitionManager` (`26`) | Maps 64 TiB thin-provisioned host LBAs to 4 KiB clusters via 7-byte 18-bit `(zone, cluster)` CAT entries. |
| **Disk-Pack & Region Metadata** | `RegionManager` (`60`), `DiskPackManager` (`40`), `DiskManager` (`54`), `DiskQueue` (`29`) | Reads/writes `DIS` sector 0, mirrored `RMMD` headers, `understandLayout` compatibility gate, and disk I/O queues. |
| **Crash Recovery & Journals** | `J2Manager` (`39`), `J1Tag` (`26`), `BitmapBlockUpdatesMonitor` (`76`) | Atomic metadata/data journaling and APM bitmap replay after dirty power loss. |
| **Background Maintenance** | `LayoutManager` (`47`), `BgSched` (`41`), `Defragmenter` (`25`), `DataScrubber` (`20`) | Non-disruptive relayout, capacity balancing, and CRC/parity self-healing scrubs. |
| **Host Interface & Telemetry** | `HAManager` (`60`), `SystemManager` (`62`), `TopEnd` (`35`), `SystemPolicy` (`34`), `DiagnosticsUploadManager` (`42`), `EventLogManager` (`39`), `PerfLog` (`43`) | Implements SCSI `0x3A` / `0xEA` (`5D`/`SAN`) and `SHMQueue` XML RPC (`5N`/`5N2`/`B810n`), watermarks (`85%`/`95%` SlowMode), and encrypted diagnostic zips. |

---

## 2. Six Ground-Truth Clean-Room Specifications Proven by Ghidra `12.2` C Decompilation

### A. Final Proof on `PQStripe` vs `DRStripe` (`XOR2DWindow @ 0x0021FC74`)
- **Finding:** Although `.rodata` contains enum label strings `PQStripe4`/`5`/`6`/`8`/`10`, **`runesa.vxe` contains ZERO `PQStripe` functions and ZERO Galois-Field / Reed-Solomon multiplication routines!**
- **Exact Algorithm Proven from `XOR2DWindow` (`0x0021FC74`) & `RecoverDRStripeBlock{Primary,Secondary,WithData}` (`0x004F37D0`, `0x004F1AC8`, `0x004F03B0`):**
  1. Compute Row Parity `P[r] = XOR(D[r][0..dw-1])` via `XORWindow`.
  2. Build diagonal slices over `[D[0..dw-1], P]` via `DataWindow::buildXOR2DWindows` (with leading `pad = p - 1 - dw` virtual zero columns where prime `p > dw`: `p=3` for `DRStripe4`, `p=5` for `DRStripe5/6`, `p=7` for `DRStripe8`, `p=11` for `DRStripe10`).
  3. Compute Diagonal Parity `Q[d] = XOR_{r=0..p-2} grid[r][(r + d) % p]` via `XORWindow`.
- **Impact:** OpenDrobo's `beyondraid/recovery/` engine ALREADY implements **100% of every parity algorithm Drobo ever actually compiled**!

### B. `ZoneTable::WriteZoneTable` (`0x0053FFDC`)
- Persists **3 redundant replicas** (`replica = 0, 1, 2`) to `(ld, region_num)` stored in `this + 0x1AC/0x1AE/0x1B0` and `this + 0x1B4/0x1B8/0x1BC`.
- Each `ZoneTableEntry` is serialized at an exact **`0x1C8` (`456`-byte)** stride starting at `*(this + 0x1C0)`, buffered into `0x8000` (32 KiB) 4 KiB-aligned `DataStore` windows and flushed via `RegionManager::Flush`.

### C. `RegionManager::WriteRMMD` (`0x001AB178`)
- Constructs a `0x200`-byte (512 B) **big-endian** `rMMDHeader`:
  - `+0x04`: format version `8` (`0x00000008` BE)
  - `+0x14`: monotonically incremented sequence number (`++seq`, BE)
  - `+0x1C`: region map payload size in bytes (`map_size`, BE)
  - `+0x70`: `GetCRC(header, 0x200)` (BE IEEE CRC-32 with `+0x70..+0x73` zeroed)
- Computes `GetCRC(map_body, map_size)` and stores it big-endian at `map_body + 0x08`.
- Writes **two mirrored copies** (primary LBA and backup LBA) via `DiskPackManager::writeThroughCache`.

### D. `CATLookupTable::WriteCATZoneHeaderData` (`0x003B2D68`)
- Zeroes `hdr + 0x118..0x11B`, computes `GetCRC(hdr, *(uint16_t*)(hdr + 8))`, writes the **little-endian** 32-bit CRC back to `hdr + 0x118`, and flushes 1 sector through `ZoneMetaDataTracker::WriteThroughCache`.

### E. `DiskPackManager::understandLayout` (`0x000903B8`)
- Reads packed 32-bit `(layout_major << 16) | layout_minor` from `this + 0xEC`.
- Checks against a hard-coded 8-entry whitelist relative to the chassis's native version (on 5N `4.2.1`: `2/19` and offsets `-15, -13, -9, -7, -6, -4, -3` → accepting `2/4, 2/6, 2/10, 2/12, 2/13, 2/15, 2/16, 2/19`, deliberately omitting 5D's `2/18`!).
- On mismatch: posts Event `0xE3` to `UserEventLogManager` and sets `*(this + 0x248) = 2` (all-red bay rejection). Our `SuperCompatible` patch simply returns `true` (`1`) cleanly!

### F. `VXI2` `mvSata` EDMA Hardware Contract (`writeEdmaRequestEntry @ 0x01041B70` & `handleEdmaResponse @ 0x010430C4`)
Decompiling `VXI2`'s SATA driver revealed the exact DMA descriptor layouts now implemented directly in QEMU [`emulation/qemu/hw/arm/armada_xp_mvsata.c`](../../emulation/qemu/hw/arm/armada_xp_mvsata.c):
- **32-byte `CRQB` (Command Request Queue Block):**
  - `+0x00` `u32 ePRD_Table_Low`, `+0x04` `u32 ePRD_Table_High`
  - `+0x08` `u16 cFlags`: `bit 0` = READ (`1`) / WRITE (`0`), `bits 5..1` = `cTag`, `bits 15..12` = **`pmPort` (`0..4` drive bay behind SATA Port Multiplier!)**
  - `+0x0A..+0x1F` (`11 × u16`): ATA register pairs `(reg << 8) | val` (`0x11` Features/NCQ count, `0x12` Sector Count, `0x13`/`0x14`/`0x15` LBA48 high-then-low, `0x16` Device `0x40`/`0xC0`, terminal `0x97xx` Command: `0x25`/`0x35` LBA48 DMA, `0x60`/`0x61` NCQ, `0xC8`/`0xCA` LBA28 DMA).
- **8-byte `CRPB` (Command Response Queue Block):**
  - `+0x00` `u16 cTag`, `+0x02` `u16 flags` (`0x0000` = GOOD), `+0x04` `u32 timestamp`.

---

## 3. Clean-Room Legacy BeyondRAID Disk-Pack Synthesizer (`emulation/legacy_pack_synthesizer.py`)

Using the exact Ghidra-verified `DIS`, `RMMD`, `ZoneTabl`, `CATLooku`, `CAT`, `HStripe`, and `DRStripe` RDP specifications above, [`emulation/legacy_pack_synthesizer.py`](../../emulation/legacy_pack_synthesizer.py) synthesizes authentic multi-disk Legacy BeyondRAID disk packs for **4-bay (`DroboMini`), 5-bay (`Drobo5N`/`Drobo5D`), 8-bay (`DroboB800fs`/`Drobo8D`/`DroboB810n`), and 12-bay (`DroboB1200i`)** chassis and proves healthy, 1-disk degraded, AND **2-disk simultaneous RDP failure recovery** through `beyondraid.recovery.BeyondRaidPack`:

```bash
# Synthesize and verify 4-bay, 5-bay, 8-bay (B800fs HStripe7+DRStripe8), & 12-bay (B1200i HStripe9+DRStripe10):
python emulation/legacy_pack_synthesizer.py --all-verify

# Generate a standalone 8-bay B800fs Legacy BeyondRAID disk-pack directory to mount in VirtualDroboServer:
python emulation/legacy_pack_synthesizer.py --model b800fs --out-dir ./b800fs_synth_pack
python emulation/virtual_drobo.py --model b800fs --legacy-disks ./b800fs_synth_pack/b800fs_ld*.img
```

---

## 4. Reproducing Our Ghidra `12.2` Headless Decompilation Pipeline

Any contributor with Ghidra `12.2` + JDK `25` can decompile any function from any Drobo `VXI2`/`VXIM`/`RTPI` ELF in ~11 seconds:

```powershell
java -Xmx3G "-Djava.awt.headless=true" "-Djava.system.class.loader=ghidra.GhidraClassLoader" `
  -cp "C:\Tools\ghidra_12.2_PUBLIC\Ghidra\Framework\Utility\lib\Utility.jar" `
  ghidra.Ghidra ghidra.app.util.headless.AnalyzeHeadless "$env:TEMP\ghidra_proj" "drobo_re" `
  -import runesa_5N_421.vxe -overwrite -noanalysis `
  -scriptPath .\ghidra_scripts -postScript DecompileTargets.java out.c "0053ffdc,001ab178,003b2d68,000903b8,0021fc74"
```
