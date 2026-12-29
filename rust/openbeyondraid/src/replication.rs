//! Native `obr send` / `obr receive` snapshot replication stream engine (`OBR2SEND` v1).
//!
//! Enables ZFS-style full and incremental block-level replication between any two `OBR2` pools —
//! even across completely different drive counts, drive sizes, redundancy levels (`SDR` -> `QDR`),
//! or encryption/compression policies!
//!
//! ## Wire Format (`OBR2SEND` v1)
//! 1. **8-byte magic:** `"OBR2SEND"`
//! 2. **4-byte version:** `1u32` (LE)
//! 3. **4-byte header JSON length + JSON [`ReplicationHeader`]**
//! 4. **Zero or more typed stripe records:**
//!    - `0x01` (`WriteStripe`): `u64 stripe_id`, `u16 k`, `u32 data_len`, `u32 crc32c`, `[u8; data_len]`
//!    - `0x02` (`DeleteStripe` / TRIM): `u64 stripe_id`
//! 5. **Trailer (`33` bytes):** `0xFF` sentinel + 32-byte **SHA-256** digest over all preceding bytes.

use std::collections::BTreeSet;
use std::io::{Read, Write};

use ring::digest;
use serde::{Deserialize, Serialize};

use crate::block_pool::BlockPool;
use crate::error::{ObrError, Result};
use crate::obr2::Obr2Pool;
use crate::parity::crc32c;

pub const OBR2_SEND_MAGIC: &[u8; 8] = b"OBR2SEND";
pub const OBR2_SEND_VERSION: u32 = 1;

const REC_WRITE_STRIPE: u8 = 0x01;
const REC_DELETE_STRIPE: u8 = 0x02;
const REC_TRAILER: u8 = 0xFF;

/// Self-describing metadata header at the start of an `OBR2SEND` stream.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ReplicationHeader {
    pub source_pool_uuid: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub dataset_name: Option<String>,
    pub snapshot_name: String,
    pub incremental_base: Option<String>,
    pub source_generation: u64,
    pub block_size: u32,
    pub virtual_size: u64,
    pub stripe_records: u64,
    pub deleted_records: u64,
}

/// Summary returned after serializing a full or incremental `OBR2SEND` stream.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SendStreamReport {
    pub snapshot_name: String,
    pub incremental_base: Option<String>,
    pub stripes_sent: u64,
    pub stripes_deleted: u64,
    pub payload_bytes: u64,
    pub stream_bytes: u64,
    pub sha256_hex: String,
}

/// Summary returned after verifying and applying an `OBR2SEND` stream onto a destination pool.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ReceiveStreamReport {
    pub source_pool_uuid: String,
    pub snapshot_name: String,
    pub incremental_base: Option<String>,
    pub stripes_written: u64,
    pub stripes_deleted: u64,
    pub payload_bytes: u64,
    pub verified_sha256: String,
    pub destination_generation: u64,
}

struct HashingWriter<W: Write> {
    inner: W,
    hasher: digest::Context,
    written: u64,
}

impl<W: Write> HashingWriter<W> {
    fn new(inner: W) -> Self {
        Self {
            inner,
            hasher: digest::Context::new(&digest::SHA256),
            written: 0,
        }
    }

    fn write_all_hashed(&mut self, buf: &[u8]) -> Result<()> {
        self.inner.write_all(buf)?;
        self.hasher.update(buf);
        self.written += buf.len() as u64;
        Ok(())
    }

    fn finish_with_trailer(mut self) -> Result<(u64, String)> {
        let digest = self.hasher.finish();
        let mut sha = [0u8; 32];
        sha.copy_from_slice(digest.as_ref());
        self.inner.write_all(&[REC_TRAILER])?;
        self.inner.write_all(&sha)?;
        self.inner.flush()?;
        self.written += 33;
        Ok((self.written, crate::crypto::hex_encode(&sha)))
    }
}

struct HashingReader<R: Read> {
    inner: R,
    hasher: digest::Context,
}

impl<R: Read> HashingReader<R> {
    fn new(inner: R) -> Self {
        Self {
            inner,
            hasher: digest::Context::new(&digest::SHA256),
        }
    }

    fn read_exact_hashed(&mut self, buf: &mut [u8]) -> Result<()> {
        self.inner.read_exact(buf)?;
        self.hasher.update(buf);
        Ok(())
    }

    fn read_u8_raw(&mut self) -> Result<u8> {
        let mut b = [0u8; 1];
        self.inner.read_exact(&mut b)?;
        Ok(b[0])
    }

    fn update_hash(&mut self, buf: &[u8]) {
        self.hasher.update(buf);
    }

    fn verify_trailer_sha256(mut self) -> Result<String> {
        let mut expected = [0u8; 32];
        self.inner.read_exact(&mut expected)?;
        let actual = self.hasher.finish();
        if actual.as_ref() != expected {
            return Err(ObrError::Integrity(
                "OBR2SEND replication stream SHA-256 trailer verification failed".into(),
            ));
        }
        Ok(crate::crypto::hex_encode(&expected))
    }
}

/// Serialize a snapshot (full, or incremental relative to `incremental_base`) into `writer`.
pub fn send_snapshot_stream<W: Write>(
    pool: &Obr2Pool,
    snapshot_name: &str,
    incremental_base: Option<&str>,
    writer: W,
) -> Result<SendStreamReport> {
    let target = pool.snapshot_by_name(snapshot_name).ok_or_else(|| {
        ObrError::InvalidArgument(format!("Snapshot '{snapshot_name}' does not exist"))
    })?;
    let base = match incremental_base {
        Some(bname) => Some(pool.snapshot_by_name(bname).ok_or_else(|| {
            ObrError::InvalidArgument(format!("Incremental base snapshot '{bname}' does not exist"))
        })?),
        None => None,
    };

    let mut to_send: Vec<u64> = Vec::new();
    let mut to_delete: Vec<u64> = Vec::new();

    if let Some(b) = base {
        let all_ids: BTreeSet<u64> = target
            .stripes
            .keys()
            .chain(b.stripes.keys())
            .copied()
            .collect();
        for sid in all_ids {
            match (b.stripes.get(&sid), target.stripes.get(&sid)) {
                (Some(old_st), Some(new_st)) => {
                    if old_st != new_st {
                        to_send.push(sid);
                    }
                }
                (None, Some(_)) => to_send.push(sid),
                (Some(_), None) => to_delete.push(sid),
                (None, None) => {}
            }
        }
    } else {
        to_send.extend(target.stripes.keys().copied());
    }

    let hdr = ReplicationHeader {
        source_pool_uuid: pool.pool_uuid().to_string(),
        dataset_name: None,
        snapshot_name: target.name.clone(),
        incremental_base: incremental_base.map(str::to_string),
        source_generation: target.generation,
        block_size: pool.block_size(),
        virtual_size: target.virtual_size,
        stripe_records: to_send.len() as u64,
        deleted_records: to_delete.len() as u64,
    };
    let hdr_json = serde_json::to_vec(&hdr)?;

    let mut hw = HashingWriter::new(writer);
    hw.write_all_hashed(OBR2_SEND_MAGIC)?;
    hw.write_all_hashed(&OBR2_SEND_VERSION.to_le_bytes())?;
    hw.write_all_hashed(&(hdr_json.len() as u32).to_le_bytes())?;
    hw.write_all_hashed(&hdr_json)?;

    let mut payload_bytes = 0u64;
    for &sid in &to_send {
        let (blocks, _notes) = pool.read_snapshot_stripe(snapshot_name, sid)?;
        let k = u16::try_from(blocks.len())
            .map_err(|_| ObrError::InvalidFormat("Stripe k overflow".into()))?;
        let mut flat = Vec::with_capacity(blocks.len() * (pool.block_size() as usize));
        for blk in &blocks {
            flat.extend_from_slice(blk);
        }
        let rec_crc = crc32c(&flat);
        hw.write_all_hashed(&[REC_WRITE_STRIPE])?;
        hw.write_all_hashed(&sid.to_le_bytes())?;
        hw.write_all_hashed(&k.to_le_bytes())?;
        hw.write_all_hashed(&(flat.len() as u32).to_le_bytes())?;
        hw.write_all_hashed(&rec_crc.to_le_bytes())?;
        hw.write_all_hashed(&flat)?;
        payload_bytes += flat.len() as u64;
    }

    for &sid in &to_delete {
        hw.write_all_hashed(&[REC_DELETE_STRIPE])?;
        hw.write_all_hashed(&sid.to_le_bytes())?;
    }

    let (stream_bytes, sha256_hex) = hw.finish_with_trailer()?;
    Ok(SendStreamReport {
        snapshot_name: hdr.snapshot_name,
        incremental_base: hdr.incremental_base,
        stripes_sent: to_send.len() as u64,
        stripes_deleted: to_delete.len() as u64,
        payload_bytes,
        stream_bytes,
        sha256_hex,
    })
}

/// Verify and apply a full or incremental `OBR2SEND` replication stream onto `dest_pool`,
/// automatically creating the replicated CoW snapshot bookmark on completion.
pub fn receive_snapshot_stream<R: Read>(
    dest_pool: &mut Obr2Pool,
    reader: R,
) -> Result<ReceiveStreamReport> {
    let mut hr = HashingReader::new(reader);
    let mut magic = [0u8; 8];
    hr.read_exact_hashed(&mut magic)?;
    if &magic != OBR2_SEND_MAGIC {
        return Err(ObrError::InvalidFormat("Invalid OBR2SEND replication stream magic".into()));
    }
    let mut ver_b = [0u8; 4];
    hr.read_exact_hashed(&mut ver_b)?;
    let ver = u32::from_le_bytes(ver_b);
    if ver != OBR2_SEND_VERSION {
        return Err(ObrError::InvalidFormat(format!(
            "Unsupported OBR2SEND version {ver}"
        )));
    }
    let mut hlen_b = [0u8; 4];
    hr.read_exact_hashed(&mut hlen_b)?;
    let hlen = u32::from_le_bytes(hlen_b) as usize;
    if hlen == 0 || hlen > 1024 * 1024 {
        return Err(ObrError::InvalidFormat("Invalid OBR2SEND header length".into()));
    }
    let mut hdr_raw = vec![0u8; hlen];
    hr.read_exact_hashed(&mut hdr_raw)?;
    let hdr: ReplicationHeader = serde_json::from_slice(&hdr_raw)?;

    if hdr.block_size != dest_pool.block_size() {
        return Err(ObrError::InvalidArgument(format!(
            "Replication block_size mismatch: stream has {} B, destination pool has {} B",
            hdr.block_size,
            dest_pool.block_size()
        )));
    }
    if let Some(ref base_name) = hdr.incremental_base {
        if dest_pool.snapshot_by_name(base_name).is_none() {
            return Err(ObrError::InvalidArgument(format!(
                "Incremental replication requires base snapshot '{base_name}' on destination pool"
            )));
        }
    }

    // Buffer and verify every record + whole-stream SHA-256 BEFORE mutating dest_pool (fail-closed!)
    let bs = hdr.block_size as usize;
    let mut staged_writes: Vec<(u64, Vec<Vec<u8>>)> = Vec::new();
    let mut staged_deletes: Vec<u64> = Vec::new();
    let mut payload_bytes = 0u64;

    loop {
        let tag = hr.read_u8_raw()?;
        if tag == REC_TRAILER {
            break;
        }
        hr.update_hash(&[tag]);
        match tag {
            REC_WRITE_STRIPE => {
                let mut meta = [0u8; 18]; // sid(8) + k(2) + len(4) + crc(4)
                hr.read_exact_hashed(&mut meta)?;
                let sid = u64::from_le_bytes(meta[0..8].try_into().unwrap());
                let k = u16::from_le_bytes(meta[8..10].try_into().unwrap()) as usize;
                let data_len = u32::from_le_bytes(meta[10..14].try_into().unwrap()) as usize;
                let expected_crc = u32::from_le_bytes(meta[14..18].try_into().unwrap());
                if k == 0 || data_len != k.saturating_mul(bs) {
                    return Err(ObrError::InvalidFormat(format!(
                        "Malformed replication write record for stripe {sid}: k={k}, len={data_len}, bs={bs}"
                    )));
                }
                let mut flat = vec![0u8; data_len];
                hr.read_exact_hashed(&mut flat)?;
                if crc32c(&flat) != expected_crc {
                    return Err(ObrError::Integrity(format!(
                        "Replication stream CRC32C mismatch on stripe {sid}"
                    )));
                }
                let blocks: Vec<Vec<u8>> = flat.chunks_exact(bs).map(|c| c.to_vec()).collect();
                payload_bytes += data_len as u64;
                staged_writes.push((sid, blocks));
            }
            REC_DELETE_STRIPE => {
                let mut sid_b = [0u8; 8];
                hr.read_exact_hashed(&mut sid_b)?;
                staged_deletes.push(u64::from_le_bytes(sid_b));
            }
            other => {
                return Err(ObrError::InvalidFormat(format!(
                    "Unknown OBR2SEND record tag 0x{other:02x}"
                )));
            }
        }
    }

    let verified_sha256 = hr.verify_trailer_sha256()?;

    // Apply verified writes & deletes to destination pool, then bookmark the received snapshot!
    if !staged_writes.is_empty() {
        dest_pool.write_stripes_batch(&staged_writes)?;
    }
    for &sid in &staged_deletes {
        let _ = dest_pool.trim_stripe(sid)?;
    }
    // Replace existing snapshot of the same name if re-receiving, otherwise create fresh bookmark
    if dest_pool.snapshot_by_name(&hdr.snapshot_name).is_some() {
        let _ = dest_pool.delete_snapshot(&hdr.snapshot_name)?;
    }
    dest_pool.create_snapshot(&hdr.snapshot_name)?;

    Ok(ReceiveStreamReport {
        source_pool_uuid: hdr.source_pool_uuid,
        snapshot_name: hdr.snapshot_name,
        incremental_base: hdr.incremental_base,
        stripes_written: staged_writes.len() as u64,
        stripes_deleted: staged_deletes.len() as u64,
        payload_bytes,
        verified_sha256,
        destination_generation: dest_pool.generation(),
    })
}
