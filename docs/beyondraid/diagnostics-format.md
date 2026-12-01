# Drobo Diagnostics & Binary Log Formats

Verified specification of Drobo diagnostic archives (`*_d.zip`), v2 log decryption, and binary diagnostic headers/records, sourced directly from official Drobo Inc. Go source code archived in [`tools/decrypt-drobo-diags/`](../../tools/decrypt-drobo-diags/README.md).

---

## 1. Diagnostic Archive Taxonomy

Diagnostic bundles pulled via Drobo Dashboard are named `<SerialNumber>_<Date>_<Time>.zip` (decrypted output: `<...>_d.zip`).

### Dispatch Rules (`decryptzip.go`, case-insensitive filename prefix)
| Prefix | Processing Action |
|---|---|
| `VX*`, `LXDMESG*`, `DROBODIAG_*` | **Decrypt** using v2 cipher (`FlagDecrypt`) |
| `EVENTLOG*`, `DISKLOG*`, `FLASHLOG*` | **Binary Decode** to `.txt` (`FlagDecode`) |
| `PERFLOG*`, `ZONETABLE*` | **Binary Decode** to `.txt` **+ Copy** original `.bin` (`FlagDecode \| FlagCopy`) |

### Key Files Inside a Diagnostic Bundle (`UnderstandingDiags.md`)
- **VxWorks / BeyondRAID side:**
  - `vxLockedDiags.txt` — Locked snapshot of all 55 BeyondRAID `DiagnosticHandler` modules + kernel diags (`LOCKED DIAGS`, `EVENT LOG`, `DISK EVENT LOG`, `KERNEL DIAGS`).
  - `vxLiveLog.txt` — In-memory VxWorks console ring log.
  - `EventLog.txt` — DiskPack lifecycle event log (stored in Zone 0 at `0x3000`; travels with the DiskPack).
  - `FlashLog.txt` — Chassis flash event log (persists across DiskPacks).
  - `DiskLog.txt` — High-frequency drive health log (scrub, defrag, temperatures).
  - `UELog.bin` — User Event Log (stored in Zone 0 at `0xFE000`; displayed in Dashboard since fw 4.2.1).
  - `VxLxCLog.txt` — Crash & power-loss logs (`Vx Kernel Automated Memory Integrity Test`, `Assertion failed`, `LX CRASH LOG FILE START`).
  - `ZoneTable.bin` / `.txt` — Full live BeyondRAID Zone Table dump (see [`zone-table-spec.md`](zone-table-spec.md)).
  - `PerfLog.bin` / `.txt` — Circular performance counter history.
  - `RTPCore1.z` — Compressed core dump of `runesa.vxe`.
- **Linux / Host side:** `nasd.log`, `LxSystemInfo.txt`, `DAPPS_<app>_<ver>.txt`, `LxDmesgISCSI*`, host `TMDiags*.log`, `DDDiags*.log`, `SystemInfo.info`.

---

## 2. V2 Log Encryption / Decryption Algorithm (`decrypt.go`)

Encrypted text diagnostics (including internal SSD `Crashlogs/crashlog-*` files) begin with the 44-byte ASCII header:

```text
DataRobotics Encrypted Data File Format: v2\n
```

*(Files without this header are treated as plaintext.)*

### Cipher Specification
- **PRNG (`RAND32`):** Standard 32-bit LCG (unsigned 32-bit wrapping arithmetic):
  ```math
\text{seed}_{n+1} = (1664525 \cdot \text{seed}_n + 1013904223) \bmod 2^{32}
```
- **Initial Seed:** `v2Seed = 0x137B12A4`
- **Per-Byte Decryption:**
  ```python
  def lcg_next(seed: int) -> int:
      return (1664525 * seed + 1013904223) & 0xFFFFFFFF

  seed = 0x137B12A4
  out = bytearray()
  for cipher_byte in payload:
      seed = lcg_next(seed)
      xor_val = (seed >> 24) & 0xFF
      seed = lcg_next(seed)
      rot_val = ((seed >> 24) & 0xFF) % 8
      rotated = ((cipher_byte << rot_val) | (cipher_byte >> (8 - rot_val))) & 0xFF
      out.append(rotated ^ xor_val)
  ```
- **Corruption Resync:** Because plaintext logs are 7-bit ASCII, if `plain_byte & 0x80 != 0`, `decryptDroboDiags` advances a trial seed forward from `v2Seed` (up to `32726 * 10` steps) searching for 32 consecutive valid 7-bit ASCII bytes; unrecoverable bytes are replaced with `0x18` (`ERROR_INDICATOR`).

---

## 3. Common Binary Header (`BinaryHdr` — 112 Bytes, Big-Endian)

Defined in `binary/decodeData.go`. Always stored in **network byte order (Big-Endian)** regardless of target CPU:

| Offset | Size | Type | Field | Values |
|---:|---:|---|---|---|
| `0x00` | 4 B | `uint32` | `HeaderVersion` | Format header version |
| `0x04` | 4 B | `uint32` | `DiagBinaryType` | `0=FlashEventLog`, `1=DiskEventLog`, `2=CachedEventLog`, `3=ZoneTable`, `4=PerfLog` |
| `0x08` | 4 B | `uint32` | `DiagBinaryFormatVersion` | Payload schema version |
| `0x0C` | 4 B | `uint32` | `Platform` | `0=Drobo, 1=Drobie, 2=DroboPro, 3=Drobo3, 4=DroboNAS, 5=Gort, 6=Voltron, 7=B800i, 8=B800fs, 9=5D, 10=5N, 11=B810n, 12=B810i, 13=Bender, 14=Gerty` |
| `0x10` | 4 B | `uint32` | `Architecture` | `0=ARM`, `1=MIPS` |
| `0x14` | 4 B | `uint32` | `Endianness` | `0=LittleEndian`, `1=BigEndian` *(governs payload decoding)* |
| `0x18` | 32 B | `char[32]` | `FirmwareVersion` | NUL-terminated firmware version string |
| `0x38` | 4 B | `uint32` | `OS` | `0=VxWorks`, `1=Linux`, `2=Mac`, `3=Windows` |
| `0x3C` | 32 B | `char[32]` | `OSVersion` | NUL-terminated OS version string |
| `0x5C` | 4 B | `uint32` | `CreationTimestamp` | Unix epoch seconds |
| `0x60` | 8 B | `uint32[2]` | `Reserved1, Reserved2` | Reserved |
| `0x68` | 4 B | `uint32` | `ImageSize` | Payload length in bytes |

---

## 4. `EventLog` & `PerfLog` Binary Records

### `EventLog` (`binary/eventlog/eventlog.go`, `EVENT_LOG_VERSION = 0x0003`)
- **Header (`eventLogHdr`, 72 bytes):** `NumEntries uint32`, `UnsafeBootCount uint32` (drives boot-loop protection), `SoftwareVersion char[60]`, `PackVer uint32` (`ESA_LAYOUT_VERSION`: stream = `PackVer >> 16`, version = `PackVer & 0xFFFF`).
- **Records (`eventLogRecord`, 128 bytes each, capacity = `8,000` entries = `1,024,000` bytes):**
  - `Timestamp uint32`
  - `MessageID uint32` (top 8 bits = severity, next 8 bits = category, low 16 bits = template ID)
  - `EventText char[120]`

### `PerfLog` (`binary/perfLog/perfLog.go`, `NUM_LOG_ENTRIES = 900`)
- Header differs between ARM (`FastTicksVal u32, TimeTns u32, TimeTs u32`) and MIPS (`FastTicksVal u64, TimeTs u32, TimeTns u32`).
- Each `PerfLogEntry` stores `Name[128]`, `Desc[128]`, `LogEntrySize u32`, `LogBytes u32`, and a 900-element `uint64` circular buffer indexed from `NextLogIndex % 900`.
