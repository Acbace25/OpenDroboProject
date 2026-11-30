# Drobo 5D ("Bumblebee") & Drobo Mini ("Wheems") Firmware Archive

Official Drobo 5D `.tdf` firmware packages (`3.2.2` through `4.2.3`) and official PDF release notes (`3.2.2` through `4.2.3`), organized by release version and **100% verified** with [`tools/tdf_pack.py`](../../../tools/tdf_pack.py).

> [!NOTE]
> **Shared 5D / Mini Container:** Every Drobo 5D `.tdf` package carries model string **`"5D/Mini"`** in its 556-byte `TDIH` header and validates with the **exact same `imageKey = 0x18812005`** signature formula (`flashCheckSignature` @ `0x0228973C`, `imageKey` @ `0x02F45708`) as the Drobo 5N — **no RSA/ECDSA cryptographic signature exists**. Releases that bundle bootloader updates carry **both** `UBBB` (Drobo 5D **"Bumblebee"** U-Boot, Marvell `kwbimage v1`) and `UBWH` (Drobo Mini **"Wheems"** U-Boot, Marvell `kwbimage v1`).

---

## 1. Verified `.tdf` Firmware Catalog (`6/6` CRC-32 & `imageKey` OK)

| Version | `.tdf` File | Exact Size (B) | `build_tag` (`0x00C`) | `header_sig` (`0x138`) | SHA-256 (Prefix) | Segments (`TDIH`) | Unpacked / Symbols |
|---|---|---:|---|---|---|---|---|
| **`3.2.2`** | [`3.2.2/release.Drobo5D.3-2-2.tdf`](3.2.2/release.Drobo5D.3-2-2.tdf) | 18,800,086 | `0x00A6309C` | `0xC59C2C47` | `5C2F075B44CB2A0E` | `UBBB` (798,156 B) + `UBWH` (798,444 B) + `VXIM` (17,202,930 B) | Verify/unpack on demand |
| **`3.5.3`** | [`3.5.3/release.Drobo5D.3-5-3.tdf`](3.5.3/release.Drobo5D.3-5-3.tdf) | 18,151,437 | `0x00B663FB` | `0x308EC1C3` | `B325D1FC102F416F` | `VXIM` (18,150,881 B) | Verify/unpack on demand |
| **`3.5.4`** | [`3.5.4/release.Drobo5D.3-5-4.tdf`](3.5.4/release.Drobo5D.3-5-4.tdf) | 18,151,845 | `0x00B86BB4` | `0x2D0B1B46` | `95FAD3C6702EB225` | `VXIM` (18,151,289 B) | Verify/unpack on demand |
| **`4.1.3`** | [`4.1.3/release.Drobo5D.4-1-3.tdf`](4.1.3/release.Drobo5D.4-1-3.tdf) | 21,521,973 | `0x00C49DE2` | `0x73B14F0E` | `7B9B2BA83445D2F8` | `UBBB` (799,788 B) + `UBWH` (800,076 B) + `VXIM` (19,921,553 B) | `4.1.3/unpacked/` (`UBBB.bin`, `UBWH.bin`, `vxWorks`, `tdih_header.bin`) — **SHA-256 round-trip verified** |
| **`4.2.1`** | [`4.2.1/release.Drobo5D.4-2-1.tdf`](4.2.1/release.Drobo5D.4-2-1.tdf) | 20,187,872 | `0x00C5C302` | `0x791D2F8D` | `3FD8F866B7BCCF4C` | `VXIM` (20,187,316 B) | Verify/unpack on demand |
| **`4.2.3`** | [`4.2.3/release.Drobo5D.4-2-3.tdf`](4.2.3/release.Drobo5D.4-2-3.tdf) | 20,188,476 | `0x00C7C564` | `0x6E3F08FF` | `B6F25B2B4AF5D102` | `VXIM` (20,187,920 B) | `4.2.3/unpacked/` (`vxWorks`, `tdih_header.bin`) + [`4.2.3/vxworks_symbols.json`](4.2.3/vxworks_symbols.json) (**29,564 symbols**) — **SHA-256 round-trip verified** |

### Why 5D `.tdf` Has Only `VXIM` (No `RTPI`, `LXKI`, or `LXFS`)
Unlike the dual-OS Drobo 5N, the Drobo 5D runs a **single monolithic VxWorks 6.8 image** with **no Linux kernel (`LXKI`) and no Linux JFFS2 rootfs (`LXFS`)**:
- `4.2.3/unpacked/vxWorks` (`20,187,920 B`, unstripped ARM32 LE ELF, `e_entry = 0x02000000`, `29,564` symbols + full DWARF `.debug_info`) embeds the unstripped BeyondRAID RTP (**`runesa.vxe`**, `11,898,048 B` = `0x00B58CC0`, `10,611` `.symtab` entries) directly inside its internal **ROMFS** starting at file offset **`0x00303278`** (`7f 45 4c 46 01 01 01 61`).
- On `4.1.3` (and `3.2.2`), `UBBB.bin` (`799,788 B`) and `UBWH.bin` (`800,076 B`) are Marvell Armada XP `kwbimage v1` U-Boot binaries; [`tools/tdf_pack.py`](../../../tools/tdf_pack.py) explicitly guards `UBBB` and `UBWH` (alongside 5N `UBSW`) behind `--allow-uboot` so accidental bootloader patches are refused.

### Quick Verify / Unpack Commands
```bash
# Verify header CRC-32, payload CRC-32, per-segment CRCs, and imageKey=0x18812005 signature
python tools/tdf_pack.py verify devices/drobo-5d/firmware/4.2.3/release.Drobo5D.4-2-3.tdf

# Inspect segments in a release that includes U-Boot (UBBB + UBWH + VXIM)
python tools/tdf_unpack.py info devices/drobo-5d/firmware/4.1.3/release.Drobo5D.4-1-3.tdf
```

---

## 2. Official Release Notes (`release-notes/`)

| Version | Official PDF | Size |
|---|---|---:|
| `3.2.2` | [`Drobo-5D-release-notes-firmware-3.2.2.pdf`](release-notes/Drobo-5D-release-notes-firmware-3.2.2.pdf) | 46.0 KiB |
| `3.5.0` | [`Drobo-5D-release-notes-firmware-3.5.0.pdf`](release-notes/Drobo-5D-release-notes-firmware-3.5.0.pdf) | 177.0 KiB |
| `3.5.1` | [`Drobo-5D-release-notes-firmware-3.5.1.pdf`](release-notes/Drobo-5D-release-notes-firmware-3.5.1.pdf) | 177.0 KiB |
| `3.5.2` | [`Drobo-5D-release-notes-firmware-3.5.2.pdf`](release-notes/Drobo-5D-release-notes-firmware-3.5.2.pdf) | 179.2 KiB |
| `3.5.3` | [`Drobo-5D-release-notes-firmware-3.5.3.pdf`](release-notes/Drobo-5D-release-notes-firmware-3.5.3.pdf) | 179.6 KiB |
| `3.5.4` | [`Drobo-5D-release-notes-firmware-3.5.4.pdf`](release-notes/Drobo-5D-release-notes-firmware-3.5.4.pdf) | 180.1 KiB |
| `4.1.3` | [`Drobo-5D-release-notes-firmware-4.1.3.pdf`](release-notes/Drobo-5D-release-notes-firmware-4.1.3.pdf) | 89.8 KiB |
| `4.2.1` | [`Drobo-5D-release-notes-firmware-4.2.1.pdf`](release-notes/Drobo-5D-release-notes-firmware-4.2.1.pdf) | 90.2 KiB |
| `4.2.3` | [`Drobo-5D-release-notes-firmware-4.2.3.pdf`](release-notes/Drobo-5D-release-notes-firmware-4.2.3.pdf) | 87.4 KiB |

---

## Related Documentation
- [**Drobo 5D Hardware & 5N Comparison (Why 5N ↔ 5D Packs Reject Each Other)**](../hardware-and-5n-comparison.md)
- [**Drobo 5N `TDIH` Container Spec**](../../drobo-5n/firmware/containers.md)
