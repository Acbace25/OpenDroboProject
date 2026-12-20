//! OpenDrobo storage daemon, live pool manager, read-only Drobo 5D SG_IO provider, and HTTP/JSON client.

pub mod client;
pub mod drobo5d_ro;
pub mod manager;
pub mod server;

pub use client::RemoteBenchClient;
pub use drobo5d_ro::{
    DiscoveredDroboSg, MockDrobo5dTransport, PhysicalDrobo5dProvider, ReadOnlyScsiCmd,
    ScsiReadOnlyTransport, discover_linux_drobo_sg,
};
#[cfg(target_os = "linux")]
pub use drobo5d_ro::LinuxSgIoReadOnly;
pub use manager::{BenchTarget, LiveBenchManager, default_sandbox_dir};
pub use server::{RunningDaemon, serve_blocking, spawn_daemon, spawn_daemon_with_deadline};
