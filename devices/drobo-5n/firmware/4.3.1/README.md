# Drobo 5N Firmware `4.3.1` — ⛔ PULLED / DO NOT FLASH (Research Archive Only)

> [!CAUTION]
> **DO NOT FLASH THIS FIRMWARE OR BUILD CUSTOM FIRMWARE ON IT!**
> Drobo **pulled** versions `4.3.0` and `4.3.1` after verified user-reported issues. This `.tdf` is preserved here **strictly for offline historical/forensic reverse-engineering reference**.
> **Use known-good Drobo 5N [`4.2.1`](../4.2.1/README.md) instead!** Both `drobo5n_leds.py build-tdf` and the OpenDrobo Web Dashboard permanently refuse to build custom firmware on `4.3.0` or `4.3.1`.

- **Device:** Drobo 5N (5-Bay NAS, Marvell Armada XP MV78460)
- **Package:** `release.Drobo5N.4-3-1.tdf` (`53,607,723` bytes, SHA-256: `8866889454ff0097cbd7f7fabfd8aadcbea5c65161e80b5ccdc486042a78bf25`)
- **Status:** **⛔ Pulled by Drobo (Verified Bad) — Historical Archive Only** (`runesa_symbols.txt` & `.json` exported strictly for offline binary comparison against `4.2.1`).

## Unpacked Segments (`unpacked/`)

Unpacked and IEEE CRC-32 verified via [`tools/tdf_unpack.py`](../../../../tools/tdf_unpack.py):

| File | Size (Bytes) | SHA-256 |
|---|---:|---|
| `LxImage` | `3,188,128` | `8ab352fcc5e7176c5d59fb94c9133cbde3d2dd2d711f51f2b43c98cb15823290` |
| `rootfs.jffs2` | `31,457,280` | `0328e439d5f19ec4255d9045d08fa0905e4cff5202dc174828690a99bc07dbb1` |
| `runesa.vxe` | `11,261,016` | `4fd19792df91f9426f77714669cb67e4e7370cd9dbb48cf608600b611905d5d8` |
| `tdih_header.bin` | `556` | `3eddc79b0fe7d44d339b6699599f28ed44e7ffcd3577dc92d1ec8653b5c28d5a` |
| `vxWorks` | `7,700,743` | `31b036ec73874fc2a960f97e0347eb829e4d7642789a2963ba97f10859006330` |
