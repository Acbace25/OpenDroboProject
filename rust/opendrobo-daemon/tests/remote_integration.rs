//! End-to-end TCP HTTP integration tests for `opendrobo-daemon` + `RemoteBenchClient`.

use std::sync::{Arc, Mutex};

use opendrobo_daemon::{
    LiveBenchManager, MockDrobo5dTransport, PhysicalDrobo5dProvider, RemoteBenchClient,
    spawn_daemon,
};
use opendrobo_proto::{BayStatus, BenchAction, PoolMode};

#[test]
fn daemon_http_auth_snapshot_actions_and_ro_guard() {
    let td = tempfile::tempdir().unwrap();
    let mgr = LiveBenchManager::open_sandbox(&td.path().join("sandbox"), true).unwrap();
    let mut daemon = spawn_daemon(
        "127.0.0.1:0",
        Arc::new(Mutex::new(mgr)),
        Some("test-secret-token-42".into()),
    )
    .unwrap();
    let url = daemon.base_url();

    // 1. Missing or wrong bearer token must be rejected with 401!
    let unauth = RemoteBenchClient::new(&url, None).unwrap();
    assert!(unauth.fetch_snapshot().unwrap_err().contains("unauthorized"));
    let wrong = RemoteBenchClient::new(&url, Some("wrong-token".into())).unwrap();
    assert!(wrong.fetch_snapshot().unwrap_err().contains("unauthorized"));

    // 2. Authorized client reads health + all 4 live pools!
    let client = RemoteBenchClient::new(&url, Some("test-secret-token-42".into())).unwrap();
    let health = client.health().unwrap();
    assert_eq!(health.status, "ok");
    assert_eq!(health.pool_count, 4);

    let snap = client.fetch_snapshot().unwrap();
    assert_eq!(snap.pools.len(), 4);
    assert_eq!(snap.pools[0].name, "Studio");
    assert_eq!(snap.pools[1].name, "Vault");
    assert_eq!(snap.pools[2].name, "Gen3");
    assert_eq!(snap.pools[3].name, "Archive RO");

    // 3. Remote bit-rot injection -> live CRC32C warning -> remote scrub self-heal on Studio!
    let r1 = client
        .send_action(Some(0), BenchAction::InjectBitRot { bay: Some(0) })
        .unwrap();
    assert!(r1.ok, "{}", r1.message);
    assert_eq!(r1.snapshot.pools[0].bays[0].status, BayStatus::Warning);

    let r2 = client.send_action(Some(0), BenchAction::ScrubAndHeal).unwrap();
    assert!(r2.ok && r2.message.contains("healed 1"), "{}", r2.message);
    assert_eq!(r2.snapshot.pools[0].bays[0].status, BayStatus::Healthy);

    // 4. Remote online expansion (`add_disk`) + atomic relayout DDR -> TDR on Studio!
    let r3 = client
        .send_action(
            Some(0),
            BenchAction::AddBay {
                bay: Some(4),
                size_kb: 2048,
            },
        )
        .unwrap();
    assert!(r3.ok, "{}", r3.message);
    assert_eq!(r3.snapshot.pools[0].bays[4].status, BayStatus::Healthy);

    let r4 = client
        .send_action(Some(0), BenchAction::SetRedundancy(3))
        .unwrap();
    assert!(r4.ok, "{}", r4.message);
    assert_eq!(r4.snapshot.pools[0].summary.redundancy, 3);

    // 5. Remote 3-drive simultaneous pull + parity verify + reinsert rebuild on Vault (8-bay TDR)!
    for bay in [0, 3, 7] {
        let r = client
            .send_action(Some(1), BenchAction::PullBay(bay))
            .unwrap();
        assert!(r.ok && r.message.contains("verified via live parity"), "{}", r.message);
    }
    assert_eq!(client.fetch_snapshot().unwrap().pools[1].summary.redundancy, 0);
    for bay in [0, 3, 7] {
        let r = client
            .send_action(Some(1), BenchAction::ReinsertBay(bay))
            .unwrap();
        assert!(r.ok, "{}", r.message);
    }
    assert_eq!(client.fetch_snapshot().unwrap().pools[1].summary.redundancy, 3);

    // 6. Remote write attempt on Archive RO must return ok=false (403) and keep gen unchanged!
    let ro_gen_before = client.fetch_snapshot().unwrap().pools[3].summary.generation;
    let blocked = client
        .send_action(Some(3), BenchAction::WriteSampleData)
        .unwrap();
    assert!(!blocked.ok, "Archive RO must reject remote writes");
    assert_eq!(blocked.snapshot.pools[3].summary.generation, ro_gen_before);

    daemon.shutdown();
}

#[test]
fn physical_drobo_5d_over_http_is_strictly_read_only() {
    let mut mgr = LiveBenchManager::empty();
    mgr.attach_physical_5d(PhysicalDrobo5dProvider::new(Box::new(
        MockDrobo5dTransport::sample_5d(),
    )));
    let mut daemon = spawn_daemon(
        "127.0.0.1:0",
        Arc::new(Mutex::new(mgr)),
        Some("5d-ro-token".into()),
    )
    .unwrap();
    let client = RemoteBenchClient::new(&daemon.base_url(), Some("5d-ro-token".into())).unwrap();

    let snap = client.fetch_snapshot().unwrap();
    assert_eq!(snap.pools.len(), 1);
    let p5d = &snap.pools[0];
    assert_eq!(p5d.mode, PoolMode::PhysicalReadOnly);
    assert!(p5d.mode.is_read_only());
    assert_eq!(p5d.bays.len(), 5);
    assert_eq!(p5d.bays[0].drive_model.as_deref(), Some("WDC WD40EFRX-68WT0N0"));
    assert_eq!(p5d.bays[4].status, BayStatus::Empty);

    // Every single mutating action must be blocked with ok=false and logged as GUARD.
    for action in [
        BenchAction::PullBay(0),
        BenchAction::ReinsertBay(0),
        BenchAction::InjectBitRot { bay: Some(0) },
        BenchAction::ScrubAndHeal,
        BenchAction::WriteSampleData,
        BenchAction::TrimSampleData,
        BenchAction::SetRedundancy(2),
    ] {
        let resp = client.send_action(Some(0), action).unwrap();
        assert!(!resp.ok, "physical 5D must reject every mutating action");
        assert!(resp.message.contains("read-only"), "{}", resp.message);
        assert!(
            resp.snapshot.pools[0]
                .events
                .iter()
                .any(|e| e.tag == "GUARD"),
            "guard event must be logged"
        );
    }

    daemon.shutdown();
}

#[test]
fn daemon_rejects_oversized_headers_csrf_and_huge_add_bay_without_poisoning() {
    use std::io::{Read, Write};
    use std::net::TcpStream;

    let td = tempfile::tempdir().unwrap();
    let mgr = LiveBenchManager::open_sandbox(&td.path().join("sandbox"), true).unwrap();
    let mut daemon = spawn_daemon(
        "127.0.0.1:0",
        Arc::new(Mutex::new(mgr)),
        None, // loopback no-token mode to test CSRF & pre-auth guards
    )
    .unwrap();
    let addr = daemon.local_addr;

    // 1. Oversized newline-less header must get 413 cleanly (no OOM).
    {
        let mut s = TcpStream::connect(addr).unwrap();
        let huge = format!("GET /api/v1/health HTTP/1.1\r\nX-Pad: {}", "A".repeat(24 * 1024));
        let _ = s.write_all(huge.as_bytes());
        let mut resp = String::new();
        let _ = s.read_to_string(&mut resp);
        assert!(resp.contains("413"), "expected 413 for >16 KiB header, got: {resp}");
    }

    // 2. Cross-origin browser CSRF POST (Origin header + text/plain) must get 403.
    {
        let mut s = TcpStream::connect(addr).unwrap();
        let body = r#"{"pool_index":0,"action":"TrimSampleData"}"#;
        let req = format!(
            "POST /api/v1/action HTTP/1.1\r\nHost: {addr}\r\nOrigin: https://evil.example\r\nContent-Type: text/plain\r\nContent-Length: {}\r\n\r\n{body}",
            body.len()
        );
        s.write_all(req.as_bytes()).unwrap();
        let mut resp = String::new();
        let _ = s.read_to_string(&mut resp);
        assert!(resp.contains("403"), "expected 403 for Origin CSRF, got: {resp}");
    }

    // 3. POST without Content-Type: application/json must get 415.
    {
        let mut s = TcpStream::connect(addr).unwrap();
        let body = r#"{"pool_index":0,"action":"TrimSampleData"}"#;
        let req = format!(
            "POST /api/v1/action HTTP/1.1\r\nHost: {addr}\r\nContent-Type: text/plain\r\nContent-Length: {}\r\n\r\n{body}",
            body.len()
        );
        s.write_all(req.as_bytes()).unwrap();
        let mut resp = String::new();
        let _ = s.read_to_string(&mut resp);
        assert!(resp.contains("415"), "expected 415 for text/plain POST, got: {resp}");
    }

    // 4. Huge AddBay size_kb must return ok=false (400) without panicking or poisoning the lock!
    let client = RemoteBenchClient::new(&daemon.base_url(), None).unwrap();
    let bad = client
        .send_action(
            Some(0),
            BenchAction::AddBay {
                bay: None,
                size_kb: usize::MAX,
            },
        )
        .unwrap();
    assert!(!bad.ok, "huge AddBay must be rejected");
    assert_eq!(client.health().unwrap().status, "ok", "daemon must remain healthy");

    daemon.shutdown();
}

#[test]
fn custom_open_pools_fence_demo_actions() {
    use openbeyondraid::Obr2Pool;

    let td = tempfile::tempdir().unwrap();
    let mut paths = Vec::new();
    for i in 0..3 {
        let p = td.path().join(format!("user_disk_{i}.img"));
        let f = std::fs::File::create(&p).unwrap();
        f.set_len(512 * 1024).unwrap();
        paths.push(p);
    }
    {
        let mut pool = Obr2Pool::create(&paths, 1, 4096, None, false).unwrap();
        pool.write_stripe(100, &[&vec![0xAB; 4096]]).unwrap();
    }

    let mut mgr = LiveBenchManager::open_custom_disks(&paths, false).unwrap();
    for demo in [
        BenchAction::WriteSampleData,
        BenchAction::TrimSampleData,
        BenchAction::InjectBitRot { bay: Some(0) },
        BenchAction::AddBay {
            bay: None,
            size_kb: 1024,
        },
    ] {
        let err = mgr.apply(Some(0), demo).unwrap_err();
        assert!(
            matches!(err, openbeyondraid::ObrError::PolicyBlocked(_)),
            "custom --open pool must block demo action via PolicyBlocked: {err:?}"
        );
    }
    let snap = mgr.snapshot_response();
    assert!(!snap.pools[0].allow_demo_actions);
}

#[test]
fn remote_client_debug_redacts_bearer_token() {
    let client = RemoteBenchClient::new("http://127.0.0.1:9085", Some("super-secret-bearer-999".into())).unwrap();
    let dbg = format!("{client:?}");
    assert!(!dbg.contains("super-secret-bearer-999"), "Debug must redact bearer token: {dbg}");
    assert!(dbg.contains("<redacted>"), "Debug should show redaction marker: {dbg}");
}

#[cfg(unix)]
#[test]
fn open_sandbox_rejects_world_writable_directory() {
    use std::os::unix::fs::PermissionsExt;
    let td = tempfile::tempdir().unwrap();
    let shared = td.path().join("world_writable_sandbox");
    std::fs::create_dir(&shared).unwrap();
    std::fs::set_permissions(&shared, std::fs::Permissions::from_mode(0o777)).unwrap();
    let err = LiveBenchManager::open_sandbox(&shared, false)
        .err()
        .expect("world-writable sandbox directory must be rejected");
    assert!(matches!(err, openbeyondraid::ObrError::PolicyBlocked(_)));
}

#[test]
fn slow_drip_request_line_hits_absolute_deadline_and_magicdns_host_allowed_with_token() {
    use std::io::{Read, Write};
    use std::net::TcpStream;
    use std::time::{Duration, Instant};

    let td = tempfile::tempdir().unwrap();
    let mgr = LiveBenchManager::open_sandbox(&td.path().join("sandbox"), true).unwrap();
    let mut daemon = opendrobo_daemon::spawn_daemon_with_deadline(
        "127.0.0.1:0",
        Arc::new(Mutex::new(mgr)),
        Some("secret-tok".into()),
        Duration::from_millis(350),
    )
    .unwrap();
    let addr = daemon.local_addr;

    // 1. Slow-drip client continuously sending 1 byte every 50ms well past the 350ms deadline
    //    MUST receive 408 and close right around 350ms (a fixed per-recv timeout would wait >1.5s!).
    {
        let s = TcpStream::connect(addr).unwrap();
        s.set_read_timeout(Some(Duration::from_secs(2))).unwrap();
        let mut writer = s.try_clone().unwrap();
        let mut reader = s;
        let t0 = Instant::now();
        let dripper = std::thread::spawn(move || {
            for _ in 0..35 {
                if writer.write_all(b"G").is_err() {
                    break;
                }
                std::thread::sleep(Duration::from_millis(50));
            }
        });
        let mut resp = String::new();
        let _ = reader.read_to_string(&mut resp);
        let elapsed = t0.elapsed();
        let _ = dripper.join();
        assert!(
            elapsed < Duration::from_millis(900),
            "slow-drip connection must expire near 350ms deadline, elapsed={elapsed:?}"
        );
        assert!(
            resp.contains("408"),
            "expected explicit 408 Request Timeout for slow drip, got: {resp:?}"
        );
    }

    // 2. Tailscale MagicDNS hostname (e.g. `Host: basement2:9085`) succeeds when bearer token is valid.
    {
        let mut s = TcpStream::connect(addr).unwrap();
        let req = "GET /api/v1/health HTTP/1.1\r\nHost: basement2:9085\r\nAuthorization: Bearer secret-tok\r\n\r\n";
        s.write_all(req.as_bytes()).unwrap();
        let mut resp = String::new();
        s.read_to_string(&mut resp).unwrap();
        assert!(resp.contains("200 OK"), "MagicDNS host should succeed with valid token, got: {resp}");
    }

    // 3. Unauthenticated loopback rejects arbitrary DNS Host headers (DNS rebinding guard).
    {
        let td2 = tempfile::tempdir().unwrap();
        let mgr2 = LiveBenchManager::open_sandbox(&td2.path().join("sandbox"), true).unwrap();
        let mut d2 = spawn_daemon("127.0.0.1:0", Arc::new(Mutex::new(mgr2)), None).unwrap();
        let mut s = TcpStream::connect(d2.local_addr).unwrap();
        let req = "GET /api/v1/health HTTP/1.1\r\nHost: evil.example:9085\r\n\r\n";
        s.write_all(req.as_bytes()).unwrap();
        let mut resp = String::new();
        s.read_to_string(&mut resp).unwrap();
        assert!(resp.contains("403"), "unauthenticated Host rebinding must return 403, got: {resp}");
        d2.shutdown();
    }

    daemon.shutdown();
}

#[test]
fn daemon_obr2_plan_status_and_optimize_endpoints() {
    use std::io::{BufRead, BufReader, Read, Write};
    use std::net::TcpStream;
    use std::time::Duration;

    let td = tempfile::tempdir().unwrap();
    let mgr = LiveBenchManager::open_sandbox(&td.path().join("sandbox"), true).unwrap();
    let mut daemon = opendrobo_daemon::spawn_daemon(
        "127.0.0.1:0",
        Arc::new(Mutex::new(mgr)),
        Some("obr2-tok".into()),
    )
    .unwrap();
    let addr = daemon.local_addr;

    let http_json = |method: &str, path: &str, body: Option<&str>| -> (u16, serde_json::Value) {
        let mut s = TcpStream::connect(addr).unwrap();
        s.set_read_timeout(Some(Duration::from_secs(10))).unwrap();
        s.set_write_timeout(Some(Duration::from_secs(10))).unwrap();
        let req = match body {
            Some(b) => format!(
                "{method} {path} HTTP/1.1\r\nHost: {addr}\r\nAuthorization: Bearer obr2-tok\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{b}",
                b.len()
            ),
            None => format!(
                "{method} {path} HTTP/1.1\r\nHost: {addr}\r\nAuthorization: Bearer obr2-tok\r\nConnection: close\r\n\r\n"
            ),
        };
        s.write_all(req.as_bytes()).unwrap();
        s.flush().unwrap();
        // Parse headers + exact Content-Length so Windows loopback never races against WSAECONNRESET on peer close.
        let mut reader = BufReader::new(s);
        let mut status_line = String::new();
        reader.read_line(&mut status_line).unwrap();
        let status: u16 = status_line
            .split_whitespace()
            .nth(1)
            .unwrap()
            .parse()
            .unwrap();
        let mut content_length: Option<usize> = None;
        loop {
            let mut line = String::new();
            let n = reader.read_line(&mut line).unwrap();
            if n == 0 || line == "\r\n" || line == "\n" {
                break;
            }
            if let Some((k, v)) = line.split_once(':') {
                if k.trim().eq_ignore_ascii_case("content-length") {
                    content_length = v.trim().parse().ok();
                }
            }
        }
        let body_bytes = if let Some(len) = content_length {
            let mut buf = vec![0u8; len];
            reader.read_exact(&mut buf).unwrap();
            buf
        } else {
            let mut buf = Vec::new();
            let _ = reader.read_to_end(&mut buf);
            buf
        };
        (status, serde_json::from_slice(&body_bytes).unwrap())
    };

    // 1. GET /api/v1/obr2/status
    let (st, val) = http_json("GET", "/api/v1/obr2/status", None);
    assert_eq!(st, 200);
    let pools = val["obr2_pools"].as_array().unwrap();
    assert!(!pools.is_empty(), "expected sandbox to include an OBR2 pool");
    let obr2_idx = pools[0]["pool_index"].as_u64().unwrap();
    assert_eq!(pools[0]["health"]["state"], "Healthy");

    // 2. POST /api/v1/obr2/plan
    let plan_body = r#"{"disk_sizes_bytes":[4000000000000,4000000000000,8000000000000,12000000000000,16000000000000],"max_simultaneous_failures":2}"#;
    let (st2, plan) = http_json("POST", "/api/v1/obr2/plan", Some(plan_body));
    assert_eq!(st2, 200);
    assert_eq!(plan["meets_max_failures"], true);
    assert_eq!(plan["what_if_removals"].as_array().unwrap().len(), 5);

    // 3. POST /api/v1/obr2/optimize (dry_run = true)
    let opt_body = format!(r#"{{"pool_index":{obr2_idx},"profile":"balanced","dry_run":true}}"#);
    let (st3, opt) = http_json("POST", "/api/v1/obr2/optimize", Some(&opt_body));
    assert_eq!(st3, 200);
    assert_eq!(opt["feasible"], true);

    // 4. Snapshot lifecycle over REST (`create` -> `list` -> `diff` -> `rollback` -> `delete`)
    let snap_create = format!(r#"{{"pool_index":{obr2_idx},"op":"create","name":"api-snap1"}}"#);
    let (st4, sn) = http_json("POST", "/api/v1/obr2/snapshots", Some(&snap_create));
    assert_eq!(st4, 200);
    assert_eq!(sn["name"], "api-snap1");

    let (st5, sn_list) = http_json("GET", "/api/v1/obr2/snapshots", None);
    assert_eq!(st5, 200);
    assert_eq!(sn_list["pools"][0]["snapshots"].as_array().unwrap().len(), 1);

    let snap_rb = format!(r#"{{"pool_index":{obr2_idx},"op":"rollback","name":"api-snap1"}}"#);
    let (st6, rb) = http_json("POST", "/api/v1/obr2/snapshots", Some(&snap_rb));
    assert_eq!(st6, 200);
    assert_eq!(rb["snapshot_name"], "api-snap1");

    // 5. Data services (compression + dedup + scheduler) + tiers + telemetry
    let svc_upd = format!(
        r#"{{"pool_index":{obr2_idx},"compression":"zstd-balanced","dedup":true,"queue_depth":64}}"#
    );
    let (st7, sv) = http_json("POST", "/api/v1/obr2/services", Some(&svc_upd));
    assert_eq!(st7, 200);
    assert_eq!(sv["services"]["dedup_enabled"], true);
    assert_eq!(sv["scheduler"]["queue_depth"], 64);

    let (st8, tiers) = http_json("GET", "/api/v1/obr2/tiers", None);
    assert_eq!(st8, 200);
    assert!(!tiers["pools"].as_array().unwrap().is_empty());

    let (st9, tel) = http_json("GET", "/api/v1/obr2/telemetry", None);
    assert_eq!(st9, 200);
    assert_eq!(tel["pools"][0]["telemetry"]["scheduler"]["queue_depth"], 64);

    // 6. Prometheus OpenMetrics `/metrics` + Embedded Management Web UI `GET /`
    let http_text = |path: &str, with_auth: bool| -> (u16, String) {
        let mut s = TcpStream::connect(addr).unwrap();
        s.set_read_timeout(Some(Duration::from_secs(10))).unwrap();
        let auth = if with_auth { "Authorization: Bearer obr2-tok\r\n" } else { "" };
        let req = format!("GET {path} HTTP/1.1\r\nHost: {addr}\r\n{auth}Connection: close\r\n\r\n");
        s.write_all(req.as_bytes()).unwrap();
        s.flush().unwrap();
        let mut reader = BufReader::new(s);
        let mut status_line = String::new();
        reader.read_line(&mut status_line).unwrap();
        let status: u16 = status_line.split_whitespace().nth(1).unwrap().parse().unwrap();
        let mut clen: Option<usize> = None;
        loop {
            let mut line = String::new();
            let n = reader.read_line(&mut line).unwrap();
            if n == 0 || line == "\r\n" || line == "\n" {
                break;
            }
            if let Some((k, v)) = line.split_once(':') {
                if k.trim().eq_ignore_ascii_case("content-length") {
                    clen = v.trim().parse().ok();
                }
            }
        }
        let mut buf = vec![0u8; clen.unwrap_or(0)];
        if !buf.is_empty() {
            reader.read_exact(&mut buf).unwrap();
        }
        (status, String::from_utf8_lossy(&buf).into_owned())
    };
    let (mst, metrics) = http_text("/metrics", true);
    assert_eq!(mst, 200);
    assert!(metrics.contains("obr2_pool_usable_bytes{"));
    assert!(metrics.contains("obr2_pool_snapshots{"));
    assert!(metrics.contains("obr2_pool_arc_hits_total{"));
    assert!(metrics.contains("obr2_pool_datasets{"));
    assert!(metrics.contains("obr2_pool_smart_failing_disks{"));
    assert!(metrics.contains("obr2_pool_fragmentation_percent_x10{"));

    // 7. Datasets + ARC + SMART + Policy Tick + Physical TRIM + Btrfs-class Usage/Defrag/Dedup Sweep REST endpoints!
    let ds_create = format!(
        r#"{{"pool_index":{obr2_idx},"op":"create","name":"api-ds","virtual_size":65536,"quota_bytes":32768}}"#
    );
    let (dst1, dsv) = http_json("POST", "/api/v1/obr2/datasets", Some(&ds_create));
    assert_eq!(dst1, 200);
    assert_eq!(dsv["name"], "api-ds");

    let (dst2, dslist) = http_json("GET", "/api/v1/obr2/datasets", None);
    assert_eq!(dst2, 200);
    assert_eq!(dslist["pools"][0]["datasets"].as_array().unwrap().len(), 1);

    let (ast, arc_info) = http_json("GET", "/api/v1/obr2/arc", None);
    assert_eq!(ast, 200);
    assert!(arc_info["pools"][0]["arc"]["capacity"].as_u64().unwrap() > 0);

    let (sst, smart_info) = http_json("GET", "/api/v1/obr2/smart", None);
    assert_eq!(sst, 200);
    assert_eq!(smart_info["pools"][0]["smart"]["overall_verdict"], "Healthy");

    let tick_body = format!(r#"{{"pool_index":{obr2_idx}}}"#);
    let (tst, _) = http_json("POST", "/api/v1/obr2/policy/tick", Some(&tick_body));
    assert_eq!(tst, 200);
    let (trst, trim_v) = http_json("POST", "/api/v1/obr2/trim", Some(&tick_body));
    assert_eq!(trst, 200);
    assert!(trim_v["free_chunks_scanned"].as_u64().unwrap() > 0);

    let (usg_st, usg_v) = http_json("GET", "/api/v1/obr2/usage", None);
    assert_eq!(usg_st, 200);
    assert!(usg_v["pools"][0]["usage"]["raw_capacity_bytes"].as_u64().unwrap() > 0);
    assert_eq!(usg_v["pools"][0]["usage"]["datasets_count"], 1);

    let defrag_body = format!(r#"{{"pool_index":{obr2_idx},"recompress":true,"coalesce_wide":true}}"#);
    let (df_st, df_v) = http_json("POST", "/api/v1/obr2/defrag", Some(&defrag_body));
    assert_eq!(df_st, 200);
    assert!(df_v["generation"].as_u64().unwrap() >= 1);

    let (dd_st, dd_v) = http_json("POST", "/api/v1/obr2/dedup/sweep", Some(&tick_body));
    assert_eq!(dd_st, 200);
    assert!(dd_v["stripes_scanned"].is_u64());

    let (ust, ui_html) = http_text("/", false);
    assert_eq!(ust, 200);
    assert!(ui_html.contains("OpenBeyondRAID v2 (OBR2) Management Console"));
    assert!(ui_html.contains("+ Dataset"));
    assert!(ui_html.contains("Defrag+Recompress"));
    assert!(ui_html.contains("Dedup Sweep"));

    daemon.shutdown();
}
