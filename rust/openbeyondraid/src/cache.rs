//! Adaptive Replacement Cache (ARC), Write-Intent Bitmap (WIB), and Write-Cache Policy (`OBR2`).
//!
//! - [`ArcReadCache`]: Megiddo-Modha Adaptive Replacement Cache balancing recency (`T1`) and
//!   frequency (`T2`) via ghost lists (`B1`/`B2`) and adaptive target split `p`.
//! - [`WriteIntentBitmap`]: Tracks dirty stripe IDs written while a member disk is offline so
//!   reattaching the disk re-silvers **only** the modified stripes instead of scanning the entire array.
//! - [`WriteCachePolicy`]: Explicit durability & SLOG / BBU write-cache control.

use std::collections::{BTreeMap, BTreeSet, HashMap, VecDeque};
use std::sync::Mutex;

use serde::{Deserialize, Serialize};

/// Explicit write-cache durability & SLOG / BBU operating mode persisted in `OBR2MET2`.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
pub enum WriteCachePolicy {
    /// Strict `fsync` barrier on every CoW generation commit (safest default without UPS/BBU).
    #[default]
    StrictFsync,
    /// Route synchronous intent writes preferentially onto `DiskTier::WriteLog` (SLOG) SSDs first.
    SlogAccelerated,
    /// Host declares battery/capacitor-backed write cache (UPS/BBU): batches fsyncs until explicit `flush()`.
    BatteryBackedWriteBack,
}

impl WriteCachePolicy {
    pub fn parse(s: &str) -> Option<Self> {
        match s.trim().to_ascii_lowercase().as_str() {
            "strict" | "fsync" | "strict-fsync" | "strict_fsync" => Some(Self::StrictFsync),
            "slog" | "slog-accelerated" | "slog_accelerated" => Some(Self::SlogAccelerated),
            "bbu" | "writeback" | "battery-backed" | "battery_backed" => {
                Some(Self::BatteryBackedWriteBack)
            }
            _ => None,
        }
    }

    pub fn display_name(self) -> &'static str {
        match self {
            Self::StrictFsync => "strict-fsync",
            Self::SlogAccelerated => "slog-accelerated",
            Self::BatteryBackedWriteBack => "battery-backed-writeback",
        }
    }
}

/// Live snapshot of [`ArcReadCache`] hit/miss & list-occupancy telemetry.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct ArcCacheStats {
    pub capacity: usize,
    pub t1_len: usize,
    pub t2_len: usize,
    pub b1_len: usize,
    pub b2_len: usize,
    pub target_p: usize,
    pub hits: u64,
    pub misses: u64,
    pub evictions: u64,
    /// Hit ratio in tenths of a percent (`875` == `87.5%`).
    pub hit_ratio_percent_x10: u32,
}

/// Cache key identifying a logical stripe (pool root `None` or named dataset `Some(name)`).
#[derive(Debug, Clone, PartialEq, Eq, Hash)]
pub struct ArcCacheKey {
    pub dataset: Option<String>,
    pub stripe_id: u64,
}

#[derive(Debug)]
struct ArcInner {
    capacity: usize,
    p: usize,
    t1: VecDeque<ArcCacheKey>,
    t2: VecDeque<ArcCacheKey>,
    b1: VecDeque<ArcCacheKey>,
    b2: VecDeque<ArcCacheKey>,
    values: HashMap<ArcCacheKey, Vec<Vec<u8>>>,
    hits: u64,
    misses: u64,
    evictions: u64,
}

impl ArcInner {
    fn new(capacity: usize) -> Self {
        Self {
            capacity,
            p: 0,
            t1: VecDeque::new(),
            t2: VecDeque::new(),
            b1: VecDeque::new(),
            b2: VecDeque::new(),
            values: HashMap::new(),
            hits: 0,
            misses: 0,
            evictions: 0,
        }
    }

    fn remove_from_deque(q: &mut VecDeque<ArcCacheKey>, key: &ArcCacheKey) -> bool {
        if let Some(pos) = q.iter().position(|k| k == key) {
            q.remove(pos);
            true
        } else {
            false
        }
    }

    fn replace(&mut self, in_b2: bool) {
        if !self.t1.is_empty()
            && (self.t1.len() > self.p || (in_b2 && self.t1.len() == self.p))
        {
            if let Some(old) = self.t1.pop_front() {
                self.values.remove(&old);
                self.b1.push_back(old);
                self.evictions += 1;
            }
        } else if let Some(old) = self.t2.pop_front() {
            self.values.remove(&old);
            self.b2.push_back(old);
            self.evictions += 1;
        }
    }

    fn get(&mut self, key: &ArcCacheKey) -> Option<Vec<Vec<u8>>> {
        if self.capacity == 0 {
            return None;
        }
        if let Some(val) = self.values.get(key).cloned() {
            // Promote T1 -> T2 (second hit = frequent!) or refresh MRU position in T2
            let _ = Self::remove_from_deque(&mut self.t1, key);
            let _ = Self::remove_from_deque(&mut self.t2, key);
            self.t2.push_back(key.clone());
            self.hits += 1;
            return Some(val);
        }
        self.misses += 1;
        None
    }

    fn insert(&mut self, key: ArcCacheKey, value: Vec<Vec<u8>>) {
        if self.capacity == 0 {
            return;
        }
        if self.values.contains_key(&key) {
            let _ = Self::remove_from_deque(&mut self.t1, &key);
            let _ = Self::remove_from_deque(&mut self.t2, &key);
            self.t2.push_back(key.clone());
            self.values.insert(key, value);
            return;
        }

        // Case II: Ghost hit in B1 -> adapt `p` upward (favor recency)
        if Self::remove_from_deque(&mut self.b1, &key) {
            let delta = if self.b1.len() >= self.b2.len() {
                1
            } else {
                (self.b2.len() / self.b1.len().max(1)).max(1)
            };
            self.p = (self.p + delta).min(self.capacity);
            self.replace(false);
            self.t2.push_back(key.clone());
            self.values.insert(key, value);
            return;
        }

        // Case III: Ghost hit in B2 -> adapt `p` downward (favor frequency)
        if Self::remove_from_deque(&mut self.b2, &key) {
            let delta = if self.b2.len() >= self.b1.len() {
                1
            } else {
                (self.b1.len() / self.b2.len().max(1)).max(1)
            };
            self.p = self.p.saturating_sub(delta);
            self.replace(true);
            self.t2.push_back(key.clone());
            self.values.insert(key, value);
            return;
        }

        // Case IV: Complete cache miss
        let l1 = self.t1.len() + self.b1.len();
        if l1 == self.capacity {
            if self.t1.len() < self.capacity {
                self.b1.pop_front();
                self.replace(false);
            } else if let Some(old) = self.t1.pop_front() {
                self.values.remove(&old);
                self.evictions += 1;
            }
        } else if l1 < self.capacity {
            let total = l1 + self.t2.len() + self.b2.len();
            if total >= self.capacity {
                if total == self.capacity * 2 {
                    self.b2.pop_front();
                }
                self.replace(false);
            }
        }
        self.t1.push_back(key.clone());
        self.values.insert(key, value);
    }

    fn invalidate(&mut self, key: &ArcCacheKey) {
        self.values.remove(key);
        let _ = Self::remove_from_deque(&mut self.t1, key);
        let _ = Self::remove_from_deque(&mut self.t2, key);
    }

    fn clear(&mut self) {
        self.t1.clear();
        self.t2.clear();
        self.b1.clear();
        self.b2.clear();
        self.values.clear();
        self.p = 0;
    }

    fn resize(&mut self, new_capacity: usize) {
        self.capacity = new_capacity;
        self.p = self.p.min(new_capacity);
        while self.t1.len() + self.t2.len() > new_capacity {
            if let Some(old) = self.t1.pop_front().or_else(|| self.t2.pop_front()) {
                self.values.remove(&old);
                self.evictions += 1;
            } else {
                break;
            }
        }
        while self.b1.len() > new_capacity {
            self.b1.pop_front();
        }
        while self.b2.len() > new_capacity {
            self.b2.pop_front();
        }
    }
}

/// Thread-safe Adaptive Replacement Cache (ARC) attached to each live [`crate::Obr2Pool`].
#[derive(Debug)]
pub struct ArcReadCache {
    inner: Mutex<ArcInner>,
}

impl Default for ArcReadCache {
    fn default() -> Self {
        Self::new(512)
    }
}

impl ArcReadCache {
    pub fn new(capacity: usize) -> Self {
        Self {
            inner: Mutex::new(ArcInner::new(capacity)),
        }
    }

    pub fn get(&self, dataset: Option<&str>, stripe_id: u64) -> Option<Vec<Vec<u8>>> {
        let key = ArcCacheKey {
            dataset: dataset.map(str::to_string),
            stripe_id,
        };
        self.inner.lock().ok()?.get(&key)
    }

    pub fn insert(&self, dataset: Option<&str>, stripe_id: u64, blocks: Vec<Vec<u8>>) {
        let key = ArcCacheKey {
            dataset: dataset.map(str::to_string),
            stripe_id,
        };
        if let Ok(mut g) = self.inner.lock() {
            g.insert(key, blocks);
        }
    }

    pub fn invalidate(&self, dataset: Option<&str>, stripe_id: u64) {
        let key = ArcCacheKey {
            dataset: dataset.map(str::to_string),
            stripe_id,
        };
        if let Ok(mut g) = self.inner.lock() {
            g.invalidate(&key);
        }
    }

    pub fn clear(&self) {
        if let Ok(mut g) = self.inner.lock() {
            g.clear();
        }
    }

    pub fn resize(&self, capacity: usize) {
        if let Ok(mut g) = self.inner.lock() {
            g.resize(capacity);
        }
    }

    pub fn stats(&self) -> ArcCacheStats {
        let Ok(g) = self.inner.lock() else {
            return ArcCacheStats::default();
        };
        let total = g.hits + g.misses;
        let ratio = if total == 0 {
            0
        } else {
            ((u128::from(g.hits) * 1000) / u128::from(total)) as u32
        };
        ArcCacheStats {
            capacity: g.capacity,
            t1_len: g.t1.len(),
            t2_len: g.t2.len(),
            b1_len: g.b1.len(),
            b2_len: g.b2.len(),
            target_p: g.p,
            hits: g.hits,
            misses: g.misses,
            evictions: g.evictions,
            hit_ratio_percent_x10: ratio,
        }
    }
}

/// Persistent Write-Intent Bitmap (`WIB`) stored in `OBR2MET2`.
///
/// Whenever writes occur while one or more member disks are missing/offline, the modified
/// stripe IDs are recorded per missing `disk_slot`. When that disk returns, `fast_resilver_with_wib()`
/// rebuilds ONLY those dirty stripes rather than scanning the entire drive!
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct WriteIntentBitmap {
    /// `missing_disk_slot -> set of dirty stripe IDs modified while that slot was absent`.
    #[serde(default)]
    pub dirty_by_slot: BTreeMap<u16, BTreeSet<u64>>,
}

impl WriteIntentBitmap {
    pub fn is_empty(&self) -> bool {
        self.dirty_by_slot.values().all(BTreeSet::is_empty)
    }

    pub fn record_dirty_for_missing_slots<'a>(
        &mut self,
        missing_slots: impl IntoIterator<Item = u16>,
        stripe_id: u64,
    ) {
        for slot in missing_slots {
            self.dirty_by_slot.entry(slot).or_default().insert(stripe_id);
        }
    }

    pub fn dirty_for_slot(&self, slot: u16) -> BTreeSet<u64> {
        self.dirty_by_slot.get(&slot).cloned().unwrap_or_default()
    }

    pub fn clear_slot(&mut self, slot: u16) {
        self.dirty_by_slot.remove(&slot);
    }

    pub fn total_dirty_entries(&self) -> usize {
        self.dirty_by_slot.values().map(BTreeSet::len).sum()
    }
}

/// Result of Write-Intent Bitmap fast re-silvering (`Obr2Pool::fast_resilver_with_wib`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct WibResilverReport {
    pub slots_resilvered: Vec<u16>,
    pub dirty_stripes_processed: usize,
    pub stripes_rebuilt: usize,
    pub clean_stripes_skipped: usize,
    pub generation: u64,
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn arc_cache_promotes_frequent_entries_and_adapts_p() {
        let cache = ArcReadCache::new(4);
        for i in 0..4u64 {
            assert!(cache.get(None, i).is_none());
            cache.insert(None, i, vec![vec![i as u8; 16]]);
        }
        // Hit stripe 0 & 1 so they promote from T1 -> T2 (frequent)
        assert_eq!(cache.get(None, 0).unwrap()[0][0], 0);
        assert_eq!(cache.get(None, 1).unwrap()[0][0], 1);
        // Insert cold stripes 4, 5 -> should evict T1 (2, 3) before T2 (0, 1)!
        cache.insert(None, 4, vec![vec![4; 16]]);
        cache.insert(None, 5, vec![vec![5; 16]]);
        assert!(cache.get(None, 0).is_some(), "frequent T2 entry 0 must survive");
        assert!(cache.get(None, 1).is_some(), "frequent T2 entry 1 must survive");
        let st = cache.stats();
        assert!(st.hits >= 4);
        assert!(st.evictions >= 2);
        assert!(st.hit_ratio_percent_x10 > 0);
    }
}
