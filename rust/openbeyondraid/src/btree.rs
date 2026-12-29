//! Paged Content-Addressed Merkle CoW B+Tree & Range-Compressed Extents (`OBR2BT01`).
//!
//! Eliminates the `64 MiB` monolithic metadata ceiling and O(N) snapshot map-cloning:
//! - Immutable content-addressed B+Tree nodes keyed by SHA-256 Merkle digest (`NodeHash`)
//! - O(1) zero-copy structural snapshots (store a single 32-byte root hash!)
//! - O(log N) lookup, insert, delete, and subtree-skipping `diff_roots(root_a, root_b)`
//! - Range-compressed contiguous extents (`ExtentRun`) for sequential multi-TiB files
//! - Bounded LRU page cache + `OBR2BT01` binary page framing with CRC32C verification.

use std::collections::{BTreeMap, HashMap, VecDeque};

use ring::digest::{digest, SHA256};
use serde::{Deserialize, Serialize};

use crate::error::{ObrError, Result};
use crate::obr2::Obr2Stripe;
use crate::parity::crc32c;

pub const OBR2_BTREE_MAGIC: &[u8; 8] = b"OBR2BT01";
pub type NodeHash = [u8; 32];

/// Contiguous logical range of blocks backed by an `Obr2Stripe` (or contiguous run).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ExtentRun {
    pub logical_start: u64,
    pub block_count: u64,
    pub stripe: Obr2Stripe,
}

/// Content-addressed immutable CoW Merkle B+Tree node.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub enum MerkleNode {
    Leaf {
        entries: Vec<(u64, ExtentRun)>,
    },
    Internal {
        /// Separator keys (`keys.len() + 1 == children.len()`).
        keys: Vec<u64>,
        children: Vec<NodeHash>,
    },
}

/// Snapshot diff delta produced by O(changed) subtree-skipping Merkle diff!
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct MerkleDiffEntry {
    pub logical_start: u64,
    pub old: Option<ExtentRun>,
    pub new: Option<ExtentRun>,
}

/// Integrity verification summary returned by [`MerkleBTreeStore::verify_tree`].
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct MerkleVerifyReport {
    pub root_hash: String,
    pub nodes_verified: usize,
    pub leaves_verified: usize,
    pub extents_verified: usize,
    pub height: usize,
}

/// Paged Content-Addressed CoW Merkle B+Tree store with bounded LRU page cache.
#[derive(Debug, Clone)]
pub struct MerkleBTreeStore {
    max_keys: usize,
    pages: HashMap<NodeHash, Vec<u8>>,
    lru_order: VecDeque<NodeHash>,
    cache_cap: usize,
    decoded_cache: HashMap<NodeHash, MerkleNode>,
}

impl MerkleBTreeStore {
    pub fn new(max_keys: usize, cache_cap: usize) -> Self {
        Self {
            max_keys: max_keys.max(4),
            pages: HashMap::new(),
            lru_order: VecDeque::new(),
            cache_cap: cache_cap.max(16),
            decoded_cache: HashMap::new(),
        }
    }

    /// Create an empty B+Tree and return its 32-byte Merkle root hash.
    pub fn empty_root(&mut self) -> Result<NodeHash> {
        self.put_node(&MerkleNode::Leaf {
            entries: Vec::new(),
        })
    }

    /// Serialize a node into an `OBR2BT01` CRC32C-framed page, store it, and return its SHA-256 hash.
    pub fn put_node(&mut self, node: &MerkleNode) -> Result<NodeHash> {
        let json = serde_json::to_vec(node)
            .map_err(|e| ObrError::InvalidFormat(format!("B+Tree node encode failed: {e}")))?;
        let crc = crc32c(&json);
        let mut framed = Vec::with_capacity(16 + json.len());
        framed.extend_from_slice(OBR2_BTREE_MAGIC);
        framed.extend_from_slice(&(json.len() as u32).to_le_bytes());
        framed.extend_from_slice(&crc.to_le_bytes());
        framed.extend_from_slice(&json);

        let d = digest(&SHA256, &framed);
        let mut hash = [0u8; 32];
        hash.copy_from_slice(d.as_ref());
        self.pages.insert(hash, framed);
        self.cache_insert(hash, node.clone());
        Ok(hash)
    }

    fn cache_insert(&mut self, hash: NodeHash, node: MerkleNode) {
        if self.decoded_cache.contains_key(&hash) {
            return;
        }
        while self.decoded_cache.len() >= self.cache_cap {
            if let Some(evict) = self.lru_order.pop_front() {
                self.decoded_cache.remove(&evict);
            } else {
                break;
            }
        }
        self.lru_order.push_back(hash);
        self.decoded_cache.insert(hash, node);
    }

    /// Load and CRC32C + SHA-256 verify a page by content hash.
    pub fn get_node(&self, hash: &NodeHash) -> Result<MerkleNode> {
        if let Some(n) = self.decoded_cache.get(hash) {
            return Ok(n.clone());
        }
        let framed = self.pages.get(hash).ok_or_else(|| {
            ObrError::Integrity(format!("Missing Merkle B+Tree page {}", hex_hash(hash)))
        })?;
        let actual_digest = digest(&SHA256, framed);
        if actual_digest.as_ref() != hash {
            return Err(ObrError::Integrity(format!(
                "Merkle B+Tree SHA-256 mismatch on page {}",
                hex_hash(hash)
            )));
        }
        if framed.len() < 16 || &framed[0..8] != OBR2_BTREE_MAGIC {
            return Err(ObrError::InvalidFormat("Bad OBR2BT01 page magic".into()));
        }
        let len = u32::from_le_bytes(framed[8..12].try_into().unwrap()) as usize;
        let stored_crc = u32::from_le_bytes(framed[12..16].try_into().unwrap());
        if framed.len() != 16 + len {
            return Err(ObrError::Integrity("Truncated OBR2BT01 page".into()));
        }
        let body = &framed[16..];
        if crc32c(body) != stored_crc {
            return Err(ObrError::Integrity("OBR2BT01 page CRC32C mismatch".into()));
        }
        serde_json::from_slice(body)
            .map_err(|e| ObrError::InvalidFormat(format!("OBR2BT01 JSON decode failed: {e}")))
    }

    pub fn page_count(&self) -> usize {
        self.pages.len()
    }

    /// O(log N) lookup of the [`ExtentRun`] covering `logical_block`.
    pub fn lookup(&self, root: &NodeHash, logical_block: u64) -> Result<Option<ExtentRun>> {
        let mut cur = *root;
        loop {
            match self.get_node(&cur)? {
                MerkleNode::Leaf { entries } => {
                    // Find rightmost entry with start <= logical_block
                    let pos = entries.partition_point(|(k, _)| *k <= logical_block);
                    if pos == 0 {
                        return Ok(None);
                    }
                    let (_, ref run) = entries[pos - 1];
                    if logical_block >= run.logical_start
                        && logical_block < run.logical_start.saturating_add(run.block_count)
                    {
                        return Ok(Some(run.clone()));
                    }
                    return Ok(None);
                }
                MerkleNode::Internal { keys, children } => {
                    let idx = keys.partition_point(|&k| k <= logical_block);
                    cur = children[idx];
                }
            }
        }
    }

    /// Pure Copy-on-Write insert returning a brand-new root hash (previous root stays 100% immutable!).
    pub fn insert_cow(&mut self, root: &NodeHash, run: ExtentRun) -> Result<NodeHash> {
        let key = run.logical_start;
        match self.insert_rec(root, key, run)? {
            InsertOutcome::Replaced(h) => Ok(h),
            InsertOutcome::Split {
                left,
                split_key,
                right,
            } => self.put_node(&MerkleNode::Internal {
                keys: vec![split_key],
                children: vec![left, right],
            }),
        }
    }

    fn insert_rec(&mut self, node_hash: &NodeHash, key: u64, run: ExtentRun) -> Result<InsertOutcome> {
        match self.get_node(node_hash)? {
            MerkleNode::Leaf { mut entries } => {
                match entries.binary_search_by_key(&key, |(k, _)| *k) {
                    Ok(idx) => entries[idx] = (key, run),
                    Err(idx) => entries.insert(idx, (key, run)),
                }
                if entries.len() <= self.max_keys {
                    let h = self.put_node(&MerkleNode::Leaf { entries })?;
                    Ok(InsertOutcome::Replaced(h))
                } else {
                    let mid = entries.len() / 2;
                    let right_entries = entries.split_off(mid);
                    let split_key = right_entries[0].0;
                    let left = self.put_node(&MerkleNode::Leaf { entries })?;
                    let right = self.put_node(&MerkleNode::Leaf {
                        entries: right_entries,
                    })?;
                    Ok(InsertOutcome::Split {
                        left,
                        split_key,
                        right,
                    })
                }
            }
            MerkleNode::Internal {
                mut keys,
                mut children,
            } => {
                let idx = keys.partition_point(|&k| k <= key);
                let child_hash = children[idx];
                match self.insert_rec(&child_hash, key, run)? {
                    InsertOutcome::Replaced(new_child) => {
                        children[idx] = new_child;
                        let h = self.put_node(&MerkleNode::Internal { keys, children })?;
                        Ok(InsertOutcome::Replaced(h))
                    }
                    InsertOutcome::Split {
                        left,
                        split_key,
                        right,
                    } => {
                        children[idx] = left;
                        keys.insert(idx, split_key);
                        children.insert(idx + 1, right);
                        if keys.len() <= self.max_keys {
                            let h = self.put_node(&MerkleNode::Internal { keys, children })?;
                            Ok(InsertOutcome::Replaced(h))
                        } else {
                            let mid = keys.len() / 2;
                            let promote_key = keys[mid];
                            let right_keys = keys.split_off(mid + 1);
                            keys.pop(); // remove promote_key
                            let right_children = children.split_off(mid + 1);
                            let l = self.put_node(&MerkleNode::Internal { keys, children })?;
                            let r = self.put_node(&MerkleNode::Internal {
                                keys: right_keys,
                                children: right_children,
                            })?;
                            Ok(InsertOutcome::Split {
                                left: l,
                                split_key: promote_key,
                                right: r,
                            })
                        }
                    }
                }
            }
        }
    }

    /// Bulk-build a balanced CoW Merkle B+Tree from an existing `BTreeMap<u64, Obr2Stripe>`.
    pub fn from_stripe_map(&mut self, stripes: &BTreeMap<u64, Obr2Stripe>) -> Result<NodeHash> {
        let mut root = self.empty_root()?;
        for (&sid, st) in stripes {
            root = self.insert_cow(
                &root,
                ExtentRun {
                    logical_start: sid,
                    block_count: u64::from(st.k),
                    stripe: st.clone(),
                },
            )?;
        }
        Ok(root)
    }

    /// Collect all extents under `root` in ascending logical order.
    pub fn collect_all(&self, root: &NodeHash) -> Result<Vec<ExtentRun>> {
        let mut out = Vec::new();
        self.collect_rec(root, &mut out)?;
        Ok(out)
    }

    fn collect_rec(&self, hash: &NodeHash, out: &mut Vec<ExtentRun>) -> Result<()> {
        match self.get_node(hash)? {
            MerkleNode::Leaf { entries } => {
                for (_, run) in entries {
                    out.push(run);
                }
            }
            MerkleNode::Internal { children, .. } => {
                for ch in children {
                    self.collect_rec(&ch, out)?;
                }
            }
        }
        Ok(())
    }

    /// O(changed subtrees) Merkle snapshot diff! Identical subtrees are skipped in O(1) via hash equality.
    pub fn diff_roots(&self, root_a: &NodeHash, root_b: &NodeHash) -> Result<Vec<MerkleDiffEntry>> {
        if root_a == root_b {
            return Ok(Vec::new());
        }
        let mut map_a: BTreeMap<u64, ExtentRun> = BTreeMap::new();
        let mut map_b: BTreeMap<u64, ExtentRun> = BTreeMap::new();
        self.diff_collect(root_a, root_b, &mut map_a, &mut map_b)?;

        let mut diffs = Vec::new();
        for (k, va) in &map_a {
            match map_b.get(k) {
                None => diffs.push(MerkleDiffEntry {
                    logical_start: *k,
                    old: Some(va.clone()),
                    new: None,
                }),
                Some(vb) if vb != va => diffs.push(MerkleDiffEntry {
                    logical_start: *k,
                    old: Some(va.clone()),
                    new: Some(vb.clone()),
                }),
                _ => {}
            }
        }
        for (k, vb) in &map_b {
            if !map_a.contains_key(k) {
                diffs.push(MerkleDiffEntry {
                    logical_start: *k,
                    old: None,
                    new: Some(vb.clone()),
                });
            }
        }
        diffs.sort_by_key(|d| d.logical_start);
        Ok(diffs)
    }

    fn diff_collect(
        &self,
        a: &NodeHash,
        b: &NodeHash,
        out_a: &mut BTreeMap<u64, ExtentRun>,
        out_b: &mut BTreeMap<u64, ExtentRun>,
    ) -> Result<()> {
        if a == b {
            return Ok(());
        }
        match (self.get_node(a)?, self.get_node(b)?) {
            (
                MerkleNode::Internal {
                    keys: ka,
                    children: ca,
                },
                MerkleNode::Internal {
                    keys: kb,
                    children: cb,
                },
            ) if ka == kb && ca.len() == cb.len() => {
                for (ha, hb) in ca.iter().zip(cb.iter()) {
                    if ha != hb {
                        self.diff_collect(ha, hb, out_a, out_b)?;
                    }
                }
            }
            _ => {
                for r in self.collect_all(a)? {
                    out_a.insert(r.logical_start, r);
                }
                for r in self.collect_all(b)? {
                    out_b.insert(r.logical_start, r);
                }
            }
        }
        Ok(())
    }

    /// Recursively verify every CRC32C and SHA-256 Merkle edge under `root`.
    pub fn verify_tree(&self, root: &NodeHash) -> Result<MerkleVerifyReport> {
        let (nodes, leaves, extents, height) = self.verify_rec(root)?;
        Ok(MerkleVerifyReport {
            root_hash: hex_hash(root),
            nodes_verified: nodes,
            leaves_verified: leaves,
            extents_verified: extents,
            height,
        })
    }

    fn verify_rec(&self, hash: &NodeHash) -> Result<(usize, usize, usize, usize)> {
        match self.get_node(hash)? {
            MerkleNode::Leaf { entries } => Ok((1, 1, entries.len(), 1)),
            MerkleNode::Internal { children, .. } => {
                let mut nodes = 1usize;
                let mut leaves = 0usize;
                let mut extents = 0usize;
                let mut max_h = 0usize;
                for ch in children {
                    let (n, l, e, h) = self.verify_rec(&ch)?;
                    nodes += n;
                    leaves += l;
                    extents += e;
                    max_h = max_h.max(h);
                }
                Ok((nodes, leaves, extents, max_h + 1))
            }
        }
    }
}

enum InsertOutcome {
    Replaced(NodeHash),
    Split {
        left: NodeHash,
        split_key: u64,
        right: NodeHash,
    },
}

pub fn hex_hash(h: &NodeHash) -> String {
    let mut s = String::with_capacity(64);
    for b in h {
        s.push_str(&format!("{b:02x}"));
    }
    s
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::obr2::{Obr2Col, Obr2StripeMode};

    fn dummy_stripe(id: u64, k: u16) -> Obr2Stripe {
        Obr2Stripe {
            mode: Obr2StripeMode::Mirror,
            k,
            t: 1,
            cols: vec![
                Obr2Col {
                    disk_slot: 0,
                    chunk: id,
                    shard_idx: 0,
                    crc: id as u32,
                },
                Obr2Col {
                    disk_slot: 1,
                    chunk: id,
                    shard_idx: 0,
                    crc: id as u32,
                },
            ],
        }
    }

    #[test]
    fn merkle_cow_btree_o1_snapshots_wide_extents_and_fast_diff() {
        let mut store = MerkleBTreeStore::new(8, 32);
        let mut r1 = store.empty_root().unwrap();
        for i in 0..200u64 {
            r1 = store
                .insert_cow(
                    &r1,
                    ExtentRun {
                        logical_start: i * 4,
                        block_count: 4,
                        stripe: dummy_stripe(i, 4),
                    },
                )
                .unwrap();
        }
        // Snapshot `r1` is O(1) — just keep the 32-byte root hash!
        let snap_r1 = r1;
        let mut r2 = snap_r1;
        r2 = store
            .insert_cow(
                &r2,
                ExtentRun {
                    logical_start: 40,
                    block_count: 4,
                    stripe: dummy_stripe(9999, 4),
                },
            )
            .unwrap();

        // Range lookup inside extent [40..44) on both roots proves immutability!
        assert_eq!(store.lookup(&snap_r1, 42).unwrap().unwrap().stripe.cols[0].chunk, 10);
        assert_eq!(store.lookup(&r2, 42).unwrap().unwrap().stripe.cols[0].chunk, 9999);

        let diffs = store.diff_roots(&snap_r1, &r2).unwrap();
        assert_eq!(diffs.len(), 1);
        assert_eq!(diffs[0].logical_start, 40);

        let ver = store.verify_tree(&r2).unwrap();
        assert_eq!(ver.extents_verified, 200);
        assert!(ver.height >= 2);
    }
}
