//! Pure-Rust local/remote state store for the OpenDrobo Hardware Bench desktop app.

#[cfg(any(target_os = "macos", test))]
pub mod connection;
pub mod store;
pub mod theme;
