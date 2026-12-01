# Drobo 5N Firmware `4.3.0` — ⛔ PULLED / DO NOT FLASH (Research Archive Only)

> [!CAUTION]
> **DO NOT FLASH THIS FIRMWARE OR BUILD CUSTOM FIRMWARE ON IT!**
> Drobo **pulled** versions `4.3.0` and `4.3.1` after verified user-reported issues. This `.tdf` is preserved here **strictly for offline historical/forensic reverse-engineering reference**.
> **Use known-good Drobo 5N [`4.2.1`](../4.2.1/README.md) instead!** Both `drobo5n_leds.py build-tdf` and the OpenDrobo Web Dashboard permanently refuse to build custom firmware on `4.3.0` or `4.3.1`.

- **Device:** Drobo 5N (5-Bay NAS, Marvell Armada XP MV78460)
- **Package:** `release.Drobo5N.4-3-0.tdf` (`53,607,723` bytes, SHA-256: `288857b27aa565fc298e83453b08b11d597982a53ee93339add1645c79b29bbd`)
- **Status:** **⛔ Pulled by Drobo (Verified Bad) — Historical Archive Only**

## Unpacked Segments (`unpacked/`)

Unpacked and IEEE CRC-32 verified via [`tools/tdf_unpack.py`](../../../../tools/tdf_unpack.py):

| File | Size (Bytes) | SHA-256 |
|---|---:|---|
| `LxImage` | `3,188,128` | `8ab352fcc5e7176c5d59fb94c9133cbde3d2dd2d711f51f2b43c98cb15823290` |
| `rootfs.jffs2` | `31,457,280` | `c5b2703462900e7a0db4389814b7e95e3a9e699a3e9f5abef26c7f95935452ba` |
| `runesa.vxe` | `11,261,016` | `e4674dbc26c78cd41c8758a8067a739f8bb2d5176df9f056e0febe820fa68cd7` |
| `tdih_header.bin` | `556` | `ab201ea29c2e52ac4259da3575f93d46e8c4981f8af04d2accd3571af2dcf2d2` |
| `vxWorks` | `7,700,743` | `f1a3db279d97ee0ea5a279a05d4fae7d5181723bc9158342dc999a6f183be8e9` |
