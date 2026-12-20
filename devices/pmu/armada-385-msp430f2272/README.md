# Armada 385 / XP `TI MSP430F2272` PMU Family (`5C` · `Gen3` · `8D` · `B810n` · `B810i`)

This hub covers all **5 Family B (`TI MSP430F2272` — 32 KiB Flash `0x8000..0xFFFF`, 1 KiB SRAM `0x0200..0x05FF`, `hdr_type = 4`)** Drobo models:

| Model | Firmware | TDIH Model | PMU Chip | Stock Version & Family Byte | App Range & Entry | Live Tier 1 CPU Proof (`STOCK` → `IMMORTAL`) |
|---|---|---|---|---|---|---|
| **Drobo 5C** | `4.2.3` | `4D` | `MSP430F2272` | `v111` (`0x036F`, Family `0x03`) | `0x8000..0xDFFE`, entry `0xA5BC` | `4` → **`0` `FCTL3` flash unlocks** (`3/3` `sendPmuVerCmd` checks) |
| **Drobo Gen3** | `4.2.3` | `4D` *(bit-exact to 5C!)* | `MSP430F2272` | `v111` (`0x036F`, Family `0x03`) | `0x8000..0xDFFE`, entry `0xA5BC` | `4` → **`0` `FCTL3` flash unlocks** (`3/3` `sendPmuVerCmd` checks) |
| **Drobo 8D** | `4.2.3` | `Gerty` | `MSP430F2272` | `v111` (`0x046F`, Family `0x04`) | `0x8000..0xDFFE`, entry `0xA594` | `4` → **`0` `FCTL3` flash unlocks** (`3/3` `sendPmuVerCmd` checks) |
| **Drobo B810n** | `4.2.2` | `Kryten` | `MSP430F2272` | `v111` (`0x046F`, Family `0x04`) | `0x8000..0xDFFE`, entry `0xA594` | `4` → **`0` `FCTL3` flash unlocks** (`3/3` `1× R3 + 2× R2` checks!) |
| **Drobo B810i** | `2.0.1` | `Heatwave` | `MSP430F2272` | `v111` (`0x046F`, Family `0x04`) | `0x8000..0xDFFE`, entry `0xA594` | `4` → **`0` `FCTL3` flash unlocks** (`3/3` `1× R3 + 2× R2` checks!) |

---

## Key Technical Findings (Verified on Real Extracted S-Records + Tier 1 CPU Emulator)

1. **Same Brownout Brick Mechanism as Family A (`MSP430F2252`):**
   - Every single Family B firmware shares the identical `Info B 0x1084` → `0xEA00` Failsafe syscall ABI and calls `writeInfoC()` (unlocking flash via `FCTL3` **`4` times on cold boot**).
   - If AC power drops while the aging internal 18650 battery is dead/flat mid-`writeInfoC()`, the MSP430F2272 can corrupt its own Flash just like `5N`/`5N2`/`5D`.
2. **No-Solder Immortal PMU `.tdf` Patcher (`tools/msp430-pmu/patch_tdf_immortal_pmu.py`):**
   - Automatically detects `hdr_type = 4`, preserves the high family byte (`0x03` for `5C`/`Gen3`, `0x04` for `8D`/`B810n`/`B810i`), neutralizes `writeInfoC()`, enforces deterministic AC `stay-off` (or optional `--power-on auto`), bumps version `111 → 112` (`0x0370` / `0x0470`), recalculates App CRC-16 at `0xDFFE`, AND patches **all `3/3` `sendPmuVerCmd()` ARM32 checks** (including the `1× MOV R3 + 2× MOV R2` layout unique to `B810n 4.2.2` & `B810i 2.0.1`!).
   - Usage example (using your own stock `.tdf`):
     ```bash
     python tools/msp430-pmu/patch_tdf_immortal_pmu.py \
       --base release.Drobo8D.4-2-3.tdf \
       --out  stock_8D_423_immortal_pmu_v112.tdf \
       --power-on stay-off
     ```
3. **Hardware Status:**
   - **Emulation / Tier 1 CPU Verified:** **5 / 5 models PASS (`0` `FCTL3` unlocks, valid `.tdf` CRCs, `3/3` `sendPmuVerCmd` checks).**
   - **Live Physical Hardware Flash:** *Community hardware testers welcome!* (Start with a known-good unit and verify UART/SBW backup first if experimenting on a bricked Family B board.)

See also: [Complete 18-Model Source Archive RE Dossier](../../../docs/stock-firmware-analysis/complete-18-model-source-archive-re.md) · [Family A (`MSP430F2252`) Hub](../armada-xp-msp430f2252/README.md).
