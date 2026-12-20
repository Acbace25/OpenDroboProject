//! Unified local + remote backend store for the GPUI Hardware Bench.
//!
//! Renders identically from [`PoolSnapshot`] whether backed by an in-process
//! [`LiveBenchManager`] or a remote `opendrobo-daemon` over Tailscale HTTP/JSON.

use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::Instant;

use opendrobo_daemon::{LiveBenchManager, RemoteBenchClient};
use opendrobo_proto::{BenchAction, BenchSnapshotResponse};

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ConnectionState {
    Local { host: String },
    RemoteConnected { host: String, url: String, rtt_ms: u32 },
    RemoteError { url: String, error: String },
}

enum BackendKind {
    Local {
        mgr: LiveBenchManager,
        cached: Arc<BenchSnapshotResponse>,
    },
    Remote {
        client: RemoteBenchClient,
        cached: Arc<BenchSnapshotResponse>,
        rtt_ms: u32,
        last_error: Option<String>,
        /// Monotonic epoch bumped on every outgoing or completed remote action so
        /// an older in-flight poll response can never overwrite newer action state.
        poll_epoch: u64,
    },
}

/// View-facing backend state owned by the GPUI root entity.
pub struct BenchStore {
    backend: BackendKind,
    pub selected: usize,
    pub ticks: u64,
}

impl BenchStore {
    pub fn open_local_sandbox(root: &Path, reset: bool) -> Result<Self, String> {
        let mut mgr = LiveBenchManager::open_sandbox(root, reset).map_err(|e| e.to_string())?;
        let cached = Arc::new(mgr.snapshot_response());
        Ok(Self {
            selected: mgr.selected,
            backend: BackendKind::Local { mgr, cached },
            ticks: 0,
        })
    }

    pub fn open_local_disks(paths: &[PathBuf], read_only: bool) -> Result<Self, String> {
        let mut mgr =
            LiveBenchManager::open_custom_disks(paths, read_only).map_err(|e| e.to_string())?;
        let cached = Arc::new(mgr.snapshot_response());
        Ok(Self {
            selected: mgr.selected,
            backend: BackendKind::Local { mgr, cached },
            ticks: 0,
        })
    }

    pub fn connect_remote(base_url: &str, token: Option<String>) -> Result<Self, String> {
        let client = RemoteBenchClient::new(base_url, token)?;
        let t0 = Instant::now();
        let cached = Arc::new(client.fetch_snapshot()?);
        let rtt_ms = (t0.elapsed().as_secs_f64() * 1000.0).round() as u32;
        let selected = cached.selected;
        Ok(Self {
            selected,
            backend: BackendKind::Remote {
                client,
                cached,
                rtt_ms,
                last_error: None,
                poll_epoch: 0,
            },
            ticks: 0,
        })
    }

    pub fn is_remote(&self) -> bool {
        matches!(self.backend, BackendKind::Remote { .. })
    }

    pub fn remote_client(&self) -> Option<RemoteBenchClient> {
        match &self.backend {
            BackendKind::Remote { client, .. } => Some(client.clone()),
            BackendKind::Local { .. } => None,
        }
    }

    /// Snapshot the current remote poll epoch and client handle before spawning a background poll.
    pub fn begin_remote_poll(&self) -> Option<(u64, RemoteBenchClient)> {
        match &self.backend {
            BackendKind::Remote {
                client, poll_epoch, ..
            } => Some((*poll_epoch, client.clone())),
            BackendKind::Local { .. } => None,
        }
    }

    /// Advance the remote poll epoch before spawning an async action so any in-flight poll
    /// started before this action is discarded when it completes. Also returns the currently
    /// selected pool UUID so the daemon can reject stale-index mutations after a restart.
    pub fn begin_remote_action(&mut self) -> Option<(RemoteBenchClient, Option<String>)> {
        let selected = self.selected;
        match &mut self.backend {
            BackendKind::Remote {
                client,
                cached,
                poll_epoch,
                ..
            } => {
                *poll_epoch = poll_epoch.wrapping_add(1);
                let expected_uuid = cached
                    .pools
                    .get(selected)
                    .map(|p| p.summary.pool_uuid.clone());
                Some((client.clone(), expected_uuid))
            }
            BackendKind::Local { .. } => None,
        }
    }

    /// Apply a snapshot fetched asynchronously on a background thread without blocking the UI.
    /// Returns `true` if the poll was accepted, or `false` if discarded as stale.
    pub fn apply_remote_poll(
        &mut self,
        epoch: u64,
        result: Result<(BenchSnapshotResponse, u32), String>,
    ) -> bool {
        let BackendKind::Remote {
            cached,
            rtt_ms,
            last_error,
            poll_epoch,
            ..
        } = &mut self.backend
        else {
            return false;
        };
        if epoch != *poll_epoch {
            return false;
        }
        match result {
            Ok((fresh, ms)) => {
                // Only reject lower revisions from the SAME daemon instance; a changed
                // `instance_id` means the daemon restarted and reset its revision counter.
                let same_instance = !fresh.instance_id.is_empty()
                    && !cached.instance_id.is_empty()
                    && fresh.instance_id == cached.instance_id;
                if same_instance && fresh.revision != 0 && fresh.revision < cached.revision {
                    return false;
                }
                *rtt_ms = ms;
                *cached = Arc::new(fresh);
                *last_error = None;
                self.clamp_selected();
                true
            }
            Err(err) => {
                *last_error = Some(err);
                true
            }
        }
    }

    /// Apply a remote action response fetched asynchronously on a background thread.
    pub fn apply_remote_action_result(
        &mut self,
        result: Result<(opendrobo_proto::ActionResponse, u32), String>,
    ) -> Result<String, String> {
        let BackendKind::Remote {
            cached,
            rtt_ms,
            last_error,
            poll_epoch,
            ..
        } = &mut self.backend
        else {
            return Err("not in remote mode".into());
        };
        *poll_epoch = poll_epoch.wrapping_add(1);
        match result {
            Ok((resp, ms)) => {
                *rtt_ms = ms;
                *cached = Arc::new(resp.snapshot);
                *last_error = None;
                self.clamp_selected();
                if resp.ok {
                    Ok(resp.message)
                } else {
                    Err(resp.message)
                }
            }
            Err(err) => {
                *last_error = Some(err.clone());
                Err(err)
            }
        }
    }

    fn clamp_selected(&mut self) {
        let len = match &self.backend {
            BackendKind::Local { cached, .. } => cached.pools.len(),
            BackendKind::Remote { cached, .. } => cached.pools.len(),
        };
        if len == 0 {
            self.selected = 0;
        } else if self.selected >= len {
            self.selected = len - 1;
        }
    }

    pub fn tick(&mut self) {
        self.ticks = self.ticks.wrapping_add(1);
        if let BackendKind::Local { mgr, .. } = &mut self.backend {
            mgr.tick();
        }
    }

    /// Refresh snapshot from remote daemon (no-op for local mode).
    pub fn poll_remote(&mut self) {
        let Some((epoch, client)) = self.begin_remote_poll() else {
            return;
        };
        let t0 = Instant::now();
        let res = client.fetch_snapshot().map(|fresh| {
            let ms = (t0.elapsed().as_secs_f64() * 1000.0).round() as u32;
            (fresh, ms)
        });
        self.apply_remote_poll(epoch, res);
    }

    pub fn connection_state(&self) -> ConnectionState {
        match &self.backend {
            BackendKind::Local { mgr, .. } => ConnectionState::Local {
                host: mgr.host.clone(),
            },
            BackendKind::Remote {
                client,
                cached,
                rtt_ms,
                last_error,
                ..
            } => match last_error {
                None => ConnectionState::RemoteConnected {
                    host: cached.host.clone(),
                    url: client.base_url.clone(),
                    rtt_ms: *rtt_ms,
                },
                Some(err) => ConnectionState::RemoteError {
                    url: client.base_url.clone(),
                    error: err.clone(),
                },
            },
        }
    }

    pub fn snapshots(&self) -> (usize, u64, ConnectionState, Arc<BenchSnapshotResponse>) {
        let conn = self.connection_state();
        let snapshot = match &self.backend {
            BackendKind::Local { cached, .. } => Arc::clone(cached),
            BackendKind::Remote { cached, .. } => Arc::clone(cached),
        };
        (self.selected, self.ticks, conn, snapshot)
    }

    pub fn apply(&mut self, action: BenchAction) -> Result<String, String> {
        if let BenchAction::SelectPool(ix) = action {
            let len = match &self.backend {
                BackendKind::Local { cached, .. } => cached.pools.len(),
                BackendKind::Remote { cached, .. } => cached.pools.len(),
            };
            if ix >= len {
                return Err(format!("No pool index {ix}"));
            }
            self.selected = ix;
            if let BackendKind::Local { mgr, cached } = &mut self.backend {
                let _ = mgr.apply(Some(ix), BenchAction::SelectPool(ix));
                *cached = Arc::new(mgr.snapshot_response());
            }
            return Ok(format!("Selected pool #{ix}"));
        }

        let target_ix = self.selected;
        match &mut self.backend {
            BackendKind::Local { mgr, cached } => {
                let res = mgr
                    .apply(Some(target_ix), action)
                    .map_err(|e| e.to_string());
                *cached = Arc::new(mgr.snapshot_response());
                res
            }
            BackendKind::Remote {
                client,
                cached,
                rtt_ms,
                last_error,
                poll_epoch,
            } => {
                *poll_epoch = poll_epoch.wrapping_add(1);
                let expected_uuid = cached
                    .pools
                    .get(target_ix)
                    .map(|p| p.summary.pool_uuid.clone());
                let t0 = Instant::now();
                match client.send_action_for_pool(Some(target_ix), expected_uuid, action) {
                    Ok(resp) => {
                        *rtt_ms = (t0.elapsed().as_secs_f64() * 1000.0).round() as u32;
                        *cached = Arc::new(resp.snapshot);
                        *last_error = None;
                        self.clamp_selected();
                        if resp.ok {
                            Ok(resp.message)
                        } else {
                            Err(resp.message)
                        }
                    }
                    Err(err) => {
                        *last_error = Some(err.clone());
                        Err(err)
                    }
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use std::sync::{Arc, Mutex};

    use opendrobo_daemon::{LiveBenchManager, spawn_daemon};
    use opendrobo_proto::BayStatus;

    use super::*;

    #[test]
    fn bench_store_remote_mode_drives_live_daemon() {
        let td = tempfile::tempdir().unwrap();
        let mgr = LiveBenchManager::open_sandbox(&td.path().join("sandbox"), true).unwrap();
        let mut daemon = spawn_daemon(
            "127.0.0.1:0",
            Arc::new(Mutex::new(mgr)),
            Some("mac-to-basement2".into()),
        )
        .unwrap();

        let mut store =
            BenchStore::connect_remote(&daemon.base_url(), Some("mac-to-basement2".into()))
                .unwrap();
        assert!(store.is_remote());
        assert!(matches!(
            store.connection_state(),
            ConnectionState::RemoteConnected { .. }
        ));

        store
            .apply(BenchAction::InjectBitRot { bay: Some(0) })
            .unwrap();
        assert_eq!(store.snapshots().3.pools[0].bays[0].status, BayStatus::Warning);

        let healed = store.apply(BenchAction::ScrubAndHeal).unwrap();
        assert!(healed.contains("healed 1"), "{healed}");
        assert_eq!(store.snapshots().3.pools[0].bays[0].status, BayStatus::Healthy);

        daemon.shutdown();
    }

    #[test]
    fn stale_remote_poll_cannot_overwrite_newer_action_snapshot() {
        let td = tempfile::tempdir().unwrap();
        let mgr = LiveBenchManager::open_sandbox(&td.path().join("sandbox"), true).unwrap();
        let mut daemon = spawn_daemon(
            "127.0.0.1:0",
            Arc::new(Mutex::new(mgr)),
            Some("poll-race-tok".into()),
        )
        .unwrap();

        let mut store =
            BenchStore::connect_remote(&daemon.base_url(), Some("poll-race-tok".into())).unwrap();

        // 1. Start a poll before an action; capture its epoch and the pre-action snapshot.
        let (stale_epoch, poll_client) = store.begin_remote_poll().unwrap();
        let stale_snap = poll_client.fetch_snapshot().unwrap();
        assert_eq!(stale_snap.pools[0].bays[0].status, BayStatus::Healthy);

        // 2. User triggers an async remote action that mutates bay 0 to Warning and bumps revision.
        let (action_client, expected_uuid) = store.begin_remote_action().unwrap();
        let action_resp = action_client
            .send_action_for_pool(
                Some(0),
                expected_uuid,
                BenchAction::InjectBitRot { bay: Some(0) },
            )
            .unwrap();
        store
            .apply_remote_action_result(Ok((action_resp, 2)))
            .unwrap();
        assert_eq!(store.snapshots().3.pools[0].bays[0].status, BayStatus::Warning);

        // 3. The older poll now completes: epoch mismatch must discard it!
        assert!(!store.apply_remote_poll(stale_epoch, Ok((stale_snap.clone(), 5))));
        assert_eq!(store.snapshots().3.pools[0].bays[0].status, BayStatus::Warning);

        // 4. Even at the current epoch, a lower server revision from the SAME instance must be discarded!
        let (cur_epoch, _) = store.begin_remote_poll().unwrap();
        assert!(!store.apply_remote_poll(cur_epoch, Ok((stale_snap.clone(), 5))));
        assert_eq!(store.snapshots().3.pools[0].bays[0].status, BayStatus::Warning);

        // 5. After a daemon restart (different instance_id, revision reset to 1), the poll MUST be accepted!
        let mut restarted_snap = stale_snap;
        restarted_snap.instance_id = "new-daemon-boot-99".into();
        restarted_snap.revision = 1;
        assert!(store.apply_remote_poll(cur_epoch, Ok((restarted_snap, 3))));
        assert_eq!(store.snapshots().3.pools[0].bays[0].status, BayStatus::Healthy);

        daemon.shutdown();
    }
}
