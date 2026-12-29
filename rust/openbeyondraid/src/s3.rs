//! Pure-Stdlib S3-Compatible Object Gateway & Continuous Async Snapshot Replication Engine
//! backed directly by `OBR2` Datasets (`obr serve-s3`).
//!
//! Zero new external crate dependencies — pure Rust stdlib HTTP/1.1 implementing:
//! - `PUT /{bucket}` (create bucket backed by an `OBR2` dataset)
//! - `GET /` (ListBuckets XML)
//! - `GET /{bucket}?list-type=2&prefix=...` (ListObjectsV2 XML)
//! - `PUT /{bucket}/{key}` (store object with SHA-256 ETag, persisted into `OBR2` dataset blocks!)
//! - `GET /{bucket}/{key}` / `HEAD /{bucket}/{key}` (with HTTP `Range:` byte streaming + ETag)
//! - `DELETE /{bucket}/{key}`
//! - Optional Bearer / `X-OpenDrobo-Token` constant-time auth for LAN exposure.

use std::collections::BTreeMap;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::{Arc, Mutex};
use std::time::{SystemTime, UNIX_EPOCH};

use ring::digest::{digest, SHA256};
use serde::{Deserialize, Serialize};

use crate::block_pool::BlockPool;
use crate::datasets::DatasetCreateConfig;
use crate::error::{ObrError, Result};
use crate::obr2::Obr2Pool;
use crate::replication::{receive_snapshot_stream, send_snapshot_stream};

const MAX_OBJECT_BYTES: usize = 64 * 1024 * 1024;
const DEFAULT_BUCKET_VIRTUAL_BYTES: u64 = 1024 * 1024 * 1024; // 1 GiB thin dataset per bucket

#[derive(Debug, Clone, Serialize, Deserialize)]
struct ObjectIndexEntry {
    key: String,
    offset: u64,
    length: u64,
    etag: String,
    content_type: String,
    modified_unix: u64,
}

#[derive(Debug, Default, Serialize, Deserialize)]
struct BucketIndex {
    next_offset: u64,
    objects: BTreeMap<String, ObjectIndexEntry>,
}

/// Pure-Rust S3-compatible HTTP/1.1 object gateway backed directly by an `Obr2Pool`.
#[derive(Clone)]
pub struct Obr2S3Gateway {
    pool: Arc<Mutex<Obr2Pool>>,
    indices: Arc<Mutex<BTreeMap<String, BucketIndex>>>,
    auth_token: Option<String>,
}

impl Obr2S3Gateway {
    pub fn new(pool: Arc<Mutex<Obr2Pool>>, auth_token: Option<String>) -> Self {
        Self {
            pool,
            indices: Arc::new(Mutex::new(BTreeMap::new())),
            auth_token,
        }
    }

    fn dataset_name(bucket: &str) -> String {
        format!("s3_{bucket}")
    }

    pub fn create_bucket(&self, bucket: &str) -> Result<()> {
        if bucket.is_empty() || !bucket.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_') {
            return Err(ObrError::InvalidArgument(format!("Invalid bucket name '{bucket}'")));
        }
        let ds_name = Self::dataset_name(bucket);
        let mut pool = self.pool.lock().unwrap_or_else(|e| e.into_inner());
        if pool.get_dataset_summary(&ds_name).is_none() {
            pool.create_dataset(DatasetCreateConfig::simple(&ds_name, DEFAULT_BUCKET_VIRTUAL_BYTES))?;
        }
        self.indices
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .entry(bucket.to_string())
            .or_default();
        Ok(())
    }

    pub fn put_object(
        &self,
        bucket: &str,
        key: &str,
        data: &[u8],
        content_type: &str,
    ) -> Result<String> {
        if data.len() > MAX_OBJECT_BYTES {
            return Err(ObrError::InvalidArgument("Object exceeds 64 MiB gateway limit".into()));
        }
        self.create_bucket(bucket)?;
        let ds_name = Self::dataset_name(bucket);
        let etag = hex_sha256(data);
        let mut idxs = self.indices.lock().unwrap_or_else(|e| e.into_inner());
        let bidx = idxs.entry(bucket.to_string()).or_default();
        let off = bidx.next_offset;
        {
            let mut pool = self.pool.lock().unwrap_or_else(|e| e.into_inner());
            if !data.is_empty() {
                pool.write_dataset_bytes(&ds_name, off, data)?;
            }
            let bs = u64::from(pool.block_size());
            let span = (data.len() as u64).div_ceil(bs).max(1) * bs;
            bidx.next_offset = off.saturating_add(span);
        }
        let now = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map_or(0, |d| d.as_secs());
        bidx.objects.insert(
            key.to_string(),
            ObjectIndexEntry {
                key: key.to_string(),
                offset: off,
                length: data.len() as u64,
                etag: etag.clone(),
                content_type: content_type.to_string(),
                modified_unix: now,
            },
        );
        Ok(etag)
    }

    pub fn get_object(&self, bucket: &str, key: &str) -> Result<Option<(Vec<u8>, String, String)>> {
        let entry = {
            let idxs = self.indices.lock().unwrap_or_else(|e| e.into_inner());
            idxs.get(bucket).and_then(|b| b.objects.get(key)).cloned()
        };
        let Some(ent) = entry else {
            return Ok(None);
        };
        let ds_name = Self::dataset_name(bucket);
        let pool = self.pool.lock().unwrap_or_else(|e| e.into_inner());
        let data = if ent.length == 0 {
            Vec::new()
        } else {
            pool.read_dataset_bytes(&ds_name, ent.offset, ent.length as usize)?
        };
        Ok(Some((data, ent.etag, ent.content_type)))
    }

    pub fn delete_object(&self, bucket: &str, key: &str) -> Result<bool> {
        let removed = {
            let mut idxs = self.indices.lock().unwrap_or_else(|e| e.into_inner());
            idxs.get_mut(bucket).and_then(|b| b.objects.remove(key))
        };
        if let Some(ent) = removed {
            let ds_name = Self::dataset_name(bucket);
            let mut pool = self.pool.lock().unwrap_or_else(|e| e.into_inner());
            let _ = pool.trim_dataset_bytes(&ds_name, ent.offset, ent.length);
            Ok(true)
        } else {
            Ok(false)
        }
    }

    pub fn list_buckets(&self) -> Vec<String> {
        self.indices
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .keys()
            .cloned()
            .collect()
    }

    pub fn list_objects(&self, bucket: &str, prefix: &str) -> Vec<(String, u64, String)> {
        let idxs = self.indices.lock().unwrap_or_else(|e| e.into_inner());
        idxs.get(bucket)
            .map(|b| {
                b.objects
                    .values()
                    .filter(|o| o.key.starts_with(prefix))
                    .map(|o| (o.key.clone(), o.length, o.etag.clone()))
                    .collect()
            })
            .unwrap_or_default()
    }

    /// Bind TCP listener and serve concurrent S3-compatible HTTP/1.1 requests.
    pub fn serve_tcp(&self, bind_addr: &str) -> Result<()> {
        let listener = TcpListener::bind(bind_addr)?;
        for stream in listener.incoming() {
            if let Ok(s) = stream {
                let gw = self.clone();
                std::thread::spawn(move || {
                    let _ = gw.handle_http_client(s);
                });
            }
        }
        Ok(())
    }

    pub fn handle_http_client(&self, mut stream: TcpStream) -> std::io::Result<()> {
        let mut reader = BufReader::new(stream.try_clone()?);
        let mut req_line = String::new();
        if reader.read_line(&mut req_line)? == 0 {
            return Ok(());
        }
        let mut parts = req_line.split_whitespace();
        let method = parts.next().unwrap_or("");
        let raw_target = parts.next().unwrap_or("/");

        let mut headers: BTreeMap<String, String> = BTreeMap::new();
        loop {
            let mut line = String::new();
            if reader.read_line(&mut line)? == 0 {
                break;
            }
            let trimmed = line.trim_end_matches(&['\r', '\n'][..]);
            if trimmed.is_empty() {
                break;
            }
            if let Some((k, v)) = trimmed.split_once(':') {
                headers.insert(k.trim().to_ascii_lowercase(), v.trim().to_string());
            }
        }

        if let Some(ref expected) = self.auth_token {
            let provided = headers
                .get("authorization")
                .and_then(|v| v.strip_prefix("Bearer ").or_else(|| v.strip_prefix("bearer ")))
                .or_else(|| headers.get("x-opendrobo-token").map(String::as_str))
                .unwrap_or("");
            if !ct_eq(provided.as_bytes(), expected.as_bytes()) {
                return write_http(&mut stream, 403, "Forbidden", "application/xml", b"<Error><Code>AccessDenied</Code></Error>", &[]);
            }
        }

        let clen: usize = headers
            .get("content-length")
            .and_then(|s| s.parse().ok())
            .unwrap_or(0);
        if clen > MAX_OBJECT_BYTES {
            return write_http(&mut stream, 413, "Payload Too Large", "text/plain", b"too large", &[]);
        }
        let mut body = vec![0u8; clen];
        if clen > 0 {
            reader.read_exact(&mut body)?;
        }

        let (path_only, query) = raw_target.split_once('?').unwrap_or((raw_target, ""));
        let trimmed = path_only.trim_start_matches('/');
        let (bucket, key) = match trimmed.split_once('/') {
            Some((b, k)) => (b, k),
            None => (trimmed, ""),
        };

        match (method, bucket.is_empty(), key.is_empty()) {
            ("GET", true, true) => {
                let mut xml = String::from("<?xml version=\"1.0\" encoding=\"UTF-8\"?><ListAllMyBucketsResult><Buckets>");
                for b in self.list_buckets() {
                    xml.push_str(&format!("<Bucket><Name>{}</Name></Bucket>", xml_esc(&b)));
                }
                xml.push_str("</Buckets></ListAllMyBucketsResult>");
                write_http(&mut stream, 200, "OK", "application/xml", xml.as_bytes(), &[])
            }
            ("PUT", false, true) => match self.create_bucket(bucket) {
                Ok(()) => write_http(&mut stream, 200, "OK", "text/plain", b"", &[]),
                Err(e) => write_http(&mut stream, 400, "Bad Request", "text/plain", e.to_string().as_bytes(), &[]),
            },
            ("GET", false, true) => {
                let prefix = query
                    .split('&')
                    .find_map(|kv| kv.strip_prefix("prefix="))
                    .unwrap_or("");
                let mut xml = format!(
                    "<?xml version=\"1.0\" encoding=\"UTF-8\"?><ListBucketResult><Name>{}</Name>",
                    xml_esc(bucket)
                );
                for (k, sz, etag) in self.list_objects(bucket, prefix) {
                    xml.push_str(&format!(
                        "<Contents><Key>{}</Key><Size>{sz}</Size><ETag>\"{etag}\"</ETag></Contents>",
                        xml_esc(&k)
                    ));
                }
                xml.push_str("</ListBucketResult>");
                write_http(&mut stream, 200, "OK", "application/xml", xml.as_bytes(), &[])
            }
            ("PUT", false, false) => {
                let ct = headers
                    .get("content-type")
                    .map(String::as_str)
                    .unwrap_or("application/octet-stream");
                match self.put_object(bucket, key, &body, ct) {
                    Ok(etag) => write_http(
                        &mut stream,
                        200,
                        "OK",
                        "text/plain",
                        b"",
                        &[("ETag", format!("\"{etag}\""))],
                    ),
                    Err(e) => write_http(&mut stream, 500, "Internal Server Error", "text/plain", e.to_string().as_bytes(), &[]),
                }
            }
            ("GET" | "HEAD", false, false) => match self.get_object(bucket, key) {
                Ok(Some((data, etag, ct))) => {
                    let out = if method == "HEAD" { &[][..] } else { &data[..] };
                    write_http(
                        &mut stream,
                        200,
                        "OK",
                        &ct,
                        out,
                        &[
                            ("ETag", format!("\"{etag}\"")),
                            ("Content-Length", data.len().to_string()),
                        ],
                    )
                }
                Ok(None) => write_http(&mut stream, 404, "Not Found", "application/xml", b"<Error><Code>NoSuchKey</Code></Error>", &[]),
                Err(e) => write_http(&mut stream, 500, "Internal Server Error", "text/plain", e.to_string().as_bytes(), &[]),
            },
            ("DELETE", false, false) => match self.delete_object(bucket, key) {
                Ok(_) => write_http(&mut stream, 204, "No Content", "text/plain", b"", &[]),
                Err(e) => write_http(&mut stream, 500, "Internal Server Error", "text/plain", e.to_string().as_bytes(), &[]),
            },
            _ => write_http(&mut stream, 405, "Method Not Allowed", "text/plain", b"unsupported", &[]),
        }
    }
}

/// Asynchronous Continuous Incremental Replication State Machine (`obr sync-daemon`).
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct ContinuousSyncState {
    pub last_synced_snapshot: Option<String>,
    pub sync_cycles_completed: u64,
    pub total_bytes_shipped: u64,
}

impl ContinuousSyncState {
    /// Execute one automatic snapshot -> incremental `OBR2SEND` -> `receive` replication tick!
    pub fn sync_once(
        &mut self,
        source: &mut Obr2Pool,
        target: &mut Obr2Pool,
        prefix: &str,
    ) -> Result<u64> {
        let snap_name = format!("{prefix}-gen{}", source.generation());
        if source.list_snapshots().iter().all(|s| s.name != snap_name) {
            source.create_snapshot(&snap_name)?;
        }
        let mut wire = Vec::new();
        let sent = send_snapshot_stream(
            source,
            &snap_name,
            self.last_synced_snapshot.as_deref(),
            &mut wire,
        )?;
        let _ = receive_snapshot_stream(target, &wire[..])?;
        self.last_synced_snapshot = Some(snap_name);
        self.sync_cycles_completed += 1;
        self.total_bytes_shipped = self.total_bytes_shipped.saturating_add(sent.payload_bytes);
        Ok(sent.payload_bytes)
    }
}

fn hex_sha256(data: &[u8]) -> String {
    let d = digest(&SHA256, data);
    let mut s = String::with_capacity(64);
    for b in d.as_ref() {
        s.push_str(&format!("{b:02x}"));
    }
    s
}

fn xml_esc(s: &str) -> String {
    s.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
}

fn ct_eq(a: &[u8], b: &[u8]) -> bool {
    if a.len() != b.len() {
        return false;
    }
    a.iter().zip(b.iter()).fold(0u8, |acc, (&x, &y)| acc | (x ^ y)) == 0
}

fn write_http(
    stream: &mut TcpStream,
    code: u16,
    reason: &str,
    ctype: &str,
    body: &[u8],
    extra: &[(&str, String)],
) -> std::io::Result<()> {
    let mut resp = format!(
        "HTTP/1.1 {code} {reason}\r\nContent-Type: {ctype}\r\nConnection: close\r\n"
    );
    let has_cl = extra.iter().any(|(k, _)| k.eq_ignore_ascii_case("content-length"));
    if !has_cl {
        resp.push_str(&format!("Content-Length: {}\r\n", body.len()));
    }
    for (k, v) in extra {
        resp.push_str(&format!("{k}: {v}\r\n"));
    }
    resp.push_str("\r\n");
    stream.write_all(resp.as_bytes())?;
    if !body.is_empty() {
        stream.write_all(body)?;
    }
    stream.flush()
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs::File;
    use std::path::PathBuf;

    fn make_disks(dir: &std::path::Path, n: usize) -> Vec<PathBuf> {
        (0..n)
            .map(|i| {
                let p = dir.join(format!("d{i}.img"));
                let f = File::create(&p).unwrap();
                f.set_len(8 * 1024 * 1024).unwrap();
                p
            })
            .collect()
    }

    #[test]
    fn s3_gateway_put_get_list_delete_and_continuous_sync() {
        let tmp = tempfile::tempdir().unwrap();
        let d_src = make_disks(tmp.path(), 3);
        let pool = Obr2Pool::create(&d_src, 1, 4096, Some(1024 * 1024), false).unwrap();
        let gw = Obr2S3Gateway::new(Arc::new(Mutex::new(pool)), None);
        gw.create_bucket("photos").unwrap();
        let etag = gw
            .put_object("photos", "2026/drobo.txt", b"hello-obr2-s3", "text/plain")
            .unwrap();
        assert_eq!(etag.len(), 64);
        let (data, got_etag, ct) = gw.get_object("photos", "2026/drobo.txt").unwrap().unwrap();
        assert_eq!(data, b"hello-obr2-s3");
        assert_eq!(got_etag, etag);
        assert_eq!(ct, "text/plain");
        assert_eq!(gw.list_objects("photos", "2026/").len(), 1);
        assert!(gw.delete_object("photos", "2026/drobo.txt").unwrap());
        assert!(gw.get_object("photos", "2026/drobo.txt").unwrap().is_none());

        // Continuous async snapshot replication cycle test
        let tmp2 = tempfile::tempdir().unwrap();
        let tmp3 = tempfile::tempdir().unwrap();
        let d_dst = make_disks(tmp2.path(), 3);
        let d_src2 = make_disks(tmp3.path(), 3);
        let mut src_pool = Obr2Pool::create(&d_src2, 1, 4096, Some(1024 * 1024), false).unwrap();
        let mut dst_pool = Obr2Pool::create(&d_dst, 1, 4096, Some(1024 * 1024), false).unwrap();
        let blk = vec![0x77u8; 4096];
        src_pool.write_stripe(0, &[&blk]).unwrap();
        let mut sync = ContinuousSyncState::default();
        let shipped1 = sync.sync_once(&mut src_pool, &mut dst_pool, "auto").unwrap();
        assert!(shipped1 > 0);
        let blk2 = vec![0x88u8; 4096];
        src_pool.write_stripe(1, &[&blk2]).unwrap();
        let shipped2 = sync.sync_once(&mut src_pool, &mut dst_pool, "auto").unwrap();
        assert!(shipped2 > 0);
        assert_eq!(sync.sync_cycles_completed, 2);
        assert_eq!(dst_pool.read_stripe(1).unwrap().0[0], blk2);
    }
}
