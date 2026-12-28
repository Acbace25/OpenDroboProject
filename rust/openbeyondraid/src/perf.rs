//! Multi-threaded Cauchy Reed-Solomon parity (`rayon`), tunable I/O scheduler config,
//! live performance telemetry (IOPS, p50/p95/p99 latency), and mixed-workload benchmarking.

use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Mutex;
use std::time::Instant;

use rayon::prelude::*;
use serde::{Deserialize, Serialize};

use crate::block_pool::BlockPool;
use crate::error::{ObrError, Result};
use crate::parity::{cauchy_encode, cauchy_recover_data, crc32c};

/// Tunable I/O scheduler & parallelism parameters persisted in `OBR2MET2`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct IoSchedulerConfig {
    /// Target maximum concurrent I/O operations in flight (`1..=256`).
    pub queue_depth: u16,
    /// Sequential write coalescing window in blocks (`1..=64`).
    pub coalesce_window_blocks: u16,
    /// Maximum inflight batch bytes before flushing (`64 KiB..=128 MiB`).
    pub max_inflight_bytes: u64,
    /// Number of parallel threads for multi-stripe parity (`0` = auto / all CPU cores).
    pub parallel_parity_threads: u16,
    /// Promote hot blocks to `FastSsd` tier after this many reads (`0` = manual only).
    pub auto_promote_read_threshold: u32,
}

impl Default for IoSchedulerConfig {
    fn default() -> Self {
        Self {
            queue_depth: 32,
            coalesce_window_blocks: 8,
            max_inflight_bytes: 8 * 1024 * 1024,
            parallel_parity_threads: 0,
            auto_promote_read_threshold: 0,
        }
    }
}

impl IoSchedulerConfig {
    pub fn validate(&self) -> Result<()> {
        if !(1..=256).contains(&self.queue_depth) {
            return Err(ObrError::InvalidArgument(format!(
                "queue_depth ({}) must be in 1..=256",
                self.queue_depth
            )));
        }
        if !(1..=64).contains(&self.coalesce_window_blocks) {
            return Err(ObrError::InvalidArgument(format!(
                "coalesce_window_blocks ({}) must be in 1..=64",
                self.coalesce_window_blocks
            )));
        }
        if !(65_536..=128 * 1024 * 1024).contains(&self.max_inflight_bytes) {
            return Err(ObrError::InvalidArgument(format!(
                "max_inflight_bytes ({}) must be in 64 KiB..=128 MiB",
                self.max_inflight_bytes
            )));
        }
        Ok(())
    }
}

/// Snapshot of live pool IOPS, latency percentiles, compression, dedup, and tier counters.
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
pub struct PoolTelemetrySnapshot {
    pub read_ops: u64,
    pub write_ops: u64,
    pub trim_ops: u64,
    pub read_bytes: u64,
    pub write_bytes: u64,
    pub read_latency_p50_us: u64,
    pub read_latency_p95_us: u64,
    pub read_latency_p99_us: u64,
    pub write_latency_p50_us: u64,
    pub write_latency_p95_us: u64,
    pub write_latency_p99_us: u64,
    pub dedup_hits: u64,
    pub dedup_saved_bytes: u64,
    pub compressed_blocks: u64,
    pub compression_saved_bytes: u64,
    pub fast_tier_reads: u64,
    pub capacity_tier_reads: u64,
    pub scheduler: IoSchedulerConfig,
}

/// Lock-light live telemetry recorder attached to each `Obr2Pool` instance.
#[derive(Debug, Default)]
pub struct PoolTelemetry {
    read_ops: AtomicU64,
    write_ops: AtomicU64,
    trim_ops: AtomicU64,
    read_bytes: AtomicU64,
    write_bytes: AtomicU64,
    dedup_hits: AtomicU64,
    dedup_saved_bytes: AtomicU64,
    compressed_blocks: AtomicU64,
    compression_saved_bytes: AtomicU64,
    fast_tier_reads: AtomicU64,
    capacity_tier_reads: AtomicU64,
    read_lat_us: Mutex<Vec<u64>>,
    write_lat_us: Mutex<Vec<u64>>,
}

const MAX_LAT_SAMPLES: usize = 512;

impl PoolTelemetry {
    pub fn record_read(&self, bytes: u64, latency_us: u64) {
        self.read_ops.fetch_add(1, Ordering::Relaxed);
        self.read_bytes.fetch_add(bytes, Ordering::Relaxed);
        if let Ok(mut v) = self.read_lat_us.lock() {
            if v.len() >= MAX_LAT_SAMPLES {
                v.remove(0);
            }
            v.push(latency_us);
        }
    }

    pub fn record_write(&self, bytes: u64, latency_us: u64) {
        self.write_ops.fetch_add(1, Ordering::Relaxed);
        self.write_bytes.fetch_add(bytes, Ordering::Relaxed);
        if let Ok(mut v) = self.write_lat_us.lock() {
            if v.len() >= MAX_LAT_SAMPLES {
                v.remove(0);
            }
            v.push(latency_us);
        }
    }

    pub fn record_trim(&self) {
        self.trim_ops.fetch_add(1, Ordering::Relaxed);
    }

    pub fn record_dedup_hit(&self, saved_bytes: u64) {
        self.dedup_hits.fetch_add(1, Ordering::Relaxed);
        self.dedup_saved_bytes.fetch_add(saved_bytes, Ordering::Relaxed);
    }

    pub fn record_compression(&self, saved_bytes: u64) {
        self.compressed_blocks.fetch_add(1, Ordering::Relaxed);
        self.compression_saved_bytes.fetch_add(saved_bytes, Ordering::Relaxed);
    }

    pub fn record_tier_read(&self, is_fast: bool) {
        if is_fast {
            self.fast_tier_reads.fetch_add(1, Ordering::Relaxed);
        } else {
            self.capacity_tier_reads.fetch_add(1, Ordering::Relaxed);
        }
    }

    pub fn snapshot(&self, scheduler: IoSchedulerConfig) -> PoolTelemetrySnapshot {
        let (rp50, rp95, rp99) = percentiles(&self.read_lat_us);
        let (wp50, wp95, wp99) = percentiles(&self.write_lat_us);
        PoolTelemetrySnapshot {
            read_ops: self.read_ops.load(Ordering::Relaxed),
            write_ops: self.write_ops.load(Ordering::Relaxed),
            trim_ops: self.trim_ops.load(Ordering::Relaxed),
            read_bytes: self.read_bytes.load(Ordering::Relaxed),
            write_bytes: self.write_bytes.load(Ordering::Relaxed),
            read_latency_p50_us: rp50,
            read_latency_p95_us: rp95,
            read_latency_p99_us: rp99,
            write_latency_p50_us: wp50,
            write_latency_p95_us: wp95,
            write_latency_p99_us: wp99,
            dedup_hits: self.dedup_hits.load(Ordering::Relaxed),
            dedup_saved_bytes: self.dedup_saved_bytes.load(Ordering::Relaxed),
            compressed_blocks: self.compressed_blocks.load(Ordering::Relaxed),
            compression_saved_bytes: self.compression_saved_bytes.load(Ordering::Relaxed),
            fast_tier_reads: self.fast_tier_reads.load(Ordering::Relaxed),
            capacity_tier_reads: self.capacity_tier_reads.load(Ordering::Relaxed),
            scheduler,
        }
    }
}

fn percentiles(samples: &Mutex<Vec<u64>>) -> (u64, u64, u64) {
    let mut vals = samples.lock().map(|v| v.clone()).unwrap_or_default();
    if vals.is_empty() {
        return (0, 0, 0);
    }
    vals.sort_unstable();
    let pick = |pct: usize| -> u64 {
        let idx = ((vals.len() - 1) * pct) / 100;
        vals[idx]
    };
    (pick(50), pick(95), pick(99))
}

/// Multi-threaded (`rayon`) Cauchy Reed-Solomon parity encoder across a batch of stripes.
///
/// Each item in `stripes` is `k` equal-length data blocks; returns `t` parity blocks per stripe.
pub fn encode_stripes_parallel(stripes: &[Vec<Vec<u8>>], t: usize) -> Result<Vec<Vec<Vec<u8>>>> {
    stripes
        .par_iter()
        .map(|blocks| {
            let refs: Vec<&[u8]> = blocks.iter().map(Vec::as_slice).collect();
            cauchy_encode(&refs, t)
        })
        .collect()
}

/// Multi-threaded (`rayon`) Cauchy Reed-Solomon recovery across a batch of degraded stripes.
///
/// Each item is `(k, t, present_shards)` where `present_shards` holds `(shard_idx, data)`.
pub fn recover_stripes_parallel(
    jobs: &[(usize, usize, Vec<(usize, Vec<u8>)>)],
) -> Result<Vec<Vec<Vec<u8>>>> {
    jobs.par_iter()
        .map(|(k, t, shards)| {
            let mut opts: Vec<Option<&[u8]>> = vec![None; k + t];
            for (i, b) in shards {
                if *i < opts.len() {
                    opts[*i] = Some(b.as_slice());
                }
            }
            cauchy_recover_data(&opts, *k, *t)
        })
        .collect()
}

/// Mixed-workload benchmark results produced by [`run_mixed_workload_benchmark`].
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct BenchmarkReport {
    pub block_size: u32,
    pub blocks_tested: usize,
    pub cpu_threads: usize,
    pub seq_write_mb_s: f64,
    pub seq_read_mb_s: f64,
    pub random_read_iops: f64,
    pub random_write_iops: f64,
    pub crc32c_single_gb_s: f64,
    pub parallel_cauchy_tdr_mb_s: f64,
    pub parallel_cauchy_recover_mb_s: f64,
}

/// Run an automated sequential + random + multi-core Cauchy RS parity benchmark on a pool.
pub fn run_mixed_workload_benchmark<P: BlockPool>(
    pool: &mut P,
    blocks_to_test: usize,
) -> Result<BenchmarkReport> {
    let bs = pool.block_size() as usize;
    let max_blocks = (pool.virtual_size() / (bs as u64)).min(blocks_to_test.max(4) as u64) as usize;
    let buf: Vec<u8> = (0..bs).map(|i| ((i * 37) ^ (i >> 3)) as u8).collect();

    // 1. Sequential write throughput
    let t0 = Instant::now();
    for i in 0..max_blocks {
        pool.write_bytes((i as u64) * (bs as u64), &buf)?;
    }
    let sw_dt = t0.elapsed().as_secs_f64().max(1e-6);
    let total_mb = (max_blocks * bs) as f64 / (1024.0 * 1024.0);
    let seq_write_mb_s = total_mb / sw_dt;

    // 2. Sequential read throughput
    let t1 = Instant::now();
    for i in 0..max_blocks {
        let got = pool.read_bytes((i as u64) * (bs as u64), bs)?;
        if got.len() != bs {
            return Err(ObrError::Integrity("short benchmark read".into()));
        }
    }
    let sr_dt = t1.elapsed().as_secs_f64().max(1e-6);
    let seq_read_mb_s = total_mb / sr_dt;

    // 3. Deterministic pseudo-random read & write IOPS
    let ops = max_blocks.min(64);
    let mut rng = 0x9E37_79B9_7F4A_7C15u64;
    let mut idxs = Vec::with_capacity(ops);
    for _ in 0..ops {
        rng ^= rng << 13;
        rng ^= rng >> 7;
        rng ^= rng << 17;
        idxs.push((rng as usize) % max_blocks);
    }
    let t2 = Instant::now();
    for &idx in &idxs {
        let _ = pool.read_bytes((idx as u64) * (bs as u64), bs)?;
    }
    let random_read_iops = ops as f64 / t2.elapsed().as_secs_f64().max(1e-6);

    let t3 = Instant::now();
    for &idx in &idxs {
        pool.write_bytes((idx as u64) * (bs as u64), &buf)?;
    }
    let random_write_iops = ops as f64 / t3.elapsed().as_secs_f64().max(1e-6);

    // 4. Hardware CRC32C throughput
    let crc_buf = vec![0x5Au8; 64 * 1024];
    let t4 = Instant::now();
    let mut sink = 0u32;
    for _ in 0..128 {
        sink ^= crc32c(&crc_buf);
    }
    let _ = sink;
    let crc32c_single_gb_s =
        (128.0 * 64.0 * 1024.0) / (1024.0 * 1024.0 * 1024.0) / t4.elapsed().as_secs_f64().max(1e-6);

    // 5. Multi-threaded Cauchy RS (k=4, t=3 TDR) encode & 3-drive recovery benchmark
    let stripe_batch: Vec<Vec<Vec<u8>>> = (0..16)
        .map(|s| {
            (0..4)
                .map(|j| vec![((s * 7 + j * 31) & 0xFF) as u8; 16 * 1024])
                .collect()
        })
        .collect();
    let batch_mb = (16 * 4 * 16 * 1024) as f64 / (1024.0 * 1024.0);
    let t5 = Instant::now();
    let parities = encode_stripes_parallel(&stripe_batch, 3)?;
    let parallel_cauchy_tdr_mb_s = batch_mb / t5.elapsed().as_secs_f64().max(1e-6);

    // Drop data shards 0, 1, 2 (3 simultaneous failures!) and recover all 16 stripes in parallel
    let rec_jobs: Vec<(usize, usize, Vec<(usize, Vec<u8>)>)> = stripe_batch
        .iter()
        .zip(parities.iter())
        .map(|(data, par)| {
            (
                4,
                3,
                vec![
                    (3, data[3].clone()),
                    (4, par[0].clone()),
                    (5, par[1].clone()),
                    (6, par[2].clone()),
                ],
            )
        })
        .collect();
    let t6 = Instant::now();
    let recovered = recover_stripes_parallel(&rec_jobs)?;
    let parallel_cauchy_recover_mb_s = batch_mb / t6.elapsed().as_secs_f64().max(1e-6);
    if recovered[0][0] != stripe_batch[0][0] {
        return Err(ObrError::Integrity("Parallel Cauchy RS self-check mismatch".into()));
    }

    Ok(BenchmarkReport {
        block_size: pool.block_size(),
        blocks_tested: max_blocks,
        cpu_threads: rayon::current_num_threads(),
        seq_write_mb_s,
        seq_read_mb_s,
        random_read_iops,
        random_write_iops,
        crc32c_single_gb_s,
        parallel_cauchy_tdr_mb_s,
        parallel_cauchy_recover_mb_s,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parallel_cauchy_rs_tdr_encode_and_3fail_recover_matches_byte_for_byte() {
        let stripes: Vec<Vec<Vec<u8>>> = (0..12)
            .map(|s| {
                (0..4)
                    .map(|j| {
                        (0..4096)
                            .map(|k| ((s * 19 + j * 53 + k * 7) & 0xFF) as u8)
                            .collect()
                    })
                    .collect()
            })
            .collect();
        let parities = encode_stripes_parallel(&stripes, 3).unwrap();
        assert_eq!(parities.len(), 12);
        let jobs: Vec<(usize, usize, Vec<(usize, Vec<u8>)>)> = stripes
            .iter()
            .zip(parities.iter())
            .map(|(d, p)| {
                (
                    4,
                    3,
                    vec![
                        (1, d[1].clone()),
                        (4, p[0].clone()),
                        (5, p[1].clone()),
                        (6, p[2].clone()),
                    ],
                )
            })
            .collect();
        let recovered = recover_stripes_parallel(&jobs).unwrap();
        assert_eq!(recovered, stripes);
    }
}
