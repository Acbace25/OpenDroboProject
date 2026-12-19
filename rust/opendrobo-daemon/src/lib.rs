//! OpenDrobo storage daemon, live pool manager, and HTTP/JSON remote client.

pub mod client;
pub mod manager;
pub mod server;

pub use client::RemoteBenchClient;
pub use manager::LiveBenchManager;
pub use server::{RunningDaemon, serve_blocking, spawn_daemon};
