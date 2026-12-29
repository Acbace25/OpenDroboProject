//! Regression tests proving all 5 Step-6 OBR2 P0 data-safety, snapshot, iSCSI reservation,
//! vdev-isolation, and dedup-GC fixes.

use std::fs::File;
use std::io::{Read, Write};
use std::path::PathBuf;
use std::sync::{Arc, Mutex};

use openbeyondraid::{
    BlockPool, DatasetCreateConfig, DiskTier, IscsiTargetServer, Obr2OpenOptions, Obr2Pool,
    VdevGroup, VdevKind,
};

fn make_sparse_disks(dir: &std::path::Path, count: usize, size_mb: u64) -> Vec<PathBuf> {
    (0..count)
        .map(|i| {
            let p = dir.join(format!("disk{i}.img"));
            let f = File::create(&p).unwrap();
            f.set_len(size_mb * 1024 * 1024).unwrap();
            p
        })
        .collect()
}

#[test]
fn dataset_and_dataset_snapshot_survive_shrink_replace_spare_and_scrub() {
    let tmp = tempfile::tempdir().unwrap();
    let disks = make_sparse_disks(tmp.path(), 5, 16);
    let extra_dir = tempfile::tempdir().unwrap();
    let extra = make_sparse_disks(extra_dir.path(), 1, 16);
    let mut pool = Obr2Pool::create(&disks, 1, 65536, Some(4 * 1024 * 1024), false).unwrap();

    let mut cfg = DatasetCreateConfig::simple("app", 1024 * 1024);
    cfg.redundancy = Some(1);
    pool.create_dataset(cfg).unwrap();

    let payload_v1: Vec<u8> = (0..(65536 * 6)).map(|i| ((i * 7 + 3) & 0xFF) as u8).collect();
    let payload_v2: Vec<u8> = (0..(65536 * 6)).map(|i| ((i * 13 + 9) & 0xFF) as u8).collect();
    pool.write_dataset_bytes("app", 0, &payload_v1).unwrap();
    pool.create_dataset_snapshot("app", "s1").unwrap();
    pool.write_dataset_bytes("app", 0, &payload_v2).unwrap();

    // 1. Shrink disk 4 (with 12 stripes across 5 disks, disk 4 is guaranteed to hold dataset+snapshot stripes!)
    let shr = pool.shrink_disks(&[&disks[4]]).unwrap();
    assert!(shr.stripes_migrated >= 1);
    drop(pool);
    // Reopen WITHOUT disk 4 — open() validation & reads must succeed!
    let mut pool = Obr2Pool::open(&disks[..4], Obr2OpenOptions::default()).unwrap();
    assert_eq!(pool.read_dataset_bytes("app", 0, payload_v2.len()).unwrap(), payload_v2);

    // 2. Replace disk 0 with extra[0] — dataset & dataset-snapshot must survive!
    let old_uuid = pool.layout_info().disks[0].disk_uuid.clone();
    pool.replace_disk(&old_uuid, &extra[0], None, None).unwrap();
    drop(pool);
    let active4 = vec![
        extra[0].clone(),
        disks[1].clone(),
        disks[2].clone(),
        disks[3].clone(),
    ];
    let mut pool = Obr2Pool::open(&active4, Obr2OpenOptions::default()).unwrap();
    assert_eq!(pool.read_dataset_bytes("app", 0, payload_v2.len()).unwrap(), payload_v2);

    // 3. Detailed scrub checks dataset stripes too!
    let rep_clean = pool.scrub_detailed(false, None, None, None, None).unwrap();
    assert!(rep_clean.stripes_checked >= 6);
    assert_eq!(rep_clean.bitrot_detected, 0);

    // 4. Mark disk 3 as hot-spare (evacuates dataset + snapshot stripes off it!), then activate it!
    let spare_uuid = pool.layout_info().disks[2].disk_uuid.clone();
    pool.set_hot_spare(&spare_uuid, true).unwrap();
    assert_eq!(pool.read_dataset_bytes("app", 0, payload_v2.len()).unwrap(), payload_v2);
    let victim_uuid = pool.layout_info().disks[0].disk_uuid.clone();
    pool.activate_hot_spare(&victim_uuid).unwrap();
    let surviving3: Vec<PathBuf> = pool
        .layout_info()
        .disks
        .iter()
        .filter_map(|d| d.path.as_ref().map(PathBuf::from))
        .collect();
    drop(pool);
    let mut pool = Obr2Pool::open(&surviving3, Obr2OpenOptions::default()).unwrap();
    assert_eq!(pool.read_dataset_bytes("app", 0, payload_v2.len()).unwrap(), payload_v2);
    // Rollback dataset snapshot `s1` after shrink + replace + hot-spare promotion -> must recover payload_v1!
    pool.rollback_dataset_snapshot("app", "s1").unwrap();
    assert_eq!(pool.read_dataset_bytes("app", 0, payload_v1.len()).unwrap(), payload_v1);
}

#[test]
fn read_snapshot_bytes_handles_wide_cauchy_stripes() {
    let tmp = tempfile::tempdir().unwrap();
    let disks = make_sparse_disks(tmp.path(), 5, 16);
    let mut pool = Obr2Pool::create(&disks, 1, 65536, Some(4 * 1024 * 1024), false).unwrap();

    let b0 = vec![0x11u8; 65536];
    let b1 = vec![0x22u8; 65536];
    let b2 = vec![0x33u8; 65536];
    // Write a wide k=3 Cauchy RS stripe starting at logical block 0 (covers blocks 0, 1, 2!)
    pool.write_stripe(0, &[&b0, &b1, &b2]).unwrap();
    pool.create_snapshot("wide_snap").unwrap();

    let b_new = vec![0x99u8; 65536];
    pool.write_stripe(0, &[&b_new, &b_new, &b_new]).unwrap();

    assert_eq!(pool.read_snapshot_bytes("wide_snap", 0, 65536).unwrap(), b0);
    assert_eq!(
        pool.read_snapshot_bytes("wide_snap", 65536, 65536).unwrap(),
        b1
    );
    assert_eq!(
        pool.read_snapshot_bytes("wide_snap", 2 * 65536, 65536)
            .unwrap(),
        b2
    );
}

#[test]
fn dedup_table_gc_and_vdev_isolation_work() {
    let tmp = tempfile::tempdir().unwrap();
    let disks = make_sparse_disks(tmp.path(), 4, 16);
    let mut pool = Obr2Pool::create(&disks, 1, 65536, Some(4 * 1024 * 1024), false).unwrap();
    pool.set_dedup(true).unwrap();

    let block = vec![0x42u8; 65536];
    pool.write_bytes(0, &block).unwrap();
    assert_eq!(pool.data_services_status().dedup_unique_hashes, 1);

    // TRIM block 0 -> dedup_table entry must be garbage-collected on commit!
    pool.trim_bytes(0, 65536).unwrap();
    assert_eq!(pool.data_services_status().dedup_unique_hashes, 0);

    // Define dedicated vdev on slots [2, 3]; root writes should stay isolated to slots [0, 1]!
    pool.define_vdev_group(VdevGroup {
        name: "fast".into(),
        kind: VdevKind::Mirror,
        disk_slots: vec![2, 3],
        tier: DiskTier::FastSsd,
    })
    .unwrap();
    let entry = pool.write_stripe(10, &[&block]).unwrap();
    assert!(
        entry
            .cols
            .iter()
            .all(|c| c.disk_slot == 0 || c.disk_slot == 1),
        "root write should stay off dedicated vdev slots 2/3, got {:?}",
        entry.cols
    );
}

struct PipeStream {
    rx: std::io::Cursor<Vec<u8>>,
    tx: Vec<u8>,
}
impl Read for PipeStream {
    fn read(&mut self, buf: &mut [u8]) -> std::io::Result<usize> {
        self.rx.read(buf)
    }
}
impl Write for PipeStream {
    fn write(&mut self, buf: &[u8]) -> std::io::Result<usize> {
        self.tx.write(buf)
    }
    fn flush(&mut self) -> std::io::Result<()> {
        Ok(())
    }
}

fn build_iscsi_pdu(
    opcode: u8,
    flags: u8,
    itt: u32,
    cmd_sn: u32,
    cdb: &[u8; 16],
    data: &[u8],
) -> Vec<u8> {
    let mut bhs = [0u8; 48];
    bhs[0] = opcode;
    bhs[1] = flags;
    let dsl = data.len();
    bhs[5] = ((dsl >> 16) & 0xFF) as u8;
    bhs[6] = ((dsl >> 8) & 0xFF) as u8;
    bhs[7] = (dsl & 0xFF) as u8;
    bhs[16..20].copy_from_slice(&itt.to_be_bytes());
    bhs[20..24].copy_from_slice(&(dsl as u32).to_be_bytes());
    bhs[24..28].copy_from_slice(&cmd_sn.to_be_bytes());
    bhs[32..48].copy_from_slice(cdb);
    let mut out = bhs.to_vec();
    out.extend_from_slice(data);
    while out.len() % 4 != 0 {
        out.push(0);
    }
    out
}

#[test]
fn iscsi_persistent_reservation_fences_unauthorized_writes() {
    let tmp = tempfile::tempdir().unwrap();
    let disks = make_sparse_disks(tmp.path(), 3, 16);
    let pool = Obr2Pool::create(&disks, 1, 65536, Some(1024 * 1024), false).unwrap();
    let srv = IscsiTargetServer::new(
        Arc::new(Mutex::new(pool)),
        "iqn.2026-12.org.opendrobo:test",
        "127.0.0.1:3260",
        false,
    );

    // Node A registers key 0x1111 and reserves exclusive write!
    srv.reservations().register(0x1111);
    assert!(srv.reservations().reserve(0x1111, 1));

    // Unregistered Node B sends WRITE(10) LBA 0, 1 sector -> MUST get SCSI_RESERVATION_CONFLICT (0x18)!
    let mut cdb = [0u8; 16];
    cdb[0] = 0x2A; // WRITE(10)
    cdb[8] = 1; // 1 sector = 512 B
    let pdu = build_iscsi_pdu(0x01, 0x80, 1, 1, &cdb, &vec![0xCCu8; 512]);
    let mut pipe = PipeStream {
        rx: std::io::Cursor::new(pdu),
        tx: Vec::new(),
    };
    srv.handle_stream(&mut pipe).unwrap();
    assert!(pipe.tx.len() >= 48);
    assert_eq!(
        pipe.tx[3], 0x18,
        "Unregistered initiator MUST receive SCSI RESERVATION CONFLICT (0x18)"
    );

    // Node A registers on its session & writes -> MUST get SCSI_GOOD (0x00)!
    let mut pr_cdb = [0u8; 16];
    pr_cdb[0] = 0x5F; // PR-OUT
    pr_cdb[1] = 0x00; // REGISTER
    let mut pr_data = [0u8; 24];
    pr_data[8..16].copy_from_slice(&0x1111u64.to_be_bytes());
    let mut reqs = build_iscsi_pdu(0x01, 0x80, 1, 1, &pr_cdb, &pr_data);
    reqs.extend_from_slice(&build_iscsi_pdu(0x01, 0x80, 2, 2, &cdb, &vec![0xDDu8; 512]));
    let mut pipe_a = PipeStream {
        rx: std::io::Cursor::new(reqs),
        tx: Vec::new(),
    };
    srv.handle_stream(&mut pipe_a).unwrap();
    assert!(pipe_a.tx.len() >= 96);
    assert_eq!(pipe_a.tx[3], 0x00, "PR-OUT REGISTER should succeed");
    assert_eq!(
        pipe_a.tx[48 + 3],
        0x00,
        "Reservation holder WRITE(10) should succeed"
    );
}
