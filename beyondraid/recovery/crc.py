"""CRC-32 variants used by BeyondRAID on-disk metadata (verified from runesa.vxe)."""

import zlib


def crc32_zero(data: bytes | bytearray | memoryview) -> int:
    """IEEE 802.3 CRC-32 with init=0x00000000 and xorout=0x00000000.

    Matches `GetCRC` (0x00250520) in Drobo 5N `runesa.vxe`, used by:
      - DIS Section A (LBA 0, 0x00..0x60 -> CRC at 0x60)
      - DIS per-disk block (LBA 0, 0x134..0x150 -> CRC at 0x150)
      - DIS expunge block (LBA 0, 0x154..0x15C -> CRC at 0x15C)
      - RMMD sector (LBA 1152 / backup, 512 B with [0x70:0x74] zeroed -> BE CRC at 0x70)
      - ZoneTabl ZIS header (56 B with [0x08:0x0C] zeroed -> LE CRC at 0x08)
      - CATLooku header (header_size B with [0x118:0x11C] zeroed -> LE CRC at 0x118)
      - Legacy Zone0InfoTable (InfoTabl) fallback CRC
    """
    return (zlib.crc32(data, 0xFFFFFFFF) ^ 0xFFFFFFFF) & 0xFFFFFFFF


def crc32_ieee(data: bytes | bytearray | memoryview) -> int:
    """Standard IEEE 802.3 CRC-32 with init=0xFFFFFFFF and xorout=0xFFFFFFFF.

    Matches `GetGPTCRC` (0x002505b8) and `getCRC32` (0x00250604) in `runesa.vxe`, used by:
      - DIS Section B pack-wide metadata (0x68..0x68+size-4 -> CRC at 0x64)
      - Zone0InfoTable (InfoTabl) primary CRC (1224 B with [0x0C:0x10] zeroed -> CRC at 0x0C)
      - Standard GPT partition table headers and entries
    """
    return zlib.crc32(data) & 0xFFFFFFFF
