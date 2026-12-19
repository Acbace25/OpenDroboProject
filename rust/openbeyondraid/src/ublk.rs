//! Pure-Rust Linux `ublk` geometry & command dispatcher over any [`BlockPool`].
//!
//! Maps `UBLK_IO_OP_*`-style requests (`Read`, `Write`, `Flush`, `Discard`, `WriteZeroes`)
//! onto an `OBR1` or `OBR2` [`BlockPool`] using checked 512-byte sector-to-byte arithmetic.
//! This crate owns only the userspace command mapping; attaching a kernel `/dev/ublk-control`
//! `io_uring` loop is left to a platform-specific daemon wrapper.

use crate::block_pool::BlockPool;
use crate::error::{ObrError, Result};

pub const UBLK_SECTOR_BYTES: u64 = 512;

fn sector_to_offset(start_sector: u64) -> Result<u64> {
    start_sector
        .checked_mul(UBLK_SECTOR_BYTES)
        .ok_or_else(|| ObrError::InvalidArgument("ublk start_sector byte offset overflow".into()))
}

fn sectors_to_len_u64(nr_sectors: u32) -> Result<u64> {
    u64::from(nr_sectors)
        .checked_mul(UBLK_SECTOR_BYTES)
        .ok_or_else(|| ObrError::InvalidArgument("ublk nr_sectors byte length overflow".into()))
}

fn sectors_to_len_usize(nr_sectors: u32) -> Result<usize> {
    let bytes = sectors_to_len_u64(nr_sectors)?;
    usize::try_from(bytes)
        .map_err(|_| ObrError::InvalidArgument("ublk length exceeds usize".into()))
}

/// Configuration derived from a [`BlockPool`] for creating a Linux `ublk` device.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct UblkDeviceGeometry {
    pub dev_sectors: u64,
    pub logical_block_size: u32,
    pub physical_block_size: u32,
    pub max_io_buf_bytes: u32,
    pub nr_hw_queues: u16,
    pub queue_depth: u16,
    pub read_only: bool,
    pub supports_discard: bool,
    pub supports_fua: bool,
}

impl UblkDeviceGeometry {
    pub fn from_pool<P: BlockPool>(pool: &P, nr_hw_queues: u16, queue_depth: u16) -> Self {
        let bs = pool.block_size();
        Self {
            dev_sectors: pool.virtual_size() / UBLK_SECTOR_BYTES,
            logical_block_size: UBLK_SECTOR_BYTES as u32,
            physical_block_size: bs,
            max_io_buf_bytes: 512 * 1024,
            nr_hw_queues: nr_hw_queues.max(1),
            queue_depth: queue_depth.max(16),
            read_only: pool.is_read_only(),
            supports_discard: !pool.is_read_only(),
            supports_fua: !pool.is_read_only(),
        }
    }
}

/// Logical Linux `ublk` I/O operation (mirrors `linux/ublk_cmd.h` `UBLK_IO_OP_*`).
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum UblkOp<'a> {
    Read { start_sector: u64, nr_sectors: u32 },
    Write { start_sector: u64, data: &'a [u8], fua: bool },
    Flush,
    Discard { start_sector: u64, nr_sectors: u32 },
    WriteZeroes { start_sector: u64, nr_sectors: u32 },
}

/// Result of dispatching a single `ublk` I/O command against a [`BlockPool`].
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum UblkCompletion {
    ReadData(Vec<u8>),
    BytesProcessed(usize),
}

/// Dispatch a `ublk` queue operation onto any `OBR1` or `OBR2` [`BlockPool`].
pub fn dispatch_ublk_op<P: BlockPool>(pool: &mut P, op: UblkOp<'_>) -> Result<UblkCompletion> {
    match op {
        UblkOp::Read {
            start_sector,
            nr_sectors,
        } => {
            let off = sector_to_offset(start_sector)?;
            let len = sectors_to_len_usize(nr_sectors)?;
            Ok(UblkCompletion::ReadData(pool.read_bytes(off, len)?))
        }
        UblkOp::Write {
            start_sector,
            data,
            fua,
        } => {
            let off = sector_to_offset(start_sector)?;
            pool.write_bytes(off, data)?;
            if fua {
                pool.flush()?;
            }
            Ok(UblkCompletion::BytesProcessed(data.len()))
        }
        UblkOp::Flush => {
            pool.flush()?;
            Ok(UblkCompletion::BytesProcessed(0))
        }
        UblkOp::Discard {
            start_sector,
            nr_sectors,
        } => {
            let off = sector_to_offset(start_sector)?;
            let len = sectors_to_len_u64(nr_sectors)?;
            pool.trim_bytes(off, len)?;
            let len_usize = usize::try_from(len)
                .map_err(|_| ObrError::InvalidArgument("discard length exceeds usize".into()))?;
            Ok(UblkCompletion::BytesProcessed(len_usize))
        }
        UblkOp::WriteZeroes {
            start_sector,
            nr_sectors,
        } => {
            let off = sector_to_offset(start_sector)?;
            let len = sectors_to_len_usize(nr_sectors)?;
            let bs = u64::from(pool.block_size());
            if off % bs == 0 && (len as u64) % bs == 0 {
                pool.trim_bytes(off, len as u64)?;
            } else {
                let zeros = vec![0u8; len];
                pool.write_bytes(off, &zeros)?;
            }
            Ok(UblkCompletion::BytesProcessed(len))
        }
    }
}
