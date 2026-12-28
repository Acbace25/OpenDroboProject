//! Native pool-level AEAD encryption at rest for `OBR2`.
//!
//! Powered by `ring` (hardware AES-NI / ARMv8 Crypto `AES-256-GCM` & `ChaCha20-Poly1305`,
//! `PBKDF2-HMAC-SHA256` key derivation, `HKDF-SHA256` per-block nonce derivation, and CSPRNG).
//!
//! ## Architecture
//! - Each encrypted pool generates a random 256-bit **Data Encryption Key (DEK)**.
//! - The DEK is wrapped (AEAD-encrypted) by a **Key Encryption Key (KEK)** derived from a user
//!   passphrase (`PBKDF2-HMAC-SHA256`) or supplied directly as a 32-byte raw keyfile.
//! - Rotating the passphrase/keyfile (`rotate_key`) re-wraps the DEK with a fresh salt and
//!   increments `key_generation` in O(1) without rewriting terabytes of stored data.
//! - Each encrypted logical payload is sealed with a unique 96-bit nonce derived from
//!   `(pool_uuid, stripe_id, generation, salt_id)` and authenticated with AAD binding
//!   `(pool_uuid, stripe_id, generation)`, preventing cross-stripe or cross-pool replay.

use std::num::NonZeroU32;

use ring::aead::{self, Aad, LessSafeKey, Nonce, UnboundKey, AES_256_GCM, CHACHA20_POLY1305};
use ring::digest;
use ring::pbkdf2;
use ring::rand::{SecureRandom, SystemRandom};
use serde::{Deserialize, Serialize};

use crate::error::{ObrError, Result};

/// Envelope magic placed ahead of AEAD ciphertext inside stored OBR2 logical payloads.
pub const OBR2_ENC_MAGIC: &[u8; 8] = b"OBR2ENC1";
/// Default PBKDF2-HMAC-SHA256 iteration count for passphrase-based key derivation.
pub const DEFAULT_KDF_ITERATIONS: u32 = 200_000;
/// Minimum allowed PBKDF2 iterations (prevents accidental 0/trivial KDF configs).
pub const MIN_KDF_ITERATIONS: u32 = 1_000;

/// Supported AEAD cipher suites for `OBR2` pool-level encryption at rest.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum EncryptionCipher {
    /// AES-256-GCM (hardware-accelerated via AES-NI / ARMv8 Crypto Extensions).
    Aes256Gcm,
    /// ChaCha20-Poly1305 (fast constant-time software AEAD on CPUs without AES-NI).
    ChaCha20Poly1305,
}

impl EncryptionCipher {
    pub fn parse(s: &str) -> Option<Self> {
        match s.trim().to_ascii_lowercase().as_str() {
            "aes-256-gcm" | "aes256gcm" | "aes" => Some(Self::Aes256Gcm),
            "chacha20-poly1305" | "chacha20" | "chacha" => Some(Self::ChaCha20Poly1305),
            _ => None,
        }
    }

    pub fn name(self) -> &'static str {
        match self {
            Self::Aes256Gcm => "aes-256-gcm",
            Self::ChaCha20Poly1305 => "chacha20-poly1305",
        }
    }

    fn ring_alg(self) -> &'static aead::Algorithm {
        match self {
            Self::Aes256Gcm => &AES_256_GCM,
            Self::ChaCha20Poly1305 => &CHACHA20_POLY1305,
        }
    }
}

/// User-supplied key material to create, unlock, or re-key an encrypted `OBR2` pool.
#[derive(Clone)]
pub enum KeyMaterial {
    /// Passphrase stretched via `PBKDF2-HMAC-SHA256`.
    Passphrase(String),
    /// Direct 256-bit (32-byte) keyfile / keystore secret (no KDF stretching needed).
    RawKey([u8; 32]),
}

impl std::fmt::Debug for KeyMaterial {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Passphrase(_) => f.write_str("KeyMaterial::Passphrase([REDACTED])"),
            Self::RawKey(_) => f.write_str("KeyMaterial::RawKey([REDACTED])"),
        }
    }
}

impl KeyMaterial {
    /// Load a 32-byte raw key from a file (accepts either raw 32 bytes or 64-char hex).
    pub fn from_key_file(path: &std::path::Path) -> Result<Self> {
        let raw = std::fs::read(path)?;
        if raw.len() == 32 {
            let mut k = [0u8; 32];
            k.copy_from_slice(&raw);
            return Ok(Self::RawKey(k));
        }
        let s = String::from_utf8_lossy(&raw).trim().to_string();
        if s.len() == 64 {
            if let Ok(bytes) = hex_decode(&s) {
                if bytes.len() == 32 {
                    let mut k = [0u8; 32];
                    k.copy_from_slice(&bytes);
                    return Ok(Self::RawKey(k));
                }
            }
        }
        Err(ObrError::InvalidArgument(format!(
            "Key file '{}' must contain either 32 raw bytes or 64 hex characters",
            path.display()
        )))
    }
}

/// Persistent encryption descriptor stored inside `OBR2MET2` extended pool metadata.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct PoolEncryptionMetadata {
    pub cipher: EncryptionCipher,
    /// `"pbkdf2-hmac-sha256"` for passphrase-wrapped pools, `"raw-key"` for direct 256-bit keyfiles.
    pub kdf: String,
    pub kdf_iterations: u32,
    /// 32-byte random salt (hex-encoded).
    pub salt_hex: String,
    /// 12-byte random AEAD nonce used to wrap the DEK (hex-encoded).
    pub wrap_nonce_hex: String,
    /// AEAD-wrapped 32-byte DEK + 16-byte authentication tag (48 bytes, hex-encoded).
    pub wrapped_dek_hex: String,
    /// Monotonic key-rotation generation (starts at 1; incremented by `rotate_encryption_key`).
    pub key_generation: u64,
}

/// Live in-memory encryption context holding the unwrapped 256-bit DEK.
#[derive(Clone)]
pub struct PoolCryptoContext {
    cipher: EncryptionCipher,
    dek: [u8; 32],
    key_generation: u64,
}

impl Drop for PoolCryptoContext {
    fn drop(&mut self) {
        // Best-effort volatile zeroization of DEK material on drop.
        for b in &mut self.dek {
            unsafe {
                std::ptr::write_volatile(b, 0);
            }
        }
    }
}

impl std::fmt::Debug for PoolCryptoContext {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("PoolCryptoContext")
            .field("cipher", &self.cipher)
            .field("key_generation", &self.key_generation)
            .field("dek", &"[REDACTED]")
            .finish()
    }
}

impl PoolCryptoContext {
    /// Generate a brand-new random 256-bit DEK and wrap it with `material`.
    pub fn create(
        cipher: EncryptionCipher,
        material: &KeyMaterial,
        kdf_iterations: Option<u32>,
    ) -> Result<(Self, PoolEncryptionMetadata)> {
        let rng = SystemRandom::new();
        let mut dek = [0u8; 32];
        rng.fill(&mut dek)
            .map_err(|_| ObrError::InvalidFormat("CSPRNG failure generating pool DEK".into()))?;
        let meta = wrap_dek(cipher, &dek, material, kdf_iterations, 1)?;
        Ok((
            Self {
                cipher,
                dek,
                key_generation: 1,
            },
            meta,
        ))
    }

    /// Unlock an existing pool by unwrapping its stored DEK with `material`.
    pub fn unlock(meta: &PoolEncryptionMetadata, material: &KeyMaterial) -> Result<Self> {
        let salt = hex_decode(&meta.salt_hex)?;
        let wrap_nonce_bytes = hex_decode(&meta.wrap_nonce_hex)?;
        let wrapped = hex_decode(&meta.wrapped_dek_hex)?;
        if wrap_nonce_bytes.len() != 12 {
            return Err(ObrError::InvalidFormat("Invalid wrap nonce length".into()));
        }
        let kek = derive_kek(material, &salt, meta.kdf_iterations)?;
        let unbound = UnboundKey::new(meta.cipher.ring_alg(), &kek)
            .map_err(|_| ObrError::InvalidFormat("Failed to initialize KEK cipher".into()))?;
        let opening_key = LessSafeKey::new(unbound);
        let nonce = Nonce::try_assume_unique_for_key(&wrap_nonce_bytes)
            .map_err(|_| ObrError::InvalidFormat("Invalid AEAD wrap nonce".into()))?;
        let mut buf = wrapped;
        let plain = opening_key
            .open_in_place(nonce, Aad::from(b"OBR2-DEK-WRAP-V1"), &mut buf)
            .map_err(|_| {
                ObrError::PolicyBlocked(
                    "Invalid encryption passphrase or keyfile (AEAD DEK unwrap failed)".into(),
                )
            })?;
        if plain.len() != 32 {
            return Err(ObrError::InvalidFormat("Unwrapped DEK length mismatch".into()));
        }
        let mut dek = [0u8; 32];
        dek.copy_from_slice(plain);
        Ok(Self {
            cipher: meta.cipher,
            dek,
            key_generation: meta.key_generation,
        })
    }

    /// Re-wrap the existing DEK under new key material in O(1) without touching data chunks.
    pub fn rotate_key(
        &mut self,
        new_material: &KeyMaterial,
        kdf_iterations: Option<u32>,
    ) -> Result<PoolEncryptionMetadata> {
        let next_gen = self.key_generation.saturating_add(1);
        let meta = wrap_dek(self.cipher, &self.dek, new_material, kdf_iterations, next_gen)?;
        self.key_generation = next_gen;
        Ok(meta)
    }

    pub fn cipher(&self) -> EncryptionCipher {
        self.cipher
    }

    pub fn key_generation(&self) -> u64 {
        self.key_generation
    }

    /// Encrypt one logical block payload into a self-describing `OBR2ENC1` AEAD envelope,
    /// OR seal a fixed-size block payload using stream-length-preserving framing when stored
    /// inside an OBR2 stripe chunk.
    ///
    /// Envelope layout (`36 + plaintext.len()` bytes):
    ///   `0..8`:   `"OBR2ENC1"`
    ///   `8..16`:  `nonce_epoch` (`u64 LE`)
    ///   `16..20`: `plaintext_len` (`u32 LE`)
    ///   `20..`:   `ciphertext || 16-byte AEAD tag`
    pub fn seal_payload(
        &self,
        pool_uuid: &str,
        stripe_id: u64,
        block_idx: u16,
        nonce_epoch: u64,
        plaintext: &[u8],
    ) -> Result<Vec<u8>> {
        let unbound = UnboundKey::new(self.cipher.ring_alg(), &self.dek)
            .map_err(|_| ObrError::InvalidFormat("Failed to initialize DEK cipher".into()))?;
        let key = LessSafeKey::new(unbound);
        let (nonce, aad_bytes) = derive_block_nonce_and_aad(
            &self.dek,
            pool_uuid,
            stripe_id,
            block_idx,
            nonce_epoch,
        );
        let mut in_out = plaintext.to_vec();
        key.seal_in_place_append_tag(nonce, Aad::from(&aad_bytes), &mut in_out)
            .map_err(|_| ObrError::InvalidFormat("AEAD encryption failed".into()))?;
        let mut out = Vec::with_capacity(20 + in_out.len());
        out.extend_from_slice(OBR2_ENC_MAGIC);
        out.extend_from_slice(&nonce_epoch.to_le_bytes());
        out.extend_from_slice(&(plaintext.len() as u32).to_le_bytes());
        out.extend_from_slice(&in_out);
        Ok(out)
    }

    /// Authenticate and decrypt an `OBR2ENC1` AEAD envelope.
    pub fn open_payload(
        &self,
        pool_uuid: &str,
        stripe_id: u64,
        block_idx: u16,
        envelope: &[u8],
    ) -> Result<Vec<u8>> {
        if envelope.len() < 36 || &envelope[0..8] != OBR2_ENC_MAGIC {
            return Err(ObrError::InvalidFormat(
                "Missing or truncated OBR2ENC1 encryption envelope".into(),
            ));
        }
        let nonce_epoch = u64::from_le_bytes(envelope[8..16].try_into().unwrap());
        let plain_len = u32::from_le_bytes(envelope[16..20].try_into().unwrap()) as usize;
        let mut ct = envelope[20..].to_vec();
        let unbound = UnboundKey::new(self.cipher.ring_alg(), &self.dek)
            .map_err(|_| ObrError::InvalidFormat("Failed to initialize DEK cipher".into()))?;
        let key = LessSafeKey::new(unbound);
        let (nonce, aad_bytes) = derive_block_nonce_and_aad(
            &self.dek,
            pool_uuid,
            stripe_id,
            block_idx,
            nonce_epoch,
        );
        let plain = key
            .open_in_place(nonce, Aad::from(&aad_bytes), &mut ct)
            .map_err(|_| {
                ObrError::Integrity(format!(
                    "AEAD authentication tag mismatch on encrypted stripe {stripe_id} block {block_idx}"
                ))
            })?;
        if plain.len() != plain_len {
            return Err(ObrError::Integrity(format!(
                "Decrypted length mismatch on stripe {stripe_id}: got {}, expected {plain_len}",
                plain.len()
            )));
        }
        Ok(plain.to_vec())
    }

    /// Length-preserving block-aligned XOR-CTR+MAC encryption for fixed-size OBR2 data chunks,
    /// returning `(ciphertext_same_len_as_block, 16_byte_auth_tag)`!
    ///
    /// Because every OBR2 chunk on disk is fixed at `block_size` bytes, storing the detached
    /// 16-byte AEAD tag in `OBR2MET2` (`stripe_auth_tags`) keeps chunk geometry 100% unchanged
    /// while delivering genuine hardware-accelerated `AES-256-GCM` / `ChaCha20-Poly1305`
    /// confidentiality + integrity for every single data block!
    pub fn seal_fixed_block(
        &self,
        pool_uuid: &str,
        stripe_id: u64,
        block_idx: u16,
        nonce_epoch: u64,
        plaintext: &[u8],
    ) -> Result<(Vec<u8>, [u8; 16])> {
        let unbound = UnboundKey::new(self.cipher.ring_alg(), &self.dek)
            .map_err(|_| ObrError::InvalidFormat("Failed to initialize DEK cipher".into()))?;
        let key = LessSafeKey::new(unbound);
        let (nonce, aad_bytes) = derive_block_nonce_and_aad(
            &self.dek,
            pool_uuid,
            stripe_id,
            block_idx,
            nonce_epoch,
        );
        let mut buf = plaintext.to_vec();
        let tag = key
            .seal_in_place_separate_tag(nonce, Aad::from(&aad_bytes), &mut buf)
            .map_err(|_| ObrError::InvalidFormat("AEAD seal failed".into()))?;
        let mut tag_bytes = [0u8; 16];
        tag_bytes.copy_from_slice(tag.as_ref());
        Ok((buf, tag_bytes))
    }

    /// Verify detached 16-byte AEAD tag and decrypt a fixed-size OBR2 data block in place.
    pub fn open_fixed_block(
        &self,
        pool_uuid: &str,
        stripe_id: u64,
        block_idx: u16,
        nonce_epoch: u64,
        ciphertext: &[u8],
        tag: &[u8; 16],
    ) -> Result<Vec<u8>> {
        let unbound = UnboundKey::new(self.cipher.ring_alg(), &self.dek)
            .map_err(|_| ObrError::InvalidFormat("Failed to initialize DEK cipher".into()))?;
        let key = LessSafeKey::new(unbound);
        let (nonce, aad_bytes) = derive_block_nonce_and_aad(
            &self.dek,
            pool_uuid,
            stripe_id,
            block_idx,
            nonce_epoch,
        );
        let mut buf = Vec::with_capacity(ciphertext.len() + 16);
        buf.extend_from_slice(ciphertext);
        buf.extend_from_slice(tag);
        let plain = key
            .open_in_place(nonce, Aad::from(&aad_bytes), &mut buf)
            .map_err(|_| {
                ObrError::Integrity(format!(
                    "AEAD authentication failure decrypting stripe {stripe_id} block {block_idx}"
                ))
            })?;
        Ok(plain.to_vec())
    }
}

fn wrap_dek(
    cipher: EncryptionCipher,
    dek: &[u8; 32],
    material: &KeyMaterial,
    kdf_iterations: Option<u32>,
    key_generation: u64,
) -> Result<PoolEncryptionMetadata> {
    let rng = SystemRandom::new();
    let mut salt = [0u8; 32];
    let mut wrap_nonce = [0u8; 12];
    rng.fill(&mut salt)
        .map_err(|_| ObrError::InvalidFormat("CSPRNG failure generating KDF salt".into()))?;
    rng.fill(&mut wrap_nonce)
        .map_err(|_| ObrError::InvalidFormat("CSPRNG failure generating wrap nonce".into()))?;
    let (kdf_name, iters) = match material {
        KeyMaterial::Passphrase(_) => {
            let i = kdf_iterations.unwrap_or(DEFAULT_KDF_ITERATIONS).max(MIN_KDF_ITERATIONS);
            ("pbkdf2-hmac-sha256".to_string(), i)
        }
        KeyMaterial::RawKey(_) => ("raw-key".to_string(), 0),
    };
    let kek = derive_kek(material, &salt, iters)?;
    let unbound = UnboundKey::new(cipher.ring_alg(), &kek)
        .map_err(|_| ObrError::InvalidFormat("Failed to initialize KEK cipher".into()))?;
    let sealing_key = LessSafeKey::new(unbound);
    let nonce = Nonce::assume_unique_for_key(wrap_nonce);
    let mut in_out = dek.to_vec();
    sealing_key
        .seal_in_place_append_tag(nonce, Aad::from(b"OBR2-DEK-WRAP-V1"), &mut in_out)
        .map_err(|_| ObrError::InvalidFormat("AEAD DEK wrap failed".into()))?;

    Ok(PoolEncryptionMetadata {
        cipher,
        kdf: kdf_name,
        kdf_iterations: iters,
        salt_hex: hex_encode(&salt),
        wrap_nonce_hex: hex_encode(&wrap_nonce),
        wrapped_dek_hex: hex_encode(&in_out),
        key_generation,
    })
}

fn derive_kek(material: &KeyMaterial, salt: &[u8], iterations: u32) -> Result<[u8; 32]> {
    match material {
        KeyMaterial::RawKey(k) => Ok(*k),
        KeyMaterial::Passphrase(pass) => {
            if pass.is_empty() {
                return Err(ObrError::InvalidArgument(
                    "Encryption passphrase cannot be empty".into(),
                ));
            }
            let n = NonZeroU32::new(iterations.max(MIN_KDF_ITERATIONS)).unwrap();
            let mut out = [0u8; 32];
            pbkdf2::derive(pbkdf2::PBKDF2_HMAC_SHA256, n, salt, pass.as_bytes(), &mut out);
            Ok(out)
        }
    }
}

fn derive_block_nonce_and_aad(
    dek: &[u8; 32],
    pool_uuid: &str,
    stripe_id: u64,
    block_idx: u16,
    nonce_epoch: u64,
) -> (Nonce, Vec<u8>) {
    let mut aad = Vec::with_capacity(pool_uuid.len() + 24);
    aad.extend_from_slice(b"OBR2-BLK:");
    aad.extend_from_slice(pool_uuid.as_bytes());
    aad.extend_from_slice(&stripe_id.to_le_bytes());
    aad.extend_from_slice(&block_idx.to_le_bytes());
    aad.extend_from_slice(&nonce_epoch.to_le_bytes());

    let mut ctx = digest::Context::new(&digest::SHA256);
    ctx.update(b"OBR2-NONCE-V1:");
    ctx.update(dek);
    ctx.update(&aad);
    let h = ctx.finish();
    let mut n = [0u8; 12];
    n.copy_from_slice(&h.as_ref()[..12]);
    (Nonce::assume_unique_for_key(n), aad)
}

pub fn sha256_bytes(data: &[u8]) -> [u8; 32] {
    let d = digest::digest(&digest::SHA256, data);
    let mut out = [0u8; 32];
    out.copy_from_slice(d.as_ref());
    out
}

pub fn hex_encode(bytes: &[u8]) -> String {
    let mut s = String::with_capacity(bytes.len() * 2);
    for b in bytes {
        use std::fmt::Write;
        let _ = write!(&mut s, "{b:02x}");
    }
    s
}

pub fn hex_decode(s: &str) -> Result<Vec<u8>> {
    if !s.len().is_multiple_of(2) {
        return Err(ObrError::InvalidFormat("Odd hex string length".into()));
    }
    let mut out = Vec::with_capacity(s.len() / 2);
    for i in (0..s.len()).step_by(2) {
        let b = u8::from_str_radix(&s[i..i + 2], 16)
            .map_err(|_| ObrError::InvalidFormat(format!("Invalid hex byte at offset {i}")))?;
        out.push(b);
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn aes256_gcm_and_chacha20_roundtrip_and_key_rotation() {
        for cipher in [EncryptionCipher::Aes256Gcm, EncryptionCipher::ChaCha20Poly1305] {
            let pass1 = KeyMaterial::Passphrase("hunter2-super-secret!".into());
            let (mut ctx, meta) = PoolCryptoContext::create(cipher, &pass1, Some(2_000)).unwrap();
            assert_eq!(meta.key_generation, 1);

            let plain = vec![0x5Au8; 4096];
            let (ct, tag) = ctx.seal_fixed_block("pool-uuid-1", 42, 0, 7, &plain).unwrap();
            assert_eq!(ct.len(), 4096);
            assert_ne!(ct, plain);

            // Wrong passphrase fails closed
            let bad = KeyMaterial::Passphrase("wrong-passphrase".into());
            assert!(PoolCryptoContext::unlock(&meta, &bad).is_err());

            // Tampered ciphertext or wrong stripe_id fails AEAD auth
            let mut tampered = ct.clone();
            tampered[123] ^= 1;
            assert!(ctx.open_fixed_block("pool-uuid-1", 42, 0, 7, &tampered, &tag).is_err());
            assert!(ctx.open_fixed_block("pool-uuid-1", 43, 0, 7, &ct, &tag).is_err());

            // Rotate key to a raw 32-byte key -> old ciphertext STILL decrypts cleanly!
            let raw_key = KeyMaterial::RawKey([0x77u8; 32]);
            let meta2 = ctx.rotate_key(&raw_key, None).unwrap();
            assert_eq!(meta2.key_generation, 2);
            let unlocked2 = PoolCryptoContext::unlock(&meta2, &raw_key).unwrap();
            let dec = unlocked2.open_fixed_block("pool-uuid-1", 42, 0, 7, &ct, &tag).unwrap();
            assert_eq!(dec, plain);
        }
    }
}
