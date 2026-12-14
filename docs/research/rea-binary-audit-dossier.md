# REA Cross-Project Binary, Package & Firmware Audit Dossier

> **Method:** Structural static inspection across all major shipped Drobo & OpenDroboProject binary families using REA (`v7.1.0`) target-free analyzers (`inspect_apk_signature`, `inspect_artifact`, `inspect_pe_certificates`, `inspect_pe_imports`, `inspect_pe_load_config`, `inspect_pe_resources`, `inspect_pe_overlay`, `inspect_binary_hardening`, `inspect_native_exports`, `inspect_kernel_build_config`, `inspect_kernel_module`, `inspect_firmware_architecture_candidates`, `inspect_byte_entropy`, `inspect_dwarf_units`, `inspect_elf_dependencies`, `inspect_elf_notes`, `inspect_go_binary`, and `audit_release_exposure`). No target binary was executed.

---

## 1. DroboShare (`v1.1.2`) Kernel, `ufsd.ko`, and `sledd` DWARF Audit

### 1.1 Exact Kernel Build & Embedded `CONFIG_IKCONFIG` (`vmlinux.bin`)
Inspected via `inspect_kernel_build_config` (SHA-256 `b620697402dd11c1f44ae607a4786acf109d83a50e867e753956d9ed3318ed9c`, `3,538,736 B`):
- **Exact Kernel Banner:**
  `Linux version 2.6.12.6-arm1 (apache@asimov.trusteddata.com) (gcc version 3.4.4 (release) (CodeSourcery ARM 2005q3-2)) #1 Thu Oct 30 14:56:04 PDT 2008`
- **Embedded `IKCFG_ST` Gzip Config:** `732` options (`0x41B40..0x4342F`, SHA-256 `f30af1ee25d31cff8da601ab4a112beb1fe0348e632320f750b0b111b3028ed8`):
  - `CONFIG_LBD=y` — **Large Block Devices (> 2 TiB) enabled** (supports Drobo 5D 64 TiB LUNs!).
  - `CONFIG_EFI_PARTITION=y` — **GPT partition tables enabled**.
  - `CONFIG_HFSPLUS_FS=y` — **HFS+ built-in**.
  - `CONFIG_IKCONFIG=y` & `CONFIG_IKCONFIG_PROC=y` — `/proc/config.gz` exposed live on device.
  - `CONFIG_MODULES=y`, `CONFIG_MODULE_UNLOAD=y`, `CONFIG_MODVERSIONS=not_set`.
  - `CONFIG_ARCH_MV88fxx81=y` — Marvell Orion `88F5182` target.
  - `CONFIG_FUSE_FS` — **Absent** (Linux `2.6.12` predates mainline FUSE merge in `2.6.14`).

### 1.2 Paragon `ufsd.ko` Kernel Module (`inspect_kernel_module`)
- **SHA-256:** `2154f52b82c9407be0c70e3b555b2d2a9c7b96539f74321196961777aa3ebe55` (`506,579 B`, ARM32 relocatable ELF).
- **`.modinfo` Declarations:**
  - `license = "Commertial product"` *(verbatim typo in Paragon's shipped binary)*
  - `author = "Andrey Shedel & Alexander Mamaev"`
  - `description = "Paragon ufsd driver"`
  - `vermagic = "2.6.12.6-arm1 ARMv5 gcc-3.4"`
  - `depends = ""`
  - `__versions = absent`, module signature trailer `= absent`.

### 1.3 `sledd` DWARF Compile-Unit Provenance (`inspect_dwarf_units`)
- `7` DWARF v2 compile units survive inside `sledd` (`0xB0B20..0xB1368`), proving Data Robotics built DroboShare userspace inside Scratchbox under developer **`slava`**:
  - `/scratchbox/users/slava/home/slava/crosstool/build/arm-none-linux-gnueabi/gcc-2005q3-glibc-2.3.5/` (`GNU AS 2.16.91`, `glibc-2.3.5`).

---

## 2. Official Windows Drobo Dashboard (`v3.5.0` & `v1.8.4`) PE & Security Audit

### 2.1 Binary Hardening, Authenticode Certificates & Internal Codename (`Alcatraz`)

| Binary | Size | Hardening (`ASLR` / `DEP` / `CFG` / `LoadConfig`) | Authenticode Signer & Validity | Embedded CodeView PDB Path (`audit_release_exposure`) |
|---|---:|---|---|---|
| **`DDService.exe`** | `3.20 MiB` | `ASLR=on`, `DEP=on`, `CFG=off`, `LoadConfig=absent` (no SafeSEH) | `Drobo Inc` (DigiCert SHA2, **expired `2020-05-07`**; SHA-1 Symantec G4 timestamp) | `C:\DDBuild_ToT\Alcatraz\TransportManager\DDService\Release\DDService.pdb` |
| **`Drobo Dashboard.exe`** | `8.36 MiB` | `ASLR=on`, `DEP=on`, `CFG=off`, `GuardFlags=unknown` | Same `Drobo Inc` cert (`2019-05-03` → `2020-05-07`) | `C:\DDBuild_ToT\Alcatraz\Host\Dashboard\Release\Drobo Dashboard.pdb` |
| **`DDAssist.exe`** | `827 KiB` | `ASLR=on`, `DEP=on`, `CFG=off`, `GuardFlags=unknown` | Same `Drobo Inc` cert (`2019-05-03` → `2020-05-07`) | `C:\DDBuild_ToT\Alcatraz\Host\DDAssist\Win\Release\DDAssist.pdb` |
| **`ipworksssl8.dll`** | `964 KiB` | **`ASLR=OFF`**, **`DEP=OFF`**, **`CFG=OFF`**, fixed base `0x27700000` | Signed third-party nsoftware DLL (`230` exports; PE timestamp **`2009-04-22 UTC`**!) | None (`IMAGE_DIRECTORY_ENTRY_DEBUG = 0`) |
| **`Drobo-Dashboard-1.8.4.exe`** | `17.91 MiB` | Legacy installer (`16.77 MiB` `NB10` overlay, entropy `7.6763`) | **UNSIGNED** (`security_directory = absent`) | — |
| **`Drobo-Dashboard-3.5.0.exe`** | `16.62 MiB` | Modern installer | `Drobo Inc` DigiCert SHA2 (`2019-05-03` → `2020-05-07`) | — |

> [!NOTE]
> **Key Security Finding (`ipworksssl8.dll`):** Official Drobo Dashboard `3.5.0` (`2019–2020`) still loads a **2009-era SSL DLL (`ipworksssl8.dll`, export timestamp `1240384708` = `2009-04-22`) compiled without ASLR or DEP** straight into the privileged `LocalSystem` Windows service `DDService.exe`! This further motivates retiring official Drobo Dashboard in favor of the zero-privilege OpenDrobo Web Dashboard.

### 2.2 PE Import & Resource Profiles
- **`DDService.exe`** (`imphash = b4d1450d355c286192aa96a1dc2bc2cd`, `17` DLLs, `412` imports): `WS2_32.dll` (`28`), `WININET.dll` (`22` — HTTP update/telemetry calls), `SETUPAPI.dll` (`7` — USB/SCSI DAS enumeration), `ipworksssl8.dll` (`5` — SMTP/SSL), `MPR.dll` (`3` — SMB share mapping).
- **`Drobo Dashboard.exe`** (`imphash = 1c431dca25cfeaecaaba452c726d8ffc`, `22` DLLs, `722` imports; `121` PE resources): embeds **`47` `XAML` layouts + `13` `XML` resources** and imports **`OPENGL32.dll` (`58` functions)** + `WININET.dll` (`22`) + `gdiplus.dll` (`19`).
- **`DDAssist.exe`** (`imphash = 7280de2a9a74be08dd9ae26fc9f65ee7`, `14` DLLs, `396` imports): system tray helper importing `WS2_32.dll` (`18`), `WSOCK32.dll` (`2`), `gdiplus.dll` (`24`).

---

## 3. Android Companion App (`DroboPix.1.0.8.apk`) Audit

Inspected via `inspect_apk_signature` + `inspect_artifact` + `inspect_analysis_view` (SHA-256 `6a29e3ff0a2ba3b9018da2478a9afda922ccfc9d349e33fd6a3088dee47aabee`, `14,290,550 B`):
- **Signing Posture (`v1_only = true`):** Signed **only** with legacy JAR v1 (`META-INF/CERT.SF` + `CERT.RSA`) — **no v2, v3, or v3.1 APK Signature Scheme** (blocks sideloading on Android 11+ targeting modern SDKs without re-signing).
- **Certificate:** Self-signed `CN=Drobo`, serial `52B49559`, RSA, valid `2017-01-17` → `2042-01-11`, SHA-256 `e4acf286990db88990acfa6237058e2dddeae6ef2d0ce6a594e38a44fe59bb10`.
- **Internal Structure (`1,803` ZIP entries, `1,685` unique nodes, `0` integrity contradictions):**
  - Multi-DEX Java payload: `classes.dex` (`8.43 MiB`) + `classes2.dex` (`5.12 MiB`).
  - Embedded **Realm mobile database JNI** across 5 ABIs: `librealm-jni.so` for `arm64-v8a` (`2.84 MiB`), `armeabi-v7a` (`1.81 MiB`), `x86` (`3.29 MiB`), `x86_64` (`3.22 MiB`), and `mips` (`3.65 MiB`).
  - *(Deep Java decompilation of `classes.dex`/`classes2.dex` requires configuring `REA_JADX_MCP_JAR` with `jadx-headless-mcp`.)*

---

## 4. Armada XP Firmware (`5N 4.2.1` & `5D 4.2.3`) Bootloader, Kernel, ELF & Entropy Audit

| Artifact | REA Tool | Key Verified Findings |
|---|---|---|
| **`5N 4.2.1 LxImage`** (`3.20 MiB`) | `inspect_firmware_architecture_candidates` | CRC-verified U-Boot `uImage`: `ih_arch=2 (arm)`, `load=0x20008000`, `entry=0x20008000`, `ih_comp=none`, `image_name="Linux-3.2.96-3"`, payload `3,199,568 B`. |
| **`5N UBSW.bin`** (`801 KiB`) & **`5D UBBB.bin`** (`800 KiB`) | `inspect_firmware_architecture_candidates` | Both strongly rank `arm-a32-le` (`3,770` vs `3,768` ARM32 prologue/epilogue hits; `4.82 hits/KiB`), confirming near-identical Marvell Armada XP U-Boot builds. |
| **`5N 4.2.1 vxWorks`** (`7.70 MiB`) | `inspect_byte_entropy` | File entropy `5.779` bits/byte (unencrypted); contains a `1.00 MiB` (`1,048,576 B`) low-entropy slab at `0x3B5000..0x4B5000`. |
| **`5D 4.2.3 vxWorks`** (`20.19 MiB`) | `inspect_byte_entropy` | File entropy `6.230` bits/byte (unencrypted); contains a `1.00 MiB` (`1,044,480 B`) low-entropy slab at `0xF49000..0x1048000` and a single `4 KiB` high-entropy block at `0x99A000`. |
| **`5N 4.2.1 runesa.vxe`** (`11.24 MiB`) | `inspect_binary_hardening` | ARM32 `ET_EXEC`, `PIE=off`, `RELRO=off`, `stripped=false` (`SHT_SYMTAB` intact!). |
| **`5N 4.2.1 nasd`** (`1.53 MiB`) | `inspect_binary_hardening` + `inspect_elf_dependencies` | ARM32 `ET_EXEC`, `PIE=off`, `NX=on`, `RELRO=off`, `stripped=true`, interpreter `/lib/ld-linux.so.3`, `DT_RPATH=/lib/system`, `11` `DT_NEEDED` shared libraries, `438` dynamic imports. |

---

## 5. OpenDroboProject Tooling Self-Audit (`decryptDiags.exe`)

- **`inspect_go_binary`:** Go `1.20.6`, `GOOS=windows`, `GOARCH=386`, `GO386=sse2`, `CGO_ENABLED=0`, `-ldflags="-s -w"`, commit `ea20bf0227add726666687db6e7261be51c503f2` (`2023-07-26`), dependencies `go-querystring v1.1.0`, `go-jira`, `webbrowser v1.2.0`.
- **`audit_release_exposure`:** **`0` exposed findings** (`no_exposure_observed_in_assessed_checks: true` — no PDB path, no leaked Go build paths, no companion debug files).

---

## See Also
- [Ghidra 12.2 Full C Decompilation Dossier](ghidra-decompilation-dossier.md)
- [DroboShare Static Reverse-Engineering Dossier](../../devices/droboshare/reverse-engineering.md)
- [Stock Firmware Telemetry & Network Analysis](../stock-firmware-analysis/README.md)
- [All 52 DroboApps & Companion Apps Audit](../stock-firmware-analysis/drobo-companion-apps-and-drobolock.md)
