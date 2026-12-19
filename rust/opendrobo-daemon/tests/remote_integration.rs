//! End-to-end TCP HTTP integration tests for `opendrobo-daemon` + `RemoteBenchClient`.

use std::sync::{Arc, Mutex};

use opendrobo_daemon::{LiveBenchManager, RemoteBenchClient, spawn_daemon};
use opendrobo_proto::{BayStatus, BenchAction};

#[test]
fn daemon_http_auth_snapshot_actions_and_ro_guard() {
    let td = tempfile::tempdir().unwrap();
    let mgr = LiveBenchManager::open_sandbox(td.path(), true).unwrap();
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
