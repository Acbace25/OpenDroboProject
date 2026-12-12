"""Clean-room CRC32C (Castagnoli) and GF(2^8) Reed-Solomon P+Q dual-parity math for OpenBeyondRAID v1."""

from __future__ import annotations

# --- CRC32C (Castagnoli, poly=0x82F63B78 reflected) ---
_CRC32C_TABLE: list[int] = []
for _i in range(256):
    _c = _i
    for _ in range(8):
        _c = (_c >> 1) ^ 0x82F63B78 if (_c & 1) else (_c >> 1)
    _CRC32C_TABLE.append(_c)


def crc32c(data: bytes | bytearray | memoryview) -> int:
    """Compute IEEE-style inverted CRC-32C (Castagnoli) over `data`."""
    crc = 0xFFFFFFFF
    tbl = _CRC32C_TABLE
    for b in data:
        crc = tbl[(crc ^ b) & 0xFF] ^ (crc >> 8)
    return (crc ^ 0xFFFFFFFF) & 0xFFFFFFFF


# --- GF(2^8) arithmetic with primitive polynomial 0x11D (x^8 + x^4 + x^3 + x^2 + 1) ---
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def gf_inv(a: int) -> int:
    if a == 0:
        raise ZeroDivisionError("GF(2^8) inverse of 0")
    return _GF_EXP[255 - _GF_LOG[a]]


def _gf_scale_bytes(data: bytes | bytearray, coeff: int) -> bytes:
    if coeff == 0:
        return bytes(len(data))
    if coeff == 1:
        return bytes(data)
    log_c = _GF_LOG[coeff]
    exp_t = _GF_EXP
    log_t = _GF_LOG
    return bytes(0 if b == 0 else exp_t[log_t[b] + log_c] for b in data)


def xor_bytes(a: bytes | bytearray, b: bytes | bytearray) -> bytes:
    if len(a) != len(b):
        raise ValueError("XOR blocks must have identical length")
    return bytes(x ^ y for x, y in zip(a, b))


def rs_encode_pq(data_blocks: list[bytes]) -> tuple[bytes, bytes]:
    """Compute clean-room GF(2^8) P (XOR) and Q (sum(2^i * D_i)) parity blocks."""
    if not data_blocks:
        raise ValueError("Need at least 1 data block")
    n = len(data_blocks[0])
    if any(len(b) != n for b in data_blocks):
        raise ValueError("All data blocks must have identical length")

    p = bytearray(n)
    q = bytearray(n)
    for i, blk in enumerate(data_blocks):
        coeff = _GF_EXP[i]  # 2^i in GF(2^8)
        scaled = _gf_scale_bytes(blk, coeff)
        for j in range(n):
            p[j] ^= blk[j]
            q[j] ^= scaled[j]
    return bytes(p), bytes(q)


def rs_recover_pq(
    data_blocks: list[bytes | None],
    p_block: bytes | None,
    q_block: bytes | None,
) -> tuple[list[bytes], bytes, bytes]:
    """Recover up to 2 missing/corrupt blocks (any combo of D, P, Q) over GF(2^8)."""
    k = len(data_blocks)
    missing_d = [i for i, b in enumerate(data_blocks) if b is None]
    missing_p = p_block is None
    missing_q = q_block is None
    total_missing = len(missing_d) + int(missing_p) + int(missing_q)
    if total_missing > 2:
        raise ValueError(f"Cannot recover {total_missing} missing blocks (max 2 for P+Q)")

    lengths = {len(b) for b in (*data_blocks, p_block, q_block) if b is not None}
    if not lengths:
        raise ValueError("No surviving blocks provided")
    if len(lengths) != 1:
        raise ValueError("All surviving data and parity blocks must have identical length")
    n = lengths.pop()

    out_d: list[bytes | None] = list(data_blocks)

    if total_missing == 0:
        assert p_block is not None and q_block is not None
        return [b for b in out_d if b is not None], p_block, q_block

    if len(missing_d) == 0:
        # Only P and/or Q missing -> simply recompute from intact data
        d_intact = [b for b in out_d if b is not None]
        p_new, q_new = rs_encode_pq(d_intact)
        return d_intact, p_new, q_new

    if len(missing_d) == 1:
        x = missing_d[0]
        if not missing_p:
            # Recover single data block from P (fast XOR)
            assert p_block is not None
            rec = bytearray(p_block)
            for i, b in enumerate(out_d):
                if i != x and b is not None:
                    for j in range(n):
                        rec[j] ^= b[j]
            out_d[x] = bytes(rec)
        else:
            # P is also missing -> recover D_x from Q: D_x = (Q ^ sum_{i!=x} 2^i * D_i) * (2^x)^-1
            assert q_block is not None
            q_rem = bytearray(q_block)
            for i, b in enumerate(out_d):
                if i != x and b is not None:
                    sc = _gf_scale_bytes(b, _GF_EXP[i])
                    for j in range(n):
                        q_rem[j] ^= sc[j]
            out_d[x] = _gf_scale_bytes(q_rem, gf_inv(_GF_EXP[x]))
        d_final = [b for b in out_d if b is not None]
        p_new, q_new = rs_encode_pq(d_final)
        return d_final, p_new, q_new

    # Two data blocks missing (x, y) — both P and Q MUST be present!
    assert p_block is not None and q_block is not None
    x, y = missing_d[0], missing_d[1]
    p_syn = bytearray(p_block)
    q_syn = bytearray(q_block)
    for i, b in enumerate(out_d):
        if b is not None:
            sc = _gf_scale_bytes(b, _GF_EXP[i])
            for j in range(n):
                p_syn[j] ^= b[j]
                q_syn[j] ^= sc[j]
    # Solve:
    #   D_x ^ D_y = p_syn
    #   g_x * D_x ^ g_y * D_y = q_syn
    # => (g_x ^ g_y) * D_y = g_x * p_syn ^ q_syn
    gx = _GF_EXP[x]
    gy = _GF_EXP[y]
    inv_denom = gf_inv(gx ^ gy)
    gx_p = _gf_scale_bytes(p_syn, gx)
    rhs = xor_bytes(gx_p, q_syn)
    d_y = _gf_scale_bytes(rhs, inv_denom)
    d_x = xor_bytes(p_syn, d_y)
    out_d[x] = d_x
    out_d[y] = d_y
    d_final = [b for b in out_d if b is not None]
    return d_final, p_block, q_block
