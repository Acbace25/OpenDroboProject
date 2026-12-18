#!/usr/bin/env python3
"""OpenDrobo Clean-Room Legacy BeyondRAID Disk-Pack Synthesizer (4 / 5 / 8 / 12 Bays).

Synthesizes spec-compliant Legacy BeyondRAID multi-disk image sets (`DIS` + `RMMD` +
3-copy `ZoneTabl` + `InfoTabl` + `CATLooku` + `CAT` + `HStripe` / `MStripe` / `Mirrored3`
/ `DRStripe` Row-Diagonal Parity) matching the exact on-disk structures & CRCs verified
from Ghidra 12.2 C decompilation of `runesa.vxe`:
  - `RegionManager::WriteRMMD` (`0x001ab178`)
  - `ZoneTable::WriteZoneTable` (`0x0053ffdc`, 3 replicas, `0x1C8`-byte entry stride)
  - `CATLookupTable::WriteCATZoneHeaderData` (`0x003b2d68`, LE CRC @ `+0x118`)
  - `XOR2DWindow` (`0x0021fc74`, Row-Diagonal Parity for `DRStripe4` / `DRStripe6` / `DRStripe8` / `DRStripe10`)

Enables end-to-end offline testing of `beyondraid.recovery.BeyondRaidPack` AND
`VirtualDroboServer(legacy_pack=...)` across 4-bay (`Mini`/`Gen3`), 5-bay (`5N`/`5D`),
8-bay (`B800fs`/`8D`/`B810n`/`B810i`), and 12-bay (`B1200i`) geometries — including
`HStripe7`, `HStripe9`, `MStripe8`, `DRStripe6`, `DRStripe8`, and `DRStripe10` 2-disk
simultaneous failure recovery — before physical drives are even available!

Zero external dependencies (Python 3 stdlib only). License: GNU GPL-3.0.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path
from typing import Any

_THIS_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _THIS_DIR.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from beyondraid.recovery import BeyondRaidPack, RedundancyType, crc32_ieee, crc32_zero  # noqa: E402
from beyondraid.recovery.models import (  # noqa: E402
    CLT_MAGIC,
    CLUSTER_BYTES,
    DIS_EXPUNGE_MAGIC,
    DIS_MAGIC,
    DIS_SENTINEL,
    RMMD_MAGIC,
    SECTOR_BYTES,
    Z0IT_MAGIC,
    ZIS_MAGIC,
    ZONE_ENTRY_SIZE,
)

# Verified RDP primes (p > data_width) matching `beyondraid/recovery/raid.py` & `DataWindow::buildXOR2DWindows`
_RDP_PRIME: dict[RedundancyType, int] = {
    RedundancyType.DRSTRIPE4: 3,   # 2D + P + Q -> p=3, rows=2
    RedundancyType.DRSTRIPE5: 5,   # 3D + P + Q -> p=5, rows=4
    RedundancyType.DRSTRIPE6: 5,   # 4D + P + Q -> p=5, rows=4
    RedundancyType.DRSTRIPE8: 7,   # 6D + P + Q -> p=7, rows=6
    RedundancyType.DRSTRIPE10: 11, # 8D + P + Q -> p=11, rows=10
}


def _xor_bytes(blocks: list[bytes]) -> bytes:
    if not blocks:
        return b""
    out = bytearray(blocks[0])
    for blk in blocks[1:]:
        for i, b in enumerate(blk):
            out[i] ^= b
    return bytes(out)


def encode_drstripe_rdp(
    data_payload: bytes,
    redundancy: RedundancyType,
    block_size: int | None = None,
) -> tuple[list[list[bytes]], int]:
    """Encode a payload into a single Row-Diagonal Parity (RDP) super-stripe matching `XOR2DWindow` (`0x21fc74`).

    Exact Corbett et al. / BeyondRAID RDP equation (with leading `pad` virtual zero columns):
      - `grid[r][0..pad-1] = 0`
      - `grid[r][pad + k]  = data[r][k]` for `k in 0..dw-1`
      - `grid[r][m]        = P[r] = XOR(data[r][0..dw-1])`
      - `Q[d]              = XOR_{r=0..m-1} grid[r][(r + d) % p]` for `d in 0..m-1`
    """
    dw = redundancy.data_width
    p = redundancy.rdp_prime
    m = redundancy.rdp_rows
    pad = redundancy.rdp_zero_pad_cols
    bs = block_size if block_size is not None else redundancy.default_block_size
    need = m * dw * bs
    padded = data_payload[:need].ljust(need, b"\x00")
    zero_blk = b"\x00" * bs

    # Full padded grid: m rows x p columns (col 0..pad-1 = 0, pad..m-1 = data, m = P)
    grid: list[list[bytes]] = []
    pos = 0
    for _r in range(m):
        row_data: list[bytes] = []
        for _k in range(dw):
            row_data.append(padded[pos : pos + bs])
            pos += bs
        p_blk = _xor_bytes(row_data)
        grid.append([zero_blk] * pad + row_data + [p_blk])

    q_col: list[bytes] = []
    for d in range(m):
        q_col.append(_xor_bytes([grid[r][(r + d) % p] for r in range(m)]))

    col_blocks: list[list[bytes]] = []
    for k in range(dw):
        col_blocks.append([grid[r][pad + k] for r in range(m)])
    col_blocks.append([grid[r][m] for r in range(m)])  # P column
    col_blocks.append(q_col)                           # Q column
    return col_blocks, bs


def _make_dis(
    *,
    pack_id: int,
    ld: int,
    zm_replicas: list[tuple[int, int]],
    primary_rmmd_lba: int,
    model: str,
    pack_uuid: bytes,
    layout_major: int = 2,
    layout_minor: int = 19,
    slot_count: int = 5,
) -> bytes:
    buf = bytearray(SECTOR_BYTES)
    struct.pack_into("<II", buf, 0x000, DIS_MAGIC, 16)
    struct.pack_into("<I", buf, 0x00C, pack_id)
    struct.pack_into("<II", buf, 0x044, ld, 1 << ld)
    struct.pack_into("<I", buf, 0x05C, DIS_SENTINEL)
    struct.pack_into("<I", buf, 0x060, crc32_zero(buf[0x000:0x060]))

    struct.pack_into("<I", buf, 0x068, 100)
    struct.pack_into("<II", buf, 0x06C, DIS_MAGIC, layout_minor)
    struct.pack_into("<HH", buf, 0x074, layout_minor, layout_major)
    struct.pack_into("<I", buf, 0x078, pack_id)
    buf[0x07C:0x084] = pack_uuid[:8].ljust(8, b"\x00")
    struct.pack_into("<II", buf, 0x084, slot_count, 0x0F)
    m_bytes = model.encode("ascii", "replace")[:15]
    buf[0x090 : 0x090 + len(m_bytes)] = m_bytes
    for i, (zld, zrn) in enumerate(zm_replicas[:3]):
        struct.pack_into("<HHI", buf, 0x0B0 + i * 8, zld, 0, zrn)
    struct.pack_into("<I", buf, 0x064, crc32_ieee(buf[0x068 : 0x068 + 96]))

    struct.pack_into("<H", buf, 0x134, ld)
    struct.pack_into("<6I", buf, 0x138, 1 << ld, 0, 42, primary_rmmd_lba, 0, DIS_SENTINEL)
    struct.pack_into("<I", buf, 0x150, crc32_zero(buf[0x134:0x150]))

    struct.pack_into("<II", buf, 0x154, DIS_EXPUNGE_MAGIC, 0)
    struct.pack_into("<I", buf, 0x15C, crc32_zero(buf[0x154:0x15C]))
    buf[0x160 : 0x160 + 12] = b"NOT EXPUNGED"
    return bytes(buf)


def _make_rmmd(*, sectors_per_region: int, padding_sectors: int, zm_region_num: int) -> bytes:
    buf = bytearray(SECTOR_BYTES)
    buf[0:4] = RMMD_MAGIC
    struct.pack_into(">IIIQQ", buf, 0x04, 8, 12, sectors_per_region, 1, 0x600)
    struct.pack_into(">I", buf, 0x74, 3)
    buf[0x78] = padding_sectors
    struct.pack_into(">I", buf, 0x84, zm_region_num)
    struct.pack_into(">I", buf, 0x70, crc32_zero(buf))
    return bytes(buf)


def _encode_zone_entry(
    zone_num: int,
    redundancy: RedundancyType,
    lds: list[int],
    rns: list[int],
    flags: int = 1,
    block_size: int | None = None,
) -> bytes:
    bs = block_size if block_size is not None else redundancy.default_block_size
    buf = bytearray(ZONE_ENTRY_SIZE)
    struct.pack_into("<II", buf, 0, zone_num, int(redundancy))
    lds_pad = (lds + [0xFFFF] * 72)[:72]
    rns_pad = (rns + [0] * 72)[:72]
    struct.pack_into("<72H", buf, 0x08, *lds_pad)
    struct.pack_into("<72I", buf, 0x98, *rns_pad)
    struct.pack_into("<4I", buf, 0x1B8, flags, 0, 0, bs)
    return bytes(buf)


def _encode_cat_entry(zone_num: int, cluster: int, hash_key: int = 0x0101, ts: int = 1) -> bytes:
    b0 = zone_num & 0xFF
    b1 = ((zone_num >> 8) & 0x3F) | ((cluster & 0x03) << 6)
    b2 = (cluster >> 2) & 0xFF
    b3 = (cluster >> 10) & 0xFF
    b4 = (hash_key & 0x07) | (((zone_num >> 14) & 0x0F) << 3)
    b5 = (hash_key >> 8) & 0xFF
    b6 = ts & 0xFF
    return bytes([b0, b1, b2, b3, b4, b5, b6])


def _det_bytes(tag: str, n: int) -> bytes:
    out = bytearray()
    i = 0
    while len(out) < n:
        out.extend(hashlib.sha256(f"{tag}:{i}".encode("ascii")).digest())
        i += 1
    return bytes(out[:n])


MODEL_SYNTH_PROFILES: dict[str, dict[str, Any]] = {
    "mini": {
        "model": "DroboMini", "bays": 4, "layout": (2, 18),
        "hstripe": RedundancyType.HSTRIPE3, "drstripe": RedundancyType.DRSTRIPE4,
    },
    "5n": {
        "model": "Drobo5N", "bays": 5, "layout": (2, 19),
        "hstripe": RedundancyType.HSTRIPE5, "drstripe": RedundancyType.DRSTRIPE5,
    },
    "5d": {
        "model": "Drobo5D", "bays": 5, "layout": (2, 18),
        "hstripe": RedundancyType.HSTRIPE5, "drstripe": RedundancyType.DRSTRIPE5,
    },
    "b800fs": {
        "model": "DroboB800fs", "bays": 8, "layout": (2, 16),
        "hstripe": RedundancyType.HSTRIPE7, "drstripe": RedundancyType.DRSTRIPE8,
    },
    "8d": {
        "model": "Drobo8D", "bays": 8, "layout": (2, 18),
        "hstripe": RedundancyType.HSTRIPE7, "drstripe": RedundancyType.DRSTRIPE8,
    },
    "b810n": {
        "model": "DroboB810n", "bays": 8, "layout": (2, 19),
        "hstripe": RedundancyType.HSTRIPE7, "drstripe": RedundancyType.DRSTRIPE8,
    },
    "b1200i": {
        "model": "DroboB1200i", "bays": 12, "layout": (2, 16),
        "hstripe": RedundancyType.HSTRIPE9, "drstripe": RedundancyType.DRSTRIPE10,
    },
}


def synthesize_legacy_pack(
    out_dir: Path,
    *,
    profile_key: str = "b800fs",
) -> dict[str, Any]:
    """Synthesize a complete multi-disk Legacy BeyondRAID pack and return paths + expected payloads."""
    prof = MODEL_SYNTH_PROFILES[profile_key]
    num_disks = int(prof["bays"])
    model_str = str(prof["model"])
    lay_maj, lay_min = prof["layout"]
    h_type: RedundancyType = prof["hstripe"]
    dr_type: RedundancyType = prof["drstripe"]

    out_dir.mkdir(parents=True, exist_ok=True)

    # Compact region geometry that still holds a full DRStripe10 super-stripe (10 rows * 16 KiB = 160 KiB/region!)
    sec_per_reg = 384   # 192 KiB per region
    pad_sec = 0
    stride = sec_per_reg + pad_sec
    rmmd_lba = 10
    pack_id = int.from_bytes(hashlib.sha256(model_str.encode()).digest()[:4], "little")
    pack_uuid = hashlib.sha256(f"uuid:{model_str}".encode()).digest()[:8]
    zone_bytes = 24 * sec_per_reg * SECTOR_BYTES

    # Allocate disk buffers (regions 0..92 -> 0-based region offsets matching BeyondRaidPack!)
    max_reg = 92
    disk_size = max_reg * stride * SECTOR_BYTES
    bufs = {ld: bytearray(disk_size) for ld in range(num_disks)}

    def write_reg(ld: int, rn: int, off: int, data: bytes) -> None:
        base = (rn * stride) * SECTOR_BYTES + off
        bufs[ld][base : base + len(data)] = data

    zm_replicas = [(0, 1), (1, 1), (2, 1)]
    rmmd_raw = _make_rmmd(sectors_per_region=sec_per_reg, padding_sectors=pad_sec, zm_region_num=1)
    for ld in range(num_disks):
        dis_raw = _make_dis(
            pack_id=pack_id, ld=ld, zm_replicas=zm_replicas, primary_rmmd_lba=rmmd_lba,
            model=model_str, pack_uuid=pack_uuid, layout_major=lay_maj, layout_minor=lay_min,
            slot_count=num_disks,
        )
        bufs[ld][0:SECTOR_BYTES] = dis_raw
        bufs[ld][rmmd_lba * SECTOR_BYTES : (rmmd_lba + 1) * SECTOR_BYTES] = rmmd_raw

    # Build Zone Table entries:
    #   Zone 0: InfoTabl + CATLooku (MIRRORED3 on LD 0,1,2, regions 2..25)
    #   Zone 1: CAT Zone 0 (MIRRORED on LD 1,2, regions 26..49)
    #   Zone 2: HStripe* (e.g., HStripe7 on B800fs / HStripe9 on B1200i!) at region 50+
    #   Zone 3: DRStripe* (e.g., DRStripe8 on B800fs / DRStripe10 on B1200i!) at region 65+
    zt_entries: list[bytes] = []

    # Zone 0 (MIRRORED3: 72 slots -> 24 per replica)
    z0_lds = [0] * 24 + [1] * 24 + [2] * 24
    z0_rns = list(range(2, 26)) * 3
    zt_entries.append(_encode_zone_entry(0, RedundancyType.MIRRORED3, z0_lds, z0_rns))

    # Zone 1 (MIRRORED: 48 slots -> 24 per replica)
    z1_lds = [1] * 24 + [2] * 24
    z1_rns = list(range(26, 50)) * 2
    zt_entries.append(_encode_zone_entry(1, RedundancyType.MIRRORED, z1_lds, z1_rns))

    # Zone 2 (HStripe*: stripe_width columns, regs_per_col each)
    h_sw = h_type.stripe_width
    h_dw = h_type.data_width
    h_rpc = h_type.regs_per_col
    h_lds: list[int] = []
    h_rns: list[int] = []
    for col in range(h_sw):
        h_lds.extend([col] * h_rpc)
        h_rns.extend(range(50, 50 + h_rpc))
    zt_entries.append(_encode_zone_entry(2, h_type, h_lds, h_rns, block_size=h_type.default_block_size))

    # Zone 3 (DRStripe*: stripe_width columns, regs_per_col each)
    dr_sw = dr_type.stripe_width
    dr_dw = dr_type.data_width
    dr_rpc = dr_type.regs_per_col
    dr_lds: list[int] = []
    dr_rns: list[int] = []
    for col in range(dr_sw):
        dr_lds.extend([col] * dr_rpc)
        dr_rns.extend(range(65, 65 + dr_rpc))
    zt_entries.append(_encode_zone_entry(3, dr_type, dr_lds, dr_rns, block_size=dr_type.default_block_size))

    # Write 3-copy ZoneTabl (`ZoneTable::WriteZoneTable @ 0x0053ffdc`)
    zis = bytearray(0x4000)
    zis[0:8] = ZIS_MAGIC
    struct.pack_into("<IIII", zis, 8, 0, 56, 9, 77)
    struct.pack_into("<3H", zis, 0x1A, 0, 1, 2)
    struct.pack_into("<3I", zis, 0x20, 1, 1, 1)
    struct.pack_into("<III", zis, 0x2C, 0x1000, len(zt_entries), zone_bytes)
    struct.pack_into("<I", zis, 8, crc32_zero(zis[:56]))
    for idx, ze in enumerate(zt_entries):
        zis[0x1000 + idx * ZONE_ENTRY_SIZE : 0x1000 + (idx + 1) * ZONE_ENTRY_SIZE] = ze
    for ld in (0, 1, 2):
        write_reg(ld, 1, 0, bytes(zis))

    # Write Zone 0: InfoTabl (Z0IT) + CATLooku (CLT, CRC @ +0x118 per `WriteCATZoneHeaderData @ 0x3b2d68`)
    z0 = bytearray(0x4000)
    z0[0:8] = Z0IT_MAGIC
    z0it_sz = 1224
    struct.pack_into("<IIII", z0, 8, z0it_sz, 0, 5, 50)
    struct.pack_into("<III", z0, 24, 0x2000, 0x1000, 6)
    z0[36:44] = b"CATLooku"
    for idx in range(1, 50):
        struct.pack_into("<I", z0, 24 + idx * 24 + 8, 0xFFFFFFFF)
    struct.pack_into("<I", z0, 12, crc32_ieee(z0[:z0it_sz]))

    clt = bytearray(0x400)
    clt[0:8] = CLT_MAGIC
    struct.pack_into("<HHI", clt, 8, 0x17E, 6, 16)
    struct.pack_into("<4I", clt, 0x10, 1, 0, 0, 0xFFFFFFFF)
    struct.pack_into("<I", clt, 0x114, 16)
    struct.pack_into("<I", clt, 0x11C, 0x1F)
    struct.pack_into("<H", clt, 0x15C, 1000)
    struct.pack_into("<I", clt, 0x118, crc32_zero(clt[:0x17E]))
    struct.pack_into("<I", clt, 0x200, 1)
    z0[0x2000 : 0x2400] = clt
    for ld in (0, 1, 2):
        write_reg(ld, 2, 0, bytes(z0))

    # Populate Zone 2 (HStripe*: 1 full stripe = h_dw * h_bs bytes)
    h_bs = h_type.default_block_size
    h_payload = _det_bytes(f"hstripe:{profile_key}", h_dw * h_bs)
    h_cols = [h_payload[c * h_bs : (c + 1) * h_bs] for c in range(h_dw)]
    h_parity = _xor_bytes(h_cols)
    for c in range(h_dw):
        write_reg(c, 50, 0, h_cols[c])
    write_reg(h_dw, 50, 0, h_parity)

    # Populate Zone 3 (DRStripe*: 1 full RDP super-stripe!)
    dr_bs = dr_type.default_block_size
    dr_rows = _RDP_PRIME[dr_type] - 1
    dr_payload = _det_bytes(f"drstripe:{profile_key}", dr_rows * dr_dw * dr_bs)
    dr_cols, _ = encode_drstripe_rdp(dr_payload, dr_type, dr_bs)
    for c in range(dr_sw):
        for r in range(dr_rows):
            write_reg(c, 65, r * dr_bs, dr_cols[c][r])

    # Populate CAT Zone 1: map first h_clusters to Zone 2, next dr_clusters to Zone 3!
    h_clusters = len(h_payload) // CLUSTER_BYTES
    dr_clusters = min(64, len(dr_payload) // CLUSTER_BYTES)  # keep CAT within first 2 sectors
    cat_buf = bytearray(SECTOR_BYTES * 4)
    slot = 0
    for i in range(h_clusters):
        sec_idx, ent_idx = divmod(slot, 73)
        off = sec_idx * SECTOR_BYTES + ent_idx * 7
        cat_buf[off : off + 7] = _encode_cat_entry(2, i)
        slot += 1
    dr_lun_start_cluster = slot
    for i in range(dr_clusters):
        sec_idx, ent_idx = divmod(slot, 73)
        off = sec_idx * SECTOR_BYTES + ent_idx * 7
        cat_buf[off : off + 7] = _encode_cat_entry(3, i)
        slot += 1
    for ld in (1, 2):
        write_reg(ld, 26, 0, bytes(cat_buf))

    disk_paths: list[Path] = []
    for ld in range(num_disks):
        p = out_dir / f"{profile_key}_ld{ld:02d}.img"
        p.write_bytes(bufs[ld])
        disk_paths.append(p)

    return {
        "profile_key": profile_key,
        "model": model_str,
        "bays": num_disks,
        "hstripe": h_type.name,
        "drstripe": dr_type.name,
        "disk_paths": [str(p) for p in disk_paths],
        "h_payload": h_payload,
        "dr_payload": dr_payload[: dr_clusters * CLUSTER_BYTES],
        "dr_full_zone_payload": dr_payload,
        "dr_lun_start_offset": dr_lun_start_cluster * CLUSTER_BYTES,
    }


def verify_synthesized_pack(info: dict[str, Any]) -> dict[str, Any]:
    """Prove `beyondraid.recovery.BeyondRaidPack` reads healthy, 1-disk degraded, AND 2-disk degraded DRStripe!"""
    paths = [Path(p) for p in info["disk_paths"]]
    # 1. Healthy full read + parity verification
    with BeyondRaidPack(paths) as pack:
        assert pack.model == info["model"]
        assert pack.z0it_crc_ok and pack.clt_crc_ok
        assert pack.read_lun(0, len(info["h_payload"])) == info["h_payload"]
        assert pack.read_lun(info["dr_lun_start_offset"], len(info["dr_payload"])) == info["dr_payload"]
        for z in (0, 1, 2, 3):
            chk, bad, _ = pack.verify_zone_parity(z, samples=8)
            assert chk > 0 and bad == 0, f"Zone {z} parity bad={bad}"

    # 2. Single-disk failure (drop LD 0) -> HStripe* + DRStripe* both survive!
    with BeyondRaidPack(paths, drop_lds=(0,)) as pack:
        assert pack.read_lun(0, len(info["h_payload"])) == info["h_payload"]
        assert pack.read_zone(3, 0, len(info["dr_full_zone_payload"])) == info["dr_full_zone_payload"]

    # 3. Double-disk simultaneous failure (drop LD 0 AND LD 3 — data+data or data+parity!) -> DRStripe* RDP survives!
    with BeyondRaidPack(paths, drop_lds=(0, 3)) as pack:
        assert pack.read_zone(3, 0, len(info["dr_full_zone_payload"])) == info["dr_full_zone_payload"]

    return {
        "profile_key": info["profile_key"],
        "model": info["model"],
        "bays": info["bays"],
        "hstripe": info["hstripe"],
        "drstripe": info["drstripe"],
        "healthy_and_parity_ok": True,
        "single_disk_drop_ok": True,
        "double_disk_rdp_drop_ok": True,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Clean-Room Legacy BeyondRAID Disk-Pack Synthesizer (4/5/8/12 Bays)")
    ap.add_argument("--model", choices=tuple(MODEL_SYNTH_PROFILES.keys()), default="b800fs")
    ap.add_argument("--out-dir", type=Path, default=Path("synthesized_legacy_pack"))
    ap.add_argument("--all-verify", action="store_true", help="Synthesize & verify 4/5/8/12-bay Legacy packs in temp dir")
    args = ap.parse_args(argv)

    if args.all_verify:
        import tempfile
        out = []
        with tempfile.TemporaryDirectory(prefix="odp_synth_") as td:
            for key in ("mini", "5n", "b800fs", "b1200i"):
                info = synthesize_legacy_pack(Path(td) / key, profile_key=key)
                res = verify_synthesized_pack(info)
                out.append(res)
                print(
                    f"[PASS] {res['model']:12s} ({res['bays']:2d} bays) | "
                    f"{res['hstripe']:8s} + {res['drstripe']:10s} | "
                    f"Healthy+CRC=OK | 1-Disk Drop=OK | 2-Disk RDP Drop=OK"
                )
        return 0

    info = synthesize_legacy_pack(args.out_dir, profile_key=args.model)
    res = verify_synthesized_pack(info)
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
