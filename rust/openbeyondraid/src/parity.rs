//! Hardware-accelerated CRC32C, GF(2^8) math, OBR1 Reed-Solomon P+Q,
//! and OBR2 generalized Cauchy Reed-Solomon (t = 1..=4 simultaneous failures).

use crate::error::{ObrError, Result};

/// Hardware-accelerated CRC-32C (Castagnoli, poly 0x82F63B78).
/// Matches Python `beyondraid.open_beyondraid.parity.crc32c` bit-for-bit.
#[inline]
pub fn crc32c(data: &[u8]) -> u32 {
    ::crc32c::crc32c(data)
}

/// GF(2^8) tables with primitive polynomial `0x11D` (`x^8 + x^4 + x^3 + x^2 + 1`),
/// matching Python `beyondraid.open_beyondraid.parity`.
struct GfTables {
    exp: [u8; 512],
    log: [u8; 256],
    /// Nibble-split multiplication tables for fast auto-vectorized slice ops:
    /// `mul_lo[c][nibble] = gf_mul(c, nibble)` and `mul_hi[c][nibble] = gf_mul(c, nibble << 4)`.
    mul_lo: [[u8; 16]; 256],
    mul_hi: [[u8; 16]; 256],
}

const fn build_gf_tables() -> GfTables {
    let mut exp = [0u8; 512];
    let mut log = [0u8; 256];
    let mut x: u16 = 1;
    let mut i = 0;
    while i < 255 {
        exp[i] = x as u8;
        log[x as usize] = i as u8;
        x <<= 1;
        if (x & 0x100) != 0 {
            x ^= 0x11D;
        }
        i += 1;
    }
    let mut j = 255;
    while j < 512 {
        exp[j] = exp[j - 255];
        j += 1;
    }

    let mut mul_lo = [[0u8; 16]; 256];
    let mut mul_hi = [[0u8; 16]; 256];
    let mut c = 1usize;
    while c < 256 {
        let log_c = log[c] as usize;
        let mut n = 1usize;
        while n < 16 {
            mul_lo[c][n] = exp[log_c + log[n] as usize];
            mul_hi[c][n] = exp[log_c + log[n << 4] as usize];
            n += 1;
        }
        c += 1;
    }

    GfTables {
        exp,
        log,
        mul_lo,
        mul_hi,
    }
}

static GF: GfTables = build_gf_tables();

#[inline]
pub fn gf_exp(i: usize) -> u8 {
    GF.exp[i % 255]
}

#[inline]
pub fn gf_mul(a: u8, b: u8) -> u8 {
    if a == 0 || b == 0 {
        0
    } else {
        GF.exp[GF.log[a as usize] as usize + GF.log[b as usize] as usize]
    }
}

#[inline]
pub fn gf_inv(a: u8) -> Result<u8> {
    if a == 0 {
        return Err(ObrError::InvalidArgument("GF(2^8) inverse of 0".into()));
    }
    Ok(GF.exp[255 - GF.log[a as usize] as usize])
}

/// XOR `src` into `dst` (`dst[i] ^= src[i]`).
#[inline]
pub fn xor_into(dst: &mut [u8], src: &[u8]) {
    assert_eq!(dst.len(), src.len());
    // Process 8 bytes at a time for fast throughput; LLVM auto-vectorizes this loop.
    let mut d_chunks = dst.chunks_exact_mut(8);
    let mut s_chunks = src.chunks_exact(8);
    for (dc, sc) in (&mut d_chunks).zip(&mut s_chunks) {
        let a = u64::from_ne_bytes(dc.try_into().unwrap());
        let b = u64::from_ne_bytes(sc.try_into().unwrap());
        dc.copy_from_slice(&(a ^ b).to_ne_bytes());
    }
    for (d, s) in d_chunks
        .into_remainder()
        .iter_mut()
        .zip(s_chunks.remainder())
    {
        *d ^= *s;
    }
}

/// Multiply-accumulate in GF(2^8): `dst[i] ^= gf_mul(coeff, src[i])`.
/// Uses runtime-detected x86_64 AVX2 (32 bytes/op) -> SSSE3 (16 bytes/op),
/// or aarch64 NEON `vqtbl1q_u8` (16 bytes/op) when available.
pub fn gf_mul_add_slice(dst: &mut [u8], src: &[u8], coeff: u8) {
    assert_eq!(dst.len(), src.len());
    if coeff == 0 {
        return;
    }
    if coeff == 1 {
        xor_into(dst, src);
        return;
    }
    let lo = &GF.mul_lo[coeff as usize];
    let hi = &GF.mul_hi[coeff as usize];

    #[cfg(target_arch = "x86_64")]
    {
        if std::arch::is_x86_feature_detected!("avx2") {
            // SAFETY: AVX2 feature presence verified dynamically above; slices have equal length.
            unsafe {
                gf_mul_add_avx2(dst, src, lo, hi);
            }
            return;
        }
        if std::arch::is_x86_feature_detected!("ssse3") {
            // SAFETY: SSSE3 feature presence verified dynamically above; slices have equal length.
            unsafe {
                gf_mul_add_ssse3(dst, src, lo, hi);
            }
            return;
        }
    }

    #[cfg(target_arch = "aarch64")]
    {
        if std::arch::is_aarch64_feature_detected!("neon") {
            // SAFETY: NEON is mandatory on aarch64 & verified above; slices have equal length.
            unsafe {
                gf_mul_add_neon(dst, src, lo, hi);
            }
            return;
        }
    }

    for (d, &b) in dst.iter_mut().zip(src.iter()) {
        *d ^= lo[(b & 0x0F) as usize] ^ hi[(b >> 4) as usize];
    }
}

#[cfg(target_arch = "x86_64")]
#[target_feature(enable = "avx2")]
unsafe fn gf_mul_add_avx2(dst: &mut [u8], src: &[u8], lo: &[u8; 16], hi: &[u8; 16]) {
    use std::arch::x86_64::*;

    // SAFETY: Caller verified AVX2 support and `dst.len() == src.len() == n`.
    // Loop bounds `i + 32 <= n` guarantee all 32-byte unaligned loads/stores are in bounds.
    let n = dst.len();
    let mut i = 0usize;
    unsafe {
        let lo128 = _mm_loadu_si128(lo.as_ptr() as *const __m128i);
        let hi128 = _mm_loadu_si128(hi.as_ptr() as *const __m128i);
        let lo_tbl = _mm256_broadcastsi128_si256(lo128);
        let hi_tbl = _mm256_broadcastsi128_si256(hi128);
        let mask_0f = _mm256_set1_epi8(0x0F);

        while i + 32 <= n {
            let v = _mm256_loadu_si256(src.as_ptr().add(i) as *const __m256i);
            let cur = _mm256_loadu_si256(dst.as_ptr().add(i) as *const __m256i);
            let v_lo = _mm256_and_si256(v, mask_0f);
            let v_hi = _mm256_and_si256(_mm256_srli_epi16(v, 4), mask_0f);
            let prod = _mm256_xor_si256(
                _mm256_shuffle_epi8(lo_tbl, v_lo),
                _mm256_shuffle_epi8(hi_tbl, v_hi),
            );
            let out = _mm256_xor_si256(cur, prod);
            _mm256_storeu_si256(dst.as_mut_ptr().add(i) as *mut __m256i, out);
            i += 32;
        }
    }
    for (d, &b) in dst[i..].iter_mut().zip(&src[i..]) {
        *d ^= lo[(b & 0x0F) as usize] ^ hi[(b >> 4) as usize];
    }
}

#[cfg(target_arch = "aarch64")]
#[target_feature(enable = "neon")]
unsafe fn gf_mul_add_neon(dst: &mut [u8], src: &[u8], lo: &[u8; 16], hi: &[u8; 16]) {
    use std::arch::aarch64::*;

    // SAFETY: Caller verified NEON support and `dst.len() == src.len() == n`.
    // Loop bounds `i + 16 <= n` guarantee all 16-byte loads/stores are in bounds.
    let n = dst.len();
    let mut i = 0usize;
    unsafe {
        let lo_tbl = vld1q_u8(lo.as_ptr());
        let hi_tbl = vld1q_u8(hi.as_ptr());
        let mask_0f = vdupq_n_u8(0x0F);

        while i + 16 <= n {
            let v = vld1q_u8(src.as_ptr().add(i));
            let cur = vld1q_u8(dst.as_ptr().add(i));
            let v_lo = vandq_u8(v, mask_0f);
            let v_hi = vshrq_n_u8(v, 4);
            let prod = veorq_u8(vqtbl1q_u8(lo_tbl, v_lo), vqtbl1q_u8(hi_tbl, v_hi));
            let out = veorq_u8(cur, prod);
            vst1q_u8(dst.as_mut_ptr().add(i), out);
            i += 16;
        }
    }
    for (d, &b) in dst[i..].iter_mut().zip(&src[i..]) {
        *d ^= lo[(b & 0x0F) as usize] ^ hi[(b >> 4) as usize];
    }
}

#[cfg(target_arch = "x86_64")]
#[target_feature(enable = "ssse3")]
unsafe fn gf_mul_add_ssse3(dst: &mut [u8], src: &[u8], lo: &[u8; 16], hi: &[u8; 16]) {
    use std::arch::x86_64::*;

    // SAFETY:
    // 1. Caller verified `is_x86_feature_detected!("ssse3")`.
    // 2. `lo` and `hi` are `&[u8; 16]`, so 16-byte unaligned loads from them are in bounds.
    // 3. Caller verified `dst.len() == src.len() == n`.
    // 4. Loop condition `i + 16 <= n` guarantees `src[i..i+16]` and `dst[i..i+16]` are in bounds.
    // 5. Remaining tail (`< 16` bytes) uses safe slice iteration below.
    let n = dst.len();
    let mut i = 0usize;
    unsafe {
        let lo_tbl = _mm_loadu_si128(lo.as_ptr() as *const __m128i);
        let hi_tbl = _mm_loadu_si128(hi.as_ptr() as *const __m128i);
        let mask_0f = _mm_set1_epi8(0x0F);

        while i + 16 <= n {
            let v = _mm_loadu_si128(src.as_ptr().add(i) as *const __m128i);
            let cur = _mm_loadu_si128(dst.as_ptr().add(i) as *const __m128i);
            let v_lo = _mm_and_si128(v, mask_0f);
            let v_hi = _mm_and_si128(_mm_srli_epi16(v, 4), mask_0f);
            let prod = _mm_xor_si128(
                _mm_shuffle_epi8(lo_tbl, v_lo),
                _mm_shuffle_epi8(hi_tbl, v_hi),
            );
            let out = _mm_xor_si128(cur, prod);
            _mm_storeu_si128(dst.as_mut_ptr().add(i) as *mut __m128i, out);
            i += 16;
        }
    }
    for (d, &b) in dst[i..].iter_mut().zip(&src[i..]) {
        *d ^= lo[(b & 0x0F) as usize] ^ hi[(b >> 4) as usize];
    }
}

/// Scale `src` by `coeff` in GF(2^8) into a newly allocated vector (SIMD-accelerated!).
pub fn gf_scale_vec(src: &[u8], coeff: u8) -> Vec<u8> {
    if coeff == 0 {
        return vec![0u8; src.len()];
    }
    if coeff == 1 {
        return src.to_vec();
    }
    let mut out = vec![0u8; src.len()];
    gf_mul_add_slice(&mut out, src, coeff);
    out
}

/// Report the active hardware SIMD backend selected at runtime for `GF(2^8)` parity math.
pub fn active_simd_backend() -> &'static str {
    #[cfg(target_arch = "x86_64")]
    {
        if std::arch::is_x86_feature_detected!("avx2") {
            return "x86_64-avx2-256bit";
        }
        if std::arch::is_x86_feature_detected!("ssse3") {
            return "x86_64-ssse3-128bit";
        }
    }
    #[cfg(target_arch = "aarch64")]
    {
        if std::arch::is_aarch64_feature_detected!("neon") {
            return "aarch64-neon-128bit";
        }
    }
    "scalar-nibble-lut"
}

// =========================================================================
// OBR1 Compatible Reed-Solomon P + Q (matches Python parity.py bit-for-bit)
// =========================================================================

/// Compute OBR1 `P` (XOR) and `Q` (`sum(2^i * D_i)`) parity blocks.
pub fn rs_encode_pq(data_blocks: &[&[u8]]) -> Result<(Vec<u8>, Vec<u8>)> {
    if data_blocks.is_empty() {
        return Err(ObrError::InvalidArgument("Need at least 1 data block".into()));
    }
    let n = data_blocks[0].len();
    if data_blocks.iter().any(|b| b.len() != n) {
        return Err(ObrError::InvalidArgument(
            "All data blocks must have identical length".into(),
        ));
    }
    let mut p = vec![0u8; n];
    let mut q = vec![0u8; n];
    for (i, blk) in data_blocks.iter().enumerate() {
        xor_into(&mut p, blk);
        gf_mul_add_slice(&mut q, blk, gf_exp(i));
    }
    Ok((p, q))
}

/// Recover up to 2 missing/corrupt blocks (any combo of D, P, Q) for OBR1.
pub fn rs_recover_pq(
    data_blocks: &[Option<&[u8]>],
    p_block: Option<&[u8]>,
    q_block: Option<&[u8]>,
) -> Result<(Vec<Vec<u8>>, Vec<u8>, Vec<u8>)> {
    let missing_d: Vec<usize> = data_blocks
        .iter()
        .enumerate()
        .filter_map(|(i, b)| if b.is_none() { Some(i) } else { None })
        .collect();
    let missing_p = p_block.is_none();
    let missing_q = q_block.is_none();
    let total_missing = missing_d.len() + usize::from(missing_p) + usize::from(missing_q);
    if total_missing > 2 {
        return Err(ObrError::Integrity(format!(
            "Cannot recover {total_missing} missing blocks (max 2 for P+Q)"
        )));
    }

    let mut block_len: Option<usize> = None;
    for blk in data_blocks
        .iter()
        .copied()
        .chain([p_block, q_block])
        .flatten()
    {
        match block_len {
            None => block_len = Some(blk.len()),
            Some(expected) if expected != blk.len() => {
                return Err(ObrError::InvalidArgument(
                    "All surviving data and parity blocks must have identical length".into(),
                ));
            }
            Some(_) => {}
        }
    }
    if block_len.is_none() {
        return Err(ObrError::InvalidArgument("No surviving blocks provided".into()));
    }

    let mut out_d: Vec<Option<Vec<u8>>> = data_blocks.iter().map(|b| b.map(|s| s.to_vec())).collect();

    if total_missing == 0 {
        let d = out_d.into_iter().map(|b| b.unwrap()).collect();
        return Ok((d, p_block.unwrap().to_vec(), q_block.unwrap().to_vec()));
    }

    if missing_d.is_empty() {
        let d: Vec<Vec<u8>> = out_d.into_iter().map(|b| b.unwrap()).collect();
        let refs: Vec<&[u8]> = d.iter().map(|v| v.as_slice()).collect();
        let (p_new, q_new) = rs_encode_pq(&refs)?;
        return Ok((d, p_new, q_new));
    }

    if missing_d.len() == 1 {
        let x = missing_d[0];
        if let Some(p_blk) = p_block {
            let mut rec = p_blk.to_vec();
            for (i, b) in out_d.iter().enumerate() {
                if i != x {
                    if let Some(v) = b {
                        xor_into(&mut rec, v);
                    }
                }
            }
            out_d[x] = Some(rec);
        } else {
            let q_blk = q_block.unwrap();
            let mut q_rem = q_blk.to_vec();
            for (i, b) in out_d.iter().enumerate() {
                if i != x {
                    if let Some(v) = b {
                        gf_mul_add_slice(&mut q_rem, v, gf_exp(i));
                    }
                }
            }
            out_d[x] = Some(gf_scale_vec(&q_rem, gf_inv(gf_exp(x))?));
        }
        let d: Vec<Vec<u8>> = out_d.into_iter().map(|b| b.unwrap()).collect();
        let refs: Vec<&[u8]> = d.iter().map(|v| v.as_slice()).collect();
        let (p_new, q_new) = rs_encode_pq(&refs)?;
        return Ok((d, p_new, q_new));
    }

    // Two data blocks missing (x, y) — both P and Q are guaranteed present.
    let p_blk = p_block.unwrap();
    let q_blk = q_block.unwrap();
    let (x, y) = (missing_d[0], missing_d[1]);
    let mut p_syn = p_blk.to_vec();
    let mut q_syn = q_blk.to_vec();
    for (i, b) in out_d.iter().enumerate() {
        if let Some(v) = b {
            xor_into(&mut p_syn, v);
            gf_mul_add_slice(&mut q_syn, v, gf_exp(i));
        }
    }
    let gx = gf_exp(x);
    let gy = gf_exp(y);
    let inv_denom = gf_inv(gx ^ gy)?;
    let mut rhs = gf_scale_vec(&p_syn, gx);
    xor_into(&mut rhs, &q_syn);
    let d_y = gf_scale_vec(&rhs, inv_denom);
    let mut d_x = p_syn;
    xor_into(&mut d_x, &d_y);
    out_d[x] = Some(d_x);
    out_d[y] = Some(d_y);
    let d: Vec<Vec<u8>> = out_d.into_iter().map(|b| b.unwrap()).collect();
    Ok((d, p_blk.to_vec(), q_blk.to_vec()))
}

// =========================================================================
// OBR2 Generalized Systematic Cauchy Reed-Solomon over GF(2^8) (t = 1..=4+)
// =========================================================================

/// Cauchy encoding matrix entry for parity row `r` (`0..t`) and data col `c` (`0..k`).
///
/// Using disjoint domain sets `X = {0, 1, ..., t-1}` and `Y = {t, t+1, ..., t+k-1}`
/// over `GF(2^8)` (valid for any `k + t <= 255`), `C[r, c] = inv(x_r ^ y_c)` guarantees
/// that EVERY square submatrix of `[I_k ; C]` is invertible (MDS property!).
///
/// Note: For `t == 1`, row 0 is normalized to all 1s (pure XOR) so SDR stays pure XOR!
fn validate_cauchy_dims(k: usize, parity_count: usize) -> Result<()> {
    if k == 0 || parity_count == 0 {
        return Err(ObrError::InvalidArgument(
            "k and parity_count must both be >= 1".into(),
        ));
    }
    if k.checked_add(parity_count).map_or(true, |sum| sum > 255) {
        return Err(ObrError::InvalidArgument(
            "k + parity_count must be <= 255 for GF(2^8) Cauchy RS".into(),
        ));
    }
    Ok(())
}

#[inline]
fn cauchy_coeff(t: usize, r: usize, c: usize) -> u8 {
    debug_assert!(r < t && t + c <= 255);
    if t == 1 {
        return 1;
    }
    // x_r = r as u8, y_c = (t + c) as u8 -> x_r ^ y_c != 0 since r < t <= t + c <= 255
    let denom = (r as u8) ^ ((t + c) as u8);
    gf_inv(denom).expect("disjoint Cauchy sets never produce zero denominator")
}

/// Encode `t` parity shards (`t >= 1`, `k + t <= 255`) from `k` equal-length data blocks.
pub fn cauchy_encode(data_blocks: &[&[u8]], parity_count: usize) -> Result<Vec<Vec<u8>>> {
    let k = data_blocks.len();
    validate_cauchy_dims(k, parity_count)?;
    let n = data_blocks[0].len();
    if data_blocks.iter().any(|b| b.len() != n) {
        return Err(ObrError::InvalidArgument(
            "All data blocks must have identical length".into(),
        ));
    }

    let mut parity = vec![vec![0u8; n]; parity_count];
    for (r, p_blk) in parity.iter_mut().enumerate() {
        for (c, &d_blk) in data_blocks.iter().enumerate() {
            let coeff = cauchy_coeff(parity_count, r, c);
            gf_mul_add_slice(p_blk, d_blk, coeff);
        }
    }
    Ok(parity)
}

/// Invert a `k x k` matrix over `GF(2^8)` using Gauss-Jordan elimination.
fn invert_gf_matrix(mut a: Vec<Vec<u8>>) -> Result<Vec<Vec<u8>>> {
    let k = a.len();
    let mut inv = vec![vec![0u8; k]; k];
    for i in 0..k {
        inv[i][i] = 1;
    }

    for col in 0..k {
        // Find pivot row >= col with non-zero entry
        let pivot = (col..k)
            .find(|&r| a[r][col] != 0)
            .ok_or_else(|| ObrError::Integrity("Singular Cauchy decoding matrix".into()))?;
        if pivot != col {
            a.swap(col, pivot);
            inv.swap(col, pivot);
        }
        let scale = gf_inv(a[col][col])?;
        if scale != 1 {
            for j in 0..k {
                a[col][j] = gf_mul(a[col][j], scale);
                inv[col][j] = gf_mul(inv[col][j], scale);
            }
        }
        for row in 0..k {
            if row == col {
                continue;
            }
            let factor = a[row][col];
            if factor != 0 {
                for j in 0..k {
                    let av = gf_mul(factor, a[col][j]);
                    let iv = gf_mul(factor, inv[col][j]);
                    a[row][j] ^= av;
                    inv[row][j] ^= iv;
                }
            }
        }
    }
    Ok(inv)
}

/// Recover the `k` data blocks from any `>= k` surviving shards without recomputing parity.
///
/// `shards` has length `k + t`: indices `0..k` are data shards, `k..k+t` are parity shards.
pub fn cauchy_recover_data(
    shards: &[Option<&[u8]>],
    k: usize,
    parity_count: usize,
) -> Result<Vec<Vec<u8>>> {
    validate_cauchy_dims(k, parity_count)?;
    if shards.len() != k + parity_count {
        return Err(ObrError::InvalidArgument(
            "shards length must equal k + parity_count".into(),
        ));
    }

    let mut present_indices: Vec<usize> = Vec::with_capacity(k);
    let mut block_len: Option<usize> = None;
    for (idx, shard) in shards.iter().enumerate() {
        if let Some(bytes) = shard {
            match block_len {
                None => block_len = Some(bytes.len()),
                Some(expected) if expected != bytes.len() => {
                    return Err(ObrError::InvalidArgument(
                        "All surviving shards must have identical length".into(),
                    ));
                }
                Some(_) => {}
            }
            if present_indices.len() < k {
                present_indices.push(idx);
            }
        }
    }

    if present_indices.len() < k {
        return Err(ObrError::Integrity(format!(
            "Need at least {k} surviving shards for Cauchy RS({k}, {parity_count}), got {}",
            present_indices.len()
        )));
    }
    let n = block_len.unwrap();

    if (0..k).all(|i| shards[i].is_some()) {
        return Ok((0..k).map(|i| shards[i].unwrap().to_vec()).collect());
    }

    let mut sub = vec![vec![0u8; k]; k];
    for (row, &shard_idx) in present_indices.iter().enumerate() {
        if shard_idx < k {
            sub[row][shard_idx] = 1;
        } else {
            let p_row = shard_idx - k;
            for col in 0..k {
                sub[row][col] = cauchy_coeff(parity_count, p_row, col);
            }
        }
    }
    let inv = invert_gf_matrix(sub)?;
    let mut recovered = vec![vec![0u8; n]; k];
    for (d_idx, out_blk) in recovered.iter_mut().enumerate() {
        if let Some(existing) = shards[d_idx] {
            out_blk.copy_from_slice(existing);
            continue;
        }
        for (row, &shard_idx) in present_indices.iter().enumerate() {
            let coeff = inv[d_idx][row];
            if coeff != 0 {
                gf_mul_add_slice(out_blk, shards[shard_idx].unwrap(), coeff);
            }
        }
    }
    Ok(recovered)
}

/// Recover all `k` data blocks + `t` parity blocks from any `>= k` surviving shards.
pub fn cauchy_recover(
    shards: &[Option<&[u8]>],
    k: usize,
    parity_count: usize,
) -> Result<(Vec<Vec<u8>>, Vec<Vec<u8>>)> {
    let data_out = cauchy_recover_data(shards, k, parity_count)?;
    let data_refs: Vec<&[u8]> = data_out.iter().map(|v| v.as_slice()).collect();
    let parity_out = cauchy_encode(&data_refs, parity_count)?;
    Ok((data_out, parity_out))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn make_pattern(seed: u8, len: usize) -> Vec<u8> {
        (0..len)
            .map(|i| seed.wrapping_mul(31).wrapping_add((i * 17 + (i >> 3)) as u8))
            .collect()
    }

    #[test]
    fn crc32c_standard_check_vector() {
        assert_eq!(crc32c(b"123456789"), 0xE306_9283);
    }

    #[test]
    fn obr1_rs_pq_exhaustive_single_and_double_erasure() {
        let blocks: Vec<Vec<u8>> = (0..5).map(|i| make_pattern(i + 1, 4096)).collect();
        let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
        let (p, q) = rs_encode_pq(&refs).unwrap();

        // Test all 7 single drops and all 21 double drops (28 combos)
        for i in 0..7 {
            let d_in: Vec<Option<&[u8]>> = (0..5)
                .map(|j| if j == i { None } else { Some(blocks[j].as_slice()) })
                .collect();
            let p_in = if i == 5 { None } else { Some(p.as_slice()) };
            let q_in = if i == 6 { None } else { Some(q.as_slice()) };
            let (rd, rp, rq) = rs_recover_pq(&d_in, p_in, q_in).unwrap();
            assert_eq!(rd, blocks);
            assert_eq!(rp, p);
            assert_eq!(rq, q);

            for k in (i + 1)..7 {
                let d_in: Vec<Option<&[u8]>> = (0..5)
                    .map(|j| {
                        if j == i || j == k {
                            None
                        } else {
                            Some(blocks[j].as_slice())
                        }
                    })
                    .collect();
                let p_in = if i == 5 || k == 5 { None } else { Some(p.as_slice()) };
                let q_in = if i == 6 || k == 6 { None } else { Some(q.as_slice()) };
                let (rd, rp, rq) = rs_recover_pq(&d_in, p_in, q_in).unwrap();
                assert_eq!(rd, blocks);
                assert_eq!(rp, p);
                assert_eq!(rq, q);
            }
        }
    }

    #[test]
    fn obr2_cauchy_tdr_exhaustive_all_56_three_drive_failures() {
        // 8-bay pool with TDR (t=3): 5 data + 3 parity = 8 shards -> C(8, 3) = 56 3-drive failures!
        let k = 5;
        let t = 3;
        let data: Vec<Vec<u8>> = (0..k).map(|i| make_pattern((i + 10) as u8, 4096)).collect();
        let refs: Vec<&[u8]> = data.iter().map(|b| b.as_slice()).collect();
        let parity = cauchy_encode(&refs, t).unwrap();
        let all: Vec<&[u8]> = refs.iter().copied().chain(parity.iter().map(|v| v.as_slice())).collect();

        let mut tested = 0;
        for a in 0..(k + t) {
            for b in (a + 1)..(k + t) {
                for c in (b + 1)..(k + t) {
                    let shards: Vec<Option<&[u8]>> = (0..(k + t))
                        .map(|idx| {
                            if idx == a || idx == b || idx == c {
                                None
                            } else {
                                Some(all[idx])
                            }
                        })
                        .collect();
                    let (rd, rp) = cauchy_recover(&shards, k, t).unwrap();
                    assert_eq!(rd, data, "failed on triple drop ({a}, {b}, {c})");
                    assert_eq!(rp, parity);
                    tested += 1;
                }
            }
        }
        assert_eq!(tested, 56);
    }

    #[test]
    fn obr2_cauchy_qdr_four_drive_failures_12_bay() {
        // 12-bay pool with QDR (t=4): 8 data + 4 parity = 12 shards -> survives ANY 4 simultaneous drops!
        let k = 8;
        let t = 4;
        let data: Vec<Vec<u8>> = (0..k).map(|i| make_pattern((i + 40) as u8, 4096)).collect();
        let refs: Vec<&[u8]> = data.iter().map(|b| b.as_slice()).collect();
        let parity = cauchy_encode(&refs, t).unwrap();
        let all: Vec<&[u8]> = refs.iter().copied().chain(parity.iter().map(|v| v.as_slice())).collect();

        // Test tricky 4-drop combinations: 4 data, 3 data + 1 parity, 2 data + 2 parity, 4 parity
        let drops = [
            [0, 1, 2, 3],
            [0, 3, 5, 7],
            [1, 4, 7, 8],
            [2, 6, 9, 11],
            [0, 8, 9, 10],
            [8, 9, 10, 11],
        ];
        for drop in drops {
            let shards: Vec<Option<&[u8]>> = (0..(k + t))
                .map(|idx| if drop.contains(&idx) { None } else { Some(all[idx]) })
                .collect();
            let (rd, rp) = cauchy_recover(&shards, k, t).unwrap();
            assert_eq!(rd, data, "failed on 4-drop {drop:?}");
            assert_eq!(rp, parity);
        }

        // 5 drops must fail cleanly
        let shards: Vec<Option<&[u8]>> = (0..(k + t))
            .map(|idx| if idx < 5 { None } else { Some(all[idx]) })
            .collect();
        assert!(cauchy_recover(&shards, k, t).is_err());
    }

    #[test]
    fn gf_mul_add_simd_matches_scalar_across_all_coeffs_and_boundaries() {
        // Test every GF(2^8) coefficient across boundary lengths around 16-byte SIMD width
        // and unaligned sub-slice offsets.
        let lengths = [0usize, 1, 15, 16, 17, 31, 32, 33, 63, 64, 65];
        for &len in &lengths {
            let backing_src = make_pattern(0x5A, len + 7);
            let backing_dst = make_pattern(0xA5, len + 7);
            for offset in [0usize, 1, 3, 7] {
                let src = &backing_src[offset..offset + len];
                let init = &backing_dst[offset..offset + len];
                for coeff in 0u8..=255 {
                    let mut got = init.to_vec();
                    gf_mul_add_slice(&mut got, src, coeff);
                    let mut expected = init.to_vec();
                    for (d, &s) in expected.iter_mut().zip(src.iter()) {
                        *d ^= gf_mul(coeff, s);
                    }
                    assert_eq!(
                        got, expected,
                        "mismatch for len={len}, offset={offset}, coeff={coeff}"
                    );
                }
            }
        }
    }
}
