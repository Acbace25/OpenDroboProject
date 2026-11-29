# Drobo 5N Firmware Archive (`devices/drobo-5n/firmware/`)

Every Drobo 5N `.tdf` firmware release we have collected is stored here by exact version, alongside its **IEEE CRC-32 verified unpacked segments** (`vxWorks`, `runesa.vxe`, `LxImage`, `rootfs.jffs2`, `tdih_header.bin`) extracted with [`tools/tdf_unpack.py`](../../../tools/tdf_unpack.py).

## Release Catalog

| Version | `.tdf` Package | Unpacked Segments | Symbols Exported | Notes |
|---|---|---|---|---|
| [**`3.1.1`**](3.1.1/README.md) | `release.Drobo5N.3-1-1.tdf` (47.8 MiB) | `vxWorks`, `runesa.vxe`, `LxImage`, `rootfs.jffs2` | — | Early 5N release (`VXI2` tag) |
| [**`4.1.2`**](4.1.2/README.md) | `release.Drobo5N.4-1-2.tdf` (50.9 MiB) | `vxWorks`, `runesa.vxe`, `LxImage`, `rootfs.jffs2` | — | 4.x series |
| [**`4.2.1`**](4.2.1/README.md) | `release.Drobo5N.4-2-1.tdf` (51.1 MiB) | `vxWorks`, `runesa.vxe`, `LxImage`, `rootfs.jffs2` | `runesa_symbols.{txt,json}` (10,573 symbols) | **Primary RE Baseline & Live Test Unit Firmware (`4.2.1-8.123.114095`)** |
| [**`4.3.0`**](4.3.0/README.md) | `release.Drobo5N.4-3-0.tdf` (51.1 MiB) | `vxWorks`, `runesa.vxe`, `LxImage`, `rootfs.jffs2` | — | 4.3 series |
| [**`4.3.1`**](4.3.1/README.md) | `release.Drobo5N.4-3-1.tdf` (51.1 MiB) | `vxWorks`, `runesa.vxe`, `LxImage`, `rootfs.jffs2` | `runesa_symbols.{txt,json}` | Latest known Drobo 5N release |
| [**`pmu/`**](pmu/README.md) | `PMU_Full_v307a.{txt,srec}` | TI MSP430F1611 flash images | — | Official MSP430 PMU firmware for dead-PMU recovery |

## Related Documentation

- [**Drobo 5N Firmware Container Spec (`containers.md`)**](containers.md) — Exact 556-byte `TDIH` header layout, `kwbimage` U-Boot, `uImage`, and ARM32 ELF details.
- [**BeyondRAID RE Proof Ledger**](../../../docs/beyondraid/reverse-engineering-methodology.md) — ARM32 disassembly proofs built directly from `4.2.1/unpacked/runesa.vxe`.
