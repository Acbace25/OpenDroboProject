# Shared Recovery, Imaging & Reverse-Engineering Tools (`tools/`)

Zero-dependency Python 3 utilities (plus official Go diagnostic decryptor source) shared across Drobo device models and firmware releases.

| Tool | Purpose | Example Usage |
|---|---|---|
| [`dump_drobo_disks.py`](./dump_drobo_disks.py) | **Read-only parallel Windows raw disk dumper** (works for 2-, 3-, 4-, 5-, and 8-bay arrays + cache SSD; auto-detects BeyondRAID LBA 0 `DIS` headers and protects your OS drive!) | `python tools/dump_drobo_disks.py --list`<br>`python tools/dump_drobo_disks.py --auto --dest D:\DroboDump` |
| [`tdf_unpack.py`](./tdf_unpack.py) | Inspect, IEEE CRC-32 verify, and unpack Drobo `.tdf` (`TDIH` 556-byte header) firmware containers (supports 5N `VXI2`/`RTPI`/`LXKI`/`LXFS`/`UBSW` and 5D/Mini `VXIM`/`UBBB`/`UBWH`) | `python tools/tdf_unpack.py info devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf`<br>`python tools/tdf_unpack.py unpack <file.tdf> --out <dir>` |
| [`tdf_pack.py`](./tdf_pack.py) | **Verify, repack, or patch Drobo `.tdf` images** with exact `flashCheckSignature` (`imageKey = 0x18812005`) + IEEE CRC-32s (**byte-identical round-trip proven** on official 5N `3.1.1`–`4.3.1` and 5D `4.1.3` & `4.2.3`; blocks `UBSW`/`UBBB`/`UBWH` U-Boot patches unless `--allow-uboot` is passed; tests in [`test_tdf_pack.py`](./test_tdf_pack.py)) | `python tools/tdf_pack.py verify devices/drobo-5d/firmware/4.2.3/release.Drobo5D.4-2-3.tdf`<br>`python tools/tdf_pack.py patch --base <orig.tdf> --replace LXFS=custom.jffs2 --out custom.tdf` |
| [`dump_elf_symbols.py`](./dump_elf_symbols.py) | Extract section tables & named C++ symbols from unstripped ARM32 ELFs (`runesa.vxe`, `vxWorks`) | `python tools/dump_elf_symbols.py devices/drobo-5n/firmware/4.2.1/unpacked/runesa.vxe --export-json syms.json` |
| [`disasm_arm32.py`](./disasm_arm32.py) | Zero-dependency ARM32 (A32) function disassembler with symbol & string-literal annotations | `python tools/disasm_arm32.py --elf devices/drobo-5n/firmware/4.2.1/unpacked/runesa.vxe --symbols devices/drobo-5n/firmware/4.2.1/runesa_symbols.json --symbol _ZNK8CATEntry4DumpERSo` |
| [`decrypt-drobo-diags/`](./decrypt-drobo-diags/README.md) | Official Drobo Inc. Go diagnostic bundle & v2 crashlog decryptor (`ZoneTable`, `EventLog`, `PerfLog`, `vxLockedDiags`), originally maintained at [jasonobroin/decryptDroboDiags](https://github.com/jasonobroin/decryptDroboDiags) | See [`decrypt-drobo-diags/README.md`](./decrypt-drobo-diags/README.md) |

*(For hardware-free BeyondRAID data recovery from `.img` clones, see [`beyondraid/recovery/`](../beyondraid/recovery/) and [`docs/guides/data-recovery.md`](../docs/guides/data-recovery.md).)*
