//! Append-Only Intent Log / SLOG Ring (`OBR2WAL1`) & Batched Parallel 2-Barrier TXG Commit Engine.
//!
//! Solves the serial per-chunk `fsync` bottleneck on spinning disks and SSDs:
//! - Small synchronous writes append sequentially to an `OBR2WAL1` CRC32C-framed intent log
//!   (1 sequential `sync_data()` per sync write, or batched across concurrent callers).
//! - Dirty stripes accumulate inside a Transaction Group (`TxgBatcher`) and flush to the
//!   main `Obr2Pool` in ONE atomic CoW generation (`write_stripes_batch`), collapsing
//!   hundreds of random per-write barriers into a single TXG commit!
//! - On power loss before TXG flush, `Obr2WalRing::recover_uncommitted()` replays every
//!   CRC32C-valid committed-to-WAL record cleanly and stops deterministically at any torn tail.

use std::collections::BTreeMap;
use std::fs::{File, OpenOptions};
use std::io::{Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

use crate::block_pool::BlockPool;
use crate::error::{ObrError, Result};
use crate::obr2::Obr2Pool;
use crate::parity::crc32c;

pub const OBR2_WAL_MAGIC: &[u8; 8] = b"OBR2WAL1";
const WAL_REC_HEADER_SIZE: usize = 32;

/// Operation kind stored inside an `OBR2WAL1` record.
#[repr(u8)]
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum WalOpKind {
    WriteBlock = 1,
    TrimRange = 2,
    TxgCheckpoint = 3,
}

impl WalOpKind {
    fn from_u8(v: u8) -> Option<Self> {
        match v {
            1 => Some(Self::WriteBlock),
            2 => Some(Self::TrimRange),
            3 => Some(Self::TxgCheckpoint),
            _ => None,
        }
    }
}

/// One CRC32C-verified intent log record recovered from `OBR2WAL1`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct WalRecord {
    pub txg_id: u64,
    pub seq: u64,
    pub op: WalOpKind,
    pub logical_offset: u64,
    pub payload: Vec<u8>,
}

/// Summary returned after replaying an `OBR2WAL1` intent log onto a pool.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct WalRecoveryReport {
    pub records_scanned: usize,
    pub records_replayed: usize,
    pub last_checkpoint_txg: u64,
    pub torn_tail_bytes_ignored: u64,
}

/// Summary returned after flushing a batched Transaction Group (TXG).
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct TxgFlushReport {
    pub txg_id: u64,
    pub blocks_committed: usize,
    pub bytes_committed: u64,
    pub trims_applied: usize,
    pub pool_generation: u64,
}

/// Append-only CRC32C-framed intent log / SLOG device (`OBR2WAL1`).
pub struct Obr2WalRing {
    path: PathBuf,
    file: File,
    next_seq: u64,
    fsync: bool,
}

impl Obr2WalRing {
    pub fn open_or_create<P: AsRef<Path>>(path: P, fsync: bool) -> Result<Self> {
        let p = path.as_ref().to_path_buf();
        let mut file = OpenOptions::new()
            .read(true)
            .write(true)
            .create(true)
            .truncate(false)
            .open(&p)?;
        let len = file.metadata()?.len();
        if len == 0 {
            file.write_all(OBR2_WAL_MAGIC)?;
            if fsync {
                file.sync_all()?;
            }
        } else {
            let mut magic = [0u8; 8];
            file.seek(SeekFrom::Start(0))?;
            file.read_exact(&mut magic)?;
            if &magic != OBR2_WAL_MAGIC {
                return Err(ObrError::InvalidFormat(format!(
                    "Invalid OBR2WAL1 magic in {}",
                    p.display()
                )));
            }
        }
        let mut wal = Self {
            path: p,
            file,
            next_seq: 1,
            fsync,
        };
        let (recs, _) = wal.scan_all_records()?;
        if let Some(last) = recs.last() {
            wal.next_seq = last.seq + 1;
        }
        Ok(wal)
    }

    pub fn path(&self) -> &Path {
        &self.path
    }

    /// Append one CRC32C-framed intent record sequentially to the WAL/SLOG file.
    pub fn append(&mut self, txg_id: u64, op: WalOpKind, logical_offset: u64, payload: &[u8]) -> Result<u64> {
        let seq = self.next_seq;
        let payload_len = u32::try_from(payload.len())
            .map_err(|_| ObrError::InvalidArgument("WAL payload exceeds 4 GiB".into()))?;
        let mut hdr = [0u8; WAL_REC_HEADER_SIZE];
        hdr[0..8].copy_from_slice(&txg_id.to_le_bytes());
        hdr[8..16].copy_from_slice(&seq.to_le_bytes());
        hdr[16..24].copy_from_slice(&logical_offset.to_le_bytes());
        hdr[24..28].copy_from_slice(&payload_len.to_le_bytes());
        hdr[28] = op as u8;
        let mut check_buf = Vec::with_capacity(29 + payload.len());
        check_buf.extend_from_slice(&hdr[..29]);
        check_buf.extend_from_slice(payload);
        let crc = crc32c(&check_buf);
        hdr[29..32].copy_from_slice(&crc.to_le_bytes()[..3]);
        // Store full 32-bit CRC trailer right after payload for strict end-to-end torn-write detection.
        self.file.seek(SeekFrom::End(0))?;
        self.file.write_all(&hdr)?;
        self.file.write_all(payload)?;
        self.file.write_all(&crc.to_le_bytes())?;
        if self.fsync {
            self.file.sync_data()?;
        }
        self.next_seq += 1;
        Ok(seq)
    }

    /// Record a durable checkpoint marker once a TXG has committed to the pool superblock.
    pub fn record_checkpoint(&mut self, txg_id: u64) -> Result<u64> {
        self.append(txg_id, WalOpKind::TxgCheckpoint, 0, &[])
    }

    /// Reset/truncate the WAL cleanly after a durable TXG commit so the ring stays compact.
    pub fn truncate_after_checkpoint(&mut self) -> Result<()> {
        self.file.set_len(8)?;
        self.file.seek(SeekFrom::Start(0))?;
        self.file.write_all(OBR2_WAL_MAGIC)?;
        if self.fsync {
            self.file.sync_all()?;
        }
        Ok(())
    }

    /// Scan all intact CRC32C-valid records, stopping safely at the first torn tail record.
    pub fn scan_all_records(&mut self) -> Result<(Vec<WalRecord>, u64)> {
        let total_len = self.file.metadata()?.len();
        if total_len < 8 {
            return Ok((Vec::new(), total_len));
        }
        self.file.seek(SeekFrom::Start(8))?;
        let mut pos = 8u64;
        let mut out = Vec::new();
        while pos + (WAL_REC_HEADER_SIZE as u64) + 4 <= total_len {
            let mut hdr = [0u8; WAL_REC_HEADER_SIZE];
            if self.file.read_exact(&mut hdr).is_err() {
                break;
            }
            let txg_id = u64::from_le_bytes(hdr[0..8].try_into().unwrap());
            let seq = u64::from_le_bytes(hdr[8..16].try_into().unwrap());
            let logical_offset = u64::from_le_bytes(hdr[16..24].try_into().unwrap());
            let plen = u32::from_le_bytes(hdr[24..28].try_into().unwrap()) as usize;
            let Some(op) = WalOpKind::from_u8(hdr[28]) else {
                break;
            };
            let rec_total = (WAL_REC_HEADER_SIZE as u64)
                .saturating_add(plen as u64)
                .saturating_add(4);
            if pos.saturating_add(rec_total) > total_len {
                break; // torn tail
            }
            let mut payload = vec![0u8; plen];
            if self.file.read_exact(&mut payload).is_err() {
                break;
            }
            let mut crc_bytes = [0u8; 4];
            if self.file.read_exact(&mut crc_bytes).is_err() {
                break;
            }
            let stored_crc = u32::from_le_bytes(crc_bytes);
            let mut check_buf = Vec::with_capacity(29 + plen);
            check_buf.extend_from_slice(&hdr[..29]);
            check_buf.extend_from_slice(&payload);
            if crc32c(&check_buf) != stored_crc {
                break; // torn / corrupted tail stops replay cleanly
            }
            out.push(WalRecord {
                txg_id,
                seq,
                op,
                logical_offset,
                payload,
            });
            pos += rec_total;
        }
        Ok((out, total_len.saturating_sub(pos)))
    }

    /// Replay every uncommitted WAL record (after the highest `TxgCheckpoint`) into `pool`!
    pub fn recover_into_pool(&mut self, pool: &mut Obr2Pool) -> Result<WalRecoveryReport> {
        let (recs, torn) = self.scan_all_records()?;
        let last_cp = recs
            .iter()
            .filter(|r| r.op == WalOpKind::TxgCheckpoint)
            .map(|r| r.txg_id)
            .max()
            .unwrap_or(0);
        let mut replayed = 0usize;
        let mut batcher = TxgBatcher::new(last_cp + 1);
        for rec in &recs {
            if rec.txg_id <= last_cp {
                continue;
            }
            match rec.op {
                WalOpKind::WriteBlock => {
                    batcher.stage_block(rec.logical_offset, rec.payload.clone());
                    replayed += 1;
                }
                WalOpKind::TrimRange => {
                    if rec.payload.len() == 8 {
                        let len = u64::from_le_bytes(rec.payload[..8].try_into().unwrap());
                        batcher.stage_trim(rec.logical_offset, len);
                        replayed += 1;
                    }
                }
                WalOpKind::TxgCheckpoint => {}
            }
        }
        if replayed > 0 {
            let fl = batcher.flush_to_pool(pool, None)?;
            self.record_checkpoint(fl.txg_id)?;
        }
        Ok(WalRecoveryReport {
            records_scanned: recs.len(),
            records_replayed: replayed,
            last_checkpoint_txg: last_cp,
            torn_tail_bytes_ignored: torn,
        })
    }
}

/// Coalescing Transaction Group (`TXG`) batcher that collapses many writes into ONE atomic CoW commit!
#[derive(Debug, Default)]
pub struct TxgBatcher {
    current_txg: u64,
    dirty_blocks: BTreeMap<u64, Vec<u8>>, // block_idx -> full block bytes
    pending_trims: Vec<(u64, u64)>,       // (offset, len)
}

impl TxgBatcher {
    pub fn new(start_txg: u64) -> Self {
        Self {
            current_txg: start_txg.max(1),
            dirty_blocks: BTreeMap::new(),
            pending_trims: Vec::new(),
        }
    }

    pub fn pending_block_count(&self) -> usize {
        self.dirty_blocks.len()
    }

    /// Stage a full block write into the current TXG (overwriting any earlier dirty copy in O(log N)).
    pub fn stage_block(&mut self, block_idx: u64, block_bytes: Vec<u8>) {
        self.dirty_blocks.insert(block_idx, block_bytes);
    }

    /// Stage a block write AND persist it immediately to an optional SLOG/WAL ring for sync durability!
    pub fn stage_block_sync(
        &mut self,
        block_idx: u64,
        block_bytes: Vec<u8>,
        wal: &mut Obr2WalRing,
    ) -> Result<u64> {
        let seq = wal.append(self.current_txg, WalOpKind::WriteBlock, block_idx, &block_bytes)?;
        self.dirty_blocks.insert(block_idx, block_bytes);
        Ok(seq)
    }

    pub fn stage_trim(&mut self, byte_offset: u64, byte_len: u64) {
        self.pending_trims.push((byte_offset, byte_len));
    }

    /// Commit ALL buffered dirty blocks in ONE atomic `Obr2Pool::write_stripes_batch` generation!
    pub fn flush_to_pool(
        &mut self,
        pool: &mut Obr2Pool,
        wal: Option<&mut Obr2WalRing>,
    ) -> Result<TxgFlushReport> {
        let txg_id = self.current_txg;
        let blocks = std::mem::take(&mut self.dirty_blocks);
        let trims = std::mem::take(&mut self.pending_trims);
        let bs = u64::from(pool.block_size());
        let blocks_committed = blocks.len();
        let bytes_committed = (blocks_committed as u64).saturating_mul(bs);

        if !blocks.is_empty() {
            let batch: Vec<(u64, Vec<Vec<u8>>)> = blocks
                .into_iter()
                .map(|(sid, data)| (sid, vec![data]))
                .collect();
            pool.write_stripes_batch(&batch)?;
        }
        let mut trims_applied = 0usize;
        for (off, len) in trims {
            trims_applied += pool.trim_bytes(off, len)?;
        }
        if let Some(w) = wal {
            w.record_checkpoint(txg_id)?;
            w.truncate_after_checkpoint()?;
        }
        self.current_txg += 1;
        Ok(TxgFlushReport {
            txg_id,
            blocks_committed,
            bytes_committed,
            trims_applied,
            pool_generation: pool.generation(),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn wal_slog_crash_recovery_replays_intact_records_and_ignores_torn_tail() {
        let tmp = tempfile::tempdir().unwrap();
        let disks: Vec<PathBuf> = (0..3)
            .map(|i| {
                let p = tmp.path().join(format!("d{i}.img"));
                let f = File::create(&p).unwrap();
                f.set_len(8 * 1024 * 1024).unwrap();
                p
            })
            .collect();
        let mut pool = Obr2Pool::create(&disks, 1, 4096, Some(1024 * 1024), false).unwrap();
        let wal_path = tmp.path().join("slog.wal");
        let mut wal = Obr2WalRing::open_or_create(&wal_path, false).unwrap();
        let mut txg = TxgBatcher::new(1);

        let b0 = vec![0xAAu8; 4096];
        let b1 = vec![0xBBu8; 4096];
        txg.stage_block_sync(0, b0.clone(), &mut wal).unwrap();
        txg.stage_block_sync(1, b1.clone(), &mut wal).unwrap();
        // Simulate power cut BEFORE TXG flush + append 17 bytes of torn garbage!
        drop(txg);
        drop(wal);
        let mut f = OpenOptions::new().append(true).open(&wal_path).unwrap();
        f.write_all(&[0xDE, 0xAD, 0xBE, 0xEF, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13]).unwrap();
        drop(f);

        let mut wal2 = Obr2WalRing::open_or_create(&wal_path, false).unwrap();
        let rec = wal2.recover_into_pool(&mut pool).unwrap();
        assert_eq!(rec.records_replayed, 2);
        assert_eq!(rec.torn_tail_bytes_ignored, 17);
        assert_eq!(pool.read_bytes(0, 4096).unwrap(), b0);
        assert_eq!(pool.read_bytes(4096, 4096).unwrap(), b1);
    }
}
