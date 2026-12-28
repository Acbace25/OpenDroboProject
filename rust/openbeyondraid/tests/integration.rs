//! Comprehensive integration, Python<->Rust OBR1 interop, OBR2 t=1..=4 durability,
//! metadata scalability, NBD, and ublk tests.

use std::io::Cursor;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};

use openbeyondraid::block_pool::BlockPool;
use openbeyondraid::nbd::{
    NbdServer, IHAVEOPT, NBDMAGIC, NBD_CMD_DISC, NBD_CMD_FLUSH, NBD_CMD_READ, NBD_CMD_TRIM,
    NBD_CMD_WRITE, NBD_CMD_WRITE_ZEROES, NBD_EPERM, NBD_FLAG_NO_ZEROES, NBD_OK, NBD_OPT_GO,
    NBD_OPT_LIST, NBD_REQUEST_MAGIC, NBD_SIMPLE_REPLY_MAGIC,
};
use openbeyondraid::obr1::{DATA_ARENA_OFFSET as OBR1_DATA_OFF, SB_SLOT_A_OFFSET, SB_SLOT_B_OFFSET};
use openbeyondraid::obr2::{OBR2_DATA_ARENA_OFFSET, OBR2_SB_SLOT_A_OFFSET, OBR2_SB_SLOT_B_OFFSET};
use openbeyondraid::ublk::{dispatch_ublk_op, UblkCompletion, UblkDeviceGeometry, UblkOp};
use openbeyondraid::{
    detect_disk_format, Obr1OpenOptions, Obr1Pool, Obr2OpenOptions, Obr2Pool, ObrError, PoolFormat,
    WriteKind,
};

fn make_disks(root: &Path, sizes_kb: &[usize]) -> Vec<PathBuf> {
    sizes_kb
        .iter()
        .enumerate()
        .map(|(i, &kb)| {
            let p = root.join(format!("disk_{i}_{kb}k.img"));
            std::fs::write(&p, vec![0u8; kb * 1024]).unwrap();
            p
        })
        .collect()
}

fn pattern(seed: u8, len: usize) -> Vec<u8> {
    (0..len)
        .map(|i| seed.wrapping_mul(29).wrapping_add(((i * 13) ^ (i >> 4)) as u8))
        .collect()
}

fn python_command() -> &'static str {
    for candidate in ["python3", "python"] {
        if Command::new(candidate)
            .arg("--version")
            .output()
            .is_ok_and(|o| o.status.success())
        {
            return candidate;
        }
    }
    "python3"
}

#[test]
fn obr1_python_rust_bidirectional_interop() {
    let td = tempfile::tempdir().unwrap();
    let disks = make_disks(td.path(), &[256, 320, 384, 512, 640]);
    let repo_root = Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .unwrap()
        .parent()
        .unwrap();

    // 1. Python creates a 5-disk DDR OBR1 pool, writes Mirror3 + RS_PQ_5 + unaligned bytes,
    //    and injects double silent bit-rot onto stripe 1!
    let py_create = r#"
import sys
from pathlib import Path
from beyondraid.open_beyondraid import OpenBeyondRaidPool
from beyondraid.open_beyondraid.pool import DATA_ARENA_OFFSET

disks = [Path(p) for p in sys.argv[1:]]
with OpenBeyondRaidPool.create(disks, redundancy=2, block_size=4096, fsync=False) as pool:
    pool.write_stripe(0, [b"M" * 4096])
    pool.write_stripe(1, [b"A" * 4096, b"B" * 4096, b"C" * 4096])
    pool.write_bytes(40960 + 123, b"hello-from-python-obr1!")
    # Inject silent double bit-rot onto first two data columns of stripe 1
    entry = pool.state["stripes"]["1"]
    for col in entry["cols"][:2]:
        dp = pool.disks[col["disk"]].path
        with dp.open("r+b") as f:
            f.seek(DATA_ARENA_OFFSET + col["chunk"] * 4096 + 77)
            b0 = f.read(1)[0]
            f.seek(DATA_ARENA_OFFSET + col["chunk"] * 4096 + 77)
            f.write(bytes([b0 ^ 0xFF]))
"#;
    let py = python_command();
    let out = Command::new(py)
        .env("PYTHONPATH", repo_root)
        .arg("-c")
        .arg(py_create)
        .args(&disks)
        .output()
        .expect("python3 must be available for interop test");
    assert!(
        out.status.success(),
        "Python OBR1 setup failed: {}",
        String::from_utf8_lossy(&out.stderr)
    );

    assert_eq!(detect_disk_format(&disks[0]).unwrap(), PoolFormat::Obr1);

    // 2. Rust opens Python's OBR1 pool in reversed bay order, heals double bit-rot,
    //    writes new data, atomically relayouts DDR -> SDR, and adds a 6th disk!
    let mut reversed = disks.clone();
    reversed.reverse();
    let mut pool = Obr1Pool::open(&reversed, Obr1OpenOptions::non_durable()).unwrap();
    assert_eq!(pool.redundancy(), 2);
    assert_eq!(pool.read_stripe(0).unwrap().0, vec![vec![b'M'; 4096]]);
    let (healed, notes) = pool.read_stripe(1).unwrap();
    assert_eq!(healed, vec![vec![b'A'; 4096], vec![b'B'; 4096], vec![b'C'; 4096]]);
    assert_eq!(
        notes.iter().filter(|n| n.contains("BIT-ROT")).count(),
        2,
        "Rust must detect both bit-rotted columns"
    );
    assert_eq!(
        pool.read_bytes(40960 + 123, 23).unwrap(),
        b"hello-from-python-obr1!"
    );

    let scrub = pool.scrub(true).unwrap();
    assert_eq!(scrub.bitrot_detected, 2);
    assert_eq!(scrub.healed, 2);

    pool.write_bytes(40960 + 200, b"written-by-rust-obr1!").unwrap();
    let rel = pool.relayout_redundancy(1).unwrap();
    assert_eq!(rel.redundancy, 1);
    assert_eq!(rel.migrated, 3);

    let extra = td.path().join("disk_5_768k.img");
    std::fs::write(&extra, vec![0u8; 768 * 1024]).unwrap();
    pool.add_disk(&extra).unwrap();
    drop(pool);

    // 3. Python reopens the Rust-modified 6-disk pool and verifies 100% integrity!
    let mut all_disks = disks.clone();
    all_disks.push(extra);
    let py_verify = r#"
import sys
from pathlib import Path
from beyondraid.open_beyondraid import OpenBeyondRaidPool

disks = [Path(p) for p in sys.argv[1:]]
with OpenBeyondRaidPool.open(disks, fsync=False) as pool:
    assert pool.redundancy == 1, f"expected SDR, got {pool.redundancy}"
    assert len(pool.disks) == 6
    assert pool.read_stripe(0)[0] == [b"M" * 4096]
    assert pool.read_stripe(1)[0] == [b"A" * 4096, b"B" * 4096, b"C" * 4096]
    assert pool.read_bytes(40960 + 123, 23) == b"hello-from-python-obr1!"
    assert pool.read_bytes(40960 + 200, 21) == b"written-by-rust-obr1!"
    rep = pool.scrub(repair=False)
    assert rep["bitrot_detected"] == 0 and rep["missing_cols"] == 0, rep
"#;
    let out2 = Command::new(py)
        .env("PYTHONPATH", repo_root)
        .arg("-c")
        .arg(py_verify)
        .args(&all_disks)
        .output()
        .unwrap();
    assert!(
        out2.status.success(),
        "Python failed to verify Rust-modified OBR1 pool: {}",
        String::from_utf8_lossy(&out2.stderr)
    );
}

#[test]
fn obr1_torn_header_every_boundary_and_fencing() {
    let td = tempfile::tempdir().unwrap();
    let disks = make_disks(td.path(), &[256, 256, 256, 256]);
    {
        let mut pool = Obr1Pool::create(&disks, 1, 4096, None, false).unwrap();
        pool.write_stripe(0, &[&vec![b'A'; 4096]]).unwrap();
    }

    for size in 1..=32 {
        {
            let mut opts = Obr1OpenOptions::non_durable();
            opts.write_hook = Some(Arc::new(move |kind, _, _| {
                if kind == WriteKind::Superblock {
                    Ok(Some(size))
                } else {
                    Ok(None)
                }
            }));
            let mut pool = Obr1Pool::open(&disks, opts).unwrap();
            let err = pool.trim_stripe(0).unwrap_err();
            assert!(matches!(err, ObrError::SimulatedPowerCut(_)));
            assert!(pool.is_fenced());
            // Fenced handle must reject any further mutation immediately
            assert!(matches!(
                pool.write_stripe(1, &[&vec![b'Z'; 4096]]),
                Err(ObrError::AmbiguousCommit(_))
            ));
        }
        let reopened = Obr1Pool::open(&disks, Obr1OpenOptions::read_only()).unwrap();
        assert_eq!(reopened.generation(), 1);
        assert_eq!(reopened.read_bytes(0, 4096).unwrap(), vec![b'A'; 4096]);
    }
    let _ = (OBR1_DATA_OFF, SB_SLOT_A_OFFSET, SB_SLOT_B_OFFSET);
}

#[test]
fn obr2_eight_bay_tdr_survives_three_simultaneous_drive_failures() {
    let td = tempfile::tempdir().unwrap();
    // 8 mixed-size drives!
    let disks = make_disks(td.path(), &[256, 256, 320, 320, 384, 384, 512, 640]);
    let d_blocks: Vec<Vec<u8>> = (0..5).map(|i| pattern(i + 1, 4096)).collect();
    let refs: Vec<&[u8]> = d_blocks.iter().map(|v| v.as_slice()).collect();
    let m_block = pattern(99, 4096);

    {
        let mut pool = Obr2Pool::create(&disks, 3, 4096, Some(2 * 1024 * 1024), false).unwrap();
        assert_eq!(pool.summary().redundancy, 3);
        pool.write_stripe(0, &[&m_block]).unwrap(); // Mirror4
        pool.write_stripe(10, &refs).unwrap(); // CauchyRS(k=5, t=3) across all 8 drives!
    }

    assert_eq!(detect_disk_format(&disks[0]).unwrap(), PoolFormat::Obr2);

    // Drop 3 simultaneous drives (several combos) -> BOTH replicated metadata AND data must survive!
    for dropped in [[0, 1, 2], [0, 4, 7], [2, 5, 6], [5, 6, 7]] {
        let mut survivors: Vec<PathBuf> = disks
            .iter()
            .enumerate()
            .filter_map(|(i, p)| if dropped.contains(&i) { None } else { Some(p.clone()) })
            .collect();
        survivors.reverse(); // bay-order independent!
        let degraded = Obr2Pool::open(&survivors, Obr2OpenOptions::read_only()).unwrap();
        assert_eq!(degraded.summary().redundancy, 0);
        assert_eq!(degraded.read_stripe(0).unwrap().0, vec![m_block.clone()]);
        assert_eq!(degraded.read_stripe(10).unwrap().0, d_blocks);
    }
}

#[test]
fn obr2_twelve_bay_qdr_survives_four_simultaneous_drive_failures_and_relayout() {
    let td = tempfile::tempdir().unwrap();
    let disks = make_disks(
        td.path(),
        &[256, 256, 256, 256, 320, 320, 320, 320, 384, 384, 512, 512],
    );
    let d8: Vec<Vec<u8>> = (0..8).map(|i| pattern(i + 20, 4096)).collect();
    let refs8: Vec<&[u8]> = d8.iter().map(|v| v.as_slice()).collect();

    {
        let mut pool = Obr2Pool::create(&disks, 4, 4096, None, false).unwrap();
        pool.write_stripe(42, &refs8).unwrap(); // CauchyRS(8, 4) across all 12 drives!
    }

    // Drop 4 drives simultaneously!
    let survivors: Vec<PathBuf> = disks.iter().skip(4).cloned().collect();
    {
        let deg = Obr2Pool::open(&survivors, Obr2OpenOptions::read_only()).unwrap();
        assert_eq!(deg.read_stripe(42).unwrap().0, d8);
    }

    // Reopen all 12 drives, test live atomic relayout QDR(4) -> TDR(3) -> DDR(2) -> SDR(1) -> TDR(3)!
    {
        let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::non_durable()).unwrap();
        for target in [3usize, 2, 1, 3] {
            let rep = pool.relayout_redundancy(target).unwrap();
            assert_eq!(rep.redundancy, target);
            assert_eq!(pool.summary().redundancy, target as i32);
            assert_eq!(pool.read_stripe(42).unwrap().0, d8);
        }
    }
}

#[test]
fn obr2_scales_far_past_obr1_64kb_json_limit() {
    let td = tempfile::tempdir().unwrap();
    // 4 drives x 16 MiB = 4096 chunks/disk -> easily fits 5,000 Mirror2 stripes + CoW metadata
    let disks = make_disks(td.path(), &[16384, 16384, 16384, 16384]);
    let stripe_count = 5_000u64;
    {
        let mut pool = Obr2Pool::create(&disks, 1, 4096, Some(64 * 1024 * 1024), false).unwrap();
        let batch: Vec<(u64, Vec<Vec<u8>>)> = (0..stripe_count)
            .map(|i| (i, vec![pattern((i % 251) as u8, 4096)]))
            .collect();
        pool.write_stripes_batch(&batch).unwrap();
        let s = pool.summary();
        assert_eq!(s.allocated_stripes, stripe_count as usize);
        // 5,000 stripes in OBR1 JSON would be >1.1 MiB (impossible in 64 KiB!); OBR2 zstd metadata is compact!
        assert!(s.metadata_bytes > 0 && s.metadata_bytes < 400_000);
    }

    // Reopen degraded (missing disk 0!) and verify metadata + data across the entire 5,000-stripe range!
    let reopened = Obr2Pool::open(&disks[1..], Obr2OpenOptions::read_only()).unwrap();
    assert_eq!(reopened.stripe_count(), stripe_count as usize);
    for sample in [0u64, 1, 137, 2499, 4999] {
        assert_eq!(
            reopened.read_stripe(sample).unwrap().0[0],
            pattern((sample % 251) as u8, 4096)
        );
    }
    let _ = (OBR2_DATA_ARENA_OFFSET, OBR2_SB_SLOT_A_OFFSET, OBR2_SB_SLOT_B_OFFSET);
}

#[test]
fn obr2_150_cycle_power_cut_chaos_torture() {
    let td = tempfile::tempdir().unwrap();
    let disks = make_disks(td.path(), &[512, 640, 768, 896, 1024]);
    {
        let _ = Obr2Pool::create(&disks, 1, 4096, Some(256 * 1024), false).unwrap();
    }

    let mut committed = std::collections::BTreeMap::<u64, Vec<u8>>::new();
    let mut crashes = 0usize;
    let mut clean = 0usize;
    let mut rng_state: u64 = 0x2026_1219_CAFE_BABE;
    let mut next_u64 = || {
        rng_state ^= rng_state << 13;
        rng_state ^= rng_state >> 7;
        rng_state ^= rng_state << 17;
        rng_state
    };

    for cycle in 0..150usize {
        let should_crash = matches!(cycle % 5, 1 | 3);
        let crash_mode = (next_u64() % 4) as usize;
        let seen = Arc::new(AtomicUsize::new(0));
        let seen_c = Arc::clone(&seen);

        let hook = Arc::new(move |kind: WriteKind, _du: &str, _arg: u64| {
            if !should_crash {
                return Ok(None);
            }
            match (crash_mode, kind) {
                (0, WriteKind::Chunk) => {
                    if seen_c.fetch_add(1, Ordering::SeqCst) == 0 {
                        return Err(ObrError::SimulatedPowerCut("mid-chunk".into()));
                    }
                }
                (1, WriteKind::MetaPage) => {
                    if seen_c.fetch_add(1, Ordering::SeqCst) == 1 {
                        return Err(ObrError::SimulatedPowerCut("mid-meta-page".into()));
                    }
                }
                (2, WriteKind::Superblock) => {
                    return Ok(Some(19)); // torn 19-byte root superblock!
                }
                (3, WriteKind::Superblock) => {
                    if seen_c.fetch_add(1, Ordering::SeqCst) == 1 {
                        // Disk 0 got full valid new superblock, disk 1 loses power mid-write!
                        return Ok(Some(27));
                    }
                }
                _ => {}
            }
            Ok(None)
        });

        let mut opts = Obr2OpenOptions::non_durable();
        opts.write_hook = Some(hook);
        let mut pool = Obr2Pool::open(&disks, opts).unwrap();

        let op = next_u64() % 10;
        let blk_id = next_u64() % 12;
        let payload = pattern((next_u64() & 0xFF) as u8, 4096);

        let res: openbeyondraid::Result<()> = if op < 7 {
            pool.write_stripe(blk_id, &[&payload]).map(|_| ())
        } else if op < 9 {
            pool.trim_stripe(blk_id).map(|_| ())
        } else {
            let target = match pool.redundancy() {
                1 => 2,
                2 => 3,
                _ => 1,
            };
            pool.relayout_redundancy(target).map(|_| ())
        };
        drop(pool);

        match res {
            Ok(()) => {
                clean += 1;
                if op < 7 {
                    committed.insert(blk_id, payload);
                } else if op < 9 {
                    committed.remove(&blk_id);
                }
            }
            Err(ObrError::SimulatedPowerCut(_)) => {
                crashes += 1;
                let reopened = Obr2Pool::open(&disks, Obr2OpenOptions::read_only()).unwrap();
                if op < 7 {
                    let actual = reopened.read_stripe(blk_id).ok().map(|(v, _)| v[0].clone());
                    let prev = committed.get(&blk_id).cloned();
                    assert!(
                        actual == prev || actual.as_deref() == Some(payload.as_slice()),
                        "Torn data on OBR2 cycle {cycle}!"
                    );
                    if actual.as_deref() == Some(payload.as_slice()) {
                        committed.insert(blk_id, payload);
                    }
                } else if op < 9 && !reopened.stripe_ids().contains(&blk_id) {
                    committed.remove(&blk_id);
                }
            }
            Err(other) => panic!("Unexpected error on OBR2 cycle {cycle}: {other}"),
        }

        // Verify 100% integrity of every committed block after reboot
        let verified = Obr2Pool::open(&disks, Obr2OpenOptions::read_only()).unwrap();
        for (&bid, expected) in &committed {
            assert_eq!(
                &verified.read_stripe(bid).unwrap().0[0],
                expected,
                "Integrity mismatch at cycle {cycle} block {bid}"
            );
        }
    }

    assert!(crashes >= 40, "expected >=40 crashes, got {crashes}");
    assert!(clean >= 80, "expected >=80 clean commits, got {clean}");
}

#[test]
fn nbd_and_ublk_roundtrip_on_obr2() {
    let td = tempfile::tempdir().unwrap();
    let disks = make_disks(td.path(), &[512, 640, 768, 896]);
    let pool = Obr2Pool::create(&disks, 2, 4096, Some(128 * 1024 * 1024), false).unwrap();

    // 1. Check ublk geometry & dispatch roundtrip first
    let geom = UblkDeviceGeometry::from_pool(&pool, 4, 128);
    assert_eq!(geom.dev_sectors, (128 * 1024 * 1024) >> 9);
    assert_eq!(geom.physical_block_size, 4096);
    assert!(geom.supports_discard && geom.supports_fua && !geom.read_only);

    let shared = Arc::new(Mutex::new(pool));
    {
        let mut p = shared.lock().unwrap();
        let data = pattern(7, 4096);
        assert_eq!(
            dispatch_ublk_op(&mut *p, UblkOp::Write { start_sector: 8, data: &data, fua: true }).unwrap(),
            UblkCompletion::BytesProcessed(4096)
        );
        assert_eq!(
            dispatch_ublk_op(&mut *p, UblkOp::Read { start_sector: 8, nr_sectors: 8 }).unwrap(),
            UblkCompletion::ReadData(data)
        );
        dispatch_ublk_op(&mut *p, UblkOp::Discard { start_sector: 8, nr_sectors: 8 }).unwrap();
        assert_eq!(
            dispatch_ublk_op(&mut *p, UblkOp::Read { start_sector: 8, nr_sectors: 8 }).unwrap(),
            UblkCompletion::ReadData(vec![0u8; 4096])
        );
    }

    // 2. Full fixed-newstyle NBD wire roundtrip including >16 MiB TRIM + RO EPERM!
    let srv = NbdServer::new(Arc::clone(&shared), "obr2", false);
    let mut c_in = Vec::new();
    c_in.extend_from_slice(&(1u32 | u32::from(NBD_FLAG_NO_ZEROES)).to_be_bytes());
    // NBD_OPT_LIST
    c_in.extend_from_slice(&IHAVEOPT.to_be_bytes());
    c_in.extend_from_slice(&NBD_OPT_LIST.to_be_bytes());
    c_in.extend_from_slice(&0u32.to_be_bytes());
    // NBD_OPT_GO ("obr2")
    let ename = b"obr2";
    let mut go_p = Vec::new();
    go_p.extend_from_slice(&(ename.len() as u32).to_be_bytes());
    go_p.extend_from_slice(ename);
    go_p.extend_from_slice(&0u16.to_be_bytes());
    c_in.extend_from_slice(&IHAVEOPT.to_be_bytes());
    c_in.extend_from_slice(&NBD_OPT_GO.to_be_bytes());
    c_in.extend_from_slice(&(go_p.len() as u32).to_be_bytes());
    c_in.extend_from_slice(&go_p);

    let push_req = |buf: &mut Vec<u8>, cmd: u16, handle: u64, off: u64, len: u32, flags: u16| {
        buf.extend_from_slice(&NBD_REQUEST_MAGIC.to_be_bytes());
        buf.extend_from_slice(&flags.to_be_bytes());
        buf.extend_from_slice(&cmd.to_be_bytes());
        buf.extend_from_slice(&handle.to_be_bytes());
        buf.extend_from_slice(&off.to_be_bytes());
        buf.extend_from_slice(&len.to_be_bytes());
    };

    let payload = pattern(11, 5000);
    push_req(&mut c_in, NBD_CMD_WRITE, 101, 512, payload.len() as u32, 0);
    c_in.extend_from_slice(&payload);
    push_req(&mut c_in, NBD_CMD_FLUSH, 102, 0, 0, 0);
    push_req(&mut c_in, NBD_CMD_READ, 103, 512, payload.len() as u32, 0);
    // Large 64 MiB TRIM (> MAX_IO_CHUNK = 16 MiB) must succeed!
    push_req(&mut c_in, NBD_CMD_TRIM, 104, 0, 64 * 1024 * 1024, 0);
    push_req(&mut c_in, NBD_CMD_WRITE_ZEROES, 105, 0, 4096, 0);
    push_req(&mut c_in, NBD_CMD_DISC, 106, 0, 0, 0);

    let mut s_out = Vec::new();
    srv.handle_stream(Cursor::new(&c_in), &mut s_out).unwrap();
    assert_eq!(u64::from_be_bytes(s_out[0..8].try_into().unwrap()), NBDMAGIC);

    // Check read-only server returns NBD_EPERM on WRITE
    let ro_srv = NbdServer::new(Arc::clone(&shared), "obr2", true);
    let mut ro_in = Vec::new();
    ro_in.extend_from_slice(&(1u32 | u32::from(NBD_FLAG_NO_ZEROES)).to_be_bytes());
    ro_in.extend_from_slice(&IHAVEOPT.to_be_bytes());
    ro_in.extend_from_slice(&NBD_OPT_GO.to_be_bytes());
    ro_in.extend_from_slice(&(go_p.len() as u32).to_be_bytes());
    ro_in.extend_from_slice(&go_p);
    push_req(&mut ro_in, NBD_CMD_WRITE, 201, 0, 4, 0);
    ro_in.extend_from_slice(b"NOPE");
    push_req(&mut ro_in, NBD_CMD_DISC, 202, 0, 0, 0);
    let mut ro_out = Vec::new();
    ro_srv.handle_stream(Cursor::new(&ro_in), &mut ro_out).unwrap();
    let tail = &ro_out[ro_out.len() - 16..];
    assert_eq!(
        (
            u32::from_be_bytes(tail[0..4].try_into().unwrap()),
            u32::from_be_bytes(tail[4..8].try_into().unwrap()),
            u64::from_be_bytes(tail[8..16].try_into().unwrap()),
        ),
        (NBD_SIMPLE_REPLY_MAGIC, NBD_EPERM, 201)
    );
    let _ = NBD_OK;
}

/// Regression for Council Opus B1: OBR2 scrub, rebuild_degraded, and summary().redundancy must
/// verify and restore metadata & manifest replicas when a metadata-bearing disk fails or rots.
#[test]
fn obr2_scrub_and_rebuild_protect_metadata_and_manifest_replicas() {
    let dir = tempfile::tempdir().unwrap();
    let disks = make_disks(dir.path(), &[512, 512, 512]);
    let (d0, d1, d2) = (&disks[0], &disks[1], &disks[2]);

    let blk = pattern(0x42, 4096);
    {
        let mut pool = Obr2Pool::create(&[d0, d1], 1, 4096, None, false).unwrap();
        pool.write_stripe(0, &[&blk]).unwrap();
        // Expand with a third disk so the fresh generation's metadata/manifest lands on d2.
        pool.add_disk(d2).unwrap();
    }

    // Drop d2 (metadata-bearing disk) and reopen with only {d0, d1}.
    {
        let mut pool = Obr2Pool::open(&[d0, d1], Obr2OpenOptions::non_durable()).unwrap();
        let scrub_before = pool.scrub(false).unwrap();
        assert!(
            scrub_before.missing_cols > 0,
            "scrub must detect missing metadata/manifest replica on lost d2"
        );
        assert_eq!(
            pool.summary().redundancy,
            0,
            "effective redundancy must reflect degraded metadata replica"
        );
        let rep = pool.rebuild_degraded().unwrap();
        assert!(
            rep.rebuilt >= 1,
            "rebuild_degraded must commit fresh metadata/manifest replicas across surviving disks"
        );
        assert_eq!(pool.summary().redundancy, 1);
    }

    // Now EITHER surviving disk alone must open the pool cleanly and return stripe 0 intact!
    for lone in [d0, d1] {
        let pool = Obr2Pool::open(&[lone], Obr2OpenOptions::read_only()).unwrap();
        let (got, _) = pool.read_stripe(0).unwrap();
        assert_eq!(got[0], blk);
    }

    // Corrupt a metadata chunk on d0 and verify scrub detects & repairs it!
    {
        let mut pool = Obr2Pool::open(&[d0, d1], Obr2OpenOptions::non_durable()).unwrap();
        let stripe0_d0_chunk = pool.disk_chunk_for_stripe(0, d0);
        let mut f = std::fs::OpenOptions::new().read(true).write(true).open(d0).unwrap();
        use std::io::{Read, Seek, SeekFrom, Write};
        for ch in 0..8u64 {
            if Some(ch) == stripe0_d0_chunk {
                continue;
            }
            let pos = OBR2_DATA_ARENA_OFFSET + ch * 4096;
            f.seek(SeekFrom::Start(pos)).unwrap();
            let mut b = [0u8; 1];
            f.read_exact(&mut b).unwrap();
            b[0] ^= 0xFF;
            f.seek(SeekFrom::Start(pos)).unwrap();
            f.write_all(&b).unwrap();
        }
        let s1 = pool.scrub(false).unwrap();
        assert!(s1.bitrot_detected > 0, "scrub must catch bit-rot in OBR2 metadata chunks");
        let s2 = pool.scrub(true).unwrap();
        assert!(s2.healed > 0, "scrub(repair=true) must heal OBR2 metadata bit-rot");
        let s3 = pool.scrub(false).unwrap();
        assert_eq!(s3.bitrot_detected, 0);
    }
}

/// Regression for Council Opus B2 / Sol B5 / Fable S3: legacy OBR1SB00 DDR pools whose JSON
/// omits the `"redundancy"` key must inherit redundancy=2 from the disk header, not downgrade to 1.
#[test]
fn obr1_legacy_ddr_superblock_without_redundancy_key_preserves_ddr() {
    let dir = tempfile::tempdir().unwrap();
    let disks = make_disks(dir.path(), &[512, 512, 512]);
    let (d0, d1, d2) = (&disks[0], &disks[1], &disks[2]);

    {
        let mut pool = Obr1Pool::create(&[d0, d1, d2], 2, 4096, None, false).unwrap();
        pool.write_stripe(0, &[&pattern(7, 4096)]).unwrap();
    }

    // Rewrite every member's active superblock slot as legacy OBR1SB00 WITHOUT `"redundancy"` key!
    for path in [d0, d1, d2] {
        use std::io::{Read, Seek, SeekFrom, Write};
        let mut f = std::fs::OpenOptions::new().read(true).write(true).open(path).unwrap();
        for slot_off in [4096u64, 4096 + 65536] {
            let mut raw = vec![0u8; 65536];
            f.seek(SeekFrom::Start(slot_off)).unwrap();
            f.read_exact(&mut raw).unwrap();
            if &raw[0..8] != b"OBR1SB01" {
                continue;
            }
            let gen_val = u64::from_le_bytes(raw[8..16].try_into().unwrap());
            let plen = u32::from_le_bytes(raw[16..20].try_into().unwrap()) as usize;
            let mut val: serde_json::Value =
                serde_json::from_slice(&raw[20..20 + plen]).unwrap();
            val.as_object_mut().unwrap().remove("redundancy");
            let new_payload = serde_json::to_vec(&val).unwrap();
            let mut legacy = vec![0u8; 65536];
            let crc = openbeyondraid::parity::crc32c(&new_payload);
            legacy[0..8].copy_from_slice(b"OBR1SB00");
            legacy[8..16].copy_from_slice(&gen_val.to_le_bytes());
            legacy[16..20].copy_from_slice(&(new_payload.len() as u32).to_le_bytes());
            legacy[20..24].copy_from_slice(&crc.to_le_bytes());
            legacy[24..24 + new_payload.len()].copy_from_slice(&new_payload);
            f.seek(SeekFrom::Start(slot_off)).unwrap();
            f.write_all(&legacy).unwrap();
        }
    }

    // Reopen and verify DDR (redundancy=2) is preserved across reads AND subsequent writes!
    let mut pool = Obr1Pool::open(&[d0, d1, d2], Obr1OpenOptions::non_durable()).unwrap();
    assert_eq!(pool.redundancy(), 2, "legacy OBR1SB00 DDR pool must not downgrade to SDR");
    pool.write_stripe(1, &[&pattern(9, 4096)]).unwrap();
    assert_eq!(pool.stripe_col_count(1), Some(3), "new stripe must keep 3 copies (DDR)");
}

/// Regression for Council Sol B2 / Terra B2: NBD_CMD_FLAG_FUA must invoke `flush()` before replying
/// on WRITE, TRIM, and WRITE_ZEROES (both hole-punching and NO_HOLE paths).
#[test]
fn nbd_fua_flushes_on_write_trim_and_write_zeroes() {
    use openbeyondraid::block_pool::PoolSummary;
    use openbeyondraid::nbd::{
        IHAVEOPT, NBD_CMD_DISC, NBD_CMD_FLAG_FUA, NBD_CMD_FLAG_NO_HOLE, NBD_CMD_TRIM,
        NBD_CMD_WRITE, NBD_CMD_WRITE_ZEROES, NBD_FLAG_NO_ZEROES, NBD_OK, NBD_OPT_GO,
        NBD_REQUEST_MAGIC, NBD_SIMPLE_REPLY_MAGIC, NbdServer,
    };
    use std::io::Cursor;
    use std::sync::{Arc, Mutex};

    struct FlushCountingPool {
        buf: Vec<u8>,
    }
    impl BlockPool for FlushCountingPool {
        fn block_size(&self) -> u32 {
            4096
        }
        fn virtual_size(&self) -> u64 {
            self.buf.len() as u64
        }
        fn is_read_only(&self) -> bool {
            false
        }
        fn read_bytes(&self, offset: u64, length: usize) -> openbeyondraid::Result<Vec<u8>> {
            let s = offset as usize;
            Ok(self.buf[s..s + length].to_vec())
        }
        fn write_bytes(&mut self, offset: u64, data: &[u8]) -> openbeyondraid::Result<()> {
            let s = offset as usize;
            self.buf[s..s + data.len()].copy_from_slice(data);
            Ok(())
        }
        fn trim_bytes(&mut self, offset: u64, length: u64) -> openbeyondraid::Result<usize> {
            let s = offset as usize;
            for b in &mut self.buf[s..s + length as usize] {
                *b = 0;
            }
            Ok(1)
        }
        fn flush(&self) -> openbeyondraid::Result<()> {
            // Track via interior mutability in the wrapper below.
            Ok(())
        }
        fn summary(&self) -> PoolSummary {
            unimplemented!()
        }
    }

    struct AtomicFlushPool {
        inner: FlushCountingPool,
        flush_count: Arc<std::sync::atomic::AtomicUsize>,
    }
    impl BlockPool for AtomicFlushPool {
        fn block_size(&self) -> u32 {
            self.inner.block_size()
        }
        fn virtual_size(&self) -> u64 {
            self.inner.virtual_size()
        }
        fn is_read_only(&self) -> bool {
            false
        }
        fn read_bytes(&self, offset: u64, length: usize) -> openbeyondraid::Result<Vec<u8>> {
            self.inner.read_bytes(offset, length)
        }
        fn write_bytes(&mut self, offset: u64, data: &[u8]) -> openbeyondraid::Result<()> {
            self.inner.write_bytes(offset, data)
        }
        fn trim_bytes(&mut self, offset: u64, length: u64) -> openbeyondraid::Result<usize> {
            self.inner.trim_bytes(offset, length)
        }
        fn flush(&self) -> openbeyondraid::Result<()> {
            self.flush_count
                .fetch_add(1, std::sync::atomic::Ordering::SeqCst);
            Ok(())
        }
        fn summary(&self) -> PoolSummary {
            self.inner.summary()
        }
    }

    let flushes = Arc::new(std::sync::atomic::AtomicUsize::new(0));
    let shared = Arc::new(Mutex::new(AtomicFlushPool {
        inner: FlushCountingPool {
            buf: vec![0u8; 64 * 1024],
        },
        flush_count: Arc::clone(&flushes),
    }));
    let srv = NbdServer::new(shared, "fua", false);

    let mut c_in = Vec::new();
    c_in.extend_from_slice(&(1u32 | u32::from(NBD_FLAG_NO_ZEROES)).to_be_bytes());
    c_in.extend_from_slice(&IHAVEOPT.to_be_bytes());
    let name = b"fua";
    let mut go_p = Vec::new();
    go_p.extend_from_slice(&(name.len() as u32).to_be_bytes());
    go_p.extend_from_slice(name);
    go_p.extend_from_slice(&0u16.to_be_bytes());
    c_in.extend_from_slice(&NBD_OPT_GO.to_be_bytes());
    c_in.extend_from_slice(&(go_p.len() as u32).to_be_bytes());
    c_in.extend_from_slice(&go_p);

    let push_req = |buf: &mut Vec<u8>, cmd: u16, handle: u64, off: u64, len: u32, flags: u16| {
        buf.extend_from_slice(&NBD_REQUEST_MAGIC.to_be_bytes());
        buf.extend_from_slice(&flags.to_be_bytes());
        buf.extend_from_slice(&cmd.to_be_bytes());
        buf.extend_from_slice(&handle.to_be_bytes());
        buf.extend_from_slice(&off.to_be_bytes());
        buf.extend_from_slice(&len.to_be_bytes());
    };

    // Non-FUA write + trim + write_zeroes -> 0 flushes
    push_req(&mut c_in, NBD_CMD_WRITE, 1, 0, 4096, 0);
    c_in.extend_from_slice(&vec![0x55; 4096]);
    push_req(&mut c_in, NBD_CMD_TRIM, 2, 0, 4096, 0);
    push_req(&mut c_in, NBD_CMD_WRITE_ZEROES, 3, 4096, 4096, 0);
    // FUA write + FUA trim + FUA write_zeroes (trim path) + FUA write_zeroes (NO_HOLE path) -> 4 flushes!
    push_req(&mut c_in, NBD_CMD_WRITE, 4, 0, 4096, NBD_CMD_FLAG_FUA);
    c_in.extend_from_slice(&vec![0xAA; 4096]);
    push_req(&mut c_in, NBD_CMD_TRIM, 5, 0, 4096, NBD_CMD_FLAG_FUA);
    push_req(&mut c_in, NBD_CMD_WRITE_ZEROES, 6, 4096, 4096, NBD_CMD_FLAG_FUA);
    push_req(
        &mut c_in,
        NBD_CMD_WRITE_ZEROES,
        7,
        8192,
        4096,
        NBD_CMD_FLAG_FUA | NBD_CMD_FLAG_NO_HOLE,
    );
    push_req(&mut c_in, NBD_CMD_DISC, 8, 0, 0, 0);

    let mut s_out = Vec::new();
    srv.handle_stream(Cursor::new(&c_in), &mut s_out).unwrap();
    // 4 FUA mutations (WRITE, TRIM, WRITE_ZEROES hole, WRITE_ZEROES NO_HOLE) + 1 final DISC flush = 5.
    assert_eq!(
        flushes.load(std::sync::atomic::Ordering::SeqCst),
        5,
        "expected 4 FUA flushes + 1 DISC flush (and 0 flushes for the 3 non-FUA ops)"
    );
    // Verify last reply (handle 7) was NBD_OK.
    let tail = &s_out[s_out.len() - 16..];
    assert_eq!(
        (
            u32::from_be_bytes(tail[0..4].try_into().unwrap()),
            u32::from_be_bytes(tail[4..8].try_into().unwrap()),
            u64::from_be_bytes(tail[8..16].try_into().unwrap()),
        ),
        (NBD_SIMPLE_REPLY_MAGIC, NBD_OK, 7)
    );
}

#[test]
fn open_options_default_to_durable_fsync() {
    assert!(Obr1OpenOptions::default().fsync);
    assert!(!Obr1OpenOptions::default().read_only);
    assert!(!Obr1OpenOptions::non_durable().fsync);

    assert!(Obr2OpenOptions::default().fsync);
    assert!(!Obr2OpenOptions::default().read_only);
    assert!(!Obr2OpenOptions::non_durable().fsync);
}

#[test]
fn obr1_rebuild_repairs_stale_member_superblock_even_with_zero_stripes() {
    let dir = tempfile::tempdir().unwrap();
    let disks = make_disks(dir.path(), &[512, 512]);
    let (d0, d1) = (&disks[0], &disks[1]);

    // 1. Create 2-disk SDR pool and write stripe 0 on both drives.
    {
        let mut pool = Obr1Pool::create(&[d0, d1], 1, 4096, None, false).unwrap();
        pool.write_stripe(0, &[&pattern(0x5A, 4096)]).unwrap();
    }

    // 2. Pull d1, trim stripe 0 on d0 (explicitly authorizing degraded 1-of-2 write).
    {
        let mut opts = Obr1OpenOptions::non_durable();
        opts.allow_degraded_write = true;
        let mut pool = Obr1Pool::open(&[d0], opts).unwrap();
        assert!(pool.trim_stripe(0).unwrap());
        assert_eq!(pool.stripe_count(), 0);
    }

    // 3. Reattach stale d1 alongside d0: read-only open must observe stale superblock
    //    (effective redundancy 0), and writable open immediately rolls d1 forward!
    {
        let ro = Obr1Pool::open(&[d0, d1], Obr1OpenOptions::read_only()).unwrap();
        assert!(ro.has_stale_members());
        assert_eq!(ro.summary().redundancy, 0);
    }
    {
        let mut pool = Obr1Pool::open(&[d0, d1], Obr1OpenOptions::non_durable()).unwrap();
        assert!(!pool.has_stale_members());
        assert_eq!(pool.summary().redundancy, 1);
        let _ = pool.rebuild_degraded().unwrap();
    }

    // 4. Now lose d0 and open d1 alone: trimmed stripe 0 must stay gone (no resurrection!).
    {
        let lone = Obr1Pool::open(&[d1], Obr1OpenOptions::read_only()).unwrap();
        assert_eq!(lone.stripe_count(), 0);
        assert!(matches!(lone.read_stripe(0), Err(ObrError::Unallocated(0))));
    }
}

#[test]
fn partial_publish_followed_by_next_write_crash_and_fresh_disk_loss_survives() {
    // Regression for Council R3 Fable B1: on a 3-disk t=1 pool, cut after 1st superblock
    // write, reopen writable, cut the next write BEFORE its superblock (after staging
    // new chunks), then lose the originally fresh disk. Both OBR1 and OBR2 must survive!
    let payload_a = pattern(0x11, 4096);
    let payload_b = pattern(0x22, 4096);
    let payload_c = pattern(0x33, 4096);

    // --- OBR1 ---
    {
        let dir = tempfile::tempdir().unwrap();
        let disks = make_disks(dir.path(), &[256, 256, 256]);
        {
            let mut pool = Obr1Pool::create(&disks, 1, 4096, None, false).unwrap();
            pool.write_stripe(0, &[&payload_a]).unwrap();
        }
        // Cut right after disk 0 receives gen 2's superblock (disks 1 & 2 stay at gen 1).
        let sb_writes = Arc::new(AtomicUsize::new(0));
        let sb_c = Arc::clone(&sb_writes);
        {
            let mut opts = Obr1OpenOptions::non_durable();
            opts.write_hook = Some(Arc::new(move |kind, _, _| {
                if kind == WriteKind::Superblock && sb_c.fetch_add(1, Ordering::SeqCst) == 1 {
                    return Err(ObrError::SimulatedPowerCut("cut after 1st sb".into()));
                }
                Ok(None)
            }));
            let mut pool = Obr1Pool::open(&disks, opts).unwrap();
            assert!(matches!(
                pool.write_stripe(0, &[&payload_b]),
                Err(ObrError::SimulatedPowerCut(_))
            ));
        }
        // Reopen writable (heals stale disks 1 & 2 to gen 2 BEFORE staging!), then cut the
        // next write right before its superblock publish (after data chunks are staged).
        {
            let mut opts = Obr1OpenOptions::non_durable();
            opts.write_hook = Some(Arc::new(move |kind, _, _| {
                if kind == WriteKind::Superblock {
                    return Err(ObrError::SimulatedPowerCut("cut before next sb".into()));
                }
                Ok(None)
            }));
            let mut pool = Obr1Pool::open(&disks, opts).unwrap();
            assert!(matches!(
                pool.write_stripe(0, &[&payload_c]),
                Err(ObrError::SimulatedPowerCut(_))
            ));
        }
        // Drop the originally fresh disk (whichever it was — test dropping EACH disk individually!).
        for dropped in 0..3 {
            let survivors: Vec<PathBuf> = disks
                .iter()
                .enumerate()
                .filter_map(|(i, p)| (i != dropped).then_some(p.clone()))
                .collect();
            let pool = Obr1Pool::open(&survivors, Obr1OpenOptions::read_only()).unwrap();
            assert_eq!(pool.read_stripe(0).unwrap().0[0], payload_b);
        }
    }

    // --- OBR2 ---
    {
        let dir = tempfile::tempdir().unwrap();
        let disks = make_disks(dir.path(), &[256, 256, 256]);
        {
            let mut pool = Obr2Pool::create(&disks, 1, 4096, None, false).unwrap();
            pool.write_stripe(0, &[&payload_a]).unwrap();
        }
        let sb_writes = Arc::new(AtomicUsize::new(0));
        let sb_c = Arc::clone(&sb_writes);
        {
            let mut opts = Obr2OpenOptions::non_durable();
            opts.write_hook = Some(Arc::new(move |kind, _, _| {
                if kind == WriteKind::Superblock && sb_c.fetch_add(1, Ordering::SeqCst) == 1 {
                    return Err(ObrError::SimulatedPowerCut("cut after 1st sb".into()));
                }
                Ok(None)
            }));
            let mut pool = Obr2Pool::open(&disks, opts).unwrap();
            assert!(matches!(
                pool.write_stripe(0, &[&payload_b]),
                Err(ObrError::SimulatedPowerCut(_))
            ));
        }
        {
            let mut opts = Obr2OpenOptions::non_durable();
            opts.write_hook = Some(Arc::new(move |kind, _, _| {
                if kind == WriteKind::Superblock {
                    return Err(ObrError::SimulatedPowerCut("cut before next sb".into()));
                }
                Ok(None)
            }));
            let mut pool = Obr2Pool::open(&disks, opts).unwrap();
            assert!(matches!(
                pool.write_stripe(0, &[&payload_c]),
                Err(ObrError::SimulatedPowerCut(_))
            ));
        }
        for dropped in 0..3 {
            let survivors: Vec<PathBuf> = disks
                .iter()
                .enumerate()
                .filter_map(|(i, p)| (i != dropped).then_some(p.clone()))
                .collect();
            let pool = Obr2Pool::open(&survivors, Obr2OpenOptions::read_only()).unwrap();
            assert_eq!(pool.read_stripe(0).unwrap().0[0], payload_b);
        }
    }
}

#[test]
fn disjoint_subsets_cannot_both_open_writable_without_quorum_override() {
    // 1. OBR1 4-disk SDR split 2 vs 2: neither half has a majority quorum.
    {
        let dir = tempfile::tempdir().unwrap();
        let disks = make_disks(dir.path(), &[256, 256, 256, 256]);
        {
            let mut p = Obr1Pool::create(&disks, 1, 4096, None, false).unwrap();
            p.write_stripe(0, &[&pattern(1, 4096)]).unwrap();
        }
        assert!(matches!(
            Obr1Pool::open(&disks[0..2], Obr1OpenOptions::non_durable()),
            Err(ObrError::PolicyBlocked(_))
        ));
        assert!(matches!(
            Obr1Pool::open(&disks[2..4], Obr1OpenOptions::non_durable()),
            Err(ObrError::PolicyBlocked(_))
        ));
        assert!(Obr1Pool::open(&disks[0..2], Obr1OpenOptions::read_only()).is_ok());
        assert!(Obr1Pool::open(&disks[0..3], Obr1OpenOptions::non_durable()).is_ok());
    }

    // 2. OBR2 4-disk DDR split 2 vs 2: both halves have metadata replicas for read-only,
    //    yet neither half can open writable without majority quorum!
    {
        let dir = tempfile::tempdir().unwrap();
        let disks = make_disks(dir.path(), &[256, 256, 256, 256]);
        {
            let mut p = Obr2Pool::create(&disks, 2, 4096, None, false).unwrap();
            p.write_stripe(0, &[&pattern(2, 4096)]).unwrap();
        }
        assert!(matches!(
            Obr2Pool::open(&disks[0..2], Obr2OpenOptions::non_durable()),
            Err(ObrError::PolicyBlocked(_))
        ));
        assert!(matches!(
            Obr2Pool::open(&disks[2..4], Obr2OpenOptions::non_durable()),
            Err(ObrError::PolicyBlocked(_))
        ));
        assert!(Obr2Pool::open(&disks[0..2], Obr2OpenOptions::read_only()).is_ok());
        assert!(Obr2Pool::open(&disks[2..4], Obr2OpenOptions::read_only()).is_ok());
        assert!(Obr2Pool::open(&disks[0..3], Obr2OpenOptions::non_durable()).is_ok());
    }
}

#[test]
fn obr1_enforces_max_k_boundary_exact_64_allowed_and_65_rejected() {
    let dir = tempfile::tempdir().unwrap();
    let max_k = openbeyondraid::obr1::MAX_OBR1_STRIPE_K;
    // 65 small disks so a 64-data + 1-parity (XOR65) stripe at the exact boundary fits!
    let sizes = vec![256usize; max_k + 1];
    let disks = make_disks(dir.path(), &sizes);
    let mut pool = Obr1Pool::create(&disks, 1, 4096, None, false).unwrap();
    let block = vec![0xAAu8; 4096];

    // k = 65 must be rejected BEFORE staging any chunks (assert 0 disk writes via write_hook).
    let writes_seen = Arc::new(AtomicUsize::new(0));
    let writes_c = Arc::clone(&writes_seen);
    pool.set_write_hook(Some(Arc::new(move |_, _, _| {
        writes_c.fetch_add(1, Ordering::SeqCst);
        Ok(None)
    })));
    let too_wide: Vec<&[u8]> = vec![block.as_slice(); max_k + 1];
    let err = pool.write_stripe(0, &too_wide).unwrap_err();
    assert!(matches!(err, ObrError::InvalidArgument(_)));
    assert_eq!(writes_seen.load(Ordering::SeqCst), 0, "k=65 must fail before staging any chunk");
    assert_eq!(pool.stripe_count(), 0);
    pool.set_write_hook(None);

    // k = 64 (exact boundary) must succeed and reopen cleanly!
    let at_limit: Vec<&[u8]> = vec![block.as_slice(); max_k];
    pool.write_stripe(0, &at_limit).unwrap();
    drop(pool);
    let reopened = Obr1Pool::open(&disks, Obr1OpenOptions::read_only()).unwrap();
    assert_eq!(reopened.read_stripe(0).unwrap().0.len(), max_k);
}

#[test]
fn obr1_legacy_stale_member_roll_forward_does_not_cause_split_brain() {
    use std::io::{Read, Seek, SeekFrom, Write};
    let dir = tempfile::tempdir().unwrap();
    let disks = make_disks(dir.path(), &[256, 256, 256]);
    {
        let mut pool = Obr1Pool::create(&disks, 2, 4096, None, false).unwrap();
        pool.write_stripe(0, &[&pattern(7, 4096)]).unwrap();
    }
    // Convert disks[0] and disks[1] to legacy OBR1SB00 WITHOUT `"redundancy"`, and leave
    // disks[2] stale (wipe its gen-1 slot so it stays at gen 0)!
    for (idx, path) in disks.iter().enumerate() {
        let mut f = std::fs::OpenOptions::new().read(true).write(true).open(path).unwrap();
        for slot_off in [SB_SLOT_A_OFFSET, SB_SLOT_B_OFFSET] {
            let mut raw = vec![0u8; 65536];
            f.seek(SeekFrom::Start(slot_off)).unwrap();
            f.read_exact(&mut raw).unwrap();
            if &raw[0..8] != b"OBR1SB01" {
                continue;
            }
            let gen_val = u64::from_le_bytes(raw[8..16].try_into().unwrap());
            if idx == 2 && gen_val == 1 {
                // Make disk 2 stale at gen 0.
                f.seek(SeekFrom::Start(slot_off)).unwrap();
                f.write_all(&vec![0u8; 65536]).unwrap();
                continue;
            }
            let plen = u32::from_le_bytes(raw[16..20].try_into().unwrap()) as usize;
            let mut val: serde_json::Value =
                serde_json::from_slice(&raw[20..20 + plen]).unwrap();
            val.as_object_mut().unwrap().remove("redundancy");
            let new_payload = serde_json::to_vec(&val).unwrap();
            let mut legacy = vec![0u8; 65536];
            let crc = openbeyondraid::parity::crc32c(&new_payload);
            legacy[0..8].copy_from_slice(b"OBR1SB00");
            legacy[8..16].copy_from_slice(&gen_val.to_le_bytes());
            legacy[16..20].copy_from_slice(&(new_payload.len() as u32).to_le_bytes());
            legacy[20..24].copy_from_slice(&crc.to_le_bytes());
            legacy[24..24 + new_payload.len()].copy_from_slice(&new_payload);
            f.seek(SeekFrom::Start(slot_off)).unwrap();
            f.write_all(&legacy).unwrap();
        }
    }

    // Reopen writable (rolls disk 2 forward verbatim without writing any new generation) and close.
    {
        let pool = Obr1Pool::open(&disks, Obr1OpenOptions::non_durable()).unwrap();
        assert_eq!(pool.redundancy(), 2);
        assert!(!pool.has_stale_members());
    }
    // Next open across all 3 disks MUST succeed cleanly (no SplitBrain!).
    let reopened = Obr1Pool::open(&disks, Obr1OpenOptions::read_only()).unwrap();
    assert_eq!(reopened.redundancy(), 2);
    assert_eq!(reopened.read_stripe(0).unwrap().0[0], pattern(7, 4096));
}

#[test]
fn crc_valid_corrupt_schema_superblock_fails_closed() {
    use std::io::{Read, Seek, SeekFrom, Write};
    let dir = tempfile::tempdir().unwrap();
    let disks = make_disks(dir.path(), &[256, 256]);
    {
        let mut pool = Obr1Pool::create(&disks, 1, 4096, None, false).unwrap();
        pool.write_stripe(0, &[&pattern(5, 4096)]).unwrap();
    }
    // Write a CRC-valid gen 2 superblock onto slot A whose JSON schema is invalid.
    let bad_json = br#"{"disks":{},"stripes":{"0":"not-a-stripe-object"}}"#;
    let mut sb = vec![0u8; 65536];
    sb[0..8].copy_from_slice(b"OBR1SB01");
    sb[8..16].copy_from_slice(&2u64.to_le_bytes());
    sb[16..20].copy_from_slice(&(bad_json.len() as u32).to_le_bytes());
    sb[20..20 + bad_json.len()].copy_from_slice(bad_json);
    let crc = openbeyondraid::parity::crc32c(&sb[0..20 + bad_json.len()]);
    sb[20 + bad_json.len()..24 + bad_json.len()].copy_from_slice(&crc.to_le_bytes());

    let mut f = std::fs::OpenOptions::new().read(true).write(true).open(&disks[0]).unwrap();
    f.seek(SeekFrom::Start(SB_SLOT_A_OFFSET)).unwrap();
    f.write_all(&sb).unwrap();
    let mut check = [0u8; 8];
    f.seek(SeekFrom::Start(SB_SLOT_A_OFFSET)).unwrap();
    f.read_exact(&mut check).unwrap();
    assert_eq!(&check, b"OBR1SB01");

    // Must fail closed with InvalidFormat instead of silently opening gen 1!
    let err = Obr1Pool::open(&disks, Obr1OpenOptions::read_only())
        .err()
        .expect("CRC-valid schema error must fail closed");
    assert!(matches!(err, ObrError::InvalidFormat(_)));
}

#[test]
fn malformed_metadata_and_truncated_backing_files_rejected_cleanly_at_open() {
    // 1. Truncated OBR1 backing file rejected cleanly at open.
    {
        let dir = tempfile::tempdir().unwrap();
        let disks = make_disks(dir.path(), &[256, 256]);
        {
            let _ = Obr1Pool::create(&disks, 1, 4096, None, false).unwrap();
        }
        let f = std::fs::OpenOptions::new().write(true).open(&disks[0]).unwrap();
        f.set_len(OBR1_DATA_OFF + 4096).unwrap();
        let err = Obr1Pool::open(&disks, Obr1OpenOptions::read_only())
            .err()
            .expect("truncated OBR1 disk must fail to open");
        assert!(matches!(err, ObrError::InvalidFormat(_)));
    }

    // 2. Truncated OBR2 backing file rejected cleanly at open.
    {
        let dir = tempfile::tempdir().unwrap();
        let disks = make_disks(dir.path(), &[256, 256]);
        {
            let _ = Obr2Pool::create(&disks, 1, 4096, None, false).unwrap();
        }
        let f = std::fs::OpenOptions::new().write(true).open(&disks[0]).unwrap();
        f.set_len(OBR2_DATA_ARENA_OFFSET + 4096).unwrap();
        let err = Obr2Pool::open(&disks, Obr2OpenOptions::read_only())
            .err()
            .expect("truncated OBR2 disk must fail to open");
        assert!(matches!(err, ObrError::InvalidFormat(_)));
    }

    // 3. OBR1 corrupted superblock with out-of-range chunk is rejected at open (never panics).
    {
        use std::io::{Read, Seek, SeekFrom, Write};
        let dir = tempfile::tempdir().unwrap();
        let disks = make_disks(dir.path(), &[256, 256]);
        {
            let mut pool = Obr1Pool::create(&disks, 1, 4096, None, false).unwrap();
            pool.write_stripe(0, &[&pattern(3, 4096)]).unwrap();
        }
        for path in &disks {
            let mut f = std::fs::OpenOptions::new().read(true).write(true).open(path).unwrap();
            for slot_off in [SB_SLOT_A_OFFSET, SB_SLOT_B_OFFSET] {
                let mut raw = vec![0u8; 65536];
                f.seek(SeekFrom::Start(slot_off)).unwrap();
                f.read_exact(&mut raw).unwrap();
                if &raw[0..8] != b"OBR1SB01" {
                    continue;
                }
                let gen_val = u64::from_le_bytes(raw[8..16].try_into().unwrap());
                let plen = u32::from_le_bytes(raw[16..20].try_into().unwrap()) as usize;
                let mut val: serde_json::Value =
                    serde_json::from_slice(&raw[20..20 + plen]).unwrap();
                if let Some(cols) = val["stripes"]["0"]["cols"].as_array_mut() {
                    cols[0]["chunk"] = serde_json::json!(999_999u64);
                }
                let new_payload = serde_json::to_vec(&val).unwrap();
                let mut sb = vec![0u8; 65536];
                sb[0..8].copy_from_slice(b"OBR1SB01");
                sb[8..16].copy_from_slice(&gen_val.to_le_bytes());
                sb[16..20].copy_from_slice(&(new_payload.len() as u32).to_le_bytes());
                sb[20..20 + new_payload.len()].copy_from_slice(&new_payload);
                let crc = openbeyondraid::parity::crc32c(&sb[0..20 + new_payload.len()]);
                sb[20 + new_payload.len()..24 + new_payload.len()]
                    .copy_from_slice(&crc.to_le_bytes());
                f.seek(SeekFrom::Start(slot_off)).unwrap();
                f.write_all(&sb).unwrap();
            }
        }
        let err = Obr1Pool::open(&disks, Obr1OpenOptions::read_only())
            .err()
            .expect("out-of-range OBR1 chunk must fail validation at open");
        assert!(matches!(err, ObrError::InvalidFormat(_)));
    }
}
