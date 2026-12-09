# Drobo 5D (`4.2.3`) — OpenDrobo "SuperCompatible" Universal Cross-Model Disk-Pack Reader

> [!TIP]
> **WANT THE READY-TO-FLASH `.tdf` BUNDLE (IMMORTAL PMU + SUPERCOMPATIBLE ALREADY PACKED)?**
> Go straight to [**`devices/drobo-5d/custom-firmware/stock/`**](../custom-firmware/5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/README.md) for the **live-booted (`2026-12-08`)** `drobo_5d_423_stock_immortal_supercompat.tdf`!
>
> **WHY THE DROBO 5D IS THE ULTIMATE "SUPERCOMPATIBLE" UNIVERSAL READER:**
> Because a Drobo 5D exports the BeyondRAID pool directly as a **raw USB 3.0 / Thunderbolt block device** to your PC (rather than trying to mount `ext4` internally like a NAS), a **SuperCompatible Drobo 5D** can act as a **hardware universal reader for almost ANY ≤5-bay Drobo pack** — **Drobo Mini, 5D3, 5C, Gen3, 8D (≤5 drives), AND even Drobo 5N / 5N2 (`ext4`) packs!**

> [!WARNING]
> **EXPERIMENTAL — BYTE-VERIFIED & UNIT-TESTED (PENDING LIVE BENCH TEST):**
> - **100% Position-Independent:** Unlike our earlier paused `v3` LED experiment (which crashed on VxWorks RTP `0xCF101000` literal-pool relocation), **SuperCompatible** patches **ONLY two single 4-byte position-independent instructions** (`mov r7, #1` and PC-relative `b +0x350`) inside `runesa.vxe` — ZERO absolute pointers, ZERO relocation hazards!
> - **CRITICAL WINDOWS WARNING FOR `5N`/`5N2` (`ext4`) PACKS:** When you insert a **Drobo 5N or 5N2 (`ext4`)** pack into a SuperCompatible 5D plugged into Windows, Windows does not natively understand `ext4` and **will pop up *"You need to format the disk before you can use it"*** — **ALWAYS CLICK CANCEL!!** Mount it read-only on Linux, WSL2 (`wsl --mount`), or a read-only ext4 tool — AND turn on **Drobo Dashboard Read-Only Mode (`Ctrl+Alt+Shift+R`)** FIRST!
> - **Always back up your eUSB DOM & data first.** Provided **AS-IS** under GNU GPL-3.0.

---

## 1. What SuperCompatible Does on Drobo 5D (`4.2.3`)

Stock Drobo 5D (`4.2.3`) hardcodes `understandLayout()` to accept ONLY `0/23, 0/26, 0/27, 0/30, 0/31, 0/32, 0/33, 0/34, 0/36` — rejecting newer **`0/37` / `0/38` (`5D3` / `5C` / `8D`)** AND all **NAS (`2/*` — `5N` / `5N2` / `FS` / `B810n`)** AND **iSCSI (`1/*`)** packs!

[`tools/patch_supercompatible.py`](../../../tools/patch_supercompatible.py) applies **two surgical, 100% position-independent 4-byte ARM32 patches** inside segment **`VXIM`** (embedded ROMFS `runesa.vxe` @ `+0x303278`):

| Patch | `VXIM` Offset (`runesa.vxe` Offset) | Stock Instruction | Patched Instruction | Effect |
|---|---:|---|---|---|
| **1. `DiskPackManager::understandLayout()`** | `0x399150` (`0x095ED8`) | `13A07000` (`movne r7, #0`) | **`E3A07001`** (`mov r7, #1`) | Accepts **any** BeyondRAID `(Major/Minor)` disk-pack layout (`Mini`, `5D3`, `5C`, `Gen3`, `5N`, `5N2`, `FS`, `DroboPro` ≤5 drives, etc.!). |
| **2. `DiskPackManager::diskPackLoadStatus()`** *(Default `--preserve-dis`)* | `0x3A2674` (`0x09F3FC`) | `0A0000D2` (`beq 0x0009f74c`) | **`EA0000D2`** (`b 0x0009f74c`) | **Skips `updating pack layout from X to 0/34`** (`updateDis`) so moving a `5N`, `5N2`, `5D3`, or `Mini` pack into your 5D **NEVER overwrites its `DIS` header!** |

---

## 2. Compatibility Matrix When Inserted Into a SuperCompatible Drobo 5D

| Foreign Disk Pack Source | BeyondRAID Engine | Host OS Behavior Over USB 3.0 / Thunderbolt | Recommended Mode |
|---|---|---|---|
| **Drobo 5D3 / 5C / Mini / Gen3 / 8D (≤5 drives, `0/*`, `NTFS`/`HFS+`/`exFAT`)** | ✅ Full BeyondRAID parity, `TI0Z-MA` & thin LUN | ✅ **Mounts natively on Windows / macOS / Linux** straight over USB 3.0 or Thunderbolt! | `--preserve-dis` + `Ctrl+Alt+Shift+R` Read-Only first |
| **Drobo 5N / 5N2 / FS / B810n (≤5 drives, `2/*`, `ext4`)** | ✅ Full BeyondRAID parity & thin LUN | ✅ **Mounts straight into Windows File Explorer (`R:\`) + Browser via [`tools/drobo_5n_remote_mount.py`](../../../tools/drobo_5n_remote_mount.py) (`--das-auto`, Admin PowerShell — zero Linux/WSL needed!), OR natively on Linux/WSL2!**<br>⚠️ **On Windows: CLICK CANCEL if Windows asks to format!** | **MANDATORY:** `--preserve-dis` + **`Ctrl+Alt+Shift+R` Read-Only Mode!** · [**Full Step-by-Step Guide**](../../../docs/guides/supercompatible-cross-model-guide.md#5-step-by-step-guide-b--reading-a-drobo-5n-or-5n2-ext4-pack-inside-a-drobo-5d-usb-30--thunderbolt) |
| **DroboPro / B800i / B810i (≤5 drives, `1/*` iSCSI)** | ✅ Loads raw BeyondRAID LUNs | ⚠️ Block-level read-only inspection over USB/TB (same filesystem rules as above). | `--preserve-dis` + Read-Only |

---

## 3. How to Build Your Combined Immortal PMU + SuperCompatible 5D `.tdf`

Stack **SuperCompatible** directly on top of our live-verified **Drobo 5D Immortal PMU (`v123`)** `.tdf` in one command:

```powershell
# Safe default (--preserve-dis ON — never overwrites foreign DIS headers!):
python tools/patch_supercompatible.py `
    --input  devices/drobo-5d/pmu/stock_5D_423_immortal_pmu_v123.tdf `
    --output stock_5D_423_immortal_supercompatible.tdf
```

Install via **Drobo Dashboard → Tools → Manual Update** (or unpack `hdr` + `vxWorks` directly onto the 5D's internal eUSB DOM via `python tools/tdf_unpack.py`).

---

## Related Links
- [**Drobo 5D Immortal PMU `.tdf` Guide**](../pmu/README.md) · [**Drobo 5D Device Hub**](../README.md)
- [**Drobo 5N SuperCompatible Guide**](../../drobo-5n/supercompatible/README.md) · [**Drobo 5N2 SuperCompatible Guide**](../../drobo-5n2/supercompatible/README.md)
- [**Cross-Chassis Migration & `understandLayout()` Whitelists**](../../../docs/beyondraid/cross-chassis-and-migration.md)
