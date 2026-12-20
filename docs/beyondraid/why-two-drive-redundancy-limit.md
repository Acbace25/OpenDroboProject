# Why Drobo / BeyondRAID Caps at 2 Drive Failures (Even on 8-Bay & 12-Bay Units)

> **Short Answer:** Even on 8-bay (`B800fs`, `B810n`, `B810i`, `8D`) and 12-bay (`B1200i`) chassis, Drobo's BeyondRAID engine is **mathematically, architecturally, and silicon-bound to at most 2 simultaneous drive failures** (Dual Disk Redundancy / DDR). Our Ghidra `12.2` decompilation of `runesa.vxe` (`7,127` functions) and our 17-family firmware audit proved **six concrete reasons** why Data Robotics stopped at 2 parity drives instead of implementing 3-drive ("Triple Disk Redundancy" / RAID-Z3) protection.

---

## 1. Plain-English Summary

Imagine solving an algebra puzzle:
- If **1** number is missing (`A + B + C = P`), simple XOR addition recovers it (`HStripe` = Single Disk Redundancy).
- If **2** numbers are missing, you need **2 independent equations**. Drobo uses **Row-Diagonal Parity (RDP)** — clever horizontal XOR rows plus diagonal XOR diagonals (`DRStripe` = Dual Disk Redundancy). It uses **only ultra-fast XOR operations** and can mathematically solve **at most 2 missing drives**.
- If **3** drives fail at once, **Row-Diagonal Parity cannot solve 3 unknowns**. You need a third independent parity equation (either triple-parity XOR like STAR/EVENODD+ or full Galois-Field `GF(2^8)` Reed-Solomon math like ZFS `RAID-Z3`). Drobo **never compiled any 3-erasure or Galois-Field math into `runesa.vxe`** — not even on the 12-bay enterprise `B1200i`.

---

## 2. The 6 Verified Technical Reasons (Backed by `runesa.vxe` Binary Evidence)

### Reason 1: `DRStripe` Is Pure XOR Row-Diagonal Parity (RDP) — Mathematically Capped at `t = 2`
Decompiling `XOR2DWindow` (`0x0021FC74`) and `RecoverDRStripeBlock{Primary,Secondary,WithData}` (`0x004F37D0`, `0x004F1AC8`, `0x004F03B0`) in `runesa.vxe` proved that every dual-parity Drobo stripe uses **Corbett et al.'s Row-Diagonal Parity (RDP)** over a prime `p`:

| Stripe Type | Used On | Data Columns (`dw`) | Parity Columns | Prime `p` | Max Simultaneous Failures |
| :--- | :--- | :---: | :---: | :---: | :---: |
| `Mirrored3` | All models (3-drive DDR zones) | `1` | `2` (3-way copy) | — | **`2`** |
| `DRStripe4` | 4-bay (`Mini`, `Gen3`) & 5+ bay | `2` | `2` (`P + Q`) | `3` | **`2`** |
| `DRStripe5` | 5-bay (`5N`, `5N2`, `5D`, `5C`, `5D3`) | `3` | `2` (`P + Q`) | `5` | **`2`** |
| `DRStripe6` | 6+ bay zones (`B800fs`, `B810n`, `8D`) | `4` | `2` (`P + Q`) | `5` | **`2`** |
| `DRStripe8` | 8-bay (`B800fs`, `B810n`, `B810i`, `8D`) | `6` | `2` (`P + Q`) | `7` | **`2`** |
| `DRStripe10` | 12-bay (`B1200i`) | `8` | `2` (`P + Q`) | `11` | **`2`** |

In RDP, there are strictly **two parity planes**:
1. **Row parity** `P[r] = XOR_{c=0..dw-1} D[r][c]`
2. **Diagonal parity** `Q[d] = XOR_{r=0..p-2} grid[r][(r + d) % p]`

Every missing block in a 2-drive failure chain is recovered because at least one diagonal contains only 1 missing symbol, which cascades across all `p - 1` rows. With **3 missing columns**, every row has 3 unknowns and every diagonal has 2–3 unknowns — the system is **strictly under-determined** and mathematically unsolvable.

### Reason 2: Zero Galois-Field / Reed-Solomon (`PQStripe`) Code in Any Shipped Firmware
Although `.rodata` in `runesa.vxe` contains enum label strings `PQStripe4`/`5`/`6`/`8`/`10` (likely leftover prototype enum stubs), our full symbol & Ghidra `12.2` audit across **all 17 firmware families** (including `B800fs`, `B810n`, `B810i`, `8D`, and `B1200i`) proved:
- **0** `PQStripe` methods compiled into `runesa.vxe`
- **0** `GF(2^8)` / `GF(2^16)` lookup or multiplication tables
- **0** Reed-Solomon / Cauchy / Vandermonde triple-parity solvers

Every single Drobo ever shipped uses only `Mirrored`, `Mirrored3`, `HStripe` (`XORWindow`), and `DRStripe` (`XOR2DWindow`).

### Reason 3: Marvell Embedded SoC Silicon Has a Hardware XOR Engine — Not a Galois-Field Multiplier
Drobo's controllers run on modest embedded SoCs:
- **Marvell Kirkwood (`MV88F6281`, 800 MHz–1.2 GHz single-core ARMv5)** — `FS`, `B800fs`, `5N` (early), `Mini`
- **Marvell Armada XP (`MV78230`, 1.6 GHz dual-core ARMv7)** — `5N`, `5N2`, `5D`, `5D3`, `B810n`, `B810i`, `8D`
- **Cavium Octeon (`CN5020`, MIPS64)** — `B1200i`

Marvell's Kirkwood and Armada XP SoCs include a dedicated **hardware XOR DMA engine (`mvXor` at MMIO `+0x60800` / `+0x60900`)** that accelerates pure `XOR` operations off-CPU. Because RDP (`DRStripe`) is 100% pure XOR, Drobo could compute dual parity at disk speed while the ARM CPU ran VxWorks `6.8`, `CATManager` thin-provisioning lookups, `BFC` mSATA caching, and SMB/iSCSI. Software `GF(2^8)` triple-parity (`P + Q + R`) on an 800 MHz ARMv5 or 1.6 GHz ARMv7 without AVX2/NEON `vqtbl1q_u8` SIMD would severely bottleneck rebuilds and random writes.

### Reason 4: On-Disk `DiskPack` & `ZoneTable` Format Is Hard-Wired to 1 vs 2 Parity Drives
- The BeyondRAID redundancy configuration bit stored in `DiskPack` metadata and exposed via SCSI Mode Page `0x3A` (`FeatureFlags` / `Redundancy`) is literally a **1-bit binary choice**: `0` = Single Disk Redundancy (1 parity), `1` = Dual Disk Redundancy (2 parity).
- Each 456-byte (`0x1C8`) `ZoneTableEntry` only encodes stripe type IDs for `MStripe`, `Mirrored3`, `HStripe{3..9}`, and `DRStripe{4,5,6,8,10}`.
- Adding 3-drive redundancy ("TDR") would have required a breaking `Layout Major 3+` on-disk schema, incompatible with Drobo's core promise of seamless pack migration and live SDR ↔ DDR toggling.

### Reason 5: Mixed-Drive-Size Geometry Makes 3-Drive Parity Brutally Expensive
BeyondRAID's headline feature is **mixing arbitrary drive capacities** in the same chassis. For any `t`-fault-tolerant mixed-size pool, the **top `t` largest drives' excess capacity cannot be protected** until you have at least `t + 1` drives at that tier:

| Example 8-Bay Mixed Pack | Raw Capacity | SDR (`t = 1`) Usable | DDR (`t = 2`) Usable | Hypothetical TDR (`t = 3`) Usable |
| :--- | :---: | :---: | :---: | :---: |
| `8 × 4 TB` (Uniform) | `32 TB` | `28 TB` (`87.5%`) | `24 TB` (`75.0%`) | `20 TB` (`62.5%`) |
| `2, 2, 4, 4, 8, 8, 12, 12 TB` (Mixed) | `52 TB` | `40 TB` (`76.9%`) | `28 TB` (`53.8%`) | **`20 TB` (`38.5%` — loses 32 TB!)** |
| `4, 4, 4, 4, 8, 8, 16, 16 TB` (Upgrade mid-way) | `64 TB` | `48 TB` (`75.0%`) | `32 TB` (`50.0%`) | **`24 TB` (`37.5%` — 3rd 16 TB still needed!)** |

In a mixed-size 8-bay Drobo, switching from 2-drive to 3-drive redundancy forces the user to buy **four** drives of a new capacity tier (instead of three for DDR or two for SDR) before gaining a single byte of usable space from the larger drives — destroying the "upgrade one or two drives at a time" experience that defined Drobo.

### Reason 6: Practical Reliability Curve on 8-Bay & 12-Bay Arrays
- Going from **1 parity drive (SDR)** to **2 parity drives (DDR)** eliminates the #1 real-world RAID killer: hitting a single Unrecoverable Read Error (URE, ~`10^-14`–`10^-15`) or a second drive failure during a multi-terabyte rebuild. That single step improves annual array survival by **~1,000×–10,000×**.
- On an **8-bay** chassis, the probability of **three independent drives failing simultaneously** within a single rebuild window (when drives aren't killed by a shared PSU/power event — which parity cannot fix anyway!) is already orders of magnitude lower than PSU, backplane, PMU, or user-error failure.
- Notice that even on the **12-bay `B1200i`**, Data Robotics kept `DRStripe` at a maximum width of **10 columns** (`DRStripe10 = 8D + P + Q`, `p = 11`) rather than 12 columns — capping both rebuild domain width and prime grid size (`10` rows instead of `12`).

---

## 3. Can OpenBeyondRAID (`OBR1` / `OBR2`) Support 3+ Drive Redundancy?

**YES — and it ALREADY DOES!** Thanks to **Rico Trevisan (`@ricotrevisan`, PR #8)**, our native Rust workspace under [`rust/`](../../rust/openbeyondraid/README.md) breaks every single legacy hardware limit:
- **`OBR1` (Python + Byte-Compatible Rust):** Implements 1-drive XOR (`SDR`) and 2-drive RS (`DDR`) with per-block `CRC32C` (`6.4 GB/s` single-core in Rust!).
- **`OBR2` (Native Rust [`rust/openbeyondraid/`](../../rust/openbeyondraid/README.md)):** Runs hardware `CRC32C` (`13.8 GB/s`) + runtime-detected x86_64 `SSSE3` (`PSHUFB`) **Cauchy Reed-Solomon over `GF(2^8)`** with configurable **`t = 1..=4` simultaneous drive failures (`SDR`, `DDR`, `TDR` = 3-drive parity @ `3.5 GB/s`, `QDR` = 4-drive parity!)** AND replicated `zstd`-compressed CoW metadata trees (verified across all 56 three-drive failures on 8-bay TDR and 4-drive simultaneous failures on 12-bay QDR!).

---

## See Also
- [algorithms-and-math.md](algorithms-and-math.md) — Complete Corbett et al. RDP & BeyondRAID parity math
- [runesa-vxe-complete-architecture.md](../stock-firmware-analysis/runesa-vxe-complete-architecture.md) — Ghidra `12.2` proof of zero `PQStripe` / GF code in `runesa.vxe`
- [open-beyondraid-v1-spec.md](open-beyondraid-v1-spec.md) — Clean-room OpenBeyondRAID specification
