# BeyondRAID Algorithms, Data Structures & Complete Mathematics

Self-contained mathematical and algorithmic reference for **BeyondRAID** (`DIS v19`, `RMMD v8`, `ZoneTabl v9`, `Z0IT v5`, `TI0Z-MA`, `CATLooku v6`) and Drobo firmware containers (`TDIH`), verified directly from ARM32 machine code in unstripped Drobo 5N (`4.2.1`) and Drobo 5D (`4.2.3`) `runesa.vxe` and confirmed bit-for-bit on live 1–5 bay SDR, DDR, and mixed-drive-size disk packs.

---

## 1. Mixed-Drive-Size Tiered Capacity Algebra

Traditional RAID-5/6 truncates every drive in an array to the size of the **smallest** drive. BeyondRAID avoids this by dividing every physical drive into uniform **Regions** (~`42.66 MiB` = `87,360` data sectors on 5N/5D) and grouping regions into **Zones** (`24` logical data regions = `1,024 MiB` = `1.00 GiB` of logical data per zone) across **capacity tiers**.

Let the sorted physical usable capacities of the $n$ data drives be $C_1 \le C_2 \le \dots \le C_n$:

### Single Disk Redundancy (SDR — Tolerates 1 Drive Failure)
Any single drive failure can lose at most the **largest** drive $C_n$. Therefore, the theoretical maximum protected data capacity is:

```math
U_{\text{SDR}} \approx \sum_{i=1}^{n-1} C_i = \left(\sum_{i=1}^{n} C_i\right) - C_n
```

- **Reserved for Expansion (Unpartnered Top Tier):** If $C_n > C_{n-1}$, the excess slice $E_{\text{SDR}} = C_n - C_{n-1}$ exists on only **1** physical drive and cannot be protected against losing drive $n$; Drobo Dashboard reports this slice as **"Reserved for expansion"**.
- **Worked Real Hardware Example (Our Live Drobo 5D `500 GB + 1 TB + 2 TB` Pack, SDR):**
  - Actual binary capacities: $C_1 = 465.76\text{ GiB}$ (`LD #0`), $C_2 = 931.51\text{ GiB}$ (`LD #1`), $C_3 = 1863.02\text{ GiB}$ (`LD #2`). Total raw = $3.18\text{ TiB}$.
  - **Tier 1 (`0 .. 465.76 GiB`, 3 drives available):** Allocated as **`HStripe3`** (`2` data + `1` XOR parity across `LD #0, #1, #2`) → $2 \times 465.76 = 931.52\text{ GiB}$ data + $465.76\text{ GiB}$ parity.
  - **Tier 2 (`465.76 .. 931.51 GiB`, 2 drives available):** Allocated as **`Mirrored`** (`1` data + `1` mirror copy across `LD #1, #2` ONLY) → $+465.75\text{ GiB}$ data + $465.75\text{ GiB}$ protection.
  - **Tier 3 (`931.51 .. 1863.02 GiB`, 1 drive available):** Only `LD #2` exists → **$931.50\text{ GiB}$ Reserved for Expansion** (unused until another $\ge 2\text{ TB}$ drive is added!).
  - **Live Hardware Confirmation:** Our live Drobo 5D `4.2.3` pack (`ZIS seq=147`) created **`126 × Mirrored` zones strictly on `LD #[1, 2]`** (preserving the precious 500 GB `LD #0` space!) and **`6 × HStripe3` zones across `LD #[0, 1, 2]`** — matching Drobo Dashboard's exact readout (`1.24 TiB` usable data after metadata/overhead, `931.50 GiB` reserved for expansion, `1.02 TiB` protection, `2.38 GiB` overhead)!

### Dual Disk Redundancy (DDR — Tolerates Any 2 Drive Failures)
Any two simultaneous drive failures can lose at most the **two largest** drives $C_n$ and $C_{n-1}$:

```math
U_{\text{DDR}} \approx \sum_{i=1}^{n-2} C_i \quad (n \ge 3)
```

- With $n = 3$ drives, every active zone uses **`Mirrored3`** (3-way mirror across all 3 drives).
- With $n = 4$ drives, BeyondRAID allocates **`DRStripe4`** (2 data + $P$ + $Q$ RDP) for user data and **`Mirrored3`** for Zone 0 / `CAT` metadata.
- With $n = 5$ drives, BeyondRAID allocates **`DRStripe5`** (3 data + $P$ + $Q$ RDP, `12 KiB` stripe blocks) for user data and **`Mirrored3`** for metadata.

---

## 2. End-to-End Virtual-to-Physical Address Translation Pipeline

Given a host request for byte offset $B_{\text{host}}$ on virtual LUN $\ell$ (thin-provisioned up to `64 TiB`):

### Step A — `AlignmentManager` (`TI0Z-MA`, `"AM-ODS"` v2) LBA Shift
Before touching the `CAT` table, BeyondRAID translates the host 512-byte sector $L_{\text{host}} = \lfloor B_{\text{host}} / 512 \rfloor$ through Zone 0's `TI0Z-MA` table (verified in `AlignmentManager::GetAdjustedLba` @ `0x00311934` and `TableReaderDefault::ReadIntoCache` @ `0x00318d34` on 5D `4.2.3`):

- Per-LUN table offset inside `TI0Z-MA`: $\text{off}(\ell) = \text{0x200} + 2560 \cdot \ell$ (5 sectors = up to 128 records of 20 bytes: `<QQI>` = `start_lba`, `num_blocks`, `adjustment_sectors`).
- Find the unique record with $L_{\text{start}} \le L_{\text{host}} < L_{\text{start}} + N_{\text{blocks}}$, then shift by $\Delta_{\text{sec}}$ (`adjustment_sectors`):

```math
L_{\text{adj}} = L_{\text{host}} + \Delta_{\text{sec}}, \qquad B_{\text{adj}} = B_{\text{host}} + 512 \cdot \Delta_{\text{sec}}
```

- **Why this exists (live 5D example):** Windows GPT creates Partition 0 (`MSR`) starting at unaligned `LBA 34` (`34 mod 8 = 2`). `AlignmentManager` shifts `LBA 34..32767` by **`+6` sectors** (`34 + 6 = 40`, exact 4 KiB cluster boundary!) and shifts Partition 1 (`NTFS`, `LBA 32768..`) by **`+8` sectors (`+4096 B` = `+1` cluster)** so NTFS 16 KiB clusters never straddle BeyondRAID 4 KiB/16 KiB boundaries!

### Step B — Virtual 4 KiB Cluster → `CATLooku` (`CLT`) → 7-Byte `CATEntry`
1. Virtual cluster index and in-cluster byte offset (`CLUSTER_BYTES = 4096`):

```math
c_{\text{virt}} = \left\lfloor \frac{B_{\text{adj}}}{4096} \right\rfloor, \qquad b_{\text{cl}} = B_{\text{adj}} \bmod 4096
```

2. Each `512 B` sector in a `CAT` zone packs **`73` × 7-byte entries** ($73 \times 7 = 511\text{ B} + 1$ trailing zero pad byte). Each `CAT` zone holds `24` data regions of $S_{\text{reg}}$ sectors (`87,360` on 5N/5D):

```math
N_{\text{CAT}} = 24 \cdot S_{\text{reg}} \cdot 73 = 153{,}054{,}720 \text{ clusters} \approx 583.86\text{ GiB of virtual LUN per CAT zone}
```

3. Select the `CAT` zone from `LUN[l].cat_zones[czIdx]` (in `CATLooku`), then locate the exact 7-byte entry:

```math
\text{czIdx} = \left\lfloor \frac{c_{\text{virt}}}{N_{\text{CAT}}} \right\rfloor, \qquad r = c_{\text{virt}} \bmod N_{\text{CAT}}
```

```math
\text{sector} = \left\lfloor \frac{r}{73} \right\rfloor, \qquad \text{entryIdx} = r \bmod 73, \qquad \text{byteOff} = 512 \cdot \text{sector} + 7 \cdot \text{entryIdx}
```

4. Unpack the **7-byte (`56-bit`) `CATEntry`** (`b[0..6]`, verified byte-for-byte in `CATEntry::Dump` @ `0x003A8768` on 5N / identical `236 B` function on 5D):

```math
\text{zoneNum} = b[0] \mid ((b[1] \mathbin{\&} \text{0x3F}) \ll 8) \mid (((b[4] \gg 3) \mathbin{\&} \text{0x0F}) \ll 14) \quad (\text{18-bit Zone ID})
```

```math
\text{clusterInZone} = (b[1] \gg 6) \mid (b[2] \ll 2) \mid (b[3] \ll 10) \quad (\text{18-bit Cluster Index})
```

```math
\text{hashKey} = (b[4] \mathbin{\&} \text{0x07}) \mid (b[5] \ll 8), \qquad \text{timestamp} = b[6]
```

   - If $\text{zoneNum} = 0$, $\text{clusterInZone} = 0$, and $b[4] = 0$, the cluster is **thin-unallocated** → return 4,096 zero bytes immediately!
   - Otherwise, logical byte offset inside data zone $\text{zoneNum}$ is:

```math
B_{\text{zone}} = 4096 \cdot \text{clusterInZone} + b_{\text{cl}}
```

### Step C — Zone Byte Offset → Region Slot → Physical Disk Byte Offset
Every physical member disk `LD` stores its own `RMMD` header (at `LBA 1152` + mid-disk backup) defining its exact region stride (`padding_sectors` = $S_{\text{pad}}$):

```math
S_{\text{stride}}(\text{LD}) = S_{\text{reg}} + S_{\text{pad}}(\text{LD}) \quad (\text{e.g. } 87360 + 8 = 87368 \text{ sectors on 5N/5D})
```

Once a zone layout maps $B_{\text{zone}}$ to a `(slot_index, in_reg)` pair, `ZoneTableEntry.regions[slot_index]` yields `(ld, rn)`, and the physical byte offset on disk `ld` is simply:

```math
B_{\text{phys}}(\text{ld}) = 512 \cdot S_{\text{stride}}(\text{ld}) \cdot \text{rn} + B_{\text{inReg}}
```

---

## 3. Redundancy Layout Geometries (All 30 `RedundancyType` Modes)

Every zone contains $R_{\text{data}} = 24$ logical data regions (`ZoneTableEntry` holds up to `72` region slots). Let $R_{\text{bytes}} = 512 \cdot S_{\text{reg}}$ be one region's data size (`44,728,320 B` on 5N/5D).

### A. Mirrored Zones (`None`, `SelfMirrored`, `Mirrored`, `Mirrored3`)
- Logical data region index $i = \lfloor B_{\text{zone}} / R_{\text{bytes}} \rfloor \in [0, 23]$, offset inside region $o = B_{\text{zone}} \bmod R_{\text{bytes}}$.
- Copy $k \in \{0, 1, \dots, K-1\}$ lives at region slot:

```math
\text{slot}(i, k) = i + 24 k \quad (K=1\text{ for None}, \; K=2\text{ for SelfMirrored/Mirrored}, \; K=3\text{ for Mirrored3})
```

### B. Striped Zones (`MStripe*`, `M3Stripe*`, `HStripe*`, `DRStripe*`, `PQStripe*`)
Let $D$ = data columns (`GetStripeDataWidth`), $W$ = total columns (`GetStripeWidth`), $R_c = 24 / D$ = regions per column, and $B_s$ = stripe block size (`16 KiB` default; **`12 KiB` for `DRStripe5` & `DRStripe6`**; `32 KiB` for `PQStripe*`):

```math
\text{blockIdx} = \left\lfloor \frac{B_{\text{zone}}}{B_s} \right\rfloor, \qquad \text{stripeIdx} = \left\lfloor \frac{\text{blockIdx}}{D} \right\rfloor, \qquad c = \text{blockIdx} \bmod D
```

```math
\text{colByte} = \text{stripeIdx} \cdot B_s + (B_{\text{zone}} \bmod B_s)
```

```math
\text{regInCol} = \left\lfloor \frac{\text{colByte}}{R_{\text{bytes}}} \right\rfloor, \qquad \text{inReg} = \text{colByte} \bmod R_{\text{bytes}}
```

```math
\text{slot}(c, \text{regInCol}) = c \cdot R_c + \text{regInCol}
```

- **Mirrored Stripes (`MStripe4/6/8/12`, `M3Stripe6/9/12`):** Column $c$'s 2nd mirror copy is at $\text{slot} + 24$; 3rd copy (for `M3Stripe*`) is at $\text{slot} + 48$.
- **Parity Placement:** For `HStripe*`, `DRStripe*`, and `PQStripe*`, horizontal parity **$P$** is **always** in column $c_P = D$ (slots $24 \dots 24 + R_c - 1$), and diagonal/secondary parity **$Q$** is **always** in column $c_Q = D + 1$ (slots $24 + R_c \dots 24 + 2 R_c - 1$). *(Unlike classic Linux `mdadm` RAID-5, BeyondRAID does **NOT** rotate parity across columns per stripe — wear/load balancing happens across zones instead!)*

---

## 4. Single-Disk Redundancy (SDR) Horizontal XOR (`HStripeW`)

For `HStripe3` ($D=2$), `HStripe4` ($D=3$), `HStripe5` ($D=4$), `HStripe7` ($D=6$), and `HStripe9` ($D=8$), every stripe row $s$ satisfies:

```math
P[s] = \bigoplus_{c=0}^{D-1} D_c[s]
```

If any single data column $m \in \{0, \dots, D-1\}$ is unavailable (missing disk or read error), it is reconstructed byte-for-byte via bitwise XOR of the surviving $D - 1$ data columns plus parity $P$:

```math
D_m[s] = P[s] \oplus \bigoplus_{\substack{c=0 \\ c \ne m}}^{D-1} D_c[s]
```

---

## 5. Dual-Disk Redundancy (DDR) Row-Diagonal Parity (`DRStripe4/5/6/8/10`)

Disassembled directly from `DataWindow::buildXOR2DWindows` (`0x0045AFAC`) and `ZoneManager::RecoverDRStripeBlockWithData` (`0x004F03B0`) in `runesa.vxe`, `DRStripe*` implements **Row-Diagonal Parity (RDP)** over $\mathbb{F}_2$ (pure XOR, zero Galois-field multiplications!) using prime modulus $p$:

| Mode | Data Cols $D$ | Prime $p$ | Super-Stripe Rows $m = p - 1$ | Leading Zero-Pad Cols $Z = m - D$ | Block Size $B_s$ | Super-Stripe Data Size |
|---|---:|---:|---:|---:|---:|---:|
| **`DRStripe4`** | `2` | `3` | `2` | `0` | `16 KiB` | $2 \times 2 \times 16 = 64\text{ KiB}$ |
| **`DRStripe5`** | `3` | `5` | `4` | **`1`** *(virtual col 0 = 0)* | **`12 KiB`** | $4 \times 3 \times 12 = 144\text{ KiB}$ |
| **`DRStripe6`** | `4` | `5` | `4` | `0` | **`12 KiB`** | $4 \times 4 \times 12 = 192\text{ KiB}$ |
| **`DRStripe8`** | `6` | `7` | `6` | `0` | `16 KiB` | $6 \times 6 \times 16 = 576\text{ KiB}$ |
| **`DRStripe10`** | `8` | `11` | `10` | **`2`** *(virtual cols 0–1 = 0)* | `16 KiB` | $10 \times 8 \times 16 = 1280\text{ KiB}$ |

### Matrix Equations
Group $m = p - 1$ consecutive stripes into one **super-stripe** indexed by row $r \in \{0, \dots, m - 1\}$ and padded column $j \in \{0, \dots, m - 1\}$:
- **Leading Zero-Padding (critical for `DRStripe5` & `DRStripe10`!):**

```math
M[r, j] = \begin{cases} \mathbf{0} & \text{if } j < Z \\ D_{j - Z}[r] & \text{if } Z \le j < m \end{cases}
```

- **Column $m$ — Horizontal Row Parity ($P$):**

```math
P[r] = \bigoplus_{j=0}^{m-1} M[r, j] \quad \text{for } r = 0, \dots, m - 1
```

- **Column $m + 1$ — Diagonal Parity ($Q$, covering all $p - 1$ data+$P$ diagonals except the omitted diagonal $p - 1$):**
  For each diagonal index $d \in \{0, \dots, p - 2\}$:

```math
Q[d] = \bigoplus_{r=0}^{m-1} M'[r,\; (r + d) \bmod p]
```

  where $M'[r, j] = M[r, j]$ for $0 \le j < m$ and $M'[r, m] = P[r]$. Cells with $(j - r) \bmod p = p - 1$ belong to the single omitted diagonal (never stored).

### Exact 2-Disk Failure Peeling Solver
Suppose **any two** columns $a < b \in \{0, \dots, m + 1\}$ are missing:
- **Case 1 ($b = m + 1$, i.e. $Q$ is missing):** Recover the single missing column $a$ row-by-row via horizontal $P$ XOR.
- **Case 2 ($a < b \le m$, i.e. two data columns or one data column + $P$ are missing):** At **every iteration**, scan all $m$ rows and all $m$ diagonals:
  1. Any **row $r$** with **exactly 1** unknown entry among $\{M'[r, 0], \dots, M'[r, m]\}$ solves that unknown immediately by XORing the other $m$ known blocks!
  2. Any **diagonal $d \in \{0, \dots, m-1\}$** with **exactly 1** unknown entry among $\{(r, (r + d) \bmod p) : 0 \le r < m\} \cup \{Q[d]\}$ solves that unknown immediately by XORing the remaining known blocks!
- Because $p$ is prime and diagonal $p - 1$ is omitted, the bipartite parity-check graph is guaranteed to have a **degree-1 starting diagonal** for **every** pair of missing columns $(a, b)$, so iterative peeling resolves all $2m$ missing blocks in at most $2m$ XOR steps! *(Verified on all `104/104` possible 2-disk failure pairs across `DRStripe4/5/6/8/10` in unit tests + `6/6` live 4-bay 5N DDR pairs + `10/10` live 5-bay 5N DDR pairs!)*

---

## 6. Integrity Checksums & Firmware Signing Algebra

1. **Standard IEEE CRC-32 (`GetGPTCRC`):** Polynomial `0xEDB88320` (reflected), init `0xFFFFFFFF`, final XOR `0xFFFFFFFF` (`zlib.crc32(data) & 0xFFFFFFFF`). Used by: GPT headers, `DIS` Section B (`+0x64`), `ZoneTabl` (`ZIS` `+0x0C`), `InfoTabl` (`Z0IT` `+0x0C`), `CATLooku` (`CLT` `+0x0C`), and `.tdf` `TDIH` headers/segments.
2. **Zero-Init Raw CRC-32 (`GetCRC`):** Same polynomial `0xEDB88320`, init `0x00000000`, **NO** final XOR (`zlib.crc32(data, 0xFFFFFFFF) ^ 0xFFFFFFFF`). Used by: `DIS` Section A (`+0x60`), `DIS` Per-Disk (`+0x150`), `DIS` Expunge (`+0x15C`), and `RMMD` (`+0x1FC`).
3. **`.tdf` Firmware Signature (`flashCheckSignature`, verified across 17/17 Drobo models):**

```math
H_{\text{sig}} = \text{0x18812005} \oplus C_{\text{payload}} \oplus L_{\text{payload}} \oplus T_{\text{build}}
```

   *(where $H_{\text{sig}}$ = `header_sig`, $C_{\text{payload}}$ = `payload_crc32`, $L_{\text{payload}}$ = `payload_size`, and $T_{\text{build}}$ = `build_tag` — no RSA, ECDSA, or cryptographic MAC is used on any Drobo firmware package.)*
