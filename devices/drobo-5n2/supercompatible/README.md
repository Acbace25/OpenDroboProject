# Drobo 5N2 (`4.2.2`) — OpenDrobo "SuperCompatible" Cross-Model Disk-Pack Firmware

> [!TIP]
> **WANT THE READY-TO-FLASH `.tdf` BUNDLE (IMMORTAL PMU + SUPERCOMPATIBLE ALREADY PACKED)?**
> Go straight to [**`devices/drobo-5n2/custom-firmware/stock/`**](../custom-firmware/5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/README.md) for the pre-built, byte-verified `drobo_5n2_422_stock_immortal_supercompat.tdf`!

> [!WARNING]
> **EXPERIMENTAL — BYTE-VERIFIED & UNIT-TESTED (PENDING LIVE BENCH TEST):**
> Stacked on top of our live-verified [**Drobo 5N2 Immortal PMU (`App_Immortal_v123`)**](../pmu/README.md), **SuperCompatible** unlocks cross-model BeyondRAID disk-pack loading directly on your Drobo 5N2!
> - **Always test first with non-critical drives** (or cloned `.img` backups).
> - **Strongly recommended:** Enable **Drobo Dashboard Read-Only Mode (`Ctrl+Alt+Shift+R`)** before inserting a foreign disk pack.
> - Provided **AS-IS** under GNU GPL-3.0 (no warranty / no liability).

---

## 1. What SuperCompatible Does on Drobo 5N2 (`4.2.2`)

Stock Drobo 5N2 (`4.2.2`) accepts `2/3..2/19` (FS / 5N / 5N2) but rejects newer `2/20+` (`B810n`) and all **DAS (`0/*`)** packs — AND automatically rewrites older `2/18` (5N) packs to `2/19` on mount (making them unreadable if moved back to a stock 5N!).

[`tools/patch_supercompatible.py`](../../../tools/patch_supercompatible.py) applies **two surgical, 100% position-independent 4-byte ARM32 patches** inside segment **`RTPI` (`runesa.vxe`)**:

| Patch | `RTPI` (`runesa.vxe`) Offset | Stock Instruction | Patched Instruction | Effect |
|---|---:|---|---|---|
| **1. `DiskPackManager::understandLayout()`** | `0x09048C` | `13A07000` (`movne r7, #0`) | **`E3A07001`** (`mov r7, #1`) | Accepts **any** BeyondRAID `(Major/Minor)` disk-pack layout (up to 5 drives!). |
| **2. `DiskPackManager::diskPackLoadStatus()`** *(Default `--preserve-dis`)* | `0x08C698` | `0A0000D1` (`beq 0x0008c9e4`) | **`EA0000D1`** (`b 0x0008c9e4`) | **Skips `updating pack layout from X to 2/19`** (`updateDis`) — letting you freely move a `5N` (`2/18`) pack into your `5N2` and back to a stock `5N` without permanently upgrading its `DIS`! |

---

## 2. Compatibility Matrix When Inserted Into a SuperCompatible Drobo 5N2

| Foreign Disk Pack Source | BeyondRAID Engine (`runesa.vxe`) | Filesystem & SMB Share Behavior on Drobo 5N2 | Recommended Mode |
|---|---|---|---|
| **Drobo 5N (`2/18`, `ext4`, ≤5 bays)** | ✅ Full BeyondRAID parity & thin LUN | ✅ **Native `ext4` mount & dual-GbE SMB/AFP shares!** With `--preserve-dis`, moving it back to a stock 5N still works! | `--preserve-dis` (safe round-trip!) |
| **Drobo FS / B810n (`2/13`, `2/20`, `2/21`, `ext4`, ≤5 drives)** | ✅ Full BeyondRAID parity & thin LUN | ✅ **Native `ext4` mount & SMB shares!** | `--preserve-dis` + Read-Only first |
| **Drobo 5D / 5D3 / 5C / Mini / Gen3 (`0/*`, `NTFS`/`HFS+`)** | ✅ `runesa.vxe` loads pack & exports block LUN to Linux cores | ⚠️ **Filesystem Caveat:** Stock 5N2 Linux auto-mounts `ext4` only. For DAS `NTFS`/`HFS+` packs, use a [**SuperCompatible Drobo 5D**](../../drobo-5d/supercompatible/README.md) or [`beyondraid/recovery`](../../../beyondraid/recovery/README.md) on your PC! | Read-Only (`Ctrl+Alt+Shift+R`) |

---

## 3. How to Build Your Combined Immortal PMU + SuperCompatible 5N2 `.tdf`

```powershell
# Safe default (--preserve-dis ON — never overwrites foreign DIS headers!):
python tools/patch_supercompatible.py `
    --input  devices/drobo-5n2/pmu/stock_5N2_422_immortal_pmu_v123.tdf `
    --output stock_5N2_422_immortal_supercompatible.tdf
```

Install via **Drobo Dashboard → Tools → Manual Update** (allow ~5 minutes for the update reboot).

---

## Related Links
- [**Drobo 5N2 Immortal PMU `.tdf` Guide**](../pmu/README.md) · [**Drobo 5N2 Device Hub**](../README.md)
- [**Drobo 5N SuperCompatible Guide**](../../drobo-5n/supercompatible/README.md) · [**Drobo 5D SuperCompatible Guide**](../../drobo-5d/supercompatible/README.md)
- [**Cross-Chassis Migration & `understandLayout()` Whitelists**](../../../docs/beyondraid/cross-chassis-and-migration.md)
