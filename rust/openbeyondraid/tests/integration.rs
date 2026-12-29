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
    compare_obr2_profiles, detect_disk_format, migrate_obr1_to_obr2, plan_obr2_profile,
    plan_obr2_scenario, verify_membership_map, LunIntent, Obr1OpenOptions, Obr1Pool, Obr2LunHint,
    Obr2OpenOptions, Obr2Pool, Obr2Profile, ObrError, PoolFormat, PoolHealthState, WriteKind,
};

fn python_command() -> &'static str {
    let candidates = if cfg!(windows) {
        ["python", "python3"]
    } else {
        ["python3", "python"]
    };
    for candidate in candidates {
        if Command::new(candidate)
            .arg("--version")
            .output()
            .is_ok_and(|o| o.status.success())
        {
            return candidate;
        }
    }
    if cfg!(windows) { "python" } else { "python3" }
}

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

#[test]
fn obr1_python_rust_bidirectional_interop() {
    let td = tempfile::tempdir().unwrap();
    let disks = make_disks(td.path(), &[256, 320, 384, 512, 640]);
    let repo_root = Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .find(|p| p.join("beyondraid").join("open_beyondraid").is_dir())
        .expect("could not locate OpenDroboProject repository root");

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
        .expect("python must be available for interop test");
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

#[test]
fn obr2_evacuate_disk_migrates_data_and_metadata_and_retires_drive_cleanly() {
    let td = tempfile::tempdir().unwrap();
    let disks = make_disks(td.path(), &[256, 320, 384, 512, 640]);
    let wide_blocks = vec![pattern(41, 4096), pattern(42, 4096)];
    let wide_refs: Vec<&[u8]> = wide_blocks.iter().map(|b| b.as_slice()).collect();

    let (evac_uuid, pre_gen) = {
        let mut pool = Obr2Pool::create(&disks, 2, 4096, Some(1024 * 1024), false).unwrap();
        for s in 0..6u64 {
            pool.write_stripe(s, &[&pattern((s + 10) as u8, 4096)]).unwrap();
        }
        pool.write_stripe(100, &wide_refs).unwrap(); // CauchyRS(k=2, t=2) = 4 cols
        pool.write_bytes(81920 + 77, b"survives-graceful-evacuation!").unwrap();

        let layout_before = pool.layout_info();
        assert_eq!(layout_before.disks.len(), 5);
        assert_eq!(layout_before.mirror_stripes, 7);
        assert_eq!(layout_before.cauchy_rs_stripes, 1);
        assert_eq!(layout_before.manifest_format, "OBR2MFST");

        let pre_gen = pool.generation();
        // Evacuate the LARGEST disk (slot 4, 640 KiB) first so both data & metadata must migrate!
        let report = pool.evacuate_disk(&disks[4]).unwrap();
        assert!(report.was_present);
        assert!(report.stripes_migrated > 0, "expected active stripes to migrate off largest disk");
        assert_eq!(report.remaining_disks, 4);
        assert_eq!(report.generation, pre_gen + 1);
        assert!(report.stripes_migrated + report.stripes_untouched == 8);

        let sum = pool.summary();
        assert_eq!(sum.present_disks, 4);
        assert_eq!(sum.known_disks, 4);
        assert_eq!(sum.redundancy, 2); // ZERO degradation!
        assert_eq!(pool.layout_info().disks.len(), 4);

        // Attempting to evacuate another disk while a 4-column CauchyRS(2,2) stripe exists
        // must fail cleanly BEFORE mutating generation or metadata!
        let gen_after_first = pool.generation();
        let err = pool.evacuate_disk(&disks[3]).unwrap_err();
        assert!(matches!(err, ObrError::NoSpace(_)), "expected NoSpace, got {err:?}");
        assert_eq!(pool.generation(), gen_after_first);

        // After trimming the wide 4-col stripe, evacuating down to 3 disks (DDR minimum t+1=3) succeeds,
        // and trying to drop to 2 disks (below t+1=3) must fail cleanly!
        pool.trim_stripe(100).unwrap();
        let rep2 = pool.evacuate_disk(&disks[3]).unwrap();
        assert_eq!(rep2.remaining_disks, 3);
        let gen_at_three = pool.generation();
        let err2 = pool.evacuate_disk(&disks[2]).unwrap_err();
        assert!(matches!(err2, ObrError::NoSpace(_)), "expected NoSpace below t+1, got {err2:?}");
        assert_eq!(pool.generation(), gen_at_three);

        (report.evacuated_disk_uuid, pre_gen)
    };
    let _ = (evac_uuid, pre_gen);

    // Permanently delete BOTH evacuated disks from disk!
    std::fs::remove_file(&disks[4]).unwrap();
    std::fs::remove_file(&disks[3]).unwrap();

    // Reopen ONLY the 3 remaining disks -> 100% healthy DDR, zero bit-rot, zero missing cols!
    let mut reopened = Obr2Pool::open(&disks[..3], Obr2OpenOptions::read_only()).unwrap();
    assert_eq!(reopened.summary().present_disks, 3);
    assert_eq!(reopened.summary().known_disks, 3);
    assert_eq!(reopened.summary().redundancy, 2);
    for s in 0..6u64 {
        assert_eq!(reopened.read_stripe(s).unwrap().0[0], pattern((s + 10) as u8, 4096));
    }
    assert_eq!(
        reopened.read_bytes(81920 + 77, 29).unwrap(),
        b"survives-graceful-evacuation!"
    );
    let scrub = reopened.scrub(false).unwrap();
    assert_eq!(scrub.bitrot_detected, 0);
    assert_eq!(scrub.missing_cols, 0);
    assert_eq!(scrub.read_errors, 0);
}

#[test]
fn obr2_evacuate_dead_missing_disk_by_uuid_heals_degraded_pool_to_healthy() {
    let td = tempfile::tempdir().unwrap();
    let disks = make_disks(td.path(), &[256, 320, 384, 512]);
    let dead_uuid = {
        let mut pool = Obr2Pool::create(&disks, 1, 4096, Some(512 * 1024), false).unwrap();
        for s in 0..8u64 {
            pool.write_stripe(s, &[&pattern((s + 50) as u8, 4096)]).unwrap();
        }
        // Destroy the LARGEST disk (slot 3, 512 KiB) which is guaranteed to hold data + metadata!
        pool.layout_info().disks[3].disk_uuid.clone()
    };

    // Physically destroy disk 3
    std::fs::remove_file(&disks[3]).unwrap();

    // Open remaining 3 disks (degraded 3/4, has majority quorum 3*2 > 4) and retire dead_uuid
    {
        let mut pool = Obr2Pool::open(&disks[..3], Obr2OpenOptions::non_durable()).unwrap();
        assert_eq!(pool.summary().present_disks, 3);
        assert_eq!(pool.summary().known_disks, 4);
        assert_eq!(pool.summary().redundancy, 0);

        let rep = pool.evacuate_disk_by_uuid(&dead_uuid).unwrap();
        assert!(!rep.was_present);
        assert_eq!(rep.evacuated_disk_uuid, dead_uuid);
        assert!(rep.stripes_migrated > 0, "expected degraded stripes to be rebuilt off dead disk");
        assert_eq!(rep.remaining_disks, 3);
        assert_eq!(pool.summary().present_disks, 3);
        assert_eq!(pool.summary().known_disks, 3);
        assert_eq!(pool.summary().redundancy, 1);
    }

    // Reopen 3 surviving disks -> 100% healthy SDR pool with zero missing columns!
    let mut verified = Obr2Pool::open(&disks[..3], Obr2OpenOptions::read_only()).unwrap();
    assert_eq!(verified.summary().present_disks, 3);
    assert_eq!(verified.summary().known_disks, 3);
    assert_eq!(verified.summary().redundancy, 1);
    for s in 0..8u64 {
        assert_eq!(verified.read_stripe(s).unwrap().0[0], pattern((s + 50) as u8, 4096));
    }
    let scrub = verified.scrub(false).unwrap();
    assert_eq!(scrub.missing_cols, 0);
    assert_eq!(scrub.bitrot_detected, 0);
}

#[test]
fn obr2_evacuate_disk_power_cut_safety_before_and_during_superblock_flip() {
    let td = tempfile::tempdir().unwrap();
    let disks = make_disks(td.path(), &[320, 384, 448, 512]);
    {
        let mut pool = Obr2Pool::create(&disks, 1, 4096, Some(512 * 1024), false).unwrap();
        for s in 0..5u64 {
            pool.write_stripe(s, &[&pattern((s + 70) as u8, 4096)]).unwrap();
        }
    }

    // 1. Power cut during MetaPage staging (BEFORE superblock flip):
    //    All 4 disks must cleanly reopen at the old generation with 100% intact data!
    {
        let mut opts = Obr2OpenOptions::non_durable();
        opts.write_hook = Some(Arc::new(|kind, _, _| {
            if kind == WriteKind::MetaPage {
                Err(ObrError::SimulatedPowerCut("meta-cut-during-evac".into()))
            } else {
                Ok(None)
            }
        }));
        let mut pool = Obr2Pool::open(&disks, opts).unwrap();
        let pre_gen = pool.generation();
        let err = pool.evacuate_disk(&disks[0]).unwrap_err();
        assert!(matches!(err, ObrError::SimulatedPowerCut(_)));
        assert!(!pool.is_fenced()); // superblock flip never started!
        drop(pool);

        let check = Obr2Pool::open(&disks, Obr2OpenOptions::read_only()).unwrap();
        assert_eq!(check.generation(), pre_gen);
        assert_eq!(check.summary().known_disks, 4);
        for s in 0..5u64 {
            assert_eq!(check.read_stripe(s).unwrap().0[0], pattern((s + 70) as u8, 4096));
        }
    }

    // 2. Power cut mid-Superblock flip (after disk 1 gets new gen, disk 2 tears mid-write):
    //    Handle is fenced, AND reopening the 3 remaining disks cleanly adopts new gen with 100% data!
    {
        let seen = Arc::new(AtomicUsize::new(0));
        let seen_c = Arc::clone(&seen);
        let mut opts = Obr2OpenOptions::non_durable();
        opts.write_hook = Some(Arc::new(move |kind, _, _| {
            if kind == WriteKind::Superblock && seen_c.fetch_add(1, Ordering::SeqCst) == 1 {
                Ok(Some(21))
            } else {
                Ok(None)
            }
        }));
        let mut pool = Obr2Pool::open(&disks, opts).unwrap();
        let pre_gen = pool.generation();
        let err = pool.evacuate_disk(&disks[0]).unwrap_err();
        assert!(matches!(err, ObrError::SimulatedPowerCut(_)));
        assert!(pool.is_fenced());
        drop(pool);

        // Remaining 3 disks recover cleanly at `pre_gen + 1` and roll forward stale disk 2/3!
        let mut recovered = Obr2Pool::open(&disks[1..], Obr2OpenOptions::non_durable()).unwrap();
        assert_eq!(recovered.generation(), pre_gen + 1);
        assert_eq!(recovered.summary().present_disks, 3);
        assert_eq!(recovered.summary().known_disks, 3);
        assert_eq!(recovered.summary().redundancy, 1);
        for s in 0..5u64 {
            assert_eq!(recovered.read_stripe(s).unwrap().0[0], pattern((s + 70) as u8, 4096));
        }
        let scrub = recovered.scrub(false).unwrap();
        assert_eq!(scrub.missing_cols, 0);
        assert_eq!(scrub.bitrot_detected, 0);
    }
}

#[test]
fn obr_cli_end_to_end_lifecycle_obr2() {
    let td = tempfile::tempdir().unwrap();
    let disks = make_disks(td.path(), &[256, 320, 384]);
    let extra = td.path().join("disk_extra_512k.img");
    std::fs::write(&extra, vec![0u8; 512 * 1024]).unwrap();
    let bin = env!("CARGO_BIN_EXE_obr");

    let run_json = |args: &[&str]| -> serde_json::Value {
        let out = Command::new(bin).args(args).output().expect("spawn obr CLI");
        assert!(
            out.status.success(),
            "obr {:?} failed:\nstdout={}\nstderr={}",
            args,
            String::from_utf8_lossy(&out.stdout),
            String::from_utf8_lossy(&out.stderr)
        );
        serde_json::from_slice(&out.stdout).expect("obr CLI must emit valid JSON")
    };

    let d0 = disks[0].to_str().unwrap();
    let d1 = disks[1].to_str().unwrap();
    let d2 = disks[2].to_str().unwrap();
    let d3 = extra.to_str().unwrap();

    // 1. create
    let created = run_json(&["create", "--format", "obr2", "--redundancy", "1", d0, d1, d2]);
    assert_eq!(created["format"], "Obr2");
    assert_eq!(created["present_disks"], 3);

    // 2. inspect --verbose
    let inspected = run_json(&["inspect", "--verbose", d0, d1, d2]);
    assert_eq!(inspected["layout"]["manifest_format"], "OBR2MFST");
    assert_eq!(inspected["layout"]["disks"].as_array().unwrap().len(), 3);

    // 3. add-disk
    let added = run_json(&["add-disk", "--new-disk", d3, d0, d1, d2]);
    assert_eq!(added["summary"]["present_disks"], 4);

    // 4. relayout SDR -> DDR
    let rel = run_json(&["relayout", "--redundancy", "2", d0, d1, d2, d3]);
    assert_eq!(rel["redundancy"], 2);

    // 5. rebalance + scrub
    let _reb = run_json(&["rebalance", d0, d1, d2, d3]);
    let scrub = run_json(&["scrub", d0, d1, d2, d3]);
    assert_eq!(scrub["bitrot_detected"], 0);
    assert_eq!(scrub["missing_cols"], 0);

    // 6. evacuate d0 cleanly, delete d0, then inspect remaining 3 disks!
    let evac = run_json(&["evacuate", "--disk", d0, d0, d1, d2, d3]);
    assert_eq!(evac["was_present"], true);
    assert_eq!(evac["remaining_disks"], 3);
    std::fs::remove_file(&disks[0]).unwrap();

    let final_insp = run_json(&["inspect", "--verbose", d1, d2, d3]);
    assert_eq!(final_insp["summary"]["present_disks"], 3);
    assert_eq!(final_insp["summary"]["known_disks"], 3);
    assert_eq!(final_insp["summary"]["redundancy"], 2);
}

#[test]
fn obr2_profiles_max_speed_balanced_max_protection_and_live_switch() {
    // 1. Compare all 3 profiles on an 8-bay mixed-size fleet (2TB, 2TB, 4TB, 4TB, 8TB, 8TB, 12TB, 16TB)
    let tb = 1024u64 * 1024 * 1024 * 1024;
    let mixed = vec![2 * tb, 2 * tb, 4 * tb, 4 * tb, 8 * tb, 8 * tb, 12 * tb, 16 * tb];
    let plans = compare_obr2_profiles(&mixed, None).unwrap();
    assert_eq!(plans.len(), 3);
    assert_eq!(plans[0].profile, Obr2Profile::MaxSpeed);
    assert_eq!(plans[0].redundancy, 1);
    assert_eq!(plans[0].recommended_block_size, 65_536);
    assert_eq!(plans[1].profile, Obr2Profile::Balanced);
    assert_eq!(plans[1].redundancy, 2);
    assert_eq!(plans[1].recommended_block_size, 16_384);
    assert_eq!(plans[2].profile, Obr2Profile::MaxProtection);
    assert_eq!(plans[2].redundancy, 4); // QDR on 6+ drives!
    assert!(plans[0].usable_capacity_bytes > plans[1].usable_capacity_bytes);
    assert!(plans[1].usable_capacity_bytes > plans[2].usable_capacity_bytes);

    // 5-bay MaxProtection selects TDR (t=3)
    let rec5 = plan_obr2_profile(&mixed[..5], Obr2Profile::MaxProtection, None).unwrap();
    assert_eq!(rec5.redundancy, 3);

    // 2. Create pool with MaxSpeed -> write data -> live switch Balanced -> MaxProtection (QDR!) -> MaxSpeed!
    let td = tempfile::tempdir().unwrap();
    let disks = make_disks(td.path(), &[512, 512, 640, 640, 768, 768]);
    let (mut pool, rec) =
        Obr2Pool::create_with_profile(&disks, Obr2Profile::MaxSpeed, Some(4096), None, false)
            .unwrap();
    assert_eq!(rec.redundancy, 1);
    for s in 0..10u64 {
        pool.write_stripe(s, &[&pattern((s + 15) as u8, 4096)]).unwrap();
    }

    let opt_bal = pool.optimize_for_profile(Obr2Profile::Balanced).unwrap();
    assert_eq!(opt_bal.previous_redundancy, 1);
    assert_eq!(opt_bal.new_redundancy, 2);

    let opt_prot = pool.optimize_for_profile(Obr2Profile::MaxProtection).unwrap();
    assert_eq!(opt_prot.previous_redundancy, 2);
    assert_eq!(opt_prot.new_redundancy, 4); // QDR across 6 disks!
    assert_eq!(pool.summary().redundancy, 4);

    let opt_speed = pool.optimize_for_profile(Obr2Profile::MaxSpeed).unwrap();
    assert_eq!(opt_speed.previous_redundancy, 4);
    assert_eq!(opt_speed.new_redundancy, 1);
    for s in 0..10u64 {
        assert_eq!(pool.read_stripe(s).unwrap().0[0], pattern((s + 15) as u8, 4096));
    }
}

#[test]
fn obr2_multi_disk_live_array_shrink_and_virtual_lun_shrink() {
    let td = tempfile::tempdir().unwrap();
    // 6-disk mixed-size DDR pool (t=2): shrink by TWO disks AT ONCE (6 -> 4) in one atomic CoW gen!
    let disks = make_disks(td.path(), &[320, 384, 448, 512, 640, 768]);
    {
        let mut pool = Obr2Pool::create(&disks, 2, 4096, Some(1024 * 1024), false).unwrap();
        for s in 0..12u64 {
            pool.write_stripe(s, &[&pattern((s + 30) as u8, 4096)]).unwrap();
        }
        // Write a tail block near 512 KiB (block 120 = byte 491520..495616)
        pool.write_bytes(120 * 4096, &pattern(200, 4096)).unwrap();

        // 1. Virtual shrink MUST refuse shrinking below 495616 B while block 120 exists!
        let err_v = pool.shrink_virtual_size(256 * 1024).unwrap_err();
        assert!(matches!(err_v, ObrError::InvalidArgument(_)));

        // After TRIMming block 120, virtual shrink down to 256 KiB succeeds cleanly!
        assert_eq!(pool.trim_bytes(120 * 4096, 4096).unwrap(), 1);
        let vrep = pool.shrink_virtual_size(256 * 1024).unwrap();
        assert_eq!(vrep.previous_virtual_size, 1024 * 1024);
        assert_eq!(vrep.new_virtual_size, 256 * 1024);
        assert_eq!(pool.virtual_size(), 256 * 1024);

        // 2. Multi-disk shrink plan: removing 4 drives from 6 (leaving 2 < t+1=3) is infeasible!
        let bad_plan = pool.shrink_plan(&disks[2..]).unwrap();
        assert!(!bad_plan.feasible);
        assert!(bad_plan.blocking_reason.is_some());

        // 3. Multi-disk shrink plan: removing the TWO largest drives (disks[4], disks[5]) -> 4 remain!
        let good_plan = pool.shrink_plan(&disks[4..]).unwrap();
        assert!(good_plan.feasible, "expected feasible shrink plan: {good_plan:?}");
        assert_eq!(good_plan.remaining_disks, 4);
        assert!(good_plan.stripes_to_migrate > 0);
        assert!(good_plan.projected_usable_bytes < good_plan.current_usable_bytes);

        let srep = pool.shrink_disks(&disks[4..]).unwrap();
        assert_eq!(srep.retired_disk_uuids.len(), 2);
        assert_eq!(srep.remaining_disks, 4);
        assert!(srep.stripes_migrated > 0);
        assert_eq!(pool.summary().present_disks, 4);
        assert_eq!(pool.summary().known_disks, 4);
        assert_eq!(pool.summary().redundancy, 2);
    }

    // Permanently delete BOTH retired largest drives!
    std::fs::remove_file(&disks[4]).unwrap();
    std::fs::remove_file(&disks[5]).unwrap();

    // Reopen ONLY the 4 surviving disks -> 100% healthy DDR, virtual_size=256 KiB, zero errors!
    let mut reopened = Obr2Pool::open(&disks[..4], Obr2OpenOptions::read_only()).unwrap();
    assert_eq!(reopened.virtual_size(), 256 * 1024);
    assert_eq!(reopened.summary().present_disks, 4);
    assert_eq!(reopened.summary().known_disks, 4);
    assert_eq!(reopened.summary().redundancy, 2);
    for s in 0..12u64 {
        assert_eq!(reopened.read_stripe(s).unwrap().0[0], pattern((s + 30) as u8, 4096));
    }
    let scrub = reopened.scrub(false).unwrap();
    assert_eq!(scrub.bitrot_detected, 0);
    assert_eq!(scrub.missing_cols, 0);
}

#[test]
fn obr_cli_plan_optimize_shrink_and_shrink_virtual_end_to_end() {
    let td = tempfile::tempdir().unwrap();
    let disks = make_disks(td.path(), &[320, 384, 448, 512, 640]);
    let bin = env!("CARGO_BIN_EXE_obr");

    let run_json = |args: &[&str]| -> serde_json::Value {
        let out = Command::new(bin).args(args).output().expect("spawn obr CLI");
        assert!(
            out.status.success(),
            "obr {:?} failed:\nstdout={}\nstderr={}",
            args,
            String::from_utf8_lossy(&out.stdout),
            String::from_utf8_lossy(&out.stderr)
        );
        serde_json::from_slice(&out.stdout).expect("obr CLI must emit valid JSON")
    };

    // 1. obr plan --sizes 2TB,4TB,8TB,12TB,16TB
    let plans = run_json(&["plan", "--sizes", "2TB,4TB,8TB,12TB,16TB"]);
    assert_eq!(plans.as_array().unwrap().len(), 3);
    assert_eq!(plans[0]["redundancy"], 1);
    assert_eq!(plans[1]["redundancy"], 2);
    assert_eq!(plans[2]["redundancy"], 3); // 5 drives -> TDR!

    let d: Vec<&str> = disks.iter().map(|p| p.to_str().unwrap()).collect();

    // 2. create with --profile max-speed --block-size 4096 --virtual-size 512KB
    let created = run_json(&[
        "create",
        "--profile",
        "max-speed",
        "--block-size",
        "4096",
        "--virtual-size",
        "512KB",
        d[0],
        d[1],
        d[2],
        d[3],
        d[4],
    ]);
    assert_eq!(created["summary"]["configured_redundancy"], 1);
    assert_eq!(created["summary"]["virtual_size"], 512 * 1024);

    // 3. optimize -> balanced (DDR)
    let opt = run_json(&["optimize", "--profile", "balanced", d[0], d[1], d[2], d[3], d[4]]);
    assert_eq!(opt["new_redundancy"], 2);

    // 4. shrink-virtual -> 256KB
    let sv = run_json(&[
        "shrink-virtual",
        "--virtual-size",
        "256KB",
        d[0],
        d[1],
        d[2],
        d[3],
        d[4],
    ]);
    assert_eq!(sv["new_virtual_size"], 256 * 1024);

    // 5. shrink-plan + multi-disk shrink removing d[3] and d[4] (5 -> 3 DDR)
    let sp = run_json(&[
        "shrink-plan",
        "--disk",
        d[3],
        "--disk",
        d[4],
        d[0],
        d[1],
        d[2],
        d[3],
        d[4],
    ]);
    assert_eq!(sp["feasible"], true);
    assert_eq!(sp["remaining_disks"], 3);

    let sr = run_json(&[
        "shrink",
        "--disk",
        d[3],
        "--disk",
        d[4],
        d[0],
        d[1],
        d[2],
        d[3],
        d[4],
    ]);
    assert_eq!(sr["remaining_disks"], 3);
    std::fs::remove_file(&disks[3]).unwrap();
    std::fs::remove_file(&disks[4]).unwrap();

    let insp = run_json(&["inspect", "--verbose", d[0], d[1], d[2]]);
    assert_eq!(insp["summary"]["present_disks"], 3);
    assert_eq!(insp["summary"]["known_disks"], 3);
    assert_eq!(insp["summary"]["redundancy"], 2);
    assert_eq!(insp["summary"]["virtual_size"], 256 * 1024);
}

#[test]
fn obr2_live_expand_multi_disk_and_virtual_lun_growth() {
    let td = tempfile::tempdir().unwrap();
    let base = make_disks(td.path(), &[256, 320, 384]);
    let extras = vec![
        td.path().join("expand_512k.img"),
        td.path().join("expand_640k.img"),
    ];
    std::fs::write(&extras[0], vec![0u8; 512 * 1024]).unwrap();
    std::fs::write(&extras[1], vec![0u8; 640 * 1024]).unwrap();

    {
        let mut pool = Obr2Pool::create(&base, 1, 4096, Some(512 * 1024), false).unwrap();
        for s in 0..8u64 {
            pool.write_stripe(s, &[&pattern((s + 11) as u8, 4096)]).unwrap();
        }
        let pre_gen = pool.generation();
        let plan = pool.expand_plan(&extras, true).unwrap();
        assert!(plan.feasible);
        assert_eq!(plan.new_disk_count, 5);
        assert!(plan.usable_gain_bytes > 0);
        assert_eq!(plan.stripes_to_rebalance, 8);

        // Single atomic generation bump adds BOTH disks + rebalances all 8 stripes!
        let rep = pool.expand_disks(&extras, true).unwrap();
        assert_eq!(rep.added_disk_uuids.len(), 2);
        assert_eq!(rep.new_disk_count, 5);
        assert_eq!(rep.rebalanced_stripes, 8);
        assert_eq!(rep.generation, pre_gen + 1);
        assert!(rep.new_usable_bytes > rep.previous_usable_bytes);

        // Grow thin LUN virtual size
        let vrep = pool.expand_virtual_size(2 * 1024 * 1024).unwrap();
        assert_eq!(vrep.previous_virtual_size, 512 * 1024);
        assert_eq!(vrep.new_virtual_size, 2 * 1024 * 1024);
        assert_eq!(pool.virtual_size(), 2 * 1024 * 1024);
    }

    let mut all = base.clone();
    all.extend_from_slice(&extras);
    let reopened = Obr2Pool::open(&all, Obr2OpenOptions::read_only()).unwrap();
    assert_eq!(reopened.summary().present_disks, 5);
    assert_eq!(reopened.virtual_size(), 2 * 1024 * 1024);
    assert!(reopened.health_status().audit.last_expand_gen.is_some());
    for s in 0..8u64 {
        assert_eq!(reopened.read_stripe(s).unwrap().0[0], pattern((s + 11) as u8, 4096));
    }
}

#[test]
fn obr2_profile_pinning_optimize_plan_and_cooperative_pause() {
    use std::sync::atomic::AtomicBool;
    let td = tempfile::tempdir().unwrap();
    let disks = make_disks(td.path(), &[384, 384, 512, 512, 640]);
    let mut pool = Obr2Pool::create(&disks, 1, 4096, None, false).unwrap();
    for s in 0..6u64 {
        pool.write_stripe(s, &[&pattern((s + 22) as u8, 4096)]).unwrap();
    }

    // Pin Balanced -> plan reports pinned_conflict for MaxProtection, unforced optimize refuses!
    pool.pin_profile(Some(Obr2Profile::Balanced)).unwrap();
    assert_eq!(pool.pinned_profile(), Some(Obr2Profile::Balanced));
    let plan = pool.optimize_plan(Obr2Profile::MaxProtection).unwrap();
    assert!(plan.feasible);
    assert!(plan.pinned_conflict);
    assert_eq!(plan.target_redundancy, 3);
    assert!(plan.bytes_to_move > 0);
    let err = pool.optimize_for_profile(Obr2Profile::MaxProtection).unwrap_err();
    assert!(matches!(err, ObrError::PolicyBlocked(_)));

    // Cooperative pause flag aborts cleanly before commit leaving generation unchanged!
    let paused = AtomicBool::new(true);
    let pre_gen = pool.generation();
    let err_pause = pool
        .optimize_for_profile_opts(Obr2Profile::MaxProtection, true, None, Some(&paused))
        .unwrap_err();
    assert!(matches!(err_pause, ObrError::PolicyBlocked(_)));
    assert_eq!(pool.generation(), pre_gen);

    // Forced unpaused optimize succeeds and persists updated pin + audit!
    let rep = pool
        .optimize_for_profile_opts(Obr2Profile::MaxProtection, true, Some(500), None)
        .unwrap();
    assert_eq!(rep.new_redundancy, 3);
    assert_eq!(pool.pinned_profile(), Some(Obr2Profile::MaxProtection));
    assert!(pool.health_status().audit.last_optimize_gen.is_some());
}

#[test]
fn obr2_failed_disk_replace_and_detailed_bitrot_scrub_and_verify_reads() {
    use std::io::{Read, Seek, SeekFrom, Write};
    let td = tempfile::tempdir().unwrap();
    let disks = make_disks(td.path(), &[256, 320, 384, 512]);
    let replacement = td.path().join("replacement_768k.img");
    std::fs::write(&replacement, vec![0u8; 768 * 1024]).unwrap();

    let dead_uuid = {
        let mut pool = Obr2Pool::create(&disks, 1, 4096, Some(512 * 1024), false).unwrap();
        for s in 0..8u64 {
            pool.write_stripe(s, &[&pattern((s + 40) as u8, 4096)]).unwrap();
        }
        // Enable paranoid verify_reads on-disk!
        pool.set_verify_reads(true).unwrap();
        pool.layout_info().disks[3].disk_uuid.clone()
    };

    // Destroy largest disk (slot 3) and replace with a BIGGER 768 KiB drive!
    std::fs::remove_file(&disks[3]).unwrap();
    {
        let mut pool = Obr2Pool::open(&disks[..3], Obr2OpenOptions::non_durable()).unwrap();
        assert_eq!(pool.health_status().state, PoolHealthState::Degraded);
        assert!(pool.verify_reads_enabled());
        let rrep = pool.replace_disk(&dead_uuid, &replacement, None, None).unwrap();
        assert_eq!(rrep.old_disk_uuid, dead_uuid);
        assert!(rrep.stripes_rebuilt > 0);
        assert_eq!(rrep.vulnerable_stripes_after, 0);
        assert_eq!(rrep.percent_complete, 100);
        assert_eq!(pool.health_status().state, PoolHealthState::Healthy);
    }

    let mut new_set = disks[..3].to_vec();
    new_set.push(replacement);

    // Inject silent 1-byte bit-rot into the SECOND mirror copy of stripe 0!
    let (bad_disk_uuid, bad_path, bad_chunk) = {
        let pool = Obr2Pool::open(&new_set, Obr2OpenOptions::read_only()).unwrap();
        let (du, p, ch) = pool.sample_allocated_chunk(None).unwrap();
        (du, p, ch)
    };
    {
        let mut f = std::fs::OpenOptions::new().read(true).write(true).open(&bad_path).unwrap();
        let off = OBR2_DATA_ARENA_OFFSET + bad_chunk * 4096 + 17;
        f.seek(SeekFrom::Start(off)).unwrap();
        let mut b = [0u8; 1];
        f.read_exact(&mut b).unwrap();
        b[0] ^= 0xFF;
        f.seek(SeekFrom::Start(off)).unwrap();
        f.write_all(&b).unwrap();
    }

    // verify_reads surfaces bit-rot even on a healthy mirror read, AND scrub_detailed attributes exact disk UUID & heals!
    {
        let mut pool = Obr2Pool::open(&new_set, Obr2OpenOptions::non_durable()).unwrap();
        let (_, notes) = pool.read_stripe(0).unwrap();
        assert!(notes.iter().any(|n| n.contains("BIT-ROT")), "verify_reads must surface mirror bit-rot: {notes:?}");

        let sc = pool.scrub_detailed(true, None, None, None, None).unwrap();
        assert_eq!(sc.bitrot_detected, 1);
        assert_eq!(sc.silent_corrections, 1);
        assert_eq!(sc.unrecoverable_stripes, 0);
        assert_eq!(sc.per_disk_bad_chunks.get(&bad_disk_uuid).copied(), Some(1));
        assert_eq!(pool.health_status().audit.last_scrub_healed, 1);

        // Second scrub is 100% clean!
        let sc2 = pool.scrub_detailed(false, None, None, None, None).unwrap();
        assert_eq!(sc2.bitrot_detected, 0);
        assert!(sc2.per_disk_bad_chunks.is_empty());
    }
}

#[test]
fn obr2_cow_snapshots_clone_hot_spares_luns_freeze_thaw_unlocked_ro_and_membership() {
    let td = tempfile::tempdir().unwrap();
    let disks = make_disks(td.path(), &[384, 384, 512, 512, 640]);
    let clone_disks = vec![
        td.path().join("clone0.img"),
        td.path().join("clone1.img"),
    ];
    std::fs::write(&clone_disks[0], vec![0u8; 384 * 1024]).unwrap();
    std::fs::write(&clone_disks[1], vec![0u8; 384 * 1024]).unwrap();

    let (spare_uuid, failed_uuid, membership_map) = {
        let mut pool = Obr2Pool::create(&disks, 1, 4096, Some(1024 * 1024), false).unwrap();

        // 1. Write v1 data -> create zero-copy CoW snapshot "v1" -> overwrite live block with v2!
        pool.write_bytes(0, b"SNAPSHOT-VERSION-ONE-DATA!").unwrap();
        let snap = pool.create_snapshot("v1").unwrap();
        assert_eq!(snap.name, "v1");
        assert_eq!(snap.stripe_count, 1);

        pool.write_bytes(0, b"LIVE-VERSION-TWO-OVERWRITE").unwrap();
        assert_eq!(pool.read_bytes(0, 26).unwrap(), b"LIVE-VERSION-TWO-OVERWRITE");
        assert_eq!(pool.read_snapshot_bytes("v1", 0, 26).unwrap(), b"SNAPSHOT-VERSION-ONE-DATA!");

        // Clone snapshot "v1" onto independent pool & verify frozen v1 data!
        let clone_rep = pool.clone_snapshot_to_pool("v1", &clone_disks, Some(1)).unwrap();
        assert!(clone_rep.verified_byte_for_byte);
        let cloned = Obr2Pool::open(&clone_disks, Obr2OpenOptions::read_only()).unwrap();
        assert_eq!(cloned.read_bytes(0, 26).unwrap(), b"SNAPSHOT-VERSION-ONE-DATA!");
        drop(cloned);

        // 2. Define per-LUN QoS hint
        pool.define_lun(Obr2LunHint {
            name: "media-share".into(),
            offset_bytes: 0,
            length_bytes: 512 * 1024,
            intent: LunIntent::SequentialMedia,
            preferred_block_size: 65_536,
            read_only: false,
        })
        .unwrap();
        assert_eq!(pool.list_luns().len(), 1);

        // 3. Configure disk 4 as standby hot-spare + partial-spare reserved free-chunk budget
        let info = pool.layout_info();
        let spare_u = info.disks[4].disk_uuid.clone();
        let fail_u = info.disks[3].disk_uuid.clone();
        pool.set_hot_spare(&spare_u, true).unwrap();
        pool.set_spare_policy(true, 4).unwrap();
        let st = pool.health_status();
        assert_eq!(st.spare_disk_uuids, vec![spare_u.clone()]);
        assert_eq!(st.reserved_free_chunks, 4);
        assert_eq!(st.snapshot_count, 1);
        assert_eq!(st.lun_count, 1);

        // 4. Emergency read-only unlocked open works EVEN WHILE we hold the exclusive write lock!
        let ro_peek = Obr2Pool::open(&disks, Obr2OpenOptions::read_only_unlocked()).unwrap();
        assert_eq!(ro_peek.read_bytes(0, 26).unwrap(), b"LIVE-VERSION-TWO-OVERWRITE");
        assert_eq!(ro_peek.read_snapshot_bytes("v1", 0, 26).unwrap(), b"SNAPSHOT-VERSION-ONE-DATA!");
        drop(ro_peek);

        // 5. Maintenance freeze persists across reopen and blocks writes until thaw!
        pool.freeze().unwrap();
        assert_eq!(pool.health_status().state, PoolHealthState::Frozen);
        assert!(matches!(
            pool.write_bytes(4096, b"blocked-while-frozen"),
            Err(ObrError::PolicyBlocked(_))
        ));
        let map = pool.export_membership_map();
        assert!(map.frozen);
        (spare_u, fail_u, map)
    };

    // Reopen -> verify frozen persisted, membership map matches, thaw, then destroy disk 3 & promote hot-spare!
    let mv = verify_membership_map(&disks, &membership_map).unwrap();
    assert!(mv.matches);

    {
        let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::non_durable()).unwrap();
        assert!(pool.is_frozen());
        assert!(matches!(pool.write_bytes(4096, b"still-frozen"), Err(ObrError::PolicyBlocked(_))));
        pool.thaw().unwrap();
        assert!(!pool.is_frozen());
    }

    // Kill primary disk 3 -> open [0,1,2,4] -> activate hot-spare -> healthy 4/4 AND snapshot v1 still intact!
    std::fs::remove_file(&disks[3]).unwrap();
    let survivors = vec![disks[0].clone(), disks[1].clone(), disks[2].clone(), disks[4].clone()];
    {
        let mut pool = Obr2Pool::open(&survivors, Obr2OpenOptions::non_durable()).unwrap();
        let rep = pool.activate_hot_spare(&failed_uuid).unwrap();
        assert_eq!(rep.old_disk_uuid, failed_uuid);
        assert_eq!(rep.new_disk_uuid, spare_uuid);
        assert_eq!(pool.health_status().state, PoolHealthState::Healthy);
        assert!(pool.health_status().spare_disk_uuids.is_empty());
        assert_eq!(pool.read_bytes(0, 26).unwrap(), b"LIVE-VERSION-TWO-OVERWRITE");
        assert_eq!(pool.read_snapshot_bytes("v1", 0, 26).unwrap(), b"SNAPSHOT-VERSION-ONE-DATA!");
        assert!(pool.delete_snapshot("v1").unwrap());
        assert!(pool.list_snapshots().is_empty());
    }
}

#[test]
fn obr2_scenario_planner_and_obr1_migration_and_block_size_migration() {
    use std::io::{Read, Seek, SeekFrom, Write};
    let tb = 1024u64 * 1024 * 1024 * 1024;
    let sizes = vec![2 * tb, 4 * tb, 8 * tb, 12 * tb, 16 * tb];
    let scen = plan_obr2_scenario(&sizes, Some(10 * tb), Some(2), None).unwrap();
    assert!(scen.meets_desired_usable);
    assert!(scen.meets_max_failures);
    assert_eq!(scen.recommended.redundancy, 2);
    assert_eq!(scen.survival_table.len(), 4);
    assert!(scen.survival_table[0].still_survives_data);
    assert!(scen.survival_table[1].still_survives_data);
    assert!(!scen.survival_table[2].still_survives_data);
    assert_eq!(scen.what_if_removals.len(), 5);

    // 1. Create OBR1 pool, write stripes, inject 1-byte bit-rot -> migrate_obr1_to_obr2 heals & verifies!
    let td = tempfile::tempdir().unwrap();
    let obr1_disks = make_disks(td.path(), &[256, 256, 320]);
    let obr2_disks = vec![
        td.path().join("mig_d0.img"),
        td.path().join("mig_d1.img"),
        td.path().join("mig_d2.img"),
        td.path().join("mig_d3.img"),
    ];
    for p in &obr2_disks {
        std::fs::write(p, vec![0u8; 384 * 1024]).unwrap();
    }
    let b0 = pattern(71, 4096);
    let b1 = pattern(72, 4096);
    let (path0, off0) = {
        let mut p1 = Obr1Pool::create(&obr1_disks, 1, 4096, Some(256 * 1024), false).unwrap();
        p1.write_stripe(0, &[&b0]).unwrap();
        p1.write_stripe(1, &[&b1]).unwrap();
        let (du0, _ch0, off0) = p1.first_stripe_chunk_location(None).unwrap();
        let path0 = p1.disk_path(&du0).unwrap().to_path_buf();
        (path0, off0)
    };
    // Flip 1 byte in an allocated chunk on disk after closing p1 cleanly (Windows-safe)
    {
        let mut f = std::fs::OpenOptions::new().read(true).write(true).open(&path0).unwrap();
        let off = off0 + 9;
        f.seek(SeekFrom::Start(off)).unwrap();
        let mut byte = [0u8; 1];
        f.read_exact(&mut byte).unwrap();
        byte[0] ^= 0xAA;
        f.seek(SeekFrom::Start(off)).unwrap();
        f.write_all(&byte).unwrap();
    }

    let mrep = migrate_obr1_to_obr2(
        &obr1_disks,
        &obr2_disks,
        None,
        Some(Obr2Profile::Balanced),
        true,
        false,
    )
    .unwrap();
    assert_eq!(mrep.source_format, PoolFormat::Obr1);
    assert_eq!(mrep.target_format, PoolFormat::Obr2);
    assert_eq!(mrep.target_redundancy, 2);
    assert_eq!(mrep.stripes_copied, 2);
    assert_eq!(mrep.source_bitrot_healed_during_copy, 1);
    assert!(mrep.verified_byte_for_byte);

    // 2. Full pool-wide block-size migration (4 KiB -> 16 KiB) with byte-for-byte verification!
    let bs16_disks = vec![
        td.path().join("bs16_d0.img"),
        td.path().join("bs16_d1.img"),
        td.path().join("bs16_d2.img"),
    ];
    for p in &bs16_disks {
        std::fs::write(p, vec![0u8; 512 * 1024]).unwrap();
    }
    let obr2_src = Obr2Pool::open(&obr2_disks, Obr2OpenOptions::read_only()).unwrap();
    assert_eq!(obr2_src.read_stripe(0).unwrap().0[0], b0);
    assert_eq!(obr2_src.read_stripe(1).unwrap().0[0], b1);
    let brep = obr2_src.migrate_block_size(&bs16_disks, 16_384, Some(1)).unwrap();
    assert_eq!(brep.old_block_size, 4096);
    assert_eq!(brep.new_block_size, 16_384);
    assert!(brep.verified_byte_for_byte);
    let obr2_16k = Obr2Pool::open(&bs16_disks, Obr2OpenOptions::read_only()).unwrap();
    assert_eq!(obr2_16k.block_size(), 16_384);
    assert_eq!(obr2_16k.read_bytes(0, 4096).unwrap(), b0);
    assert_eq!(obr2_16k.read_bytes(4096, 4096).unwrap(), b1);
}

#[test]
fn obr_cli_complete_18_point_lifecycle_end_to_end() {
    let td = tempfile::tempdir().unwrap();
    let disks = make_disks(td.path(), &[320, 384, 448]);
    let extra = td.path().join("cli_expand_512k.img");
    std::fs::write(&extra, vec![0u8; 512 * 1024]).unwrap();
    let bin = env!("CARGO_BIN_EXE_obr");

    let run_json = |args: &[&str]| -> serde_json::Value {
        let out = Command::new(bin).args(args).output().expect("spawn obr CLI");
        assert!(
            out.status.success(),
            "obr {:?} failed:\nstdout={}\nstderr={}",
            args,
            String::from_utf8_lossy(&out.stdout),
            String::from_utf8_lossy(&out.stderr)
        );
        serde_json::from_slice(&out.stdout).expect("obr CLI must emit valid JSON")
    };

    // Scenario planner with --desired-usable & --max-failures
    let scen = run_json(&[
        "plan",
        "--sizes",
        "4TB,4TB,8TB,12TB,12TB",
        "--desired-usable",
        "12TB",
        "--max-failures",
        "2",
    ]);
    assert_eq!(scen["meets_max_failures"], true);
    assert_eq!(scen["what_if_removals"].as_array().unwrap().len(), 5);

    let d0 = disks[0].to_str().unwrap();
    let d1 = disks[1].to_str().unwrap();
    let d2 = disks[2].to_str().unwrap();
    let d3 = extra.to_str().unwrap();

    run_json(&["create", "--format", "obr2", "--redundancy", "1", "--virtual-size", "256KB", d0, d1, d2]);
    let st = run_json(&["status", d0, d1, d2]);
    assert_eq!(st["state"], "Healthy");

    let ep = run_json(&["expand-plan", "--disk", d3, "--rebalance", d0, d1, d2]);
    assert_eq!(ep["feasible"], true);
    let er = run_json(&["expand", "--disk", d3, "--rebalance", d0, d1, d2]);
    assert_eq!(er["new_disk_count"], 4);

    let ev = run_json(&["expand-virtual", "--virtual-size", "1MB", d0, d1, d2, d3]);
    assert_eq!(ev["new_virtual_size"], 1024 * 1024);

    let sn = run_json(&["snapshot", "create", "--name", "snap-cli", d0, d1, d2, d3]);
    assert_eq!(sn["name"], "snap-cli");
    let sn_list = run_json(&["snapshot", "list", d0, d1, d2, d3]);
    assert_eq!(sn_list.as_array().unwrap().len(), 1);

    let luns = run_json(&[
        "lun", "add", "--name", "db-lun", "--offset", "0", "--length", "256KB", "--intent", "db",
        d0, d1, d2, d3,
    ]);
    assert_eq!(luns.as_array().unwrap().len(), 1);

    let pinned = run_json(&["pin-profile", "--profile", "balanced", d0, d1, d2, d3]);
    assert_eq!(pinned["pinned_profile"], "Balanced");
    let opt_dry = run_json(&["optimize", "--profile", "max-protection", "--dry-run", d0, d1, d2, d3]);
    assert_eq!(opt_dry["pinned_conflict"], true);

    let fr = run_json(&["freeze", d0, d1, d2, d3]);
    assert_eq!(fr["state"], "Frozen");
    let th = run_json(&["thaw", d0, d1, d2, d3]);
    assert_eq!(th["state"], "Healthy");

    let vr = run_json(&["verify-reads", "--enable", d0, d1, d2, d3]);
    assert_eq!(vr["verify_reads"], true);

    // Membership export + verify
    let mmap = run_json(&["membership", "export", d0, d1, d2, d3]);
    let map_path = td.path().join("membership.json");
    std::fs::write(&map_path, serde_json::to_vec_pretty(&mmap).unwrap()).unwrap();
    let mv = run_json(&["membership", "verify", "--map", map_path.to_str().unwrap(), d0, d1, d2, d3]);
    assert_eq!(mv["matches"], true);

    let sc = run_json(&["scrub", "--repair", d0, d1, d2, d3]);
    assert_eq!(sc["unrecoverable_stripes"], 0);
}

#[test]
fn obr2_snapshot_rollback_and_diff_preserves_lineage() {
    let td = tempfile::tempdir().unwrap();
    let disks = make_disks(td.path(), &[512; 3]);
    let mut pool = Obr2Pool::create(&disks, 1, 4096, Some(256 * 1024), false).unwrap();

    let v1_a = vec![0x11u8; 4096];
    let v1_b = vec![0x22u8; 4096];
    pool.write_stripe(0, &[&v1_a]).unwrap();
    pool.write_stripe(1, &[&v1_b]).unwrap();
    pool.create_snapshot("snap-v1").unwrap();

    // Mutate stripe 0, add stripe 2, delete stripe 1
    let v2_a = vec![0x99u8; 4096];
    let v2_c = vec![0xCCu8; 4096];
    pool.write_stripe(0, &[&v2_a]).unwrap();
    pool.write_stripe(2, &[&v2_c]).unwrap();
    pool.trim_stripe(1).unwrap();
    pool.create_snapshot("snap-v2").unwrap();

    let diff = pool.diff_snapshots("snap-v1", Some("snap-v2")).unwrap();
    assert_eq!(diff.added_stripes, vec![2]);
    assert_eq!(diff.modified_stripes, vec![0]);
    assert_eq!(diff.removed_stripes, vec![1]);
    assert_eq!(diff.unchanged_stripes, 0);

    // Atomic O(1) CoW rollback to snap-v1
    let gen_before = pool.generation();
    let rb = pool.rollback_snapshot("snap-v1").unwrap();
    assert_eq!(rb.snapshot_name, "snap-v1");
    assert!(rb.new_generation > gen_before);
    assert_eq!(pool.read_stripe(0).unwrap().0[0], v1_a);
    assert_eq!(pool.read_stripe(1).unwrap().0[0], v1_b);
    assert!(pool.read_stripe(2).is_err());

    // Snap-v2 must STILL be readable after rollback!
    assert_eq!(pool.read_snapshot_stripe("snap-v2", 0).unwrap().0[0], v2_a);
    assert_eq!(pool.read_snapshot_stripe("snap-v2", 2).unwrap().0[0], v2_c);
}

#[test]
fn obr2_native_aead_encryption_aes_and_chacha_key_rotation_and_degraded_recovery() {
    use openbeyondraid::{EncryptionCipher, KeyMaterial};

    for cipher in [EncryptionCipher::Aes256Gcm, EncryptionCipher::ChaCha20Poly1305] {
        let td = tempfile::tempdir().unwrap();
        let disks = make_disks(td.path(), &[512; 4]);
        let key1 = KeyMaterial::Passphrase("hunter2-obr2-secret".into());
        let key2 = KeyMaterial::Passphrase("rotated-passphrase-2026".into());

        let blk0 = vec![0x42u8; 4096];
        let blk1 = vec![0x7Au8; 4096];
        let blk0_new = vec![0xEEu8; 4096];
        {
            let mut pool = Obr2Pool::create_encrypted(
                &disks,
                2,
                4096,
                Some(256 * 1024),
                false,
                cipher,
                &key1,
                Some(1_000),
            )
            .unwrap();
            assert!(pool.is_encrypted());
            pool.write_stripe(0, &[&blk0, &blk1]).unwrap();
            pool.create_snapshot("enc-snap").unwrap();
            pool.write_stripe(0, &[&blk0_new, &blk1]).unwrap();
            assert_eq!(pool.read_stripe(0).unwrap().0, vec![blk0_new.clone(), blk1.clone()]);
            assert_eq!(
                pool.read_snapshot_stripe("enc-snap", 0).unwrap().0,
                vec![blk0.clone(), blk1.clone()]
            );

            // Verify raw disk bytes DO NOT contain the plaintext 4096-byte run!
            let disk0_raw = std::fs::read(&disks[0]).unwrap();
            assert!(!disk0_raw.windows(128).any(|w| w == [0x42u8; 128]));

            // Rotate KEK in O(1)
            let st = pool.rotate_encryption_key(&key2, Some(1_000)).unwrap();
            assert_eq!(st.key_version, 2);
        }

        // Opening WITHOUT a key must fail closed!
        assert!(matches!(
            Obr2Pool::open(&disks, Obr2OpenOptions::read_only()),
            Err(ObrError::PolicyBlocked(_))
        ));
        // Opening with OLD key after rotation must fail closed!
        assert!(matches!(
            Obr2Pool::open(&disks, Obr2OpenOptions::read_only().with_encryption_key(key1)),
            Err(ObrError::PolicyBlocked(_))
        ));
        // Opening DEGRADED (missing 2 of 4 disks -> full DDR parity recovery!) with NEW key must succeed!
        let degraded = Obr2Pool::open(
            &disks[0..2],
            Obr2OpenOptions::read_only().with_encryption_key(key2),
        )
        .unwrap();
        assert_eq!(degraded.read_stripe(0).unwrap().0, vec![blk0_new, blk1.clone()]);
        assert_eq!(
            degraded.read_snapshot_stripe("enc-snap", 0).unwrap().0,
            vec![blk0, blk1]
        );
    }
}

#[test]
fn obr2_send_receive_full_and_incremental_replication_across_geometries() {
    let td = tempfile::tempdir().unwrap();
    let src_dir = td.path().join("src");
    let dst_dir = td.path().join("dst");
    std::fs::create_dir_all(&src_dir).unwrap();
    std::fs::create_dir_all(&dst_dir).unwrap();
    let src_disks = make_disks(&src_dir, &[512; 3]);
    let dst_disks = make_disks(&dst_dir, &[512; 5]);

    // Source: 3-disk SDR; Destination: 5-disk DDR (completely different geometry & redundancy!)
    let mut src = Obr2Pool::create(&src_disks, 1, 4096, Some(256 * 1024), false).unwrap();
    let mut dst = Obr2Pool::create(&dst_disks, 2, 4096, Some(256 * 1024), false).unwrap();

    let b0 = vec![0x10u8; 4096];
    let b1 = vec![0x20u8; 4096];
    let b2 = vec![0x30u8; 4096];
    src.write_stripe(0, &[&b0]).unwrap();
    src.write_stripe(1, &[&b1]).unwrap();
    src.write_stripe(2, &[&b2]).unwrap();
    src.create_snapshot("base").unwrap();

    // 1. Full send -> receive
    let mut full_stream = Vec::new();
    let srep = src.send_snapshot("base", None, &mut full_stream).unwrap();
    assert_eq!(srep.stripes_sent, 3);
    assert_eq!(srep.stripes_deleted, 0);

    // Tampered stream MUST fail SHA-256 verification before mutating dst!
    let mut tampered = full_stream.clone();
    let mid = tampered.len() / 2;
    tampered[mid] ^= 0xFF;
    assert!(dst.receive_snapshot(&tampered[..]).is_err());
    assert_eq!(dst.stripe_count(), 0);

    let rrep = dst.receive_snapshot(&full_stream[..]).unwrap();
    assert_eq!(rrep.stripes_written, 3);
    assert_eq!(dst.read_stripe(0).unwrap().0[0], b0);
    assert_eq!(dst.read_stripe(1).unwrap().0[0], b1);
    assert_eq!(dst.read_stripe(2).unwrap().0[0], b2);

    // 2. Incremental: modify stripe 1, delete stripe 2, add stripe 3
    let b1_new = vec![0x25u8; 4096];
    let b3 = vec![0x40u8; 4096];
    src.write_stripe(1, &[&b1_new]).unwrap();
    src.trim_stripe(2).unwrap();
    src.write_stripe(3, &[&b3]).unwrap();
    src.create_snapshot("inc1").unwrap();

    let mut inc_stream = Vec::new();
    let srep2 = src
        .send_snapshot("inc1", Some("base"), &mut inc_stream)
        .unwrap();
    assert_eq!(srep2.stripes_sent, 2); // stripe 1 + stripe 3 (stripe 0 skipped!)
    assert_eq!(srep2.stripes_deleted, 1); // stripe 2

    let rrep2 = dst.receive_snapshot(&inc_stream[..]).unwrap();
    assert_eq!(rrep2.stripes_written, 2);
    assert_eq!(rrep2.stripes_deleted, 1);
    assert_eq!(dst.read_stripe(0).unwrap().0[0], b0);
    assert_eq!(dst.read_stripe(1).unwrap().0[0], b1_new);
    assert!(dst.read_stripe(2).is_err());
    assert_eq!(dst.read_stripe(3).unwrap().0[0], b3);
    // Base snapshot on dst still holds original b1 & b2!
    assert_eq!(dst.read_snapshot_stripe("base", 2).unwrap().0[0], b2);
}

#[test]
fn obr2_tiered_storage_promote_evict_and_fault_isolation() {
    use openbeyondraid::DiskTier;

    let td = tempfile::tempdir().unwrap();
    let disks = make_disks(td.path(), &[512; 4]);
    let mut pool = Obr2Pool::create(&disks, 1, 4096, Some(256 * 1024), false).unwrap();

    let layout = pool.layout_info();
    // Mark disks 0 & 1 as FastSsd, leaving disks 2 & 3 as CapacityHdd
    pool.set_disk_tier(&layout.disks[0].disk_uuid, DiskTier::FastSsd)
        .unwrap();
    pool.set_disk_tier(&layout.disks[1].disk_uuid, DiskTier::FastSsd)
        .unwrap();

    let data = vec![0x5Au8; 4096];
    pool.write_stripe(0, &[&data]).unwrap();
    pool.write_stripe(1, &[&data]).unwrap();

    // Promote stripe 0 to FastSsd tier -> both replicas land on slots 0 & 1!
    let prom = pool.promote_stripes_to_fast_tier(&[0]).unwrap();
    assert_eq!(prom.stripes_moved, 1);
    let ts_after_prom = pool.tier_stats();
    assert!(ts_after_prom.fast_tier_stripes >= 1);

    // Evict all stripes down to CapacityHdd tier -> both replicas move to slots 2 & 3!
    let ev = pool.evict_stripes_to_capacity_tier(&[0, 1]).unwrap();
    assert_eq!(ev.stripes_moved, 2);
    let ts_after_ev = pool.tier_stats();
    assert_eq!(ts_after_ev.capacity_tier_stripes, 2);
    assert_eq!(pool.read_stripe(0).unwrap().0[0], data);
    assert_eq!(pool.read_stripe(1).unwrap().0[0], data);
}

#[test]
fn obr2_compression_and_opt_in_dedup_space_savings_and_cow_safety() {
    use openbeyondraid::CompressionCodec;

    let td = tempfile::tempdir().unwrap();
    let disks = make_disks(td.path(), &[512; 3]);
    let mut pool = Obr2Pool::create(&disks, 1, 4096, Some(256 * 1024), false).unwrap();

    pool.set_compression(CompressionCodec::ZstdBalanced).unwrap();
    pool.set_dedup(true).unwrap();

    // Compressible block (repeated ASCII text)
    let compressible: Vec<u8> = b"OpenBeyondRAID-v2-compressible-payload-".repeat(120)[..4096].to_vec();
    // Pseudo-random incompressible block
    let mut rng = 0x1234_5678_9ABC_DEF0u64;
    let incompressible: Vec<u8> = (0..4096)
        .map(|_| {
            rng ^= rng << 13;
            rng ^= rng >> 7;
            rng ^= rng << 17;
            (rng & 0xFF) as u8
        })
        .collect();

    pool.write_stripe(0, &[&compressible]).unwrap();
    pool.write_stripe(1, &[&compressible]).unwrap(); // Dedup hit!
    pool.write_stripe(2, &[&compressible]).unwrap(); // Dedup hit!
    pool.write_stripe(3, &[&incompressible]).unwrap(); // Auto-skipped by compressor!

    let svc = pool.data_services_status();
    assert_eq!(svc.compression, CompressionCodec::ZstdBalanced);
    assert!(svc.dedup_enabled);
    assert_eq!(svc.dedup_shared_stripes, 2);
    assert_eq!(svc.dedup_saved_bytes, 2 * 4096);
    assert!(svc.compression_saved_bytes > 3000);
    assert_eq!(pool.read_stripe(0).unwrap().0[0], compressible);
    assert_eq!(pool.read_stripe(1).unwrap().0[0], compressible);
    assert_eq!(pool.read_stripe(2).unwrap().0[0], compressible);
    assert_eq!(pool.read_stripe(3).unwrap().0[0], incompressible);

    // Overwrite original stripe 0 — CoW MUST NOT corrupt dedup aliases 1 & 2!
    let updated = vec![0x77u8; 4096];
    pool.write_stripe(0, &[&updated]).unwrap();
    assert_eq!(pool.read_stripe(0).unwrap().0[0], updated);
    assert_eq!(pool.read_stripe(1).unwrap().0[0], compressible);
    assert_eq!(pool.read_stripe(2).unwrap().0[0], compressible);

    // Reopen from disk to prove dedup aliasing passes validate_obr2_state cleanly!
    drop(pool);
    let reopened = Obr2Pool::open(&disks, Obr2OpenOptions::read_only()).unwrap();
    assert_eq!(reopened.read_stripe(0).unwrap().0[0], updated);
    assert_eq!(reopened.read_stripe(1).unwrap().0[0], compressible);
    assert_eq!(reopened.read_stripe(3).unwrap().0[0], incompressible);
}

#[test]
fn obr2_auto_heal_with_spares_and_live_hot_replace() {
    let td = tempfile::tempdir().unwrap();
    let disks = make_disks(td.path(), &[512; 4]);
    let fresh_disk = td.path().join("fresh.img");
    std::fs::File::create(&fresh_disk)
        .unwrap()
        .set_len(512 * 1024)
        .unwrap();

    let (d0_uuid, d3_uuid) = {
        let mut pool = Obr2Pool::create(&disks, 1, 4096, Some(256 * 1024), false).unwrap();
        let layout = pool.layout_info();
        let u0 = layout.disks[0].disk_uuid.clone();
        let u3 = layout.disks[3].disk_uuid.clone();
        pool.set_hot_spare(&u3, true).unwrap();
        pool.set_spare_policy(true, 0).unwrap();
        for s in 0..8u64 {
            pool.write_stripe(s, &[&vec![(s + 1) as u8; 4096]]).unwrap();
        }
        (u0, u3)
    };

    // Simulate failure of disk 0: open with disks[1..4] (including spare disk 3) and auto-heal!
    let mut degraded = Obr2Pool::open(&disks[1..4], Obr2OpenOptions::non_durable()).unwrap();
    let heal = degraded.auto_heal_with_spares().unwrap();
    assert_eq!(heal.missing_disks_found, 1);
    assert_eq!(heal.spares_available, 1);
    assert_eq!(heal.replacements.len(), 1);
    assert_eq!(heal.replacements[0].old_disk_uuid, d0_uuid);
    assert_eq!(heal.replacements[0].new_disk_uuid, d3_uuid);
    assert!(heal.remaining_missing_uuids.is_empty());

    // Now proactively live hot-replace healthy disk 1 with `fresh_disk` (zero degradation!)
    let d1_uuid = degraded.layout_info().disks[0].disk_uuid.clone();
    let hrep = degraded.hot_replace_disk(&d1_uuid, &fresh_disk).unwrap();
    assert_eq!(hrep.vulnerable_stripes_after, 0);
    for s in 0..8u64 {
        assert_eq!(degraded.read_stripe(s).unwrap().0[0], vec![(s + 1) as u8; 4096]);
    }
}

#[test]
fn obr2_parallel_parity_scheduler_telemetry_and_mixed_benchmark() {
    use openbeyondraid::{
        encode_stripes_parallel, recover_stripes_parallel, run_mixed_workload_benchmark,
        IoSchedulerConfig,
    };

    let td = tempfile::tempdir().unwrap();
    let disks = make_disks(td.path(), &[512; 3]);
    let mut pool = Obr2Pool::create(&disks, 1, 4096, Some(256 * 1024), false).unwrap();

    let cfg = IoSchedulerConfig {
        queue_depth: 64,
        coalesce_window_blocks: 16,
        max_inflight_bytes: 16 * 1024 * 1024,
        parallel_parity_threads: 2,
        auto_promote_read_threshold: 4,
    };
    pool.set_io_scheduler(cfg.clone()).unwrap();

    let bench = run_mixed_workload_benchmark(&mut pool, 8).unwrap();
    assert_eq!(bench.blocks_tested, 8);
    assert!(bench.seq_write_mb_s > 0.0);
    assert!(bench.seq_read_mb_s > 0.0);
    assert!(bench.parallel_cauchy_tdr_mb_s > 0.0);

    let tel = pool.telemetry_snapshot();
    assert!(tel.read_ops >= 8);
    assert!(tel.write_ops >= 8);
    assert_eq!(tel.scheduler, cfg);

    // Direct parallel Cauchy RS QDR (k=3, t=4) smoke check
    let batch = vec![vec![vec![0x11; 1024], vec![0x22; 1024], vec![0x33; 1024]]];
    let pars = encode_stripes_parallel(&batch, 4).unwrap();
    assert_eq!(pars[0].len(), 4);
    let rec = recover_stripes_parallel(&[(
        3,
        4,
        vec![
            (3, pars[0][0].clone()),
            (4, pars[0][1].clone()),
            (5, pars[0][2].clone()),
            (6, pars[0][3].clone()),
        ],
    )])
    .unwrap();
    assert_eq!(rec, batch);
}

#[test]
fn obr2_iscsi_target_rfc3720_session_and_nfs_smb_share_configs() {
    use openbeyondraid::{generate_share_config, IscsiTargetServer};
    use std::io::{Read, Write};
    use std::net::{TcpListener, TcpStream};
    use std::sync::{Arc, Mutex};

    let td = tempfile::tempdir().unwrap();
    let disks = make_disks(td.path(), &[512; 3]);
    let pool = Arc::new(Mutex::new(
        Obr2Pool::create(&disks, 1, 4096, Some(128 * 1024), false).unwrap(),
    ));

    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let addr = listener.local_addr().unwrap();
    let server = Arc::new(IscsiTargetServer::new(
        Arc::clone(&pool),
        "iqn.2026-01.org.opendrobo:test-lun0",
        addr.to_string(),
        false,
    ));
    let srv_handle = std::thread::spawn(move || {
        let (mut stream, _) = listener.accept().unwrap();
        server.handle_stream(&mut stream).unwrap();
    });

    let send_pdu = |s: &mut TcpStream, bhs: &[u8; 48], data: &[u8]| {
        s.write_all(bhs).unwrap();
        if !data.is_empty() {
            s.write_all(data).unwrap();
            let pad = (4 - (data.len() % 4)) % 4;
            if pad > 0 {
                s.write_all(&[0u8; 3][..pad]).unwrap();
            }
        }
        s.flush().unwrap();
    };
    let recv_pdu = |s: &mut TcpStream| -> ([u8; 48], Vec<u8>) {
        let mut bhs = [0u8; 48];
        s.read_exact(&mut bhs).unwrap();
        let dsl = ((bhs[5] as usize) << 16) | ((bhs[6] as usize) << 8) | (bhs[7] as usize);
        let pad = (4 - (dsl % 4)) % 4;
        let mut data = vec![0u8; dsl + pad];
        if !data.is_empty() {
            s.read_exact(&mut data).unwrap();
        }
        data.truncate(dsl);
        (bhs, data)
    };
    let set_dsl = |bhs: &mut [u8; 48], n: usize| {
        bhs[5] = ((n >> 16) & 0xFF) as u8;
        bhs[6] = ((n >> 8) & 0xFF) as u8;
        bhs[7] = (n & 0xFF) as u8;
    };

    let mut client = TcpStream::connect(addr).unwrap();

    // 1. Login Request -> Login Response
    let mut login = [0u8; 48];
    login[0] = 0x03;
    login[1] = 0x87; // Transit CSG=1 -> NSG=3
    let ldata = b"InitiatorName=iqn.test:init\0SessionType=Normal\0AuthMethod=None\0";
    set_dsl(&mut login, ldata.len());
    send_pdu(&mut client, &login, ldata);
    let (lresp, _) = recv_pdu(&mut client);
    assert_eq!(lresp[0] & 0x3F, 0x23);

    // 2. Text Request (SendTargets=All)
    let mut text = [0u8; 48];
    text[0] = 0x04;
    text[1] = 0x80;
    let tdata = b"SendTargets=All\0";
    set_dsl(&mut text, tdata.len());
    send_pdu(&mut client, &text, tdata);
    let (tresp, tpayload) = recv_pdu(&mut client);
    assert_eq!(tresp[0] & 0x3F, 0x24);
    assert!(String::from_utf8_lossy(&tpayload).contains("iqn.2026-01.org.opendrobo:test-lun0"));

    // 3. SCSI INQUIRY (0x12)
    let mut inq = [0u8; 48];
    inq[0] = 0x01;
    inq[1] = 0xC0;
    inq[20..24].copy_from_slice(&36u32.to_be_bytes());
    inq[32] = 0x12;
    inq[36] = 36;
    send_pdu(&mut client, &inq, &[]);
    let (iresp, idata) = recv_pdu(&mut client);
    assert_eq!(iresp[0] & 0x3F, 0x25);
    assert!(String::from_utf8_lossy(&idata).contains("OPENDROB"));

    // 4. SCSI WRITE(10) 8 sectors (4096 B) at LBA 0
    let payload = vec![0xABu8; 4096];
    let mut wcmd = [0u8; 48];
    wcmd[0] = 0x01;
    wcmd[1] = 0xA0; // Final + Write
    set_dsl(&mut wcmd, payload.len());
    wcmd[20..24].copy_from_slice(&(payload.len() as u32).to_be_bytes());
    wcmd[32] = 0x2A; // WRITE(10)
    wcmd[39..41].copy_from_slice(&8u16.to_be_bytes());
    send_pdu(&mut client, &wcmd, &payload);
    let (wresp, _) = recv_pdu(&mut client);
    assert_eq!(wresp[0] & 0x3F, 0x21);
    assert_eq!(wresp[3], 0x00); // SCSI GOOD

    // 5. SCSI READ(10) 8 sectors at LBA 0 -> matches written bytes!
    let mut rcmd = [0u8; 48];
    rcmd[0] = 0x01;
    rcmd[1] = 0xC0;
    rcmd[20..24].copy_from_slice(&4096u32.to_be_bytes());
    rcmd[32] = 0x28; // READ(10)
    rcmd[39..41].copy_from_slice(&8u16.to_be_bytes());
    send_pdu(&mut client, &rcmd, &[]);
    let (rresp, rdata) = recv_pdu(&mut client);
    assert_eq!(rresp[0] & 0x3F, 0x25);
    assert_eq!(rdata, payload);

    // 6. Logout
    let mut logout = [0u8; 48];
    logout[0] = 0x06;
    logout[1] = 0x80;
    send_pdu(&mut client, &logout, &[]);
    let (lo_resp, _) = recv_pdu(&mut client);
    assert_eq!(lo_resp[0] & 0x3F, 0x26);
    drop(client);
    srv_handle.join().unwrap();

    // 7. NFSv4 & Samba SMB3 share config generators
    let nfs = generate_share_config("nfs", "media", "/mnt/obr2", "10.0.0.0/24", false).unwrap();
    assert!(nfs.contains("/mnt/obr2 10.0.0.0/24(rw,"));
    let smb = generate_share_config("smb", "media", "/mnt/obr2", "10.0.0.0/24", true).unwrap();
    assert!(smb.contains("[media]") && smb.contains("read only = yes"));
}

#[test]
fn obr2_independent_datasets_quotas_recursive_snapshots_clones_and_blockpool_adapter() {
    use openbeyondraid::{
        ChecksumAlgo, CompressionCodec, DatasetBlockPool, DatasetCreateConfig, LunIntent,
    };
    use std::sync::{Arc, Mutex};

    let td = tempfile::tempdir().unwrap();
    let disks = make_disks(td.path(), &[512; 4]);
    let mut pool = Obr2Pool::create(&disks, 1, 4096, Some(256 * 1024), false).unwrap();

    // Dataset 1: DDR (t=2), SHA-256 checksums, strict 8 KiB refquota (live) + 16 KiB total quota (live + snapshots)!
    let mut cfg1 = DatasetCreateConfig::simple("db-prod", 64 * 1024);
    cfg1.redundancy = Some(2);
    cfg1.checksum = Some(ChecksumAlgo::Sha256);
    cfg1.intent = Some(LunIntent::RandomDb);
    cfg1.refquota_bytes = Some(8192);
    cfg1.quota_bytes = Some(16384);
    let ds1 = pool.create_dataset(cfg1).unwrap();
    assert_eq!(ds1.redundancy, 2);
    assert_eq!(ds1.checksum, ChecksumAlgo::Sha256);

    // Dataset 2: SDR (t=1), zstd-balanced compression!
    let mut cfg2 = DatasetCreateConfig::simple("media-vol", 64 * 1024);
    cfg2.redundancy = Some(1);
    cfg2.compression = Some(CompressionCodec::ZstdBalanced);
    pool.create_dataset(cfg2).unwrap();

    // Write 8 KiB into db-prod (fits refquota), then 3rd live block MUST fail refquota!
    let b0 = vec![0xAAu8; 4096];
    let b1 = vec![0xBBu8; 4096];
    let b2 = vec![0xCCu8; 4096];
    pool.write_dataset_bytes("db-prod", 0, &b0).unwrap();
    pool.write_dataset_bytes("db-prod", 4096, &b1).unwrap();
    assert!(matches!(
        pool.write_dataset_bytes("db-prod", 8192, &b2),
        Err(ObrError::NoSpace(_))
    ));

    // Recursive snapshot across root + ALL datasets in one atomic generation!
    let rec = pool.create_recursive_snapshot("nightly-01").unwrap();
    assert!(rec.root_included);
    assert_eq!(rec.datasets_snapshotted.len(), 2);

    // Zero-copy writable clone from db-prod@nightly-01
    let cl = pool
        .clone_dataset("db-prod", "nightly-01", "db-staging")
        .unwrap();
    assert_eq!(cl.inherited_stripes, 2);

    // Mutate staging clone — parent db-prod MUST remain untouched!
    let mut_blk = vec![0x55u8; 4096];
    pool.write_dataset_bytes("db-staging", 0, &mut_blk).unwrap();
    assert_eq!(pool.read_dataset_bytes("db-staging", 0, 4096).unwrap(), mut_blk);
    assert_eq!(pool.read_dataset_bytes("db-prod", 0, 4096).unwrap(), b0);

    // Mutate db-prod then rollback to nightly-01!
    pool.write_dataset_bytes("db-prod", 0, &mut_blk).unwrap();
    assert_eq!(pool.read_dataset_bytes("db-prod", 0, 4096).unwrap(), mut_blk);
    pool.rollback_dataset_snapshot("db-prod", "nightly-01").unwrap();
    assert_eq!(pool.read_dataset_bytes("db-prod", 0, 4096).unwrap(), b0);

    // Export media-vol via DatasetBlockPool trait adapter!
    let shared = Arc::new(Mutex::new(pool));
    let mut ds_bp = DatasetBlockPool::new(Arc::clone(&shared), "media-vol").unwrap();
    let sample = b"OBR2-DATASET-BLOCKPOOL-PAYLOAD".repeat(150);
    ds_bp.write_bytes(0, &sample[..4096]).unwrap();
    assert_eq!(ds_bp.read_bytes(0, 4096).unwrap(), &sample[..4096]);
    assert_eq!(ds_bp.trim_bytes(0, 4096).unwrap(), 1);
}

#[test]
fn obr2_arc_read_cache_wib_fast_resilver_and_write_cache_policy() {
    use openbeyondraid::WriteCachePolicy;

    let td = tempfile::tempdir().unwrap();
    let disks = make_disks(td.path(), &[512; 4]);
    let mut pool = Obr2Pool::create(&disks, 1, 4096, Some(256 * 1024), false).unwrap();

    // Write 6 stripes and test ARC read cache hits + invalidation
    for s in 0..6u64 {
        pool.write_stripe(s, &[&vec![(s + 10) as u8; 4096]]).unwrap();
    }
    let _ = pool.read_stripe(0).unwrap(); // miss -> populate T1
    let _ = pool.read_stripe(0).unwrap(); // hit -> promote T2!
    let _ = pool.read_stripe(0).unwrap(); // hit in T2!
    let arc1 = pool.arc_stats();
    assert!(arc1.hits >= 2, "expected ARC hits >= 2, got {arc1:?}");
    assert!(arc1.t2_len >= 1, "expected frequent stripe promoted to T2");

    // Write-Cache Policy toggle + flush
    pool.set_write_cache_policy(WriteCachePolicy::BatteryBackedWriteBack)
        .unwrap();
    pool.flush().unwrap();
    drop(pool);

    // Simulate transient disconnect of disk 0: open degraded on disks[1..4] and write ONLY stripes 0 & 1!
    {
        let mut degraded = Obr2Pool::open(&disks[1..4], Obr2OpenOptions::non_durable()).unwrap();
        degraded.write_stripe(0, &[&vec![0xF1u8; 4096]]).unwrap();
        degraded.write_stripe(1, &[&vec![0xF2u8; 4096]]).unwrap();
        assert_eq!(
            degraded.write_intent_bitmap().total_dirty_entries(),
            2,
            "WIB must record exact 2 dirty stripes for missing slot 0"
        );
    }

    // Reattach disk 0 and run WIB fast re-silver -> rebuilds ONLY the 2 dirty stripes, skipping 4 clean ones!
    let mut reattached = Obr2Pool::open(&disks, Obr2OpenOptions::non_durable()).unwrap();
    let wib_rep = reattached.fast_resilver_with_wib().unwrap();
    assert_eq!(wib_rep.stripes_rebuilt, 2);
    assert_eq!(wib_rep.clean_stripes_skipped, 4);
    assert!(reattached.write_intent_bitmap().is_empty());
    assert_eq!(reattached.read_stripe(0).unwrap().0[0], vec![0xF1u8; 4096]);
    assert_eq!(reattached.read_stripe(1).unwrap().0[0], vec![0xF2u8; 4096]);
    assert_eq!(reattached.read_stripe(5).unwrap().0[0], vec![15u8; 4096]);
}

#[test]
fn obr2_adaptive_wide_stripe_coalescing_sha256_checksums_and_physical_trim() {
    use openbeyondraid::ChecksumAlgo;

    let td = tempfile::tempdir().unwrap();
    let disks = make_disks(td.path(), &[512; 5]);
    let mut pool = Obr2Pool::create(&disks, 1, 4096, Some(256 * 1024), false).unwrap();
    pool.set_adaptive_striping(true).unwrap();
    pool.set_checksum_algo(ChecksumAlgo::Sha256).unwrap();

    // Write 16 KiB sequential aligned payload -> MUST coalesce into a wide CauchyRs(4, 1) stripe!
    let mut payload = vec![0u8; 16 * 1024];
    for (i, b) in payload.iter_mut().enumerate() {
        *b = ((i * 13) ^ (i >> 5)) as u8;
    }
    pool.write_bytes(0, &payload).unwrap();
    let lay = pool.layout_info();
    assert!(
        lay.cauchy_rs_stripes >= 1,
        "adaptive striping must coalesce 16 KiB sequential write into wide CauchyRs stripe: {lay:?}"
    );
    assert_eq!(pool.read_bytes(0, 16 * 1024).unwrap(), payload);

    // Partial unaligned read & RMW write inside the wide stripe!
    let patch = vec![0x7Eu8; 512];
    pool.write_bytes(5000, &patch).unwrap();
    payload[5000..5512].copy_from_slice(&patch);
    assert_eq!(pool.read_bytes(0, 16 * 1024).unwrap(), payload);

    // Logical TRIM + Physical Member Hole-Punch TRIM
    assert!(pool.trim_bytes(0, 16 * 1024).unwrap() >= 4);
    let trim_rep = pool.reclaim_free_space_trim(Some(64)).unwrap();
    assert!(trim_rep.free_chunks_scanned > 0);
    #[cfg(target_os = "linux")]
    assert!(trim_rep.os_supported);
}

#[test]
fn obr2_multi_vdev_declarative_apply_forensic_rescue_policy_smart_pr_and_soak_suite() {
    use openbeyondraid::{
        apply_declarative_spec, evaluate_smart_health, forensic_rescue_pool, run_soak_chaos_suite,
        ChecksumAlgo, CompressionCodec, DeclarativeDatasetSpec, DeclarativePoolSpec,
        DeclarativeVdevSpec, DiskTier, PoolPolicyConfig, ReservationManager, SmartVerdict,
        VdevKind, WriteCachePolicy,
    };

    let td = tempfile::tempdir().unwrap();
    let disks = make_disks(td.path(), &[512; 5]);
    let mut pool = Obr2Pool::create(&disks, 1, 4096, Some(128 * 1024), false).unwrap();

    // 1. Declarative desired-state apply (multi-vdev + dataset + policy + compression + checksum)
    let spec = DeclarativePoolSpec {
        profile: None,
        compression: Some(CompressionCodec::ZstdFast),
        checksum: Some(ChecksumAlgo::Sha256),
        dedup_enabled: Some(false),
        adaptive_striping: Some(true),
        write_cache_policy: Some(WriteCachePolicy::SlogAccelerated),
        verify_reads: Some(false),
        policy: Some(PoolPolicyConfig {
            auto_scrub_every_gens: 1,
            auto_rebalance_skew_pct: 0,
            max_background_mbps: 0,
            auto_heal_on_missing: true,
            auto_trim_free_chunks: true,
            async_replication_target: None,
        }),
        vdevs: vec![
            DeclarativeVdevSpec {
                name: "nvme-mirror".into(),
                kind: VdevKind::Mirror,
                disk_slots: vec![0, 1],
                tier: DiskTier::FastSsd,
            },
            DeclarativeVdevSpec {
                name: "hdd-rs".into(),
                kind: VdevKind::CauchyRs { redundancy: 1 },
                disk_slots: vec![2, 3, 4],
                tier: DiskTier::CapacityHdd,
            },
        ],
        datasets: vec![DeclarativeDatasetSpec {
            name: "fast-db".into(),
            virtual_size: 32 * 1024,
            redundancy: Some(1),
            compression: Some(CompressionCodec::ZstdFast),
            checksum: Some(ChecksumAlgo::Sha256),
            intent: None,
            quota_bytes: Some(16 * 1024),
            refquota_bytes: None,
            reservation_bytes: 0,
            read_only: false,
            vdev_group: Some("nvme-mirror".into()),
            qos: Default::default(),
        }],
    };
    let apply_rep = apply_declarative_spec(&mut pool, &spec).unwrap();
    assert_eq!(apply_rep.vdevs_configured, 2);
    assert_eq!(apply_rep.datasets_created, 1);
    assert_eq!(pool.vdev_status().vdevs.len(), 2);

    // Write data into root + vdev-pinned dataset
    let root_blk = vec![0x33u8; 4096];
    pool.write_stripe(0, &[&root_blk]).unwrap();
    pool.write_dataset_bytes("fast-db", 0, &vec![0x99u8; 4096])
        .unwrap();

    // 2. Autonomous policy tick (auto-scrub + auto-trim!)
    let tick = pool.run_policy_tick().unwrap();
    assert!(tick.scrubbed_stripes >= 1);

    // 3. SMART predictive failure analytics
    let fleet = pool.smart_fleet_health();
    assert_eq!(fleet.overall_verdict, SmartVerdict::Healthy);
    let failing = evaluate_smart_health(
        "dead-disk",
        Some("/dev/sdz".into()),
        "smartctl",
        Some(63),
        32,
        2,
        1,
        10,
        Some(98),
        Some(42_000),
    );
    assert_eq!(failing.verdict, SmartVerdict::PredictiveFailure);
    assert!(failing.recommended_action.contains("hot-replace"));
    drop(pool);

    // 4. Strictly read-only partial-pool forensic rescue (`obr rescue`) with disk 0 missing!
    let rescued_path = td.path().join("rescued.img");
    let rescue = forensic_rescue_pool(&disks[1..5], Some(&rescued_path), None).unwrap();
    assert_eq!(rescue.stripes_recovered, 1);
    assert_eq!(rescue.stripes_unrecoverable, 0);
    let rescued_bytes = std::fs::read(&rescued_path).unwrap();
    assert_eq!(&rescued_bytes[0..4096], &root_blk[..]);

    // 5. SCSI-3 Persistent Reservation HA multipath fencing (`ReservationManager`)
    let pr = ReservationManager::new();
    pr.register(0x1111);
    pr.register(0x2222);
    assert!(pr.reserve(0x1111, 1));
    assert!(pr.check_write_allowed(Some(0x1111)));
    assert!(!pr.check_write_allowed(Some(0x2222)));
    assert!(pr.preempt(0x2222, 0x1111, 1));
    assert!(pr.check_write_allowed(Some(0x2222)));
    assert!(!pr.check_write_allowed(Some(0x1111)));

    // 6. Full automated soak & chaos proof suite!
    let soak_dir = td.path().join("soak");
    let soak = run_soak_chaos_suite(&soak_dir, 4).unwrap();
    assert!(soak.all_checks_passed, "soak suite failed: {soak:?}");
    assert!(soak.to_markdown().contains("PASS (100% Verified)"));
}

#[test]
fn obr2_btrfs_parity_dataset_send_defrag_dedup_sweep_filtered_balance_reflink_and_usage() {
    use openbeyondraid::{
        CompressionCodec, DatasetCreateConfig, EncryptionCipher, KeyMaterial,
    };

    // 1. Per-Dataset Full & Incremental `send` / `receive` across different geometries (3-disk SDR -> 4-disk DDR)
    {
        let td = tempfile::tempdir().unwrap();
        let src_dir = td.path().join("ds_src");
        let dst_dir = td.path().join("ds_dst");
        std::fs::create_dir_all(&src_dir).unwrap();
        std::fs::create_dir_all(&dst_dir).unwrap();
        let src_disks = make_disks(&src_dir, &[512; 3]);
        let dst_disks = make_disks(&dst_dir, &[512; 4]);

        let mut src = Obr2Pool::create(&src_disks, 1, 4096, Some(256 * 1024), false).unwrap();
        let mut dst = Obr2Pool::create(&dst_disks, 2, 4096, Some(256 * 1024), false).unwrap();

        src.create_dataset(DatasetCreateConfig::simple("db-prod", 64 * 1024))
            .unwrap();
        let b0 = vec![0x11u8; 4096];
        let b1 = vec![0x22u8; 4096];
        let b2 = vec![0x33u8; 4096];
        src.write_dataset_bytes("db-prod", 0, &b0).unwrap();
        src.write_dataset_bytes("db-prod", 4096, &b1).unwrap();
        src.write_dataset_bytes("db-prod", 8192, &b2).unwrap();
        src.create_dataset_snapshot("db-prod", "s1").unwrap();

        // Full send + tamper check + receive (auto-creates `db-prod` on `dst`!)
        let mut full_stream = Vec::new();
        let srep = src
            .send_dataset_snapshot("db-prod", "s1", None, &mut full_stream)
            .unwrap();
        assert_eq!(srep.stripes_sent, 3);
        assert_eq!(srep.stripes_deleted, 0);

        let mut tampered = full_stream.clone();
        let mid = tampered.len() / 2;
        tampered[mid] ^= 0xFF;
        assert!(dst.receive_dataset_snapshot(&tampered[..], None).is_err());
        assert!(dst.get_dataset_summary("db-prod").is_none());

        let rrep = dst
            .receive_dataset_snapshot(&full_stream[..], None)
            .unwrap();
        assert_eq!(rrep.stripes_written, 3);
        assert_eq!(dst.read_dataset_bytes("db-prod", 0, 4096).unwrap(), b0);
        assert_eq!(dst.read_dataset_bytes("db-prod", 4096, 4096).unwrap(), b1);
        assert_eq!(dst.read_dataset_bytes("db-prod", 8192, 4096).unwrap(), b2);

        // Incremental send: modify block 1, trim block 2, add block 3
        let b1_new = vec![0x29u8; 4096];
        let b3 = vec![0x44u8; 4096];
        src.write_dataset_bytes("db-prod", 4096, &b1_new).unwrap();
        src.trim_dataset_bytes("db-prod", 8192, 4096).unwrap();
        src.write_dataset_bytes("db-prod", 12288, &b3).unwrap();
        src.create_dataset_snapshot("db-prod", "s2").unwrap();

        let mut inc_stream = Vec::new();
        let srep2 = src
            .send_dataset_snapshot("db-prod", "s2", Some("s1"), &mut inc_stream)
            .unwrap();
        assert_eq!(srep2.stripes_sent, 2);
        assert_eq!(srep2.stripes_deleted, 1);

        let rrep2 = dst
            .receive_dataset_snapshot(&inc_stream[..], None)
            .unwrap();
        assert_eq!(rrep2.stripes_written, 2);
        assert_eq!(rrep2.stripes_deleted, 1);
        assert_eq!(dst.read_dataset_bytes("db-prod", 0, 4096).unwrap(), b0);
        assert_eq!(dst.read_dataset_bytes("db-prod", 4096, 4096).unwrap(), b1_new);
        assert_eq!(dst.read_dataset_bytes("db-prod", 8192, 4096).unwrap(), vec![0u8; 4096]);
        assert_eq!(dst.read_dataset_bytes("db-prod", 12288, 4096).unwrap(), b3);

        // Rolling back `dst` dataset to `s1` proves base snapshot remained intact!
        dst.rollback_dataset_snapshot("db-prod", "s1").unwrap();
        assert_eq!(dst.read_dataset_bytes("db-prod", 4096, 4096).unwrap(), b1);
        assert_eq!(dst.read_dataset_bytes("db-prod", 8192, 4096).unwrap(), b2);
    }

    // 2. CoW Defragmentation + Retroactive Re-Compression + Wide-Stripe Coalescing + Filtered Balance
    {
        let td = tempfile::tempdir().unwrap();
        let disks = make_disks(td.path(), &[512; 5]);
        let mut pool = Obr2Pool::create(&disks, 1, 4096, Some(256 * 1024), false).unwrap();

        let mut expected = Vec::with_capacity(16 * 1024);
        for s in 0..4u64 {
            let blk = format!("OBR2-DEFRAG-RECOMPRESS-STRIPE-{s}-")
                .as_bytes()
                .repeat(160)[..4096]
                .to_vec();
            pool.write_stripe(s, &[&blk]).unwrap();
            expected.extend_from_slice(&blk);
        }
        assert_eq!(pool.layout_info().cauchy_rs_stripes, 0);

        // Enable zstd-balanced & adaptive wide striping retroactively, then defrag + recompress + coalesce!
        pool.set_compression(CompressionCodec::ZstdBalanced).unwrap();
        pool.set_adaptive_striping(true).unwrap();
        let defrag = pool.defragment_pool(true, true).unwrap();
        assert_eq!(defrag.stripes_defragged, 4);
        assert_eq!(defrag.extents_coalesced, 1);
        assert_eq!(defrag.blocks_recompressed, 4);
        assert!(defrag.bytes_saved_recompression > 10_000);
        assert_eq!(pool.layout_info().cauchy_rs_stripes, 1);
        assert_eq!(pool.read_bytes(0, 16 * 1024).unwrap(), expected);

        // Write 3 more standalone stripes and verify filtered/capped balance moves EXACTLY `max_stripes = 2`!
        for s in 10..13u64 {
            pool.write_stripe(s, &[&vec![s as u8; 4096]]).unwrap();
        }
        let bal = pool
            .rebalance_filtered(Some(0), Some(2), None, None)
            .unwrap();
        assert_eq!(bal.stripes_evaluated, 4); // 1 coalesced + 3 standalone
        assert_eq!(bal.stripes_moved, 2);
        assert_eq!(bal.stripes_skipped, 2);
        assert!(bal.bytes_moved > 0);
        assert_eq!(pool.read_bytes(0, 16 * 1024).unwrap(), expected);
    }

    // 3. Out-of-Band `dedup_sweep()` + Server-Side O(1) `reflink_copy_range()` + `space_usage_report()`
    //    (all tested on an AES-256-GCM ENCRYPTED pool + reopened from disk to verify `validate_obr2_state`!)
    {
        let td = tempfile::tempdir().unwrap();
        let disks = make_disks(td.path(), &[512; 3]);
        let key = KeyMaterial::Passphrase("obr2-btrfs-parity-secret".into());

        let dup_blk = b"OUT-OF-BAND-DEDUP-SWEEP-BLOCK---".repeat(128);
        let uniq_blk = vec![0x9Au8; 4096];
        let overwritten = vec![0x5Fu8; 4096];
        let ds_blk0 = vec![0xA1u8; 4096];
        let ds_blk1 = vec![0xB2u8; 4096];
        let ds_blk0_new = vec![0xC3u8; 4096];

        {
            let mut pool = Obr2Pool::create_encrypted(
                &disks,
                1,
                4096,
                Some(256 * 1024),
                false,
                EncryptionCipher::Aes256Gcm,
                &key,
                Some(1_000),
            )
            .unwrap();

            // Inline dedup is OFF: write 3 identical blocks + 1 unique block
            pool.write_stripe(0, &[&dup_blk]).unwrap();
            pool.write_stripe(1, &[&dup_blk]).unwrap();
            pool.write_stripe(2, &[&dup_blk]).unwrap();
            pool.write_stripe(3, &[&uniq_blk]).unwrap();

            // Out-of-band SHA-256 sweep collapses stripes 1 & 2 onto stripe 0's encrypted chunks!
            let sw = pool.dedup_sweep().unwrap();
            assert_eq!(sw.stripes_scanned, 4);
            assert_eq!(sw.unique_hashes, 2);
            assert_eq!(sw.duplicate_stripes_collapsed, 2);
            assert_eq!(sw.physical_chunks_freed, 4);
            assert_eq!(sw.bytes_reclaimed, 4 * 4096);

            // Overwriting canonical stripe 0 must NOT break dedup aliases 1 & 2!
            pool.write_stripe(0, &[&overwritten]).unwrap();
            assert_eq!(pool.read_stripe(0).unwrap().0[0], overwritten);
            assert_eq!(pool.read_stripe(1).unwrap().0[0], dup_blk);
            assert_eq!(pool.read_stripe(2).unwrap().0[0], dup_blk);

            // Server-side O(1) reflink: cross-dataset (`ds-a` -> `ds-b`) AND root (`1` -> `5`)!
            pool.create_dataset(DatasetCreateConfig::simple("ds-a", 64 * 1024))
                .unwrap();
            pool.create_dataset(DatasetCreateConfig::simple("ds-b", 64 * 1024))
                .unwrap();
            pool.write_dataset_bytes("ds-a", 0, &ds_blk0).unwrap();
            pool.write_dataset_bytes("ds-a", 4096, &ds_blk1).unwrap();

            let rf_ds = pool
                .reflink_copy_range(Some("ds-a"), 0, Some("ds-b"), 2, 2)
                .unwrap();
            assert_eq!(rf_ds.blocks_reflinked, 2);
            assert_eq!(rf_ds.physical_chunks_allocated, 0);

            // Mutate source `ds-a` block 0 -> destination `ds-b` block 2 stays untouched!
            pool.write_dataset_bytes("ds-a", 0, &ds_blk0_new).unwrap();
            assert_eq!(pool.read_dataset_bytes("ds-a", 0, 4096).unwrap(), ds_blk0_new);
            assert_eq!(pool.read_dataset_bytes("ds-b", 8192, 4096).unwrap(), ds_blk0);
            assert_eq!(pool.read_dataset_bytes("ds-b", 12288, 4096).unwrap(), ds_blk1);

            let rf_root = pool.reflink_copy_range(None, 1, None, 5, 1).unwrap();
            assert_eq!(rf_root.blocks_reflinked, 1);
            assert_eq!(rf_root.physical_chunks_allocated, 0);
            assert_eq!(pool.read_stripe(5).unwrap().0[0], dup_blk);

            // Detailed `btrfs fi usage`-style space & fragmentation report
            let usage = pool.space_usage_report();
            assert!(usage.raw_capacity_bytes > 0);
            assert!(usage.usable_capacity_bytes > 0);
            assert!(usage.allocated_physical_bytes > 0);
            assert_eq!(usage.datasets_count, 2);
            assert!(usage.dedup_saved_bytes > 0);
        }

        // Reopen encrypted pool from disk -> proves `validate_obr2_state` accepts out-of-band dedup + reflink!
        let reopened = Obr2Pool::open(
            &disks,
            Obr2OpenOptions::read_only().with_encryption_key(key),
        )
        .unwrap();
        assert_eq!(reopened.read_stripe(0).unwrap().0[0], overwritten);
        assert_eq!(reopened.read_stripe(1).unwrap().0[0], dup_blk);
        assert_eq!(reopened.read_stripe(2).unwrap().0[0], dup_blk);
        assert_eq!(reopened.read_stripe(3).unwrap().0[0], uniq_blk);
        assert_eq!(reopened.read_stripe(5).unwrap().0[0], dup_blk);
        assert_eq!(reopened.read_dataset_bytes("ds-a", 0, 4096).unwrap(), ds_blk0_new);
        assert_eq!(reopened.read_dataset_bytes("ds-b", 8192, 4096).unwrap(), ds_blk0);
        assert_eq!(reopened.read_dataset_bytes("ds-b", 12288, 4096).unwrap(), ds_blk1);
    }
}
