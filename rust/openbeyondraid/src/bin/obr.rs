//! CLI & benchmark runner for the Rust `OpenBeyondRAID` (`OBR1` & `OBR2`) storage engine.

use std::env;
use std::path::PathBuf;
use std::sync::{Arc, Mutex};
use std::time::Instant;

use openbeyondraid::block_pool::BlockPool;
use openbeyondraid::iscsi::{generate_share_config, IscsiTargetServer};
use openbeyondraid::nbd::NbdServer;
use openbeyondraid::parity::{cauchy_encode, cauchy_recover, crc32c, rs_encode_pq};
use openbeyondraid::{
    apply_declarative_spec, compare_obr2_profiles, detect_disk_format, forensic_rescue_pool,
    migrate_obr1_to_obr2, plan_obr2_scenario, run_mixed_workload_benchmark, run_soak_chaos_suite,
    verify_membership_map, ChecksumAlgo, CompressionCodec, DatasetBlockPool, DatasetCreateConfig,
    DatasetQos, DeclarativePoolSpec, DiskTier, EncryptionCipher, IoPriority, KeyMaterial,
    LunIntent, MembershipMap, Obr1OpenOptions, Obr1Pool, Obr2LunHint, Obr2OpenOptions, Obr2Pool,
    Obr2Profile, PoolFormat, PoolPolicyConfig, VdevGroup, VdevKind, WriteCachePolicy,
};

fn resolve_key_material(
    passphrase: Option<&str>,
    key_file: Option<&std::path::Path>,
) -> openbeyondraid::Result<Option<KeyMaterial>> {
    if let Some(kf) = key_file {
        return Ok(Some(KeyMaterial::from_key_file(kf)?));
    }
    if let Some(p) = passphrase {
        return Ok(Some(KeyMaterial::Passphrase(p.to_string())));
    }
    if let Ok(env_pass) = env::var("OBR2_PASSPHRASE") {
        if !env_pass.is_empty() {
            return Ok(Some(KeyMaterial::Passphrase(env_pass)));
        }
    }
    Ok(None)
}

fn usage() -> ! {
    eprintln!(
        "OpenBeyondRAID Rust CLI (OBR1 + OBR2)\n\n\
         Usage:\n\
         \tobr plan [--sizes 2TB,4TB,8TB,12TB] [--desired-usable <size>] [--max-failures 1..4] [--block-size <bytes>] [<disk1> <disk2> ...]\n\
         \tobr create [--format obr1|obr2] [--profile max-speed|balanced|max-protection] [--redundancy 1..4] [--block-size 4096] [--virtual-size <size>] [--encrypt aes-256-gcm|chacha20-poly1305 --passphrase <p>|--key-file <f>] <disk1> <disk2> ...\n\
         \tobr status [--read-only-force] [--verify-reads] [--passphrase <p>|--key-file <f>] <disk1> [disk2 ...]\n\
         \tobr inspect [--verbose] [--read-only-force] <disk1> [disk2 ...]\n\
         \tobr optimize --profile max-speed|balanced|max-protection [--dry-run] [--force] [--max-bandwidth-mbps <N>] <disk1> [disk2 ...]\n\
         \tobr pin-profile (--profile max-speed|balanced|max-protection | --clear) <disk1> [disk2 ...]\n\
         \tobr expand-plan --disk <new_disk>... [--rebalance] <existing_disk1> [existing_disk2 ...]\n\
         \tobr expand --disk <new_disk>... [--rebalance] <existing_disk1> [existing_disk2 ...]\n\
         \tobr expand-virtual --virtual-size <size> <disk1> [disk2 ...]\n\
         \tobr add-disk --new-disk <path> <existing_disk1> [existing_disk2 ...]\n\
         \tobr shrink-plan (--disk <path> | --uuid <uuid>)... <disk1> [disk2 ...]\n\
         \tobr shrink (--disk <path> | --uuid <uuid>)... [--allow-degraded-write] <disk1> [disk2 ...]\n\
         \tobr shrink-virtual --virtual-size <size> <disk1> [disk2 ...]\n\
         \tobr replace --old-uuid <uuid> --new-disk <path> [--max-bandwidth-mbps <N>] [--allow-degraded-write] <disk1> [disk2 ...]\n\
         \tobr hot-replace --old-uuid <uuid> --new-disk <path> <disk1> [disk2 ...]\n\
         \tobr evacuate (--disk <path> | --uuid <uuid>) [--allow-degraded-write] <disk1> [disk2 ...]\n\
         \tobr scrub [--repair] [--start-stripe <N>] [--max-stripes <N>] [--max-bandwidth-mbps <N>] [--allow-degraded-write] <disk1> [disk2 ...]\n\
         \tobr spare (set --uuid <u> | clear --uuid <u> | policy --auto-replace true|false --reserved-chunks <N> | activate --failed-uuid <u> | auto-heal [--allow-degraded-write]) <disk1> [disk2 ...]\n\
         \tobr snapshot (create --name <n> | list | delete --name <n> | rollback --name <n> | diff --from <n> [--to <n>] | clone --name <n> --out-disk <p>...) <disk1> [disk2 ...]\n\
         \tobr crypto (status | rotate-key (--new-passphrase <p> | --new-key-file <f>)) [--passphrase <p>|--key-file <f>] <disk1> [disk2 ...]\n\
         \tobr send --snapshot <name> [--base <base_snap>] [--out <file>] <disk1> [disk2 ...]\n\
         \tobr receive [--in <file>] <disk1> [disk2 ...]\n\
         \tobr tier (set --uuid <u> --tier hdd|ssd|read-cache|write-log | status | promote [--stripes 0,1,2] | evict [--stripes 0,1,2]) <disk1> [disk2 ...]\n\
         \tobr compression (set --codec none|zstd-fast|zstd-balanced|zstd-max | status) <disk1> [disk2 ...]\n\
         \tobr dedup (enable | disable | status | sweep) <disk1> [disk2 ...]\n\
         \tobr defrag [--recompress] [--coalesce-wide] <disk1> [disk2 ...]\n\
         \tobr usage <disk1> [disk2 ...]\n\
         \tobr reflink [--src-dataset <ds>] --src-block <N> [--dst-dataset <ds>] --dst-block <N> --blocks <count> <disk1> [disk2 ...]\n\
         \tobr perf (bench [--blocks 64] | stats | tune [--queue-depth N] [--coalesce N] [--threads N]) <disk1> [disk2 ...]\n\
         \tobr lun (add --name <n> --offset <sz> --length <sz> --intent general|media|db|backup [--block-size N] [--read-only] | list | remove --name <n>) <disk1> [disk2 ...]\n\
         \tobr freeze <disk1> [disk2 ...]\n\
         \tobr thaw <disk1> [disk2 ...]\n\
         \tobr verify-reads (--enable | --disable) <disk1> [disk2 ...]\n\
         \tobr membership (export <disk1> [disk2 ...] | verify --map <file.json> <disk1> [disk2 ...])\n\
         \tobr migrate-obr1 --target-disk <p>... [--profile max-speed|balanced|max-protection | --redundancy 1..4] [--no-verify] <obr1_disk1> [obr1_disk2 ...]\n\
         \tobr migrate-block-size --block-size <bytes> --target-disk <p>... [--redundancy 1..4] <disk1> [disk2 ...]\n\
         \tobr rebuild [--allow-degraded-write] <disk1> [disk2 ...]\n\
         \tobr rebalance <disk1> [disk2 ...]\n\
         \tobr relayout --redundancy <1..4> <disk1> [disk2 ...]\n\
         \tobr serve-nbd [--addr 127.0.0.1:10810] [--export obr] [--read-only] [--allow-remote] <disk1> [disk2 ...]\n\
         \tobr serve-iscsi [--addr 127.0.0.1:3260] [--iqn iqn.2026-01.org.opendrobo:obr2] [--dataset <name>] [--read-only] [--allow-remote] <disk1> [disk2 ...]\n\
         \tobr serve-s3 [--addr 127.0.0.1:9000] [--token <secret>] [--allow-remote] <disk1> [disk2 ...]\n\
         \tobr simd-info\n\
         \tobr dataset (create --name <n> --virtual-size <sz> [--redundancy 1..4] [--compression ...] [--checksum crc32c|sha256] [--quota <sz>] [--refquota <sz>] [--reservation <sz>] [--vdev <name>] [--priority low|normal|high|realtime] | list | delete --name <n> | snapshot --name <ds> --snap <sn> | rollback --name <ds> --snap <sn> | clone --source <ds> --snap <sn> --name <clone> | send --name <ds> --snap <sn> [--base <sn>] [--out <file>] | receive [--name <dest_ds>] [--in <file>]) <disk1> [disk2 ...]\n\
         \tobr snapshot-recursive --name <snap> <disk1> [disk2 ...]\n\
         \tobr vdev (add --name <n> --kind mirror|sdr|ddr|tdr|qdr|mixed --slots 0,1 [--tier hdd|ssd|read-cache|write-log] | remove --name <n> | status) <disk1> [disk2 ...]\n\
         \tobr checksum --algo crc32c|sha256 <disk1> [disk2 ...]\n\
         \tobr adaptive (--enable | --disable) <disk1> [disk2 ...]\n\
         \tobr write-cache --policy strict-fsync|slog-accelerated|battery-backed <disk1> [disk2 ...]\n\
         \tobr wib-resilver <disk1> [disk2 ...]\n\
         \tobr trim [--max-chunks-per-disk N] <disk1> [disk2 ...]\n\
         \tobr policy (show | set [--scrub-gens N] [--skew-pct N] [--max-mbps N] [--auto-heal true|false] [--auto-trim true|false] | tick) <disk1> [disk2 ...]\n\
         \tobr smart <disk1> [disk2 ...]\n\
         \tobr apply --file <spec.json> <disk1> [disk2 ...]\n\
         \tobr rescue [--out <recovered.img>] [--passphrase <p>|--key-file <f>] <surviving_disk1> [surviving_disk2 ...]\n\
         \tobr soak-test [--cycles 8] [--markdown]\n\
         \tobr share-config --protocol nfs|smb --name <share> --mount <path> [--cidr 192.168.0.0/24] [--read-only]\n\
         \tobr bench"
    );
    std::process::exit(2);
}

fn parse_human_bytes(raw: &str) -> openbeyondraid::Result<u64> {
    let s = raw.trim();
    if s.is_empty() {
        return Err(openbeyondraid::ObrError::InvalidArgument("Empty size string".into()));
    }
    let split = s.find(|c: char| !c.is_ascii_digit()).unwrap_or(s.len());
    let num: u64 = s[..split].parse().map_err(|_| {
        openbeyondraid::ObrError::InvalidArgument(format!("Invalid byte size '{raw}'"))
    })?;
    let unit = s[split..].trim().to_ascii_lowercase();
    let mult: u64 = match unit.as_str() {
        "" | "b" => 1,
        "k" | "kb" | "kib" => 1024,
        "m" | "mb" | "mib" => 1024 * 1024,
        "g" | "gb" | "gib" => 1024 * 1024 * 1024,
        "t" | "tb" | "tib" => 1024u64 * 1024 * 1024 * 1024,
        _ => {
            return Err(openbeyondraid::ObrError::InvalidArgument(format!(
                "Unknown size unit in '{raw}' (use B, KB, MB, GB, TB)"
            )));
        }
    };
    num.checked_mul(mult).ok_or_else(|| {
        openbeyondraid::ObrError::InvalidArgument(format!("Size overflow for '{raw}'"))
    })
}

fn run_bench() {
    println!("=== OpenBeyondRAID Rust Performance & Scale Benchmark ===");

    // 1. Hardware CRC32C throughput over 64 MiB
    let buf = vec![0xA5u8; 64 * 1024 * 1024];
    let t0 = Instant::now();
    let crc = crc32c(&buf);
    let dt = t0.elapsed().as_secs_f64();
    println!(
        "CRC32C (64 MiB):         {:8.2} MB/s  ({:.2} ms, crc=0x{crc:08X})",
        64.0 / dt,
        dt * 1000.0
    );

    // 2. OBR1 RS P+Q (4 data + P + Q) over 32 MiB of data (2048 x 16 KiB stripes)
    let chunk_sz = 16 * 1024;
    let d_blocks: Vec<Vec<u8>> = (0..4)
        .map(|i| vec![(i as u8).wrapping_mul(37).wrapping_add(11); chunk_sz])
        .collect();
    let refs: Vec<&[u8]> = d_blocks.iter().map(|v| v.as_slice()).collect();
    let iters = 512; // 512 * 64 KiB = 32 MiB data
    let t0 = Instant::now();
    let mut sink = 0u8;
    for _ in 0..iters {
        let (p, q) = rs_encode_pq(&refs).unwrap();
        sink ^= p[0] ^ q[0];
    }
    let dt = t0.elapsed().as_secs_f64();
    println!(
        "OBR1 RS P+Q (4+2, 32MiB):{:8.2} MB/s  ({:.2} ms, sink={sink})",
        32.0 / dt,
        dt * 1000.0
    );

    // 3. OBR2 Cauchy RS TDR (5 data + 3 parity = 8-bay, 3 simultaneous failures!)
    let d5: Vec<Vec<u8>> = (0..5)
        .map(|i| vec![(i as u8).wrapping_mul(53).wrapping_add(7); chunk_sz])
        .collect();
    let refs5: Vec<&[u8]> = d5.iter().map(|v| v.as_slice()).collect();
    let iters5 = 400; // 400 * 80 KiB = 32 MiB data
    let t0 = Instant::now();
    let mut last_p = Vec::new();
    for _ in 0..iters5 {
        last_p = cauchy_encode(&refs5, 3).unwrap();
        sink ^= last_p[0][0];
    }
    let dt = t0.elapsed().as_secs_f64();
    let data_mb = (iters5 * 5 * chunk_sz) as f64 / (1024.0 * 1024.0);
    println!(
        "OBR2 Cauchy TDR (5+3):   {:8.2} MB/s  ({:.2} ms, sink={sink})",
        data_mb / dt,
        dt * 1000.0
    );

    // 4. OBR2 Cauchy TDR 3-drive simultaneous recovery benchmark
    let shards: Vec<Option<&[u8]>> = vec![
        None,
        Some(refs5[1]),
        None,
        Some(refs5[3]),
        None,
        Some(last_p[0].as_slice()),
        Some(last_p[1].as_slice()),
        Some(last_p[2].as_slice()),
    ];
    let t0 = Instant::now();
    for _ in 0..200 {
        let (rec, _) = cauchy_recover(&shards, 5, 3).unwrap();
        sink ^= rec[0][0];
    }
    let dt = t0.elapsed().as_secs_f64();
    let rec_mb = (200 * 5 * chunk_sz) as f64 / (1024.0 * 1024.0);
    println!(
        "OBR2 TDR 3-fail recover: {:8.2} MB/s  ({:.2} ms, sink={sink})",
        rec_mb / dt,
        dt * 1000.0
    );

    // 5. OBR2 metadata scalability proof: 10,000 stripes (would blow past OBR1's 64 KiB JSON limit by >30x!)
    let tmp = create_private_bench_dir().expect("failed to create private benchmark directory");
    let disks: Vec<PathBuf> = (0..4)
        .map(|i| {
            let p = tmp.join(format!("d{i}.img"));
            let f = std::fs::OpenOptions::new()
                .write(true)
                .create_new(true)
                .open(&p)
                .expect("failed to create exclusive benchmark image");
            f.set_len(32 * 1024 * 1024)
                .expect("failed to size benchmark image");
            p
        })
        .collect();
    let mut pool = Obr2Pool::create(&disks, 1, 4096, Some(100 * 1024 * 1024), false).unwrap();
    let blk = vec![0x42u8; 4096];
    let batch: Vec<(u64, Vec<Vec<u8>>)> = (0..10_000u64).map(|i| (i, vec![blk.clone()])).collect();
    let t0 = Instant::now();
    pool.write_stripes_batch(&batch).unwrap();
    let write_dt = t0.elapsed().as_secs_f64();
    let summary = pool.summary();
    drop(pool);

    let t1 = Instant::now();
    let reopened = Obr2Pool::open(&disks, Obr2OpenOptions::read_only()).unwrap();
    let open_dt = t1.elapsed().as_secs_f64();
    assert_eq!(reopened.stripe_count(), 10_000);
    assert_eq!(reopened.read_stripe(9_999).unwrap().0[0], blk);
    drop(reopened);
    let _ = std::fs::remove_dir_all(&tmp);

    println!(
        "OBR2 10,000-stripe CoW:  committed in {:.1} ms, reopened in {:.2} ms, compressed meta = {} B (~{:.1} B/stripe)",
        write_dt * 1000.0,
        open_dt * 1000.0,
        summary.metadata_bytes,
        summary.metadata_bytes as f64 / 10_000.0
    );
}

fn create_private_bench_dir() -> std::io::Result<PathBuf> {
    for _ in 0..32 {
        let dir = std::env::temp_dir().join(format!("obr2-bench-{}", uuid::Uuid::new_v4().simple()));
        let mut builder = std::fs::DirBuilder::new();
        #[cfg(unix)]
        {
            use std::os::unix::fs::DirBuilderExt;
            builder.mode(0o700);
        }
        match builder.create(&dir) {
            Ok(()) => return Ok(dir),
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
            Err(e) => return Err(e),
        }
    }
    Err(std::io::Error::new(
        std::io::ErrorKind::AlreadyExists,
        "could not allocate unique benchmark directory",
    ))
}

fn main() {
    if let Err(err) = run() {
        eprintln!("obr: {err}");
        std::process::exit(1);
    }
}

fn run() -> openbeyondraid::Result<()> {
    let args: Vec<String> = env::args().skip(1).collect();
    if args.is_empty() {
        usage();
    }
    match args[0].as_str() {
        "bench" => {
            run_bench();
            Ok(())
        }
        "plan" => {
            let mut sizes: Vec<u64> = Vec::new();
            let mut desired_usable: Option<u64> = None;
            let mut max_failures: Option<usize> = None;
            let mut block_size: Option<u32> = None;
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--sizes" => {
                        i += 1;
                        let spec = args.get(i).unwrap_or_else(|| usage());
                        for part in spec.split(',') {
                            if !part.trim().is_empty() {
                                sizes.push(parse_human_bytes(part)?);
                            }
                        }
                    }
                    "--desired-usable" => {
                        i += 1;
                        desired_usable = Some(parse_human_bytes(
                            args.get(i).unwrap_or_else(|| usage()),
                        )?);
                    }
                    "--max-failures" => {
                        i += 1;
                        max_failures = Some(
                            args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage()),
                        );
                    }
                    "--block-size" => {
                        i += 1;
                        block_size = Some(
                            args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage()),
                        );
                    }
                    p => {
                        let meta = std::fs::metadata(p)?;
                        sizes.push(meta.len());
                    }
                }
                i += 1;
            }
            if sizes.len() < 2 {
                usage();
            }
            if desired_usable.is_some() || max_failures.is_some() {
                let scenario =
                    plan_obr2_scenario(&sizes, desired_usable, max_failures, block_size)?;
                println!("{}", serde_json::to_string_pretty(&scenario)?);
            } else {
                let plans = compare_obr2_profiles(&sizes, block_size)?;
                println!("{}", serde_json::to_string_pretty(&plans)?);
            }
            Ok(())
        }
        "status" => {
            let mut ro_force = false;
            let mut verify_reads = false;
            let mut passphrase: Option<String> = None;
            let mut key_file: Option<PathBuf> = None;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--read-only-force" => ro_force = true,
                    "--verify-reads" => verify_reads = true,
                    "--passphrase" => {
                        i += 1;
                        passphrase = Some(args.get(i).cloned().unwrap_or_else(|| usage()));
                    }
                    "--key-file" => {
                        i += 1;
                        key_file = Some(PathBuf::from(args.get(i).unwrap_or_else(|| usage())));
                    }
                    a => disks.push(PathBuf::from(a)),
                }
                i += 1;
            }
            if disks.is_empty() {
                usage();
            }
            match detect_disk_format(&disks[0])? {
                PoolFormat::Obr1 => {
                    let sum = Obr1Pool::open(&disks, Obr1OpenOptions::read_only())?.summary();
                    println!("{}", serde_json::to_string_pretty(&sum)?);
                }
                PoolFormat::Obr2 => {
                    let mut opts = if ro_force {
                        Obr2OpenOptions::read_only_unlocked()
                    } else {
                        Obr2OpenOptions::read_only()
                    };
                    opts.verify_reads = verify_reads;
                    opts.encryption_key =
                        resolve_key_material(passphrase.as_deref(), key_file.as_deref())?;
                    let pool = Obr2Pool::open(&disks, opts)?;
                    println!("{}", serde_json::to_string_pretty(&pool.health_status())?);
                }
            }
            Ok(())
        }
        "create" => {
            let mut format = PoolFormat::Obr2;
            let mut profile: Option<Obr2Profile> = None;
            let mut redundancy: Option<usize> = None;
            let mut block_size: Option<u32> = None;
            let mut virtual_size: Option<u64> = None;
            let mut encrypt_cipher: Option<EncryptionCipher> = None;
            let mut passphrase: Option<String> = None;
            let mut key_file: Option<PathBuf> = None;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--format" => {
                        i += 1;
                        format = match args.get(i).map(String::as_str) {
                            Some("obr1") => PoolFormat::Obr1,
                            Some("obr2") => PoolFormat::Obr2,
                            _ => usage(),
                        };
                    }
                    "--profile" => {
                        i += 1;
                        profile = Some(
                            args.get(i)
                                .and_then(|s| Obr2Profile::parse(s))
                                .unwrap_or_else(|| usage()),
                        );
                    }
                    "--redundancy" => {
                        i += 1;
                        redundancy = Some(
                            args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage()),
                        );
                    }
                    "--block-size" => {
                        i += 1;
                        block_size = Some(
                            args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage()),
                        );
                    }
                    "--virtual-size" => {
                        i += 1;
                        virtual_size = Some(parse_human_bytes(
                            args.get(i).unwrap_or_else(|| usage()),
                        )?);
                    }
                    "--encrypt" => {
                        i += 1;
                        encrypt_cipher = Some(
                            args.get(i)
                                .and_then(|s| EncryptionCipher::parse(s))
                                .unwrap_or_else(|| usage()),
                        );
                    }
                    "--passphrase" => {
                        i += 1;
                        passphrase = Some(args.get(i).cloned().unwrap_or_else(|| usage()));
                    }
                    "--key-file" => {
                        i += 1;
                        key_file = Some(PathBuf::from(args.get(i).unwrap_or_else(|| usage())));
                    }
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            if let Some(cipher) = encrypt_cipher {
                if format != PoolFormat::Obr2 {
                    return Err(openbeyondraid::ObrError::InvalidArgument(
                        "--encrypt is supported on OBR2 pools only".into(),
                    ));
                }
                let key = resolve_key_material(passphrase.as_deref(), key_file.as_deref())?
                    .ok_or_else(|| {
                        openbeyondraid::ObrError::InvalidArgument(
                            "--encrypt requires --passphrase, --key-file, or OBR2_PASSPHRASE".into(),
                        )
                    })?;
                let red = redundancy.unwrap_or(1);
                let bs = block_size.unwrap_or(4096);
                if disks.len() < red + 1 {
                    usage();
                }
                let pool = Obr2Pool::create_encrypted(
                    &disks,
                    red,
                    bs,
                    virtual_size,
                    true,
                    cipher,
                    &key,
                    None,
                )?;
                let out = serde_json::json!({
                    "summary": pool.summary(),
                    "encryption": pool.encryption_status(),
                });
                println!("{}", serde_json::to_string_pretty(&out)?);
                return Ok(());
            }
            if let Some(prof) = profile {
                if format != PoolFormat::Obr2 {
                    return Err(openbeyondraid::ObrError::InvalidArgument(
                        "--profile is supported on OBR2 pools only".into(),
                    ));
                }
                if disks.len() < 2 {
                    usage();
                }
                let (pool, rec) =
                    Obr2Pool::create_with_profile(&disks, prof, block_size, virtual_size, true)?;
                let out = serde_json::json!({
                    "recommendation": rec,
                    "summary": pool.summary(),
                });
                println!("{}", serde_json::to_string_pretty(&out)?);
                return Ok(());
            }
            let red = redundancy.unwrap_or(1);
            let bs = block_size.unwrap_or(4096);
            if disks.len() < red + 1 {
                usage();
            }
            let summary = match format {
                PoolFormat::Obr1 => Obr1Pool::create(&disks, red, bs, virtual_size, true)?.summary(),
                PoolFormat::Obr2 => Obr2Pool::create(&disks, red, bs, virtual_size, true)?.summary(),
            };
            println!("{}", serde_json::to_string_pretty(&summary)?);
            Ok(())
        }
        "optimize" => {
            let mut profile: Option<Obr2Profile> = None;
            let mut dry_run = false;
            let mut force = false;
            let mut max_bw: Option<u64> = None;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--profile" => {
                        i += 1;
                        profile = args.get(i).and_then(|s| Obr2Profile::parse(s));
                    }
                    "--dry-run" => dry_run = true,
                    "--force" => force = true,
                    "--max-bandwidth-mbps" => {
                        i += 1;
                        max_bw = Some(
                            args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage()),
                        );
                    }
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            let prof = profile.unwrap_or_else(|| usage());
            if disks.is_empty() {
                usage();
            }
            match detect_disk_format(&disks[0])? {
                PoolFormat::Obr1 => {
                    return Err(openbeyondraid::ObrError::InvalidArgument(
                        "Profile optimization (`optimize`) is supported on OBR2 pools only".into(),
                    ));
                }
                PoolFormat::Obr2 => {
                    if dry_run {
                        let pool = Obr2Pool::open(&disks, Obr2OpenOptions::read_only())?;
                        let plan = pool.optimize_plan(prof)?;
                        println!("{}", serde_json::to_string_pretty(&plan)?);
                    } else {
                        let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                        let report = pool.optimize_for_profile_opts(prof, force, max_bw, None)?;
                        println!("{}", serde_json::to_string_pretty(&report)?);
                    }
                }
            }
            Ok(())
        }
        "pin-profile" => {
            let mut profile: Option<Obr2Profile> = None;
            let mut clear = false;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--profile" => {
                        i += 1;
                        profile = args.get(i).and_then(|s| Obr2Profile::parse(s));
                    }
                    "--clear" => clear = true,
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            if (!clear && profile.is_none()) || disks.is_empty() {
                usage();
            }
            let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
            pool.pin_profile(if clear { None } else { profile })?;
            println!("{}", serde_json::to_string_pretty(&pool.health_status())?);
            Ok(())
        }
        "expand-plan" => {
            let mut new_disks: Vec<PathBuf> = Vec::new();
            let mut rebalance = false;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--disk" => {
                        i += 1;
                        new_disks.push(PathBuf::from(args.get(i).unwrap_or_else(|| usage())));
                    }
                    "--rebalance" => rebalance = true,
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            if new_disks.is_empty() || disks.is_empty() {
                usage();
            }
            let pool = Obr2Pool::open(&disks, Obr2OpenOptions::read_only())?;
            let plan = pool.expand_plan(&new_disks, rebalance)?;
            println!("{}", serde_json::to_string_pretty(&plan)?);
            Ok(())
        }
        "expand" => {
            let mut new_disks: Vec<PathBuf> = Vec::new();
            let mut rebalance = false;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--disk" => {
                        i += 1;
                        new_disks.push(PathBuf::from(args.get(i).unwrap_or_else(|| usage())));
                    }
                    "--rebalance" => rebalance = true,
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            if new_disks.is_empty() || disks.is_empty() {
                usage();
            }
            let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
            let rep = pool.expand_disks(&new_disks, rebalance)?;
            println!("{}", serde_json::to_string_pretty(&rep)?);
            Ok(())
        }
        "expand-virtual" => {
            let mut new_vsize: Option<u64> = None;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                if args[i] == "--virtual-size" {
                    i += 1;
                    new_vsize = Some(parse_human_bytes(args.get(i).unwrap_or_else(|| usage()))?);
                } else {
                    disks.push(PathBuf::from(&args[i]));
                }
                i += 1;
            }
            let target_sz = new_vsize.unwrap_or_else(|| usage());
            if disks.is_empty() {
                usage();
            }
            let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
            let rep = pool.expand_virtual_size(target_sz)?;
            println!("{}", serde_json::to_string_pretty(&rep)?);
            Ok(())
        }
        "replace" => {
            let mut old_uuid: Option<String> = None;
            let mut new_disk: Option<PathBuf> = None;
            let mut max_bw: Option<u64> = None;
            let mut allow_degraded_write = false;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--old-uuid" => {
                        i += 1;
                        old_uuid = Some(args.get(i).cloned().unwrap_or_else(|| usage()));
                    }
                    "--new-disk" => {
                        i += 1;
                        new_disk = Some(PathBuf::from(args.get(i).unwrap_or_else(|| usage())));
                    }
                    "--max-bandwidth-mbps" => {
                        i += 1;
                        max_bw = Some(
                            args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage()),
                        );
                    }
                    "--allow-degraded-write" => allow_degraded_write = true,
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            let old_u = old_uuid.unwrap_or_else(|| usage());
            let new_d = new_disk.unwrap_or_else(|| usage());
            if disks.is_empty() {
                usage();
            }
            let mut opts = Obr2OpenOptions::durable();
            opts.allow_degraded_write = allow_degraded_write;
            let mut pool = Obr2Pool::open(&disks, opts)?;
            let rep = pool.replace_disk(&old_u, &new_d, max_bw, None)?;
            println!("{}", serde_json::to_string_pretty(&rep)?);
            Ok(())
        }
        "spare" => {
            if args.len() < 3 {
                usage();
            }
            let sub = args[1].as_str();
            let mut uuid: Option<String> = None;
            let mut auto_replace = false;
            let mut reserved_chunks = 0u64;
            let mut allow_degraded_write = false;
            let mut disks = Vec::new();
            let mut i = 2;
            while i < args.len() {
                match args[i].as_str() {
                    "--uuid" | "--failed-uuid" => {
                        i += 1;
                        uuid = Some(args.get(i).cloned().unwrap_or_else(|| usage()));
                    }
                    "--auto-replace" => {
                        i += 1;
                        auto_replace = args
                            .get(i)
                            .and_then(|s| s.parse::<bool>().ok())
                            .unwrap_or_else(|| usage());
                    }
                    "--reserved-chunks" => {
                        i += 1;
                        reserved_chunks = args
                            .get(i)
                            .and_then(|s| s.parse::<u64>().ok())
                            .unwrap_or_else(|| usage());
                    }
                    "--allow-degraded-write" => allow_degraded_write = true,
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            if disks.is_empty() {
                usage();
            }
            let mut opts = Obr2OpenOptions::durable();
            opts.allow_degraded_write = allow_degraded_write;
            let mut pool = Obr2Pool::open(&disks, opts)?;
            match sub {
                "set" => {
                    pool.set_hot_spare(uuid.as_deref().unwrap_or_else(|| usage()), true)?;
                    println!("{}", serde_json::to_string_pretty(&pool.health_status())?);
                }
                "clear" => {
                    pool.set_hot_spare(uuid.as_deref().unwrap_or_else(|| usage()), false)?;
                    println!("{}", serde_json::to_string_pretty(&pool.health_status())?);
                }
                "policy" => {
                    pool.set_spare_policy(auto_replace, reserved_chunks)?;
                    println!("{}", serde_json::to_string_pretty(&pool.health_status())?);
                }
                "activate" => {
                    let rep = pool.activate_hot_spare(uuid.as_deref().unwrap_or_else(|| usage()))?;
                    println!("{}", serde_json::to_string_pretty(&rep)?);
                }
                "auto-heal" => {
                    let rep = pool.auto_heal_with_spares()?;
                    println!("{}", serde_json::to_string_pretty(&rep)?);
                }
                _ => usage(),
            }
            Ok(())
        }
        "hot-replace" => {
            let mut old_uuid: Option<String> = None;
            let mut new_disk: Option<PathBuf> = None;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--old-uuid" => {
                        i += 1;
                        old_uuid = Some(args.get(i).cloned().unwrap_or_else(|| usage()));
                    }
                    "--new-disk" => {
                        i += 1;
                        new_disk = Some(PathBuf::from(args.get(i).unwrap_or_else(|| usage())));
                    }
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            let old_u = old_uuid.unwrap_or_else(|| usage());
            let new_d = new_disk.unwrap_or_else(|| usage());
            if disks.is_empty() {
                usage();
            }
            let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
            let rep = pool.hot_replace_disk(&old_u, &new_d)?;
            println!("{}", serde_json::to_string_pretty(&rep)?);
            Ok(())
        }
        "snapshot" => {
            if args.len() < 3 {
                usage();
            }
            let sub = args[1].as_str();
            let mut name: Option<String> = None;
            let mut from_name: Option<String> = None;
            let mut to_name: Option<String> = None;
            let mut out_disks: Vec<PathBuf> = Vec::new();
            let mut disks = Vec::new();
            let mut i = 2;
            while i < args.len() {
                match args[i].as_str() {
                    "--name" => {
                        i += 1;
                        name = Some(args.get(i).cloned().unwrap_or_else(|| usage()));
                    }
                    "--from" => {
                        i += 1;
                        from_name = Some(args.get(i).cloned().unwrap_or_else(|| usage()));
                    }
                    "--to" => {
                        i += 1;
                        to_name = Some(args.get(i).cloned().unwrap_or_else(|| usage()));
                    }
                    "--out-disk" => {
                        i += 1;
                        out_disks.push(PathBuf::from(args.get(i).unwrap_or_else(|| usage())));
                    }
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            if disks.is_empty() {
                usage();
            }
            match sub {
                "list" => {
                    let pool = Obr2Pool::open(&disks, Obr2OpenOptions::read_only())?;
                    println!("{}", serde_json::to_string_pretty(&pool.list_snapshots())?);
                }
                "create" => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                    let snap = pool.create_snapshot(name.as_deref().unwrap_or_else(|| usage()))?;
                    println!("{}", serde_json::to_string_pretty(&snap)?);
                }
                "delete" => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                    let deleted = pool.delete_snapshot(name.as_deref().unwrap_or_else(|| usage()))?;
                    println!("{}", serde_json::to_string_pretty(&serde_json::json!({ "deleted": deleted }))?);
                }
                "rollback" => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                    let rep = pool.rollback_snapshot(name.as_deref().unwrap_or_else(|| usage()))?;
                    println!("{}", serde_json::to_string_pretty(&rep)?);
                }
                "diff" => {
                    let pool = Obr2Pool::open(&disks, Obr2OpenOptions::read_only())?;
                    let from = from_name.or(name).unwrap_or_else(|| usage());
                    let rep = pool.diff_snapshots(&from, to_name.as_deref())?;
                    println!("{}", serde_json::to_string_pretty(&rep)?);
                }
                "clone" => {
                    if out_disks.is_empty() {
                        usage();
                    }
                    let pool = Obr2Pool::open(&disks, Obr2OpenOptions::read_only())?;
                    let rep = pool.clone_snapshot_to_pool(
                        name.as_deref().unwrap_or_else(|| usage()),
                        &out_disks,
                        None,
                    )?;
                    println!("{}", serde_json::to_string_pretty(&rep)?);
                }
                _ => usage(),
            }
            Ok(())
        }
        "crypto" => {
            if args.len() < 3 {
                usage();
            }
            let sub = args[1].as_str();
            let mut passphrase: Option<String> = None;
            let mut key_file: Option<PathBuf> = None;
            let mut new_passphrase: Option<String> = None;
            let mut new_key_file: Option<PathBuf> = None;
            let mut disks = Vec::new();
            let mut i = 2;
            while i < args.len() {
                match args[i].as_str() {
                    "--passphrase" => {
                        i += 1;
                        passphrase = Some(args.get(i).cloned().unwrap_or_else(|| usage()));
                    }
                    "--key-file" => {
                        i += 1;
                        key_file = Some(PathBuf::from(args.get(i).unwrap_or_else(|| usage())));
                    }
                    "--new-passphrase" => {
                        i += 1;
                        new_passphrase = Some(args.get(i).cloned().unwrap_or_else(|| usage()));
                    }
                    "--new-key-file" => {
                        i += 1;
                        new_key_file = Some(PathBuf::from(args.get(i).unwrap_or_else(|| usage())));
                    }
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            if disks.is_empty() {
                usage();
            }
            let key = resolve_key_material(passphrase.as_deref(), key_file.as_deref())?;
            match sub {
                "status" => {
                    let mut opts = Obr2OpenOptions::read_only();
                    opts.encryption_key = key;
                    let pool = Obr2Pool::open(&disks, opts)?;
                    println!("{}", serde_json::to_string_pretty(&pool.encryption_status())?);
                }
                "rotate-key" => {
                    let new_key = if let Some(ref kf) = new_key_file {
                        KeyMaterial::from_key_file(kf)?
                    } else if let Some(ref np) = new_passphrase {
                        KeyMaterial::Passphrase(np.clone())
                    } else {
                        usage();
                    };
                    let mut opts = Obr2OpenOptions::durable();
                    opts.encryption_key = key;
                    let mut pool = Obr2Pool::open(&disks, opts)?;
                    let status = pool.rotate_encryption_key(&new_key, None)?;
                    println!("{}", serde_json::to_string_pretty(&status)?);
                }
                _ => usage(),
            }
            Ok(())
        }
        "send" => {
            let mut snap: Option<String> = None;
            let mut base: Option<String> = None;
            let mut out_file: Option<PathBuf> = None;
            let mut passphrase: Option<String> = None;
            let mut key_file: Option<PathBuf> = None;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--snapshot" => {
                        i += 1;
                        snap = Some(args.get(i).cloned().unwrap_or_else(|| usage()));
                    }
                    "--base" => {
                        i += 1;
                        base = Some(args.get(i).cloned().unwrap_or_else(|| usage()));
                    }
                    "--out" => {
                        i += 1;
                        out_file = Some(PathBuf::from(args.get(i).unwrap_or_else(|| usage())));
                    }
                    "--passphrase" => {
                        i += 1;
                        passphrase = Some(args.get(i).cloned().unwrap_or_else(|| usage()));
                    }
                    "--key-file" => {
                        i += 1;
                        key_file = Some(PathBuf::from(args.get(i).unwrap_or_else(|| usage())));
                    }
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            let snap_name = snap.unwrap_or_else(|| usage());
            if disks.is_empty() {
                usage();
            }
            let mut opts = Obr2OpenOptions::read_only();
            opts.encryption_key =
                resolve_key_material(passphrase.as_deref(), key_file.as_deref())?;
            let pool = Obr2Pool::open(&disks, opts)?;
            if let Some(out_p) = out_file {
                let f = std::fs::File::create(&out_p)?;
                let rep = pool.send_snapshot(&snap_name, base.as_deref(), f)?;
                println!("{}", serde_json::to_string_pretty(&rep)?);
            } else {
                let stdout = std::io::stdout();
                let _rep = pool.send_snapshot(&snap_name, base.as_deref(), stdout.lock())?;
            }
            Ok(())
        }
        "receive" => {
            let mut in_file: Option<PathBuf> = None;
            let mut passphrase: Option<String> = None;
            let mut key_file: Option<PathBuf> = None;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--in" => {
                        i += 1;
                        in_file = Some(PathBuf::from(args.get(i).unwrap_or_else(|| usage())));
                    }
                    "--passphrase" => {
                        i += 1;
                        passphrase = Some(args.get(i).cloned().unwrap_or_else(|| usage()));
                    }
                    "--key-file" => {
                        i += 1;
                        key_file = Some(PathBuf::from(args.get(i).unwrap_or_else(|| usage())));
                    }
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            if disks.is_empty() {
                usage();
            }
            let mut opts = Obr2OpenOptions::durable();
            opts.encryption_key =
                resolve_key_material(passphrase.as_deref(), key_file.as_deref())?;
            let mut pool = Obr2Pool::open(&disks, opts)?;
            let rep = if let Some(in_p) = in_file {
                let f = std::fs::File::open(&in_p)?;
                pool.receive_snapshot(f)?
            } else {
                let stdin = std::io::stdin();
                pool.receive_snapshot(stdin.lock())?
            };
            println!("{}", serde_json::to_string_pretty(&rep)?);
            Ok(())
        }
        "tier" => {
            if args.len() < 3 {
                usage();
            }
            let sub = args[1].as_str();
            let mut uuid: Option<String> = None;
            let mut tier: Option<DiskTier> = None;
            let mut stripe_ids: Vec<u64> = Vec::new();
            let mut disks = Vec::new();
            let mut i = 2;
            while i < args.len() {
                match args[i].as_str() {
                    "--uuid" => {
                        i += 1;
                        uuid = Some(args.get(i).cloned().unwrap_or_else(|| usage()));
                    }
                    "--tier" => {
                        i += 1;
                        tier = Some(
                            args.get(i)
                                .and_then(|s| DiskTier::parse(s))
                                .unwrap_or_else(|| usage()),
                        );
                    }
                    "--stripes" => {
                        i += 1;
                        for part in args.get(i).unwrap_or_else(|| usage()).split(',') {
                            if !part.trim().is_empty() {
                                stripe_ids.push(part.trim().parse().unwrap_or_else(|_| usage()));
                            }
                        }
                    }
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            if disks.is_empty() {
                usage();
            }
            match sub {
                "status" => {
                    let pool = Obr2Pool::open(&disks, Obr2OpenOptions::read_only())?;
                    println!("{}", serde_json::to_string_pretty(&pool.tier_stats())?);
                }
                "set" => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                    pool.set_disk_tier(
                        uuid.as_deref().unwrap_or_else(|| usage()),
                        tier.unwrap_or_else(|| usage()),
                    )?;
                    println!("{}", serde_json::to_string_pretty(&pool.tier_stats())?);
                }
                "promote" => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                    let rep = pool.promote_stripes_to_fast_tier(&stripe_ids)?;
                    println!("{}", serde_json::to_string_pretty(&rep)?);
                }
                "evict" => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                    let rep = pool.evict_stripes_to_capacity_tier(&stripe_ids)?;
                    println!("{}", serde_json::to_string_pretty(&rep)?);
                }
                _ => usage(),
            }
            Ok(())
        }
        "compression" => {
            if args.len() < 3 {
                usage();
            }
            let sub = args[1].as_str();
            let mut codec: Option<CompressionCodec> = None;
            let mut disks = Vec::new();
            let mut i = 2;
            while i < args.len() {
                if args[i] == "--codec" {
                    i += 1;
                    codec = Some(
                        args.get(i)
                            .and_then(|s| CompressionCodec::parse(s))
                            .unwrap_or_else(|| usage()),
                    );
                } else {
                    disks.push(PathBuf::from(&args[i]));
                }
                i += 1;
            }
            if disks.is_empty() {
                usage();
            }
            match sub {
                "status" => {
                    let pool = Obr2Pool::open(&disks, Obr2OpenOptions::read_only())?;
                    println!("{}", serde_json::to_string_pretty(&pool.data_services_status())?);
                }
                "set" => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                    pool.set_compression(codec.unwrap_or_else(|| usage()))?;
                    println!("{}", serde_json::to_string_pretty(&pool.data_services_status())?);
                }
                _ => usage(),
            }
            Ok(())
        }
        "dedup" => {
            if args.len() < 3 {
                usage();
            }
            let sub = args[1].as_str();
            let disks: Vec<PathBuf> = args[2..].iter().map(PathBuf::from).collect();
            if disks.is_empty() {
                usage();
            }
            match sub {
                "status" => {
                    let pool = Obr2Pool::open(&disks, Obr2OpenOptions::read_only())?;
                    println!("{}", serde_json::to_string_pretty(&pool.data_services_status())?);
                }
                "enable" => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                    pool.set_dedup(true)?;
                    println!("{}", serde_json::to_string_pretty(&pool.data_services_status())?);
                }
                "disable" => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                    pool.set_dedup(false)?;
                    println!("{}", serde_json::to_string_pretty(&pool.data_services_status())?);
                }
                "sweep" => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                    let rep = pool.dedup_sweep()?;
                    println!("{}", serde_json::to_string_pretty(&rep)?);
                }
                _ => usage(),
            }
            Ok(())
        }
        "defrag" => {
            let mut recompress = false;
            let mut coalesce_wide = false;
            let mut disks = Vec::new();
            for a in &args[1..] {
                match a.as_str() {
                    "--recompress" => recompress = true,
                    "--coalesce-wide" => coalesce_wide = true,
                    p => disks.push(PathBuf::from(p)),
                }
            }
            if disks.is_empty() { usage(); }
            let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
            let rep = pool.defragment_pool(recompress, coalesce_wide)?;
            println!("{}", serde_json::to_string_pretty(&rep)?);
            Ok(())
        }
        "usage" => {
            let disks: Vec<PathBuf> = args[1..].iter().map(PathBuf::from).collect();
            if disks.is_empty() { usage(); }
            let pool = Obr2Pool::open(&disks, Obr2OpenOptions::read_only())?;
            println!("{}", serde_json::to_string_pretty(&pool.space_usage_report())?);
            Ok(())
        }
        "reflink" => {
            let mut src_ds: Option<String> = None;
            let mut dst_ds: Option<String> = None;
            let mut src_blk: Option<u64> = None;
            let mut dst_blk: Option<u64> = None;
            let mut blocks: Option<u64> = None;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--src-dataset" => { i += 1; src_ds = Some(args.get(i).cloned().unwrap_or_else(|| usage())); }
                    "--dst-dataset" => { i += 1; dst_ds = Some(args.get(i).cloned().unwrap_or_else(|| usage())); }
                    "--src-block" => { i += 1; src_blk = Some(args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage())); }
                    "--dst-block" => { i += 1; dst_blk = Some(args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage())); }
                    "--blocks" => { i += 1; blocks = Some(args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage())); }
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            if disks.is_empty() { usage(); }
            let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
            let rep = pool.reflink_copy_range(
                src_ds.as_deref(),
                src_blk.unwrap_or_else(|| usage()),
                dst_ds.as_deref(),
                dst_blk.unwrap_or_else(|| usage()),
                blocks.unwrap_or_else(|| usage()),
            )?;
            println!("{}", serde_json::to_string_pretty(&rep)?);
            Ok(())
        }
        "perf" => {
            if args.len() < 3 {
                usage();
            }
            let sub = args[1].as_str();
            let mut blocks = 32usize;
            let mut qd: Option<u16> = None;
            let mut coalesce: Option<u16> = None;
            let mut threads: Option<u16> = None;
            let mut disks = Vec::new();
            let mut i = 2;
            while i < args.len() {
                match args[i].as_str() {
                    "--blocks" => {
                        i += 1;
                        blocks = args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage());
                    }
                    "--queue-depth" => {
                        i += 1;
                        qd = Some(args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage()));
                    }
                    "--coalesce" => {
                        i += 1;
                        coalesce = Some(args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage()));
                    }
                    "--threads" => {
                        i += 1;
                        threads = Some(args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage()));
                    }
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            if disks.is_empty() {
                usage();
            }
            match sub {
                "stats" => {
                    let pool = Obr2Pool::open(&disks, Obr2OpenOptions::read_only())?;
                    println!("{}", serde_json::to_string_pretty(&pool.telemetry_snapshot())?);
                }
                "bench" => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::non_durable())?;
                    let rep = run_mixed_workload_benchmark(&mut pool, blocks)?;
                    println!("{}", serde_json::to_string_pretty(&rep)?);
                }
                "tune" => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                    let mut cfg = pool.telemetry_snapshot().scheduler;
                    if let Some(v) = qd {
                        cfg.queue_depth = v;
                    }
                    if let Some(v) = coalesce {
                        cfg.coalesce_window_blocks = v;
                    }
                    if let Some(v) = threads {
                        cfg.parallel_parity_threads = v;
                    }
                    pool.set_io_scheduler(cfg)?;
                    println!("{}", serde_json::to_string_pretty(&pool.telemetry_snapshot())?);
                }
                _ => usage(),
            }
            Ok(())
        }
        "lun" => {
            if args.len() < 3 {
                usage();
            }
            let sub = args[1].as_str();
            let mut name: Option<String> = None;
            let mut offset = 0u64;
            let mut length = 0u64;
            let mut intent = LunIntent::General;
            let mut bs: Option<u32> = None;
            let mut read_only = false;
            let mut disks = Vec::new();
            let mut i = 2;
            while i < args.len() {
                match args[i].as_str() {
                    "--name" => {
                        i += 1;
                        name = Some(args.get(i).cloned().unwrap_or_else(|| usage()));
                    }
                    "--offset" => {
                        i += 1;
                        offset = parse_human_bytes(args.get(i).unwrap_or_else(|| usage()))?;
                    }
                    "--length" => {
                        i += 1;
                        length = parse_human_bytes(args.get(i).unwrap_or_else(|| usage()))?;
                    }
                    "--intent" => {
                        i += 1;
                        intent = args
                            .get(i)
                            .and_then(|s| LunIntent::parse(s))
                            .unwrap_or_else(|| usage());
                    }
                    "--block-size" => {
                        i += 1;
                        bs = Some(
                            args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage()),
                        );
                    }
                    "--read-only" => read_only = true,
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            if disks.is_empty() {
                usage();
            }
            match sub {
                "list" => {
                    let pool = Obr2Pool::open(&disks, Obr2OpenOptions::read_only())?;
                    println!("{}", serde_json::to_string_pretty(&pool.list_luns())?);
                }
                "add" => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                    let hint = Obr2LunHint {
                        name: name.unwrap_or_else(|| usage()),
                        offset_bytes: offset,
                        length_bytes: length,
                        intent,
                        preferred_block_size: bs.unwrap_or_else(|| intent.default_preferred_block_size()),
                        read_only,
                    };
                    pool.define_lun(hint)?;
                    println!("{}", serde_json::to_string_pretty(&pool.list_luns())?);
                }
                "remove" => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                    let removed = pool.remove_lun(name.as_deref().unwrap_or_else(|| usage()))?;
                    println!("{}", serde_json::to_string_pretty(&serde_json::json!({ "removed": removed }))?);
                }
                _ => usage(),
            }
            Ok(())
        }
        "freeze" => {
            let disks: Vec<PathBuf> = args[1..].iter().map(PathBuf::from).collect();
            if disks.is_empty() {
                usage();
            }
            let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
            pool.freeze()?;
            println!("{}", serde_json::to_string_pretty(&pool.health_status())?);
            Ok(())
        }
        "thaw" => {
            let disks: Vec<PathBuf> = args[1..].iter().map(PathBuf::from).collect();
            if disks.is_empty() {
                usage();
            }
            let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
            pool.thaw()?;
            println!("{}", serde_json::to_string_pretty(&pool.health_status())?);
            Ok(())
        }
        "verify-reads" => {
            let mut enabled: Option<bool> = None;
            let mut disks = Vec::new();
            for a in &args[1..] {
                match a.as_str() {
                    "--enable" => enabled = Some(true),
                    "--disable" => enabled = Some(false),
                    p => disks.push(PathBuf::from(p)),
                }
            }
            let flag = enabled.unwrap_or_else(|| usage());
            if disks.is_empty() {
                usage();
            }
            let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
            pool.set_verify_reads(flag)?;
            println!("{}", serde_json::to_string_pretty(&pool.health_status())?);
            Ok(())
        }
        "membership" => {
            if args.len() < 3 {
                usage();
            }
            let sub = args[1].as_str();
            let mut map_file: Option<PathBuf> = None;
            let mut disks = Vec::new();
            let mut i = 2;
            while i < args.len() {
                if args[i] == "--map" {
                    i += 1;
                    map_file = Some(PathBuf::from(args.get(i).unwrap_or_else(|| usage())));
                } else {
                    disks.push(PathBuf::from(&args[i]));
                }
                i += 1;
            }
            if disks.is_empty() {
                usage();
            }
            match sub {
                "export" => {
                    let pool = Obr2Pool::open(&disks, Obr2OpenOptions::read_only())?;
                    println!("{}", serde_json::to_string_pretty(&pool.export_membership_map())?);
                }
                "verify" => {
                    let mf = map_file.unwrap_or_else(|| usage());
                    let raw = std::fs::read_to_string(&mf)?;
                    let map: MembershipMap = serde_json::from_str(&raw)?;
                    let rep = verify_membership_map(&disks, &map)?;
                    println!("{}", serde_json::to_string_pretty(&rep)?);
                }
                _ => usage(),
            }
            Ok(())
        }
        "migrate-obr1" => {
            let mut targets: Vec<PathBuf> = Vec::new();
            let mut profile: Option<Obr2Profile> = None;
            let mut redundancy: Option<usize> = None;
            let mut verify = true;
            let mut sources = Vec::new();
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--target-disk" => {
                        i += 1;
                        targets.push(PathBuf::from(args.get(i).unwrap_or_else(|| usage())));
                    }
                    "--profile" => {
                        i += 1;
                        profile = args.get(i).and_then(|s| Obr2Profile::parse(s));
                    }
                    "--redundancy" => {
                        i += 1;
                        redundancy = Some(
                            args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage()),
                        );
                    }
                    "--no-verify" => verify = false,
                    p => sources.push(PathBuf::from(p)),
                }
                i += 1;
            }
            if targets.len() < 2 || sources.is_empty() {
                usage();
            }
            let rep = migrate_obr1_to_obr2(&sources, &targets, redundancy, profile, verify, true)?;
            println!("{}", serde_json::to_string_pretty(&rep)?);
            Ok(())
        }
        "migrate-block-size" => {
            let mut new_bs: Option<u32> = None;
            let mut targets: Vec<PathBuf> = Vec::new();
            let mut redundancy: Option<usize> = None;
            let mut sources = Vec::new();
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--block-size" => {
                        i += 1;
                        new_bs = Some(
                            args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage()),
                        );
                    }
                    "--target-disk" => {
                        i += 1;
                        targets.push(PathBuf::from(args.get(i).unwrap_or_else(|| usage())));
                    }
                    "--redundancy" => {
                        i += 1;
                        redundancy = Some(
                            args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage()),
                        );
                    }
                    p => sources.push(PathBuf::from(p)),
                }
                i += 1;
            }
            let bs = new_bs.unwrap_or_else(|| usage());
            if targets.len() < 2 || sources.is_empty() {
                usage();
            }
            let pool = Obr2Pool::open(&sources, Obr2OpenOptions::read_only())?;
            let rep = pool.migrate_block_size(&targets, bs, redundancy)?;
            println!("{}", serde_json::to_string_pretty(&rep)?);
            Ok(())
        }
        "shrink-plan" => {
            let mut target_disks: Vec<PathBuf> = Vec::new();
            let mut target_uuids: Vec<String> = Vec::new();
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--disk" => {
                        i += 1;
                        target_disks.push(PathBuf::from(args.get(i).unwrap_or_else(|| usage())));
                    }
                    "--uuid" => {
                        i += 1;
                        target_uuids.push(args.get(i).cloned().unwrap_or_else(|| usage()));
                    }
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            if target_disks.is_empty() == target_uuids.is_empty() {
                usage();
            }
            for td in &target_disks {
                let td_canon = std::fs::canonicalize(td).ok();
                let already = disks.iter().any(|d| {
                    td_canon
                        .as_ref()
                        .and_then(|tc| std::fs::canonicalize(d).ok().map(|dc| &dc == tc))
                        .unwrap_or(false)
                });
                if !already {
                    disks.push(td.clone());
                }
            }
            if disks.is_empty() {
                usage();
            }
            match detect_disk_format(&disks[0])? {
                PoolFormat::Obr1 => {
                    return Err(openbeyondraid::ObrError::InvalidArgument(
                        "Array shrink planning (`shrink-plan`) is supported on OBR2 pools only".into(),
                    ));
                }
                PoolFormat::Obr2 => {
                    let pool = Obr2Pool::open(&disks, Obr2OpenOptions::read_only())?;
                    let plan = if !target_disks.is_empty() {
                        pool.shrink_plan(&target_disks)?
                    } else {
                        let refs: Vec<&str> = target_uuids.iter().map(String::as_str).collect();
                        pool.shrink_plan_by_uuids(&refs)?
                    };
                    println!("{}", serde_json::to_string_pretty(&plan)?);
                }
            }
            Ok(())
        }
        "shrink" => {
            let mut target_disks: Vec<PathBuf> = Vec::new();
            let mut target_uuids: Vec<String> = Vec::new();
            let mut allow_degraded_write = false;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--disk" => {
                        i += 1;
                        target_disks.push(PathBuf::from(args.get(i).unwrap_or_else(|| usage())));
                    }
                    "--uuid" => {
                        i += 1;
                        target_uuids.push(args.get(i).cloned().unwrap_or_else(|| usage()));
                    }
                    "--allow-degraded-write" => allow_degraded_write = true,
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            if target_disks.is_empty() == target_uuids.is_empty() {
                usage();
            }
            for td in &target_disks {
                let td_canon = std::fs::canonicalize(td).ok();
                let already = disks.iter().any(|d| {
                    td_canon
                        .as_ref()
                        .and_then(|tc| std::fs::canonicalize(d).ok().map(|dc| &dc == tc))
                        .unwrap_or(false)
                });
                if !already {
                    disks.push(td.clone());
                }
            }
            if disks.is_empty() {
                usage();
            }
            match detect_disk_format(&disks[0])? {
                PoolFormat::Obr1 => {
                    return Err(openbeyondraid::ObrError::InvalidArgument(
                        "Live array shrink (`shrink`) is supported on OBR2 pools only".into(),
                    ));
                }
                PoolFormat::Obr2 => {
                    let mut opts = Obr2OpenOptions::durable();
                    opts.allow_degraded_write = allow_degraded_write;
                    let mut pool = Obr2Pool::open(&disks, opts)?;
                    let report = if !target_disks.is_empty() {
                        pool.shrink_disks(&target_disks)?
                    } else {
                        let refs: Vec<&str> = target_uuids.iter().map(String::as_str).collect();
                        pool.shrink_disks_by_uuid(&refs)?
                    };
                    println!("{}", serde_json::to_string_pretty(&report)?);
                }
            }
            Ok(())
        }
        "shrink-virtual" => {
            let mut new_vsize: Option<u64> = None;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                if args[i] == "--virtual-size" {
                    i += 1;
                    new_vsize = Some(parse_human_bytes(
                        args.get(i).unwrap_or_else(|| usage()),
                    )?);
                } else {
                    disks.push(PathBuf::from(&args[i]));
                }
                i += 1;
            }
            let target_sz = new_vsize.unwrap_or_else(|| usage());
            if disks.is_empty() {
                usage();
            }
            match detect_disk_format(&disks[0])? {
                PoolFormat::Obr1 => {
                    return Err(openbeyondraid::ObrError::InvalidArgument(
                        "Virtual LUN shrink (`shrink-virtual`) is supported on OBR2 pools only".into(),
                    ));
                }
                PoolFormat::Obr2 => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                    let report = pool.shrink_virtual_size(target_sz)?;
                    println!("{}", serde_json::to_string_pretty(&report)?);
                }
            }
            Ok(())
        }
        "inspect" => {
            let mut verbose = false;
            let mut ro_force = false;
            let mut disks = Vec::new();
            for a in &args[1..] {
                if a == "--verbose" || a == "-v" {
                    verbose = true;
                } else if a == "--read-only-force" {
                    ro_force = true;
                } else {
                    disks.push(PathBuf::from(a));
                }
            }
            if disks.is_empty() {
                usage();
            }
            match detect_disk_format(&disks[0])? {
                PoolFormat::Obr1 => {
                    let summary = Obr1Pool::open(&disks, Obr1OpenOptions::read_only())?.summary();
                    println!("{}", serde_json::to_string_pretty(&summary)?);
                }
                PoolFormat::Obr2 => {
                    let opts = if ro_force {
                        Obr2OpenOptions::read_only_unlocked()
                    } else {
                        Obr2OpenOptions::read_only()
                    };
                    let pool = Obr2Pool::open(&disks, opts)?;
                    if verbose {
                        let out = serde_json::json!({
                            "summary": pool.summary(),
                            "layout": pool.layout_info(),
                            "health": pool.health_status(),
                        });
                        println!("{}", serde_json::to_string_pretty(&out)?);
                    } else {
                        println!("{}", serde_json::to_string_pretty(&pool.summary())?);
                    }
                }
            }
            Ok(())
        }
        "add-disk" => {
            let mut new_disk: Option<PathBuf> = None;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                if args[i] == "--new-disk" {
                    i += 1;
                    new_disk = Some(PathBuf::from(args.get(i).unwrap_or_else(|| usage())));
                } else {
                    disks.push(PathBuf::from(&args[i]));
                }
                i += 1;
            }
            let new_disk = new_disk.unwrap_or_else(|| usage());
            if disks.is_empty() {
                usage();
            }
            let (disk_uuid, summary) = match detect_disk_format(&disks[0])? {
                PoolFormat::Obr1 => {
                    let mut pool = Obr1Pool::open(&disks, Obr1OpenOptions::durable())?;
                    let uuid = pool.add_disk(&new_disk)?;
                    (uuid, pool.summary())
                }
                PoolFormat::Obr2 => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                    let uuid = pool.add_disk(&new_disk)?;
                    (uuid, pool.summary())
                }
            };
            let out = serde_json::json!({
                "added_disk_uuid": disk_uuid,
                "summary": summary,
            });
            println!("{}", serde_json::to_string_pretty(&out)?);
            Ok(())
        }
        "rebuild" => {
            let mut allow_degraded_write = false;
            let mut disks = Vec::new();
            for a in &args[1..] {
                if a == "--allow-degraded-write" {
                    allow_degraded_write = true;
                } else {
                    disks.push(PathBuf::from(a));
                }
            }
            if disks.is_empty() {
                usage();
            }
            let report = match detect_disk_format(&disks[0])? {
                PoolFormat::Obr1 => {
                    let mut opts = Obr1OpenOptions::durable();
                    opts.allow_degraded_write = allow_degraded_write;
                    Obr1Pool::open(&disks, opts)?.rebuild_degraded()?
                }
                PoolFormat::Obr2 => {
                    let mut opts = Obr2OpenOptions::durable();
                    opts.allow_degraded_write = allow_degraded_write;
                    Obr2Pool::open(&disks, opts)?.rebuild_degraded()?
                }
            };
            println!("{}", serde_json::to_string_pretty(&report)?);
            Ok(())
        }
        "rebalance" => {
            let mut overloaded_pct: Option<u32> = None;
            let mut max_stripes: Option<usize> = None;
            let mut max_bw: Option<u64> = None;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--overloaded-pct" => { i += 1; overloaded_pct = Some(args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage())); }
                    "--max-stripes" => { i += 1; max_stripes = Some(args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage())); }
                    "--max-bandwidth-mbps" => { i += 1; max_bw = Some(args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage())); }
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            if disks.is_empty() {
                usage();
            }
            match detect_disk_format(&disks[0])? {
                PoolFormat::Obr1 => {
                    let report = Obr1Pool::open(&disks, Obr1OpenOptions::durable())?.rebalance()?;
                    println!("{}", serde_json::to_string_pretty(&report)?);
                }
                PoolFormat::Obr2 => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                    if overloaded_pct.is_some() || max_stripes.is_some() || max_bw.is_some() {
                        let report = pool.rebalance_filtered(overloaded_pct, max_stripes, None, max_bw)?;
                        println!("{}", serde_json::to_string_pretty(&report)?);
                    } else {
                        let report = pool.rebalance()?;
                        println!("{}", serde_json::to_string_pretty(&report)?);
                    }
                }
            }
            Ok(())
        }
        "evacuate" => {
            let mut target_disk: Option<PathBuf> = None;
            let mut target_uuid: Option<String> = None;
            let mut allow_degraded_write = false;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--disk" => {
                        i += 1;
                        target_disk = Some(PathBuf::from(args.get(i).unwrap_or_else(|| usage())));
                    }
                    "--uuid" => {
                        i += 1;
                        target_uuid = Some(args.get(i).cloned().unwrap_or_else(|| usage()));
                    }
                    "--allow-degraded-write" => allow_degraded_write = true,
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            if target_disk.is_none() == target_uuid.is_none() {
                usage();
            }
            if let Some(ref td) = target_disk {
                let td_canon = std::fs::canonicalize(td).ok();
                let already = disks.iter().any(|d| {
                    td_canon
                        .as_ref()
                        .and_then(|tc| std::fs::canonicalize(d).ok().map(|dc| &dc == tc))
                        .unwrap_or(false)
                });
                if !already {
                    disks.push(td.clone());
                }
            }
            if disks.is_empty() {
                usage();
            }
            match detect_disk_format(&disks[0])? {
                PoolFormat::Obr1 => {
                    return Err(openbeyondraid::ObrError::InvalidArgument(
                        "Graceful CoW disk evacuation (`evacuate`) is supported on OBR2 pools only".into(),
                    ));
                }
                PoolFormat::Obr2 => {
                    let mut opts = Obr2OpenOptions::durable();
                    opts.allow_degraded_write = allow_degraded_write;
                    let mut pool = Obr2Pool::open(&disks, opts)?;
                    let report = if let Some(ref td) = target_disk {
                        pool.evacuate_disk(td)?
                    } else {
                        pool.evacuate_disk_by_uuid(target_uuid.as_deref().unwrap())?
                    };
                    println!("{}", serde_json::to_string_pretty(&report)?);
                }
            }
            Ok(())
        }
        "scrub" => {
            let mut repair = false;
            let mut allow_degraded_write = false;
            let mut start_stripe: Option<u64> = None;
            let mut max_stripes: Option<usize> = None;
            let mut max_bw: Option<u64> = None;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--repair" => repair = true,
                    "--allow-degraded-write" => allow_degraded_write = true,
                    "--start-stripe" => {
                        i += 1;
                        start_stripe = Some(
                            args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage()),
                        );
                    }
                    "--max-stripes" => {
                        i += 1;
                        max_stripes = Some(
                            args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage()),
                        );
                    }
                    "--max-bandwidth-mbps" => {
                        i += 1;
                        max_bw = Some(
                            args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage()),
                        );
                    }
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            if disks.is_empty() {
                usage();
            }
            match detect_disk_format(&disks[0])? {
                PoolFormat::Obr1 => {
                    let mut opts = if repair {
                        Obr1OpenOptions::durable()
                    } else {
                        Obr1OpenOptions::read_only()
                    };
                    opts.allow_degraded_write = allow_degraded_write;
                    let report = Obr1Pool::open(&disks, opts)?.scrub(repair)?;
                    println!("{}", serde_json::to_string_pretty(&report)?);
                }
                PoolFormat::Obr2 => {
                    let mut opts = if repair {
                        Obr2OpenOptions::durable()
                    } else {
                        Obr2OpenOptions::read_only()
                    };
                    opts.allow_degraded_write = allow_degraded_write;
                    let report = Obr2Pool::open(&disks, opts)?.scrub_detailed(
                        repair,
                        start_stripe,
                        max_stripes,
                        max_bw,
                        None,
                    )?;
                    println!("{}", serde_json::to_string_pretty(&report)?);
                }
            }
            Ok(())
        }
        "relayout" => {
            let mut redundancy = None;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                if args[i] == "--redundancy" {
                    i += 1;
                    redundancy = args.get(i).and_then(|s| s.parse().ok());
                } else {
                    disks.push(PathBuf::from(&args[i]));
                }
                i += 1;
            }
            let target = redundancy.unwrap_or_else(|| usage());
            if disks.is_empty() {
                usage();
            }
            let report = match detect_disk_format(&disks[0])? {
                PoolFormat::Obr1 => Obr1Pool::open(&disks, Obr1OpenOptions::durable())?
                    .relayout_redundancy(target)?,
                PoolFormat::Obr2 => Obr2Pool::open(&disks, Obr2OpenOptions::durable())?
                    .relayout_redundancy(target)?,
            };
            println!("{}", serde_json::to_string_pretty(&report)?);
            Ok(())
        }
        "serve-nbd" => {
            let mut addr = "127.0.0.1:10810".to_string();
            let mut export = "obr".to_string();
            let mut read_only = false;
            let mut allow_remote = false;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--addr" => {
                        i += 1;
                        addr = args.get(i).cloned().unwrap_or_else(|| usage());
                    }
                    "--export" => {
                        i += 1;
                        export = args.get(i).cloned().unwrap_or_else(|| usage());
                    }
                    "--read-only" => read_only = true,
                    "--allow-remote" => allow_remote = true,
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            if disks.is_empty() {
                usage();
            }
            let parsed_addr: std::net::SocketAddr = addr.parse().map_err(|e| {
                openbeyondraid::ObrError::InvalidArgument(format!("Invalid --addr '{addr}': {e}"))
            })?;
            if !parsed_addr.ip().to_canonical().is_loopback() && !allow_remote {
                return Err(openbeyondraid::ObrError::PolicyBlocked(format!(
                    "Refusing unauthenticated non-loopback NBD bind '{addr}' (pass --allow-remote to override)"
                )));
            }
            match detect_disk_format(&disks[0])? {
                PoolFormat::Obr1 => {
                    let opts = if read_only { Obr1OpenOptions::read_only() } else { Obr1OpenOptions::durable() };
                    let pool = Arc::new(Mutex::new(Obr1Pool::open(&disks, opts)?));
                    println!("Serving OBR1 pool on nbd://{addr}/{export} (read_only={read_only})");
                    NbdServer::new(pool, export, read_only).serve_tcp(&addr)?;
                }
                PoolFormat::Obr2 => {
                    let opts = if read_only { Obr2OpenOptions::read_only() } else { Obr2OpenOptions::durable() };
                    let pool = Arc::new(Mutex::new(Obr2Pool::open(&disks, opts)?));
                    println!("Serving OBR2 pool on nbd://{addr}/{export} (read_only={read_only})");
                    NbdServer::new(pool, export, read_only).serve_tcp(&addr)?;
                }
            }
            Ok(())
        }
        "serve-iscsi" => {
            let mut addr = "127.0.0.1:3260".to_string();
            let mut iqn = "iqn.2026-01.org.opendrobo:obr2".to_string();
            let mut dataset_opt: Option<String> = None;
            let mut read_only = false;
            let mut allow_remote = false;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--addr" => {
                        i += 1;
                        addr = args.get(i).cloned().unwrap_or_else(|| usage());
                    }
                    "--iqn" => {
                        i += 1;
                        iqn = args.get(i).cloned().unwrap_or_else(|| usage());
                    }
                    "--dataset" => {
                        i += 1;
                        dataset_opt = Some(args.get(i).cloned().unwrap_or_else(|| usage()));
                    }
                    "--read-only" => read_only = true,
                    "--allow-remote" => allow_remote = true,
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            if disks.is_empty() {
                usage();
            }
            let parsed_addr: std::net::SocketAddr = addr.parse().map_err(|e| {
                openbeyondraid::ObrError::InvalidArgument(format!("Invalid --addr '{addr}': {e}"))
            })?;
            if !parsed_addr.ip().to_canonical().is_loopback() && !allow_remote {
                return Err(openbeyondraid::ObrError::PolicyBlocked(format!(
                    "Refusing unauthenticated non-loopback iSCSI bind '{addr}' (pass --allow-remote to override)"
                )));
            }
            match detect_disk_format(&disks[0])? {
                PoolFormat::Obr1 => {
                    let opts = if read_only { Obr1OpenOptions::read_only() } else { Obr1OpenOptions::durable() };
                    let pool = Arc::new(Mutex::new(Obr1Pool::open(&disks, opts)?));
                    println!("Serving OBR1 pool over RFC 3720 iSCSI on {addr} ({iqn}, read_only={read_only})");
                    IscsiTargetServer::new(pool, iqn, addr.clone(), read_only).serve_tcp(&addr)?;
                }
                PoolFormat::Obr2 => {
                    let opts = if read_only { Obr2OpenOptions::read_only() } else { Obr2OpenOptions::durable() };
                    let pool = Arc::new(Mutex::new(Obr2Pool::open(&disks, opts)?));
                    if let Some(ds_name) = dataset_opt {
                        let ds_pool = Arc::new(Mutex::new(DatasetBlockPool::new(pool, &ds_name)?));
                        println!("Serving OBR2 dataset '{ds_name}' over RFC 3720 iSCSI on {addr} ({iqn})");
                        IscsiTargetServer::new(ds_pool, iqn, addr.clone(), read_only).serve_tcp(&addr)?;
                    } else {
                        println!("Serving OBR2 pool over RFC 3720 iSCSI on {addr} ({iqn}, read_only={read_only})");
                        IscsiTargetServer::new(pool, iqn, addr.clone(), read_only).serve_tcp(&addr)?;
                    }
                }
            }
            Ok(())
        }
        "dataset" => {
            if args.len() < 3 {
                usage();
            }
            let sub = args[1].as_str();
            let mut name: Option<String> = None;
            let mut source: Option<String> = None;
            let mut snap: Option<String> = None;
            let mut base: Option<String> = None;
            let mut out_file: Option<PathBuf> = None;
            let mut in_file: Option<PathBuf> = None;
            let mut vsize: Option<u64> = None;
            let mut redundancy: Option<usize> = None;
            let mut compression: Option<CompressionCodec> = None;
            let mut checksum: Option<ChecksumAlgo> = None;
            let mut quota: Option<u64> = None;
            let mut refquota: Option<u64> = None;
            let mut reservation: u64 = 0;
            let mut vdev: Option<String> = None;
            let mut priority = IoPriority::Normal;
            let mut disks = Vec::new();
            let mut i = 2;
            while i < args.len() {
                match args[i].as_str() {
                    "--name" => { i += 1; name = Some(args.get(i).cloned().unwrap_or_else(|| usage())); }
                    "--source" => { i += 1; source = Some(args.get(i).cloned().unwrap_or_else(|| usage())); }
                    "--snap" => { i += 1; snap = Some(args.get(i).cloned().unwrap_or_else(|| usage())); }
                    "--base" => { i += 1; base = Some(args.get(i).cloned().unwrap_or_else(|| usage())); }
                    "--out" => { i += 1; out_file = Some(PathBuf::from(args.get(i).unwrap_or_else(|| usage()))); }
                    "--in" => { i += 1; in_file = Some(PathBuf::from(args.get(i).unwrap_or_else(|| usage()))); }
                    "--virtual-size" => { i += 1; vsize = Some(parse_human_bytes(args.get(i).unwrap_or_else(|| usage()))?); }
                    "--redundancy" => { i += 1; redundancy = Some(args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage())); }
                    "--compression" => { i += 1; compression = Some(args.get(i).and_then(|s| CompressionCodec::parse(s)).unwrap_or_else(|| usage())); }
                    "--checksum" => { i += 1; checksum = Some(args.get(i).and_then(|s| ChecksumAlgo::parse(s)).unwrap_or_else(|| usage())); }
                    "--quota" => { i += 1; quota = Some(parse_human_bytes(args.get(i).unwrap_or_else(|| usage()))?); }
                    "--refquota" => { i += 1; refquota = Some(parse_human_bytes(args.get(i).unwrap_or_else(|| usage()))?); }
                    "--reservation" => { i += 1; reservation = parse_human_bytes(args.get(i).unwrap_or_else(|| usage()))?; }
                    "--vdev" => { i += 1; vdev = Some(args.get(i).cloned().unwrap_or_else(|| usage())); }
                    "--priority" => { i += 1; priority = args.get(i).and_then(|s| IoPriority::parse(s)).unwrap_or_else(|| usage()); }
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            if disks.is_empty() { usage(); }
            match sub {
                "list" => {
                    let pool = Obr2Pool::open(&disks, Obr2OpenOptions::read_only())?;
                    println!("{}", serde_json::to_string_pretty(&pool.list_datasets())?);
                }
                "create" => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                    let mut cfg = DatasetCreateConfig::simple(
                        name.unwrap_or_else(|| usage()),
                        vsize.unwrap_or_else(|| usage()),
                    );
                    cfg.redundancy = redundancy;
                    cfg.compression = compression;
                    cfg.checksum = checksum;
                    cfg.quota_bytes = quota;
                    cfg.refquota_bytes = refquota;
                    cfg.reservation_bytes = reservation;
                    cfg.vdev_group = vdev;
                    cfg.qos = DatasetQos { max_iops: None, max_mbps: None, priority };
                    let sum = pool.create_dataset(cfg)?;
                    println!("{}", serde_json::to_string_pretty(&sum)?);
                }
                "delete" => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                    let ok = pool.delete_dataset(name.as_deref().unwrap_or_else(|| usage()))?;
                    println!("{}", serde_json::to_string_pretty(&serde_json::json!({ "deleted": ok }))?);
                }
                "snapshot" => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                    let sum = pool.create_dataset_snapshot(
                        name.as_deref().unwrap_or_else(|| usage()),
                        snap.as_deref().unwrap_or_else(|| usage()),
                    )?;
                    println!("{}", serde_json::to_string_pretty(&sum)?);
                }
                "rollback" => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                    let sum = pool.rollback_dataset_snapshot(
                        name.as_deref().unwrap_or_else(|| usage()),
                        snap.as_deref().unwrap_or_else(|| usage()),
                    )?;
                    println!("{}", serde_json::to_string_pretty(&sum)?);
                }
                "clone" => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                    let rep = pool.clone_dataset(
                        source.as_deref().unwrap_or_else(|| usage()),
                        snap.as_deref().unwrap_or_else(|| usage()),
                        name.as_deref().unwrap_or_else(|| usage()),
                    )?;
                    println!("{}", serde_json::to_string_pretty(&rep)?);
                }
                "send" => {
                    let pool = Obr2Pool::open(&disks, Obr2OpenOptions::read_only())?;
                    let ds_n = name.as_deref().unwrap_or_else(|| usage());
                    let sn = snap.as_deref().unwrap_or_else(|| usage());
                    if let Some(op) = out_file {
                        let f = std::fs::File::create(&op)?;
                        let rep = pool.send_dataset_snapshot(ds_n, sn, base.as_deref(), f)?;
                        println!("{}", serde_json::to_string_pretty(&rep)?);
                    } else {
                        let stdout = std::io::stdout();
                        let _ = pool.send_dataset_snapshot(ds_n, sn, base.as_deref(), stdout.lock())?;
                    }
                }
                "receive" => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                    let rep = if let Some(ip) = in_file {
                        let f = std::fs::File::open(&ip)?;
                        pool.receive_dataset_snapshot(f, name.as_deref())?
                    } else {
                        let stdin = std::io::stdin();
                        pool.receive_dataset_snapshot(stdin.lock(), name.as_deref())?
                    };
                    println!("{}", serde_json::to_string_pretty(&rep)?);
                }
                _ => usage(),
            }
            Ok(())
        }
        "snapshot-recursive" => {
            let mut snap: Option<String> = None;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                if args[i] == "--name" {
                    i += 1;
                    snap = Some(args.get(i).cloned().unwrap_or_else(|| usage()));
                } else {
                    disks.push(PathBuf::from(&args[i]));
                }
                i += 1;
            }
            if disks.is_empty() { usage(); }
            let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
            let rep = pool.create_recursive_snapshot(snap.as_deref().unwrap_or_else(|| usage()))?;
            println!("{}", serde_json::to_string_pretty(&rep)?);
            Ok(())
        }
        "vdev" => {
            if args.len() < 3 { usage(); }
            let sub = args[1].as_str();
            let mut name: Option<String> = None;
            let mut kind: Option<VdevKind> = None;
            let mut slots: Vec<u16> = Vec::new();
            let mut tier = DiskTier::CapacityHdd;
            let mut disks = Vec::new();
            let mut i = 2;
            while i < args.len() {
                match args[i].as_str() {
                    "--name" => { i += 1; name = Some(args.get(i).cloned().unwrap_or_else(|| usage())); }
                    "--kind" => { i += 1; kind = Some(args.get(i).and_then(|s| VdevKind::parse(s)).unwrap_or_else(|| usage())); }
                    "--slots" => {
                        i += 1;
                        for p in args.get(i).unwrap_or_else(|| usage()).split(',') {
                            if !p.trim().is_empty() {
                                slots.push(p.trim().parse().unwrap_or_else(|_| usage()));
                            }
                        }
                    }
                    "--tier" => { i += 1; tier = args.get(i).and_then(|s| DiskTier::parse(s)).unwrap_or_else(|| usage()); }
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            if disks.is_empty() { usage(); }
            match sub {
                "status" => {
                    let pool = Obr2Pool::open(&disks, Obr2OpenOptions::read_only())?;
                    println!("{}", serde_json::to_string_pretty(&pool.vdev_status())?);
                }
                "add" => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                    let rep = pool.define_vdev_group(VdevGroup {
                        name: name.unwrap_or_else(|| usage()),
                        kind: kind.unwrap_or_else(|| usage()),
                        disk_slots: slots,
                        tier,
                    })?;
                    println!("{}", serde_json::to_string_pretty(&rep)?);
                }
                "remove" => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                    let ok = pool.remove_vdev_group(name.as_deref().unwrap_or_else(|| usage()))?;
                    println!("{}", serde_json::to_string_pretty(&serde_json::json!({ "removed": ok }))?);
                }
                _ => usage(),
            }
            Ok(())
        }
        "checksum" => {
            let mut algo: Option<ChecksumAlgo> = None;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                if args[i] == "--algo" {
                    i += 1;
                    algo = Some(args.get(i).and_then(|s| ChecksumAlgo::parse(s)).unwrap_or_else(|| usage()));
                } else {
                    disks.push(PathBuf::from(&args[i]));
                }
                i += 1;
            }
            if disks.is_empty() { usage(); }
            let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
            pool.set_checksum_algo(algo.unwrap_or_else(|| usage()))?;
            println!("{}", serde_json::to_string_pretty(&pool.health_status())?);
            Ok(())
        }
        "adaptive" => {
            let mut enabled: Option<bool> = None;
            let mut disks = Vec::new();
            for a in &args[1..] {
                match a.as_str() {
                    "--enable" => enabled = Some(true),
                    "--disable" => enabled = Some(false),
                    p => disks.push(PathBuf::from(p)),
                }
            }
            if disks.is_empty() { usage(); }
            let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
            pool.set_adaptive_striping(enabled.unwrap_or_else(|| usage()))?;
            println!("{}", serde_json::to_string_pretty(&pool.health_status())?);
            Ok(())
        }
        "write-cache" => {
            let mut policy: Option<WriteCachePolicy> = None;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                if args[i] == "--policy" {
                    i += 1;
                    policy = Some(args.get(i).and_then(|s| WriteCachePolicy::parse(s)).unwrap_or_else(|| usage()));
                } else {
                    disks.push(PathBuf::from(&args[i]));
                }
                i += 1;
            }
            if disks.is_empty() { usage(); }
            let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
            pool.set_write_cache_policy(policy.unwrap_or_else(|| usage()))?;
            println!("{}", serde_json::to_string_pretty(&pool.health_status())?);
            Ok(())
        }
        "wib-resilver" => {
            let disks: Vec<PathBuf> = args[1..].iter().map(PathBuf::from).collect();
            if disks.is_empty() { usage(); }
            let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
            let rep = pool.fast_resilver_with_wib()?;
            println!("{}", serde_json::to_string_pretty(&rep)?);
            Ok(())
        }
        "trim" => {
            let mut max_chunks: Option<u64> = None;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                if args[i] == "--max-chunks-per-disk" {
                    i += 1;
                    max_chunks = Some(args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage()));
                } else {
                    disks.push(PathBuf::from(&args[i]));
                }
                i += 1;
            }
            if disks.is_empty() { usage(); }
            let pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
            let rep = pool.reclaim_free_space_trim(max_chunks)?;
            println!("{}", serde_json::to_string_pretty(&rep)?);
            Ok(())
        }
        "policy" => {
            if args.len() < 3 { usage(); }
            let sub = args[1].as_str();
            let mut scrub_gens: Option<u64> = None;
            let mut skew_pct: Option<u32> = None;
            let mut max_mbps: Option<u64> = None;
            let mut auto_heal: Option<bool> = None;
            let mut auto_trim: Option<bool> = None;
            let mut disks = Vec::new();
            let mut i = 2;
            while i < args.len() {
                match args[i].as_str() {
                    "--scrub-gens" => { i += 1; scrub_gens = Some(args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage())); }
                    "--skew-pct" => { i += 1; skew_pct = Some(args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage())); }
                    "--max-mbps" => { i += 1; max_mbps = Some(args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage())); }
                    "--auto-heal" => { i += 1; auto_heal = Some(args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage())); }
                    "--auto-trim" => { i += 1; auto_trim = Some(args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage())); }
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            if disks.is_empty() { usage(); }
            match sub {
                "show" => {
                    let pool = Obr2Pool::open(&disks, Obr2OpenOptions::read_only())?;
                    println!("{}", serde_json::to_string_pretty(pool.policy_config())?);
                }
                "set" => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                    let mut cfg: PoolPolicyConfig = pool.policy_config().clone();
                    if let Some(v) = scrub_gens { cfg.auto_scrub_every_gens = v; }
                    if let Some(v) = skew_pct { cfg.auto_rebalance_skew_pct = v; }
                    if let Some(v) = max_mbps { cfg.max_background_mbps = v; }
                    if let Some(v) = auto_heal { cfg.auto_heal_on_missing = v; }
                    if let Some(v) = auto_trim { cfg.auto_trim_free_chunks = v; }
                    pool.set_policy(cfg)?;
                    println!("{}", serde_json::to_string_pretty(pool.policy_config())?);
                }
                "tick" => {
                    let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
                    let rep = pool.run_policy_tick()?;
                    println!("{}", serde_json::to_string_pretty(&rep)?);
                }
                _ => usage(),
            }
            Ok(())
        }
        "smart" => {
            let disks: Vec<PathBuf> = args[1..].iter().map(PathBuf::from).collect();
            if disks.is_empty() { usage(); }
            let pool = Obr2Pool::open(&disks, Obr2OpenOptions::read_only())?;
            println!("{}", serde_json::to_string_pretty(&pool.smart_fleet_health())?);
            Ok(())
        }
        "apply" => {
            let mut file: Option<PathBuf> = None;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                if args[i] == "--file" || args[i] == "-f" {
                    i += 1;
                    file = Some(PathBuf::from(args.get(i).unwrap_or_else(|| usage())));
                } else {
                    disks.push(PathBuf::from(&args[i]));
                }
                i += 1;
            }
            let fp = file.unwrap_or_else(|| usage());
            if disks.is_empty() { usage(); }
            let spec: DeclarativePoolSpec = serde_json::from_str(&std::fs::read_to_string(&fp)?)?;
            let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::durable())?;
            let rep = apply_declarative_spec(&mut pool, &spec)?;
            println!("{}", serde_json::to_string_pretty(&rep)?);
            Ok(())
        }
        "rescue" => {
            let mut out_img: Option<PathBuf> = None;
            let mut passphrase: Option<String> = None;
            let mut key_file: Option<PathBuf> = None;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--out" => { i += 1; out_img = Some(PathBuf::from(args.get(i).unwrap_or_else(|| usage()))); }
                    "--passphrase" => { i += 1; passphrase = Some(args.get(i).cloned().unwrap_or_else(|| usage())); }
                    "--key-file" => { i += 1; key_file = Some(PathBuf::from(args.get(i).unwrap_or_else(|| usage()))); }
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            if disks.is_empty() { usage(); }
            let key = resolve_key_material(passphrase.as_deref(), key_file.as_deref())?;
            let rep = forensic_rescue_pool(&disks, out_img.as_deref(), key)?;
            println!("{}", serde_json::to_string_pretty(&rep)?);
            Ok(())
        }
        "soak-test" => {
            let mut cycles = 8usize;
            let mut md = false;
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--cycles" => { i += 1; cycles = args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage()); }
                    "--markdown" => md = true,
                    _ => usage(),
                }
                i += 1;
            }
            let tmp = create_private_bench_dir()?;
            let rep = run_soak_chaos_suite(&tmp, cycles)?;
            let _ = std::fs::remove_dir_all(&tmp);
            if md {
                print!("{}", rep.to_markdown());
            } else {
                println!("{}", serde_json::to_string_pretty(&rep)?);
            }
            Ok(())
        }
        "share-config" => {
            let mut protocol: Option<String> = None;
            let mut share_name = "obr2".to_string();
            let mut mount_path: Option<String> = None;
            let mut cidr = "192.168.0.0/24".to_string();
            let mut read_only = false;
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--protocol" => {
                        i += 1;
                        protocol = Some(args.get(i).cloned().unwrap_or_else(|| usage()));
                    }
                    "--name" => {
                        i += 1;
                        share_name = args.get(i).cloned().unwrap_or_else(|| usage());
                    }
                    "--mount" => {
                        i += 1;
                        mount_path = Some(args.get(i).cloned().unwrap_or_else(|| usage()));
                    }
                    "--cidr" => {
                        i += 1;
                        cidr = args.get(i).cloned().unwrap_or_else(|| usage());
                    }
                    "--read-only" => read_only = true,
                    _ => usage(),
                }
                i += 1;
            }
            let snippet = generate_share_config(
                protocol.as_deref().unwrap_or_else(|| usage()),
                &share_name,
                mount_path.as_deref().unwrap_or_else(|| usage()),
                &cidr,
                read_only,
            )?;
            print!("{snippet}");
            Ok(())
        }
        "simd-info" => {
            println!(
                "{}",
                serde_json::json!({
                    "gf256_simd_backend": openbeyondraid::parity::active_simd_backend(),
                    "crc32c_hw": true,
                    "lrc_supported": true,
                    "merkle_btree_magic": "OBR2BT01",
                    "wal_ring_magic": "OBR2WAL1",
                })
            );
            Ok(())
        }
        "serve-s3" => {
            let mut addr = "127.0.0.1:9000".to_string();
            let mut token: Option<String> = None;
            let mut allow_remote = false;
            let mut disks = Vec::new();
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--addr" => { i += 1; addr = args.get(i).cloned().unwrap_or_else(|| usage()); }
                    "--token" => { i += 1; token = Some(args.get(i).cloned().unwrap_or_else(|| usage())); }
                    "--allow-remote" => allow_remote = true,
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            if disks.is_empty() { usage(); }
            if !allow_remote && !addr.starts_with("127.0.0.1:") && !addr.starts_with("[::1]:") && !addr.starts_with("localhost:") {
                return Err(openbeyondraid::ObrError::PolicyBlocked(
                    "Refusing non-loopback S3 bind without --allow-remote (and recommended --token)".into(),
                ));
            }
            let pool = Obr2Pool::open(&disks, Obr2OpenOptions::default())?;
            let gw = openbeyondraid::Obr2S3Gateway::new(Arc::new(Mutex::new(pool)), token);
            eprintln!("Serving OBR2 S3 Gateway on http://{addr}");
            gw.serve_tcp(&addr)
        }
        _ => usage(),
    }
}
