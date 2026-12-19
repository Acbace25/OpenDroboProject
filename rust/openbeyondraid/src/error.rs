//! Error types for OpenBeyondRAID (`OBR1` & `OBR2`).

use std::fmt;
use std::io;

/// Result alias for OpenBeyondRAID operations.
pub type Result<T> = std::result::Result<T, ObrError>;

/// Unified error type across OBR1, OBR2, parity math, locking, and NBD.
#[derive(Debug)]
pub enum ObrError {
    /// Underlying filesystem / disk I/O error.
    Io(io::Error),
    /// Pool handle was opened read-only and refuses mutations.
    ReadOnly(String),
    /// A superblock publication failed partway; on-disk state may be ambiguous until reopened.
    AmbiguousCommit(String),
    /// Operation prohibited by application policy (e.g., physical read-only or `--open` sandbox guard).
    PolicyBlocked(String),
    /// Pool handle is closed / unavailable.
    Closed(String),
    /// One or more member disks are exclusively locked by another handle or process.
    Locked(String),
    /// Divergent metadata detected at the highest valid generation across disks.
    SplitBrain { generation: u64, detail: String },
    /// Not enough free physical chunks or metadata capacity to satisfy allocation.
    NoSpace(String),
    /// Malformed or incompatible disk header, superblock, or metadata page.
    InvalidFormat(String),
    /// End-to-end CRC32C bit-rot or unrecoverable erasure error.
    Integrity(String),
    /// Requested logical stripe is unallocated / trimmed.
    Unallocated(u64),
    /// Invalid caller parameter or unsupported configuration.
    InvalidArgument(String),
    /// Byte-addressable I/O overlaps a multi-block (`k > 1`) stripe.
    MultiBlockOverlap { stripe_id: u64, k: usize },
    /// Simulated AC power loss injected by a test write hook.
    SimulatedPowerCut(String),
}

impl ObrError {
    /// True if a mutation may have partially published a new root on at least one member disk.
    pub fn is_ambiguous_commit(&self) -> bool {
        matches!(self, Self::AmbiguousCommit(_) | Self::SimulatedPowerCut(_))
    }
}

impl fmt::Display for ObrError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Io(e) => write!(f, "I/O error: {e}"),
            Self::ReadOnly(msg) => write!(f, "read-only pool: {msg}"),
            Self::AmbiguousCommit(msg) => write!(f, "ambiguous commit (pool fenced): {msg}"),
            Self::PolicyBlocked(msg) => write!(f, "blocked by policy: {msg}"),
            Self::Closed(msg) => write!(f, "pool closed: {msg}"),
            Self::Locked(msg) => write!(f, "member already locked: {msg}"),
            Self::SplitBrain { generation, detail } => {
                write!(f, "split-brain at generation {generation}: {detail}")
            }
            Self::NoSpace(msg) => write!(f, "no space left on pool: {msg}"),
            Self::InvalidFormat(msg) => write!(f, "invalid format: {msg}"),
            Self::Integrity(msg) => write!(f, "integrity error: {msg}"),
            Self::Unallocated(id) => write!(f, "stripe {id} is unallocated / trimmed"),
            Self::InvalidArgument(msg) => write!(f, "invalid argument: {msg}"),
            Self::MultiBlockOverlap { stripe_id, k } => {
                write!(f, "byte I/O cannot address multi-block stripe {stripe_id} (k={k})")
            }
            Self::SimulatedPowerCut(msg) => write!(f, "simulated power cut: {msg}"),
        }
    }
}

impl std::error::Error for ObrError {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        match self {
            Self::Io(e) => Some(e),
            _ => None,
        }
    }
}

impl From<io::Error> for ObrError {
    fn from(err: io::Error) -> Self {
        Self::Io(err)
    }
}

impl From<serde_json::Error> for ObrError {
    fn from(err: serde_json::Error) -> Self {
        Self::InvalidFormat(format!("JSON metadata error: {err}"))
    }
}
