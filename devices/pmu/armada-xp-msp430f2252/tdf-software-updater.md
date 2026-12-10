# No-Solder Stock `.tdf` Immortal PMU Software Updater (`Drobo 5N` · `Drobo 5N2` · `Drobo 5D`)

> [!IMPORTANT]
> **✅ WORLD-FIRST LIVE-VERIFIED 3-FOR-3 ACROSS PHYSICAL DROBO `5N`, `5N2`, AND `5D` (`2026-12-07`)!**
> All three stock-patched Immortal PMU `.tdf` software updaters have now been **flashed and live-verified on physical hardware into official Drobo Dashboard** (~5 minutes total from update reboot to ready, zero soldering required for already-working Drobos!):
> - **Drobo 5N (`4.2.1`, `DRA165101A00178`):** ✅ **LIVE-VERIFIED!** [`devices/drobo-5n/pmu/README.md`](../../drobo-5n/pmu/README.md) (`stock_5N_421_immortal_pmu_v124.tdf`)
> - **Drobo 5N2 (`4.2.2`, `DRA171802300677`):** ✅ **LIVE-VERIFIED!** [`devices/drobo-5n2/pmu/README.md`](../../drobo-5n2/pmu/README.md) (`stock_5N2_422_immortal_pmu_v124.tdf` — also cleanly downgraded `4.3.1 → 4.2.2`!)
> - **Drobo 5D (`4.2.3`, `DRB163401701003`):** ✅ **LIVE-VERIFIED!** [`devices/drobo-5d/pmu/README.md`](../../drobo-5d/pmu/README.md) (`stock_5D_423_immortal_pmu_v124.tdf`)
>
> *Live Bench Engineering Note:* During the very first 5D bench run, we discovered that `App_v122`'s UART `'V'` command at `0xC7C0` (`BIS #0x007A, R13`) hardcodes `0x007A` instead of reading `0x1000` (which caused an immediate clean reboot loop while accidentally proving `App_Immortal` survived 5 straight minutes of battery-less reboots without bricking!). Patching `0xC7C2` (`0x7A → 0x7B`) fixed it on the first try across all 3 models!
>
> *Always back up your internal eUSB DOM and data first, and **NEVER** patch pulled/unsafe `4.3.0` / `4.3.1` firmware (permanently blocked by [`patch_tdf_immortal_pmu.py`](../../../tools/msp430-pmu/patch_tdf_immortal_pmu.py)!).*

---

## 1. How a Normal Drobo Dashboard `.tdf` Update Patches the MSP430 PMU Automatically!

Disassembling **`sysPmuInit`**, **`sendPmuVerCmd`**, **`pmuVerNeedsUpgrade`**, and **`pmuReprogram`** inside official unstripped Drobo `vxWorks` proves that **already-working Drobo 5N, 5N2, and 5D units can upgrade their `MSP430F2252` to Layer 1 (`App_Immortal_v124`, zero runtime flash writes!) purely through a standard Drobo Dashboard manual firmware update — ZERO disassembly, ZERO soldering, ZERO TI programmer!**

### Verified Discovery Across All 3 Known-Good Stock `4.2.x` Releases

| Model | Known-Good Stock Base `.tdf` | `vxWorks` Segment | Embedded `Pmu_DVT_Firmware` | Stock `sendPmuVerCmd` Trigger (`3× mov r3`) | Patched Trigger | Resulting `App_Immortal_v124` CRC-16 |
|---|---|---|---|---|---|---|
| **Drobo 5N** | `release.Drobo5N.4-2-1.tdf` (`4.2.1`) | `VXI2` (`7,696,633 B`) | `App_v122` (`0x7A`) | **`0x78` (`120`)** @ `0xAFFE8`, `0xB0034`, `0xB0080` *(explains why stock 5N units stayed on `v120`!)* | **`0x7C` (`123`)** | **`0xAEBC`** (`stay-off`) |
| **Drobo 5N2** | `release.Drobo5N2.4-2-2.tdf` (`4.2.2`) | `VXI2` (`7,696,141 B`) | `App_v122` (`0x7A`) | **`0x78` (`120`)** @ `0xAFFC0`, `0xB000C`, `0xB0058` *(explains why stock 5N2 units stayed on `v120`!)* | **`0x7C` (`123`)** | **`0xAEBC`** (`stay-off`) |
| **Drobo 5D** | `release.Drobo5D.4-2-3.tdf` (`4.2.3`) | `VXIM` (`20,187,920 B`) | `App_v122` (`0x7A`) | **`0x7A` (`122`)** @ `0xAFB84`, `0xAFBD0`, `0xAFC1C` *(why stock 5D units upgraded to `v122`!)* | **`0x7C` (`123`)** | **`0xAEBC`** (`stay-off`) |

### Why It Is 100% Clean, Size-Preserving, and Downgrade-Proof
1. **Zero ELF Relocation Risk:** `patch_tdf_immortal_pmu.py` does NOT change a single byte of `vxWorks` size or move any symbol! It replaces ONLY **5 fixed-length ASCII S-Record strings** inside `Pmu_DVT_Firmware` (`S1131000`, `S113C7C0` hardcoded UART `'V'` version!, `S113DC90`, `S113DD70`, `S113E7F0`) and **3 single-word ARM instructions** (`mov r3, #0x78/#0x7a` → `mov r3, #0x7b`) inside `sendPmuVerCmd()` — leaving stock `runesa.vxe`, `LxImage`, and `rootfs.jffs2` **100.000% untouched!**
2. **One-Time Automatic Upgrade on First Reboot:** When `vxWorks` boots and queries the PMU (`V` command), `pmuVerNeedsUpgrade()` compares `current < 123` (`120 < 123` or `122 < 123`), checks `DramValidFlag` (so it never flashes while DRAM holds unflushed dirty data!), sends `'F'` to enter `Failsafe_v3`, streams the 636 S-Record lines of `App_Immortal_v124` over UART2 (`38400 8N1`), verifies CRC-16 (`0xAEBC`), and reboots cleanly! On the next boot, `App_Immortal_v124`'s `'V'` command at `0xC7C2` replies `1.0.0x307B` (`123`), so `vxWorks` prints `"PMU is up to date"` and boots normally!
3. **Stock Firmware Will NEVER Overwrite It Later:** Because `pmuVerNeedsUpgrade()` uses **`bge` (`>=`)**, even if you later flash stock official `4.2.1`, `4.2.2`, or `4.2.3` back, stock `vxWorks` evaluates **`123 >= 120` / `123 >= 122`** → prints `"PMU is up to date"` and **leaves `App_Immortal_v124` permanently installed!**

---

## 2. Building Patched Stock `.tdf` Images (`patch_tdf_immortal_pmu.py`)

```powershell
# Drobo 5N (4.2.1 known-good stock base + Layer 1 Immortal PMU v124, Stay Off):
python tools/msp430-pmu/patch_tdf_immortal_pmu.py `
  --base devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf `
  --power-on stay-off `
  --out stock_5N_421_immortal_pmu_v124.tdf

# Drobo 5N2 (4.2.2 known-good stock base + Layer 1 Immortal PMU v124, Stay Off):
python tools/msp430-pmu/patch_tdf_immortal_pmu.py `
  --base release.Drobo5N2.4-2-2.tdf `
  --power-on stay-off `
  --out stock_5N2_422_immortal_pmu_v124.tdf

# Drobo 5D (4.2.3 known-good stock base + Layer 1 Immortal PMU v124, Stay Off):
python tools/msp430-pmu/patch_tdf_immortal_pmu.py `
  --base devices/drobo-5d/firmware/4.2.3/release.Drobo5D.4-2-3.tdf `
  --power-on stay-off `
  --out stock_5D_423_immortal_pmu_v124.tdf
```

*(Pass `--power-on auto` instead of `stay-off` if you prefer automatic power-on when 12 V AC returns!)*

---

## 3. Important Safety Caveats

- **Layer 1 Only:** In-band UART2 flashing updates `App` (`0x1000` + `0xC000`–`0xE7FF`), NOT `Failsafe_v3` (**Layer 2 `full-lockdown`** requires `MSP-FET430UIF` over Spy-Bi-Wire). Still, Layer 1 alone eliminates 100% of runtime `writeInfoC` brownouts!
- **One-Time 5-Second Flash Window (Trap B):** During the ~5-second UART2 S-Record transfer on the first reboot after updating via Drobo Dashboard, `Failsafe_v3` erases `App` on `S0` before writing `S1` records. **Never interrupt 12 V power during that reboot** (keep the unit on a solid 12 V brick / UPS!).
- **Cannot Revive Already-Bricked Boards:** Units already dead (`0xF32C = 0x0000` inside `Failsafe_v3`) must be revived once via Spy-Bi-Wire (`MSP-FET430UIF`), where you can flash **Layer 1 + Layer 2 (`full-lockdown`)** directly!
