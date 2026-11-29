# Drobo 5N Firmware `4.2.1`

- **Device:** Drobo 5N (5-Bay NAS, Marvell Armada XP MV78460)
- **Package:** `release.Drobo5N.4-2-1.tdf` (`53,589,509` bytes, SHA-256: `3268e940594350571e558cdf6a352139be471d616098cb589e0c36a24840af40`)
- **Role:** **Primary RE Baseline & Live Test Unit Firmware (`4.2.1-8.123.114095`)** — all BeyondRAID ARM32 disassembly proofs in [`reverse-engineering-methodology.md`](../../../../docs/beyondraid/reverse-engineering-methodology.md) target this exact `unpacked/runesa.vxe`.

## Unpacked Segments (`unpacked/`)

Unpacked and IEEE CRC-32 verified via [`tools/tdf_unpack.py`](../../../../tools/tdf_unpack.py):

| File | Size (Bytes) | SHA-256 |
|---|---:|---|
| `LxImage` | `3,199,632` | `356e4d2b7bd0cd909c9766be368432a181380d4b3e3758bef3d2de74fa211056` |
| `rootfs.jffs2` | `31,457,280` | `57004c1d95ed4bf0737e19e377c5cc3ac97b659eed2059a83889717f913542c7` |
| `runesa.vxe` | `11,235,408` | `3945c6f4ea6f483ab25e31c2f453f648acd0cc2405957feca19780a9493d1d47` |
| `tdih_header.bin` | `556` | `eba7a168c4beb4645b35c165c55c9ac6b7cf162b3c87669804dbc739e9d4a6e0` |
| `vxWorks` | `7,696,633` | `1683ca242f6177ae13e1f038937551ae6338bcf5f2ec761100d07617ab67b41d` |
