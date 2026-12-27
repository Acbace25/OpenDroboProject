//! CLI & benchmark runner for the Rust `OpenBeyondRAID` (`OBR1` & `OBR2`) storage engine.

use std::env;
use std::path::PathBuf;
use std::sync::{Arc, Mutex};
use std::time::Instant;

use openbeyondraid::block_pool::BlockPool;
use openbeyondraid::nbd::NbdServer;
use openbeyondraid::parity::{cauchy_encode, cauchy_recover, crc32c, rs_encode_pq};
use openbeyondraid::{detect_disk_format, Obr1OpenOptions, Obr1Pool, Obr2OpenOptions, Obr2Pool, PoolFormat};

fn usage() -> ! {
    eprintln!(
        "OpenBeyondRAID Rust CLI (OBR1 + OBR2)\n\n\
         Usage:\n\
         \tobr create [--format obr1|obr2] [--redundancy 1..4] [--block-size 4096] <disk1> <disk2> ...\n\
         \tobr inspect <disk1> [disk2 ...]\n\
         \tobr scrub [--repair] <disk1> [disk2 ...]\n\
         \tobr relayout --redundancy <1..4> <disk1> [disk2 ...]\n\
         \tobr serve-nbd [--addr 127.0.0.1:10810] [--export obr] [--read-only] <disk1> [disk2 ...]\n\
         \tobr bench"
    );
    std::process::exit(2);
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
        "create" => {
            let mut format = PoolFormat::Obr2;
            let mut redundancy = 1usize;
            let mut block_size = 4096u32;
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
                    "--redundancy" => {
                        i += 1;
                        redundancy = args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage());
                    }
                    "--block-size" => {
                        i += 1;
                        block_size = args.get(i).and_then(|s| s.parse().ok()).unwrap_or_else(|| usage());
                    }
                    p => disks.push(PathBuf::from(p)),
                }
                i += 1;
            }
            if disks.len() < redundancy + 1 {
                usage();
            }
            let summary = match format {
                PoolFormat::Obr1 => Obr1Pool::create(&disks, redundancy, block_size, None, true)?.summary(),
                PoolFormat::Obr2 => Obr2Pool::create(&disks, redundancy, block_size, None, true)?.summary(),
            };
            println!("{}", serde_json::to_string_pretty(&summary)?);
            Ok(())
        }
        "inspect" => {
            let disks: Vec<PathBuf> = args[1..].iter().map(PathBuf::from).collect();
            if disks.is_empty() {
                usage();
            }
            let summary = match detect_disk_format(&disks[0])? {
                PoolFormat::Obr1 => Obr1Pool::open(&disks, Obr1OpenOptions::read_only())?.summary(),
                PoolFormat::Obr2 => Obr2Pool::open(&disks, Obr2OpenOptions::read_only())?.summary(),
            };
            println!("{}", serde_json::to_string_pretty(&summary)?);
            Ok(())
        }
        "scrub" => {
            let mut repair = false;
            let mut disks = Vec::new();
            for a in &args[1..] {
                if a == "--repair" {
                    repair = true;
                } else {
                    disks.push(PathBuf::from(a));
                }
            }
            if disks.is_empty() {
                usage();
            }
            let report = match detect_disk_format(&disks[0])? {
                PoolFormat::Obr1 => {
                    let opts = if repair { Obr1OpenOptions::durable() } else { Obr1OpenOptions::read_only() };
                    Obr1Pool::open(&disks, opts)?.scrub(repair)?
                }
                PoolFormat::Obr2 => {
                    let opts = if repair { Obr2OpenOptions::durable() } else { Obr2OpenOptions::read_only() };
                    Obr2Pool::open(&disks, opts)?.scrub(repair)?
                }
            };
            println!("{}", serde_json::to_string_pretty(&report)?);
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
        _ => usage(),
    }
}
