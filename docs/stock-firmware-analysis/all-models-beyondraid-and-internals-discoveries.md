# Cross-Model BeyondRAID Internals, Unowned-Unit Emulation Proofs & Hardware Boundaries

What we can **genuinely prove and discover via binary reverse-engineering + 4-tier emulation for Drobo models we do NOT physically own** (`Mini`, `Gen3`, `5C`, `5D3`, `8D`, `B810n`, `B810i`, `B800fs`, `B800i`, `B1200i`, `DroboPro`, `Drobo FS`, `Drobo S`, `Gen2`), **AND** an honest engineering boundary of what still requires physical hardware (or future full QEMU `mvSata` DMA bring-up).

---

## 1. Major Binary Discoveries Across All 17 Stock Firmware Families

Directly sweeping the unpacked `VXI2`, `VXIM`, `RTPI`, and `LXFS` segments of all 17 archived Drobo firmware families answered four major open research questions **without needing physical units**:

| Model Family | Firmware Swept | `HStripe` | `DRStripe` (`XOR2DWindow`) | `MStripe` | `PQStripe` (`4/5/6/8/10`) | `DroboDR` | `Google Analytics` (`UA-18066430`) | `understandLayout` | `DataScrubber` & `SlowMode` |
|---|---|---:|---:|---:|---|---|---|---|---|
| **Gen 2** | `1.4.2` | 5 | 5 | 0 | ❌ None | ❌ | ❌ | ✅ | ✅ |
| **Drobo S** | `2.1.5` | 6 | 6 | 0 | ❌ None | ❌ | ❌ | ✅ | ✅ |
| **DroboPro** | `1.2.3` | 6 | 6 | 0 | ❌ None | ❌ | ❌ | ✅ | ✅ |
| **Drobo FS** | `1.2.7` | 6 | 6 | 0 | ❌ None | ❌ | ❌ | ✅ | ✅ |
| **Drobo B800fs / ProFS** | `2.1.8` | 6 | 6 | 0 | ❌ **None!** | ❌ | ❌ | ✅ | ✅ |
| **Drobo B800i / Elite** | `2.0.6` | 6 | 6 | 6 | ❌ None | ❌ | ❌ | ✅ | ✅ |
| **Drobo B1200i** *(MIPS64 BE Dual-OS)* | `1.3.7` | ✅ `HStripe` (`runesa.vxe`) | ✅ `DRStripe10` | ✅ | ✅ **SOLE MODEL with compiled `PQStripe4..10` (`GF(2^8)` RS)!** | ✅ **Present!** | ❌ | ✅ (`3/1`, `3/2`) | ✅ |
| **Drobo Mini** | `3.5.1` | 6 | 6 | 7 | ❌ Enum string only *(0 compiled `PQStripe`!)* | ❌ | ❌ | ✅ | ✅ |
| **Drobo Gen 3** | `4.2.3` | 6 | 6 | 7 | ❌ Enum string only *(0 compiled `PQStripe`!)* | ❌ | ❌ | ✅ | ✅ |
| **Drobo 5C** | `4.2.3` | 6 | 6 | 7 | ❌ Enum string only *(0 compiled `PQStripe`!)* | ❌ | ❌ | ✅ | ✅ |
| **Drobo 5D** | `4.2.3` | 6 | 6 | 7 | ❌ Enum string only *(0 compiled `PQStripe`!)* | ❌ | ❌ | ✅ | ✅ |
| **Drobo 5D3** | `4.2.3` | 6 | 6 | 7 | ❌ Enum string only *(0 compiled `PQStripe`!)* | ❌ | ❌ | ✅ | ✅ |
| **Drobo 8D** | `4.2.3` | 6 | 6 | 7 | ❌ Enum string only *(0 compiled `PQStripe`!)* | ❌ | ❌ | ✅ | ✅ |
| **Drobo 5N** | `4.2.1` | 6 | 6 | 7 | ❌ Enum string only *(0 compiled `PQStripe`!)* | ✅ **Hidden!** | ✅ **Present** | ✅ | ✅ |
| **Drobo 5N2** | `4.2.2` | 6 | 6 | 7 | ❌ Enum string only *(0 compiled `PQStripe`!)* | ✅ Present | ✅ **Present** | ✅ | ✅ |
| **Drobo B810n** | `4.2.2` | 6 | 6 | 7 | ❌ Enum string only *(0 compiled `PQStripe`!)* | ✅ Present | ✅ **Present** | ✅ | ✅ |
| **Drobo B810i** | `2.0.1` | 6 | 6 | 7 | ❌ Enum string only *(0 compiled `PQStripe`!)* | ✅ **Present!** | ❌ | ✅ | ✅ |

### Key Breakthroughs Proven Above
1. **Definitive `PQStripe` Closure (`b1200i-drobos-gen2-deep-re.md`):** Headless Ghidra `12.2` decompilation proved that **ALL 16 ARM Drobo models** (`Gen2`, `S`, `Pro`, `FS`, `B800fs`, `B800i`, `Mini`, `Gen3`, `5C`, `5D`, `5D3`, `8D`, `5N`, `5N2`, `B810n`, `B810i`) compile **ZERO `PQStripe` / Galois-field code** (the `PQStripe` strings present in Armada XP binaries are unused `ZoneTable` enum-name debug strings only!). **ONLY the Cavium Octeon MIPS64 BE `B1200i`** compiles real hardware `GF(2^8)` Reed-Solomon `PQStripe4..10`!
2. **All 10 Armada XP (`VxWorks 6.8`) Models Share One Unified BeyondRAID Codebase:** `Mini`, `Gen3`, `5C`, `5D`, `5D3`, `8D`, `5N`, `5N2`, `B810n`, and `B810i` all compile the exact same stripe hierarchy (`HStripe` + `DRStripe` RDP + `MStripe`), `DataScrubber`, `InLabMode`, `SlowMode` watermarks, and `understandLayout`.
3. **Google Analytics (`UA-18066430`) Is Exclusive to `5N`, `5N2`, and `B810n`:** Older NAS units (`Drobo FS`, `B800fs`), all DAS units (`Gen2` through `8D`), and iSCSI SAN units (`B800i`, `B810i`, `B1200i`) do **not** embed Google Analytics.
4. **`DroboDR` Exists Inside `B810i` AND `B1200i`:** Not just `5N2`/`B810n` (and hidden `5N`).

---

## 2. Emulation-Verified Immortal PMU & SuperCompatible Proofs on All 7 Unowned MSP430 Models

Using [`tools/msp430-pmu/patch_tdf_immortal_pmu.py`](../../tools/msp430-pmu/patch_tdf_immortal_pmu.py), [`tools/patch_supercompatible.py`](../../tools/patch_supercompatible.py), and [`emulation/firmware_verifier.py`](../../emulation/firmware_verifier.py), we tested all 7 unowned modern MSP430 models directly inside our emulator:

| Unowned Model | Stock Firmware | Stock Tier 1 MSP430 Boot (`FCTL3` Brick Proof!) | Patched Immortal PMU | Patched Tier 1 MSP430 Boot | SuperCompatible Patch |
|---|---|---|---|---|---|
| **Drobo 5D3** | `4.2.3` | `V = 1.0.0x307A` — ⚠️ **`6` `FCTL3` flash unlocks!** | ✅ **PASS** (`v124`) | ✅ `V = 1.0.0x307C` — **`0` unlocks!** | ✅ **PASS** |
| **Drobo Mini** | `3.5.1` | `V = 1.0.0x3078` — ⚠️ **`6` `FCTL3` flash unlocks!** | ✅ **PASS** (`v121`) | ✅ `V = 1.0.0x3079` — **`0` unlocks!** | *(Targets `3.5.5`)* |
| **Drobo 5C** | `4.2.3` | Family B `MSP430F2272` (`0x8000..0xDFFE`) | ✅ **PASS** (`v112`) | ✅ S-Record + CRC-16 + TDIH Verified | ✅ **PASS** |
| **Drobo Gen 3** | `4.2.3` | Family B `MSP430F2272` (`0x8000..0xDFFE`) | ✅ **PASS** (`v112`) | ✅ S-Record + CRC-16 + TDIH Verified | ✅ **PASS** |
| **Drobo 8D** | `4.2.3` | Family B `MSP430F2272` (`0x8000..0xDFFE`) | ✅ **PASS** (`v112`) | ✅ S-Record + CRC-16 + TDIH Verified | ✅ **PASS** |
| **Drobo B810n** | `4.2.2` | Family B `MSP430F2272` (`0x8000..0xDFFE`) | ✅ **PASS** (`v112`) | ✅ S-Record + CRC-16 + TDIH Verified | ✅ **PASS** |
| **Drobo B810i** | `2.0.1` | Family B `MSP430F2272` (`0x8000..0xDFFE`) | ✅ **PASS** (`v112`) | ✅ S-Record + CRC-16 + TDIH Verified | ✅ **PASS** |

> **Critical Discovery Caught by Emulation Alone:** Stock `5D3` (`4.2.3`) and stock `Mini` (`3.5.1`) BOTH execute **`6` `FCTL3` Info-C flash unlocks on cold boot** inside our Tier 1 CPU — proving they suffer from the **exact same brownout self-bricking bug** as `5N`, `5N2`, and `5D`, and proving our Immortal PMU patch drops them to **0 flash unlocks**!

---

## 3. Automated 4 / 5 / 8 / 12-Bay Multi-Model Virtual Disk Benchmark (`emulation/all_models_disk_bench.py`)

Run our turnkey multi-geometry virtual disk & protocol stress suite anytime:

```bash
python emulation/all_models_disk_bench.py
```

Verified live across all 4 Drobo chassis bay geometries (`~4.3 seconds` total):
- **4-Bay (`mini` / `gen3` / `gen2`):** Mixed `2+3+4+6 MiB` → `SDR → DDR` relayout → 1-byte silent bit-rot → **CRC32C Scrub Repaired=1** → **DDR 2-Drive Simultaneous Pull Survived (`100%` exact readback)** → SCSI Mode Page `0x3A` 4-slot verified.
- **5-Bay (`5n` / `5n2` / `5d` / `5d3` / `5c` / `fs` / `s`):** Mixed `2+3+4+6+8 MiB` → `SDR → DDR` → **Scrub Repaired=1** → **DDR 2-Drive Pull Survived** → Tier 1 MSP430 (`0` unlocks) + LAN + SCSI `0x3A` 5-slot verified.
- **8-Bay (`b800fs` / `b810n` / `b810i` / `8d` / `b800i` / `pro` / `8n` / `b820n`):** `6 bays → +2 live online expansion → 8 bays` → `SDR → DDR` → **Scrub Repaired=1** → **DDR 2-Drive Pull Survived** → Live RFC 3720 iSCSI (`TCP`) + SCSI `0x3A` 8-slot verified.
- **12-Bay (`b1200i`):** `12 mixed bays` → `SDR → DDR` → **Scrub Repaired=1** → **DDR 2-Drive Pull Survived** → Live RFC 3720 iSCSI (`TCP`) + SCSI `0x3A` 12-slot verified.

---

## 4. Honest Engineering Boundary: What Emulation CAN vs. CANNOT Replace Yet

Being 100% transparent about what software emulation proves vs. what still needs real hardware (or future QEMU kernel bring-up):

| Capability / Test | Possible Today via Emulation + Binary RE? | Why / What Else Is Needed |
|---|---|---|
| Prove MSP430 PMU boot, brick bug (`6` `FCTL3` unlocks), and Immortal PMU (`0` unlocks) on unowned models | ✅ **YES (100% Real CPU Execution)** | Runs real TI MSP430 machine code extracted straight from official `.tdf`s. |
| Discover every model's BeyondRAID stripe classes (`PQStripe`/`DRStripe`/`HStripe`), `DroboDR`, `imageKey`, SoC map, and telemetry | ✅ **YES (100% Ground-Truth Binary RE)** | Extracted directly from official unpacked `VXI2`/`VXIM`/`RTPI`/`LXFS` images. |
| Verify custom `.tdf`/`.tds` CRCs, Zero Phone-Home `/etc/hosts`, `sledd` NOP, and SuperCompatible patches before flashing | ✅ **YES (4-Tier `firmware_verifier.py`)** | Catches corruption, U-Boot hazards, and flash unlocks in ~6 seconds. |
| Run 4/5/8/12-bay mixed-drive SDR/DDR, bit-rot self-heal, bay pull, live expansion, LAN `DRINASD`, & RFC 3720 iSCSI tests | ✅ **YES (`all_models_disk_bench.py`)** | Runs on clean-room `OpenBeyondRAID v1` (`OBR1`) + all 21 Virtual Drobo protocols. |
| **Generate genuine closed-source *Legacy BeyondRAID* disk packs (`DIS`/`RMMD`/`ZoneTabl`) from `B800fs` / `8D` / `B1200i` without owning them** | ❌ **NOT YET** | `VirtualDroboServer` writes `OBR1` (clean-room) and only reads *existing* Legacy packs RO. Making Drobo's closed-source `runesa.vxe` format blank virtual disks requires upgrading `emulation/qemu/hw/arm/armada_xp_mvsata.c` to full block-backed CRQB/CRPB DMA + booting unmodified `VXI2`+`RTPI` end-to-end in QEMU. |
| **Physical PCB photos, pinouts (`JP3`/`SBW`), battery failure forensics, thermal curves, and live hardware flash validation** | ❌ **Physical Hardware Only** | Cannot be simulated; requires real motherboards (like your `B800fs`, `DroboShare`, `5N`, `5N2`, `5D`, and community submissions). |
