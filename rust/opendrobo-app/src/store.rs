//! Unified local + remote backend store for the GPUI Hardware Bench.
//!
//! Renders identically from [`PoolSnapshot`] whether backed by an in-process
//! [`LiveBenchManager`] or a remote `opendrobo-daemon` over Tailscale HTTP/JSON.

use std::path::{Path, PathBuf};
use std::time::Instant;

use opendrobo_daemon::{LiveBenchManager, RemoteBenchClient};
use opendrobo_proto::{BenchAction, BenchSnapshotResponse, PoolSnapshot};

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ConnectionState {
    Local { host: String },
    RemoteConnected { host: String, url: String, rtt_ms: u32 },
    RemoteError { url: String, error: String },
}

enum BackendKind {
    Local {
        mgr: LiveBenchManager,
        cached: BenchSnapshotResponse,
    },
    Remote {
        client: RemoteBenchClient,
        cached: BenchSnapshotResponse,
        rtt_ms: u32,
        last_error: Option<String>,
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
        let cached = mgr.snapshot_response();
        Ok(Self {
            selected: mgr.selected,
            backend: BackendKind::Local { mgr, cached },
            ticks: 0,
        })
    }

    pub fn open_local_disks(paths: &[PathBuf], read_only: bool) -> Result<Self, String> {
        let mut mgr =
            LiveBenchManager::open_custom_disks(paths, read_only).map_err(|e| e.to_string())?;
        let cached = mgr.snapshot_response();
        Ok(Self {
            selected: mgr.selected,
            backend: BackendKind::Local { mgr, cached },
            ticks: 0,
        })
    }

    pub fn connect_remote(base_url: &str, token: Option<String>) -> Result<Self, String> {
        let client = RemoteBenchClient::new(base_url, token)?;
        let t0 = Instant::now();
        let cached = client.fetch_snapshot()?;
        let rtt_ms = (t0.elapsed().as_secs_f64() * 1000.0).round() as u32;
        let selected = cached.selected;
        Ok(Self {
            selected,
            backend: BackendKind::Remote {
                client,
                cached,
                rtt_ms,
                last_error: None,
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

    /// Apply a snapshot fetched asynchronously on a background thread without blocking the UI.
    pub fn apply_remote_poll(&mut self, result: Result<(BenchSnapshotResponse, u32), String>) {
        let BackendKind::Remote {
            cached,
            rtt_ms,
            last_error,
            ..
        } = &mut self.backend
        else {
            return;
        };
        match result {
            Ok((fresh, ms)) => {
                *rtt_ms = ms;
                *cached = fresh;
                *last_error = None;
                self.clamp_selected();
            }
            Err(err) => {
                *last_error = Some(err);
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
            ..
        } = &mut self.backend
        else {
            return Err("not in remote mode".into());
        };
        match result {
            Ok((resp, ms)) => {
                *rtt_ms = ms;
                *cached = resp.snapshot;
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
        let BackendKind::Remote {
            client,
            cached,
            rtt_ms,
            last_error,
        } = &mut self.backend
        else {
            return;
        };
        let t0 = Instant::now();
        match client.fetch_snapshot() {
            Ok(fresh) => {
                *rtt_ms = (t0.elapsed().as_secs_f64() * 1000.0).round() as u32;
                *cached = fresh;
                if self.selected >= cached.pools.len() && !cached.pools.is_empty() {
                    self.selected = 0;
                }
                *last_error = None;
            }
            Err(err) => {
                *last_error = Some(err);
            }
        }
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

    pub fn snapshots(&self) -> (usize, u64, ConnectionState, Vec<PoolSnapshot>) {
        let conn = self.connection_state();
        let pools = match &self.backend {
            BackendKind::Local { cached, .. } => cached.pools.clone(),
            BackendKind::Remote { cached, .. } => cached.pools.clone(),
        };
        (self.selected, self.ticks, conn, pools)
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
                *cached = mgr.snapshot_response();
            }
            return Ok(format!("Selected pool #{ix}"));
        }

        let target_ix = self.selected;
        match &mut self.backend {
            BackendKind::Local { mgr, cached } => {
                let res = mgr
                    .apply(Some(target_ix), action)
                    .map_err(|e| e.to_string());
                *cached = mgr.snapshot_response();
                res
            }
            BackendKind::Remote {
                client,
                cached,
                rtt_ms,
                last_error,
            } => {
                let t0 = Instant::now();
                match client.send_action(Some(target_ix), action) {
                    Ok(resp) => {
                        *rtt_ms = (t0.elapsed().as_secs_f64() * 1000.0).round() as u32;
                        *cached = resp.snapshot;
                        *last_error = None;
                        if cached.pools.is_empty() {
                            self.selected = 0;
                        } else if self.selected >= cached.pools.len() {
                            self.selected = cached.pools.len() - 1;
                        }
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
        let mgr = LiveBenchManager::open_sandbox(td.path(), true).unwrap();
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
        assert_eq!(store.snapshots().3[0].bays[0].status, BayStatus::Warning);

        let healed = store.apply(BenchAction::ScrubAndHeal).unwrap();
        assert!(healed.contains("healed 1"), "{healed}");
        assert_eq!(store.snapshots().3[0].bays[0].status, BayStatus::Healthy);

        daemon.shutdown();
    }
}
