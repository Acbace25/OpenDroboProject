//! Minimal, hardened stdlib HTTP/1.1 JSON server exposing `LiveBenchManager` over loopback or Tailscale.

use std::collections::BTreeMap;
use std::io::{self, BufRead, BufReader, Read, Write};
use std::net::{IpAddr, SocketAddr, TcpListener, TcpStream};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicU64, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex, OnceLock};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

use openbeyondraid::{KeyMaterial, ObrError};
use opendrobo_proto::{
    ActionRequest, ActionResponse, HealthResponse, Obr2DatasetRequest, Obr2DefragRequest,
    Obr2JobRequest, Obr2JobState, Obr2JobStatus, Obr2OptimizeRequest, Obr2PlanRequest,
    Obr2PoolIndexRequest, Obr2ServicesRequest, Obr2SnapshotRequest, Obr2UnlockRequest,
    Obr2UnlockResponse,
};

fn global_jobs() -> &'static Mutex<BTreeMap<u64, Obr2JobStatus>> {
    static JOBS: OnceLock<Mutex<BTreeMap<u64, Obr2JobStatus>>> = OnceLock::new();
    JOBS.get_or_init(|| Mutex::new(BTreeMap::new()))
}

fn next_job_id() -> u64 {
    static SEQ: AtomicU64 = AtomicU64::new(1);
    SEQ.fetch_add(1, Ordering::Relaxed)
}

use crate::manager::LiveBenchManager;

const MAX_HEADER_BYTES: usize = 16 * 1024;
const MAX_BODY_BYTES: usize = 64 * 1024;
const MAX_CONCURRENT_CONNS: usize = 32;
const REQUEST_DEADLINE: Duration = Duration::from_secs(5);

struct ConnGuard(Arc<AtomicUsize>);

impl ConnGuard {
    fn try_acquire(counter: &Arc<AtomicUsize>) -> Option<Self> {
        let mut cur = counter.load(Ordering::Relaxed);
        loop {
            if cur >= MAX_CONCURRENT_CONNS {
                return None;
            }
            match counter.compare_exchange_weak(
                cur,
                cur + 1,
                Ordering::AcqRel,
                Ordering::Relaxed,
            ) {
                Ok(_) => return Some(Self(Arc::clone(counter))),
                Err(next) => cur = next,
            }
        }
    }
}

impl Drop for ConnGuard {
    fn drop(&mut self) {
        self.0.fetch_sub(1, Ordering::AcqRel);
    }
}

/// Running HTTP daemon handle; stops cleanly on `shutdown()`.
pub struct RunningDaemon {
    pub local_addr: SocketAddr,
    stop: Arc<AtomicBool>,
    join: Option<JoinHandle<()>>,
}

impl RunningDaemon {
    pub fn base_url(&self) -> String {
        format!("http://{}", self.local_addr)
    }

    pub fn shutdown(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
        // Poke the listener so `accept()` wakes immediately.
        let _ = TcpStream::connect_timeout(&self.local_addr, Duration::from_millis(200));
        if let Some(j) = self.join.take() {
            let _ = j.join();
        }
    }
}

impl Drop for RunningDaemon {
    fn drop(&mut self) {
        self.shutdown();
    }
}

/// Bind `addr` and spawn the HTTP/1.1 JSON daemon in a background thread.
pub fn spawn_daemon(
    addr: &str,
    manager: Arc<Mutex<LiveBenchManager>>,
    bearer_token: Option<String>,
) -> io::Result<RunningDaemon> {
    spawn_daemon_with_deadline(addr, manager, bearer_token, REQUEST_DEADLINE)
}

/// Bind `addr` and spawn the HTTP/1.1 JSON daemon with an explicit per-request wall-clock deadline.
pub fn spawn_daemon_with_deadline(
    addr: &str,
    manager: Arc<Mutex<LiveBenchManager>>,
    bearer_token: Option<String>,
    request_deadline: Duration,
) -> io::Result<RunningDaemon> {
    let listener = TcpListener::bind(addr)?;
    let local_addr = listener.local_addr()?;
    let stop = Arc::new(AtomicBool::new(false));
    let stop_bg = Arc::clone(&stop);
    let active_conns = Arc::new(AtomicUsize::new(0));

    let join = thread::spawn(move || {
        for incoming in listener.incoming() {
            if stop_bg.load(Ordering::SeqCst) {
                break;
            }
            let Ok(mut stream) = incoming else {
                continue;
            };
            let Some(guard) = ConnGuard::try_acquire(&active_conns) else {
                let _ = stream.set_write_timeout(Some(Duration::from_millis(500)));
                let _ = write_json(
                    &mut stream,
                    503,
                    "Service Unavailable",
                    &serde_json::json!({"error": "too many concurrent connections"}),
                );
                continue;
            };
            let mgr = Arc::clone(&manager);
            let tok = bearer_token.clone();
            thread::spawn(move || {
                let _guard = guard;
                let _ = handle_connection(stream, local_addr, &mgr, tok.as_deref(), request_deadline);
            });
        }
    });

    Ok(RunningDaemon {
        local_addr,
        stop,
        join: Some(join),
    })
}

/// Run the HTTP/1.1 daemon synchronously on the current thread (used by the CLI binary).
pub fn serve_blocking(
    addr: &str,
    manager: Arc<Mutex<LiveBenchManager>>,
    bearer_token: Option<String>,
) -> io::Result<()> {
    let listener = TcpListener::bind(addr)?;
    let local_addr = listener.local_addr()?;
    let active_conns = Arc::new(AtomicUsize::new(0));
    for incoming in listener.incoming() {
        let Ok(mut stream) = incoming else {
            continue;
        };
        let Some(guard) = ConnGuard::try_acquire(&active_conns) else {
            let _ = stream.set_write_timeout(Some(Duration::from_millis(500)));
            let _ = write_json(
                &mut stream,
                503,
                "Service Unavailable",
                &serde_json::json!({"error": "too many concurrent connections"}),
            );
            continue;
        };
        let mgr = Arc::clone(&manager);
        let tok = bearer_token.clone();
        thread::spawn(move || {
            let _guard = guard;
            let _ = handle_connection(stream, local_addr, &mgr, tok.as_deref(), REQUEST_DEADLINE);
        });
    }
    Ok(())
}

fn constant_time_eq(a: &[u8], b: &[u8]) -> bool {
    if a.len() != b.len() {
        return false;
    }
    let mut diff = 0u8;
    for (&x, &y) in a.iter().zip(b.iter()) {
        diff |= x ^ y;
    }
    diff == 0
}

fn extract_bearer_token(header: &str) -> Option<&str> {
    let (scheme, token) = header.trim().split_once(' ')?;
    if scheme.eq_ignore_ascii_case("bearer") {
        Some(token.trim())
    } else {
        None
    }
}

fn host_matches_listener(
    host_header: &str,
    local_addr: SocketAddr,
    has_bearer_token: bool,
) -> bool {
    let raw = host_header.trim();
    if raw.is_empty() {
        return false;
    }
    let host_only = if let Some(rest) = raw.strip_prefix('[') {
        rest.split(']').next().unwrap_or("")
    } else {
        raw.split(':').next().unwrap_or("")
    };
    if host_only.is_empty() {
        return false;
    }
    let bound_ip = local_addr.ip().to_canonical();
    if bound_ip.is_loopback() && host_only.eq_ignore_ascii_case("localhost") {
        return true;
    }
    if let Ok(parsed_ip) = host_only.parse::<IpAddr>() {
        let parsed = parsed_ip.to_canonical();
        if bound_ip.is_unspecified() {
            return true;
        }
        return parsed == bound_ip || (bound_ip.is_loopback() && parsed.is_loopback());
    }
    // When bearer-token auth is enforced, allow Tailscale MagicDNS / LAN hostnames (token defeats DNS rebinding).
    has_bearer_token
        && host_only
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'.')
}

/// Socket reader that enforces a single absolute wall-clock deadline across every underlying `read()`.
struct DeadlineReader {
    stream: TcpStream,
    deadline: Instant,
}

impl Read for DeadlineReader {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        let Some(rem) = self.deadline.checked_duration_since(Instant::now()) else {
            return Err(io::Error::new(
                io::ErrorKind::TimedOut,
                "request deadline exceeded",
            ));
        };
        self.stream
            .set_read_timeout(Some(rem.max(Duration::from_millis(1))))?;
        match self.stream.read(buf) {
            Err(e)
                if matches!(
                    e.kind(),
                    io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut
                ) =>
            {
                Err(io::Error::new(
                    io::ErrorKind::TimedOut,
                    "request deadline exceeded",
                ))
            }
            other => other,
        }
    }
}

/// Read one `\n`-terminated line without ever buffering more than `max_bytes`.
fn read_line_bounded<R: BufRead>(
    reader: &mut R,
    max_bytes: usize,
) -> io::Result<Option<(String, usize)>> {
    let mut buf = Vec::with_capacity(256.min(max_bytes));
    let mut limited = reader.by_ref().take((max_bytes + 1) as u64);
    let n = limited.read_until(b'\n', &mut buf)?;
    if n == 0 {
        return Ok(None);
    }
    if n > max_bytes || (n == max_bytes && !buf.ends_with(b"\n")) {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "header line exceeds limit",
        ));
    }
    let line = String::from_utf8(buf)
        .map_err(|_| io::Error::new(io::ErrorKind::InvalidData, "non-UTF-8 HTTP header"))?;
    Ok(Some((line, n)))
}

fn handle_connection(
    mut stream: TcpStream,
    local_addr: SocketAddr,
    manager: &Arc<Mutex<LiveBenchManager>>,
    expected_token: Option<&str>,
    request_deadline: Duration,
) -> io::Result<()> {
    let deadline = Instant::now() + request_deadline;
    stream.set_write_timeout(Some(request_deadline))?;

    let mut reader = BufReader::new(DeadlineReader {
        stream: stream.try_clone()?,
        deadline,
    });
    let mut header_remaining = MAX_HEADER_BYTES;

    let req_line = match read_line_bounded(&mut reader, header_remaining) {
        Ok(Some((line, n))) => {
            header_remaining = header_remaining.saturating_sub(n);
            line
        }
        Ok(None) => return Ok(()),
        Err(e) if e.kind() == io::ErrorKind::TimedOut => {
            return write_json(
                &mut stream,
                408,
                "Request Timeout",
                &serde_json::json!({"error": "request deadline exceeded"}),
            );
        }
        Err(e) if e.kind() == io::ErrorKind::InvalidData => {
            return write_json(
                &mut stream,
                413,
                "Payload Too Large",
                &serde_json::json!({"error": "request line too large or invalid"}),
            );
        }
        Err(e) => return Err(e),
    };

    let parts: Vec<&str> = req_line.trim().split_whitespace().collect();
    if parts.len() < 2 {
        return write_json(
            &mut stream,
            400,
            "Bad Request",
            &serde_json::json!({"error": "malformed request line"}),
        );
    }
    let method = parts[0];
    let path = parts[1].split('?').next().unwrap_or(parts[1]);

    let mut auth_header: Option<String> = None;
    let mut host_header: Option<String> = None;
    let mut origin_header: Option<String> = None;
    let mut content_type: Option<String> = None;
    let mut content_length: usize = 0;

    loop {
        let line = match read_line_bounded(&mut reader, header_remaining) {
            Ok(Some((line, n))) => {
                header_remaining = header_remaining.saturating_sub(n);
                line
            }
            Ok(None) => break,
            Err(e) if e.kind() == io::ErrorKind::TimedOut => {
                return write_json(
                    &mut stream,
                    408,
                    "Request Timeout",
                    &serde_json::json!({"error": "request deadline exceeded"}),
                );
            }
            Err(e) if e.kind() == io::ErrorKind::InvalidData => {
                return write_json(
                    &mut stream,
                    413,
                    "Payload Too Large",
                    &serde_json::json!({"error": "headers exceed 16 KiB limit"}),
                );
            }
            Err(e) => return Err(e),
        };
        let trimmed = line.trim();
        if trimmed.is_empty() {
            break;
        }
        if let Some((k, v)) = trimmed.split_once(':') {
            let key = k.trim().to_ascii_lowercase();
            let val = v.trim();
            match key.as_str() {
                "authorization" => auth_header = Some(val.to_string()),
                "host" => host_header = Some(val.to_string()),
                "origin" => origin_header = Some(val.to_string()),
                "content-type" => content_type = Some(val.to_string()),
                "content-length" => content_length = val.parse().unwrap_or(usize::MAX),
                _ => {}
            }
        }
    }

    // Reject browser cross-origin requests (CSRF) on all bindings, including unauthenticated loopback.
    // Permit strict same-origin requests from our own embedded OBR2 Management Web UI (`http://<Host>`).
    if let Some(ref origin) = origin_header {
        let same_origin = host_header
            .as_deref()
            .is_some_and(|h| origin.eq_ignore_ascii_case(&format!("http://{h}")));
        if !same_origin {
            return write_json(
                &mut stream,
                403,
                "Forbidden",
                &serde_json::json!({"error": "browser cross-origin requests are rejected"}),
            );
        }
    }
    if let Some(ref host) = host_header {
        if !host_matches_listener(host, local_addr, expected_token.is_some()) {
            return write_json(
                &mut stream,
                403,
                "Forbidden",
                &serde_json::json!({"error": "Host header does not match daemon listener"}),
            );
        }
    }

    // Serve the zero-secret embedded OBR2 Management Web UI shell at `GET /` (browser then
    // authenticates `/api/v1/*` requests with the user's Bearer token when auth is enabled).
    if method == "GET" && (path == "/" || path == "/index.html") {
        return write_text(&mut stream, 200, "OK", "text/html; charset=utf-8", EMBEDDED_OBR2_WEB_UI);
    }

    // Enforce bearer token BEFORE reading request body.
    if let Some(expected) = expected_token {
        let provided = auth_header
            .as_deref()
            .and_then(extract_bearer_token)
            .unwrap_or("");
        if !constant_time_eq(provided.as_bytes(), expected.as_bytes()) {
            return write_json(
                &mut stream,
                401,
                "Unauthorized",
                &serde_json::json!({"error": "missing or invalid bearer token"}),
            );
        }
    }

    if method == "POST" {
        let is_json = content_type
            .as_deref()
            .and_then(|ct| ct.split(';').next())
            .map(|mime| mime.trim().eq_ignore_ascii_case("application/json"))
            .unwrap_or(false);
        if !is_json {
            return write_json(
                &mut stream,
                415,
                "Unsupported Media Type",
                &serde_json::json!({"error": "POST requests require Content-Type: application/json"}),
            );
        }
    }

    if content_length > MAX_BODY_BYTES {
        return write_json(
            &mut stream,
            413,
            "Payload Too Large",
            &serde_json::json!({"error": "body exceeds 64 KiB"}),
        );
    }

    let mut body = vec![0u8; content_length];
    if content_length > 0 {
        match reader.read_exact(&mut body) {
            Ok(()) => {}
            Err(e) if e.kind() == io::ErrorKind::TimedOut => {
                return write_json(
                    &mut stream,
                    408,
                    "Request Timeout",
                    &serde_json::json!({"error": "request deadline exceeded"}),
                );
            }
            Err(e) => return Err(e),
        }
    }

    match (method, path) {
        ("GET", "/api/v1/health") => {
            let resp = {
                let mgr = manager.lock().unwrap_or_else(|e| e.into_inner());
                HealthResponse {
                    status: "ok".into(),
                    host: mgr.host.clone(),
                    version: env!("CARGO_PKG_VERSION").into(),
                    pool_count: mgr.pools.len(),
                }
            };
            write_json(&mut stream, 200, "OK", &resp)
        }
        ("GET", "/api/v1/snapshot") => {
            let resp = {
                let mut mgr = manager.lock().unwrap_or_else(|e| e.into_inner());
                mgr.snapshot_response()
            };
            write_json(&mut stream, 200, "OK", &resp)
        }
        ("GET", "/metrics") => {
            let body = {
                let mgr = manager.lock().unwrap_or_else(|e| e.into_inner());
                mgr.prometheus_metrics()
            };
            write_text(
                &mut stream,
                200,
                "OK",
                "text/plain; version=0.0.4; charset=utf-8",
                &body,
            )
        }
        ("GET", "/api/v1/obr2/snapshots") => {
            let res = {
                let mgr = manager.lock().unwrap_or_else(|e| e.into_inner());
                mgr.obr2_snapshots(None)
            };
            match res {
                Ok(v) => write_json(&mut stream, 200, "OK", &v),
                Err(err) => write_json(
                    &mut stream,
                    400,
                    "Bad Request",
                    &serde_json::json!({"error": err.to_string()}),
                ),
            }
        }
        ("POST", "/api/v1/obr2/snapshots") => {
            let req: Obr2SnapshotRequest = match serde_json::from_slice(&body) {
                Ok(r) => r,
                Err(e) => {
                    return write_json(
                        &mut stream,
                        400,
                        "Bad Request",
                        &serde_json::json!({"error": format!("invalid snapshot JSON: {e}")}),
                    );
                }
            };
            let res = {
                let mut mgr = manager.lock().unwrap_or_else(|e| e.into_inner());
                mgr.obr2_snapshot_op(req.pool_index, &req.op, &req.name, req.to.as_deref())
            };
            match res {
                Ok(v) => write_json(&mut stream, 200, "OK", &v),
                Err(err) => {
                    let (code, reason) = match &err {
                        ObrError::ReadOnly(_) | ObrError::PolicyBlocked(_) => (403, "Forbidden"),
                        ObrError::InvalidArgument(_) => (400, "Bad Request"),
                        _ => (500, "Internal Server Error"),
                    };
                    write_json(&mut stream, code, reason, &serde_json::json!({"error": err.to_string()}))
                }
            }
        }
        ("GET", "/api/v1/obr2/tiers") => {
            let tiers = {
                let mgr = manager.lock().unwrap_or_else(|e| e.into_inner());
                mgr.obr2_tiers()
            };
            write_json(&mut stream, 200, "OK", &serde_json::json!({ "pools": tiers }))
        }
        ("GET", "/api/v1/obr2/services") => {
            let svcs = {
                let mgr = manager.lock().unwrap_or_else(|e| e.into_inner());
                mgr.obr2_services()
            };
            write_json(&mut stream, 200, "OK", &serde_json::json!({ "pools": svcs }))
        }
        ("POST", "/api/v1/obr2/services") => {
            let req: Obr2ServicesRequest = match serde_json::from_slice(&body) {
                Ok(r) => r,
                Err(e) => {
                    return write_json(
                        &mut stream,
                        400,
                        "Bad Request",
                        &serde_json::json!({"error": format!("invalid services JSON: {e}")}),
                    );
                }
            };
            let codec = match req.compression {
                Some(ref c) => match openbeyondraid::CompressionCodec::parse(c) {
                    Some(parsed) => Some(parsed),
                    None => {
                        return write_json(
                            &mut stream,
                            400,
                            "Bad Request",
                            &serde_json::json!({"error": format!("unknown compression codec '{c}'")}),
                        );
                    }
                },
                None => None,
            };
            let res = {
                let mut mgr = manager.lock().unwrap_or_else(|e| e.into_inner());
                mgr.obr2_update_services(req.pool_index, codec, req.dedup, req.queue_depth)
            };
            match res {
                Ok(v) => write_json(&mut stream, 200, "OK", &v),
                Err(err) => {
                    let (code, reason) = match &err {
                        ObrError::ReadOnly(_) | ObrError::PolicyBlocked(_) => (403, "Forbidden"),
                        ObrError::InvalidArgument(_) => (400, "Bad Request"),
                        _ => (500, "Internal Server Error"),
                    };
                    write_json(&mut stream, code, reason, &serde_json::json!({"error": err.to_string()}))
                }
            }
        }
        ("GET", "/api/v1/obr2/telemetry") => {
            let tel = {
                let mgr = manager.lock().unwrap_or_else(|e| e.into_inner());
                mgr.obr2_telemetry()
            };
            write_json(&mut stream, 200, "OK", &serde_json::json!({ "pools": tel }))
        }
        ("GET", "/api/v1/obr2/datasets") => {
            let ds = {
                let mgr = manager.lock().unwrap_or_else(|e| e.into_inner());
                mgr.obr2_datasets()
            };
            write_json(&mut stream, 200, "OK", &serde_json::json!({ "pools": ds }))
        }
        ("POST", "/api/v1/obr2/datasets") => {
            let req: Obr2DatasetRequest = match serde_json::from_slice(&body) {
                Ok(r) => r,
                Err(e) => {
                    return write_json(
                        &mut stream,
                        400,
                        "Bad Request",
                        &serde_json::json!({"error": format!("invalid dataset JSON: {e}")}),
                    );
                }
            };
            let res = {
                let mut mgr = manager.lock().unwrap_or_else(|e| e.into_inner());
                mgr.obr2_dataset_op(
                    req.pool_index,
                    &req.op,
                    &req.name,
                    req.virtual_size,
                    req.redundancy,
                    req.quota_bytes,
                    req.snap.as_deref(),
                    req.source.as_deref(),
                )
            };
            match res {
                Ok(v) => write_json(&mut stream, 200, "OK", &v),
                Err(err) => {
                    let (code, reason) = match &err {
                        ObrError::ReadOnly(_) | ObrError::PolicyBlocked(_) => (403, "Forbidden"),
                        ObrError::InvalidArgument(_) => (400, "Bad Request"),
                        _ => (500, "Internal Server Error"),
                    };
                    write_json(&mut stream, code, reason, &serde_json::json!({"error": err.to_string()}))
                }
            }
        }
        ("GET", "/api/v1/obr2/arc") | ("GET", "/api/v1/obr2/vdevs") => {
            let info = {
                let mgr = manager.lock().unwrap_or_else(|e| e.into_inner());
                mgr.obr2_arc_and_vdevs()
            };
            write_json(&mut stream, 200, "OK", &serde_json::json!({ "pools": info }))
        }
        ("GET", "/api/v1/obr2/smart") => {
            let sm = {
                let mgr = manager.lock().unwrap_or_else(|e| e.into_inner());
                mgr.obr2_smart_reports()
            };
            write_json(&mut stream, 200, "OK", &serde_json::json!({ "pools": sm }))
        }
        ("POST", "/api/v1/obr2/policy/tick") => {
            let req: Obr2PoolIndexRequest = match serde_json::from_slice(&body) {
                Ok(r) => r,
                Err(e) => return write_json(&mut stream, 400, "Bad Request", &serde_json::json!({"error": format!("invalid policy tick JSON: {e}")})),
            };
            let res = {
                let mut mgr = manager.lock().unwrap_or_else(|e| e.into_inner());
                mgr.obr2_policy_tick(req.pool_index)
            };
            match res {
                Ok(v) => write_json(&mut stream, 200, "OK", &v),
                Err(err) => write_json(&mut stream, 400, "Bad Request", &serde_json::json!({"error": err.to_string()})),
            }
        }
        ("POST", "/api/v1/obr2/trim") => {
            let req: Obr2PoolIndexRequest = match serde_json::from_slice(&body) {
                Ok(r) => r,
                Err(e) => return write_json(&mut stream, 400, "Bad Request", &serde_json::json!({"error": format!("invalid trim JSON: {e}")})),
            };
            let res = {
                let mut mgr = manager.lock().unwrap_or_else(|e| e.into_inner());
                mgr.obr2_physical_trim(req.pool_index)
            };
            match res {
                Ok(v) => write_json(&mut stream, 200, "OK", &v),
                Err(err) => write_json(&mut stream, 400, "Bad Request", &serde_json::json!({"error": err.to_string()})),
            }
        }
        ("GET", "/api/v1/obr2/usage") => {
            let u = {
                let mgr = manager.lock().unwrap_or_else(|e| e.into_inner());
                mgr.obr2_usage_reports()
            };
            write_json(&mut stream, 200, "OK", &serde_json::json!({ "pools": u }))
        }
        ("POST", "/api/v1/obr2/defrag") => {
            let req: Obr2DefragRequest = match serde_json::from_slice(&body) {
                Ok(r) => r,
                Err(e) => return write_json(&mut stream, 400, "Bad Request", &serde_json::json!({"error": format!("invalid defrag JSON: {e}")})),
            };
            let res = {
                let mut mgr = manager.lock().unwrap_or_else(|e| e.into_inner());
                mgr.obr2_defrag(req.pool_index, req.recompress, req.coalesce_wide)
            };
            match res {
                Ok(v) => write_json(&mut stream, 200, "OK", &v),
                Err(err) => write_json(&mut stream, 400, "Bad Request", &serde_json::json!({"error": err.to_string()})),
            }
        }
        ("POST", "/api/v1/obr2/dedup/sweep") => {
            let req: Obr2PoolIndexRequest = match serde_json::from_slice(&body) {
                Ok(r) => r,
                Err(e) => return write_json(&mut stream, 400, "Bad Request", &serde_json::json!({"error": format!("invalid sweep JSON: {e}")})),
            };
            let res = {
                let mut mgr = manager.lock().unwrap_or_else(|e| e.into_inner());
                mgr.obr2_dedup_sweep(req.pool_index)
            };
            match res {
                Ok(v) => write_json(&mut stream, 200, "OK", &v),
                Err(err) => write_json(&mut stream, 400, "Bad Request", &serde_json::json!({"error": err.to_string()})),
            }
        }
        ("GET", "/api/v1/obr2/status") => {
            let reports = {
                let mgr = manager.lock().unwrap_or_else(|e| e.into_inner());
                mgr.obr2_status_reports()
            };
            write_json(
                &mut stream,
                200,
                "OK",
                &serde_json::json!({ "obr2_pools": reports }),
            )
        }
        ("POST", "/api/v1/obr2/plan") => {
            let req: Obr2PlanRequest = match serde_json::from_slice(&body) {
                Ok(r) => r,
                Err(e) => {
                    return write_json(
                        &mut stream,
                        400,
                        "Bad Request",
                        &serde_json::json!({"error": format!("invalid plan JSON: {e}")}),
                    );
                }
            };
            match openbeyondraid::plan_obr2_scenario(
                &req.disk_sizes_bytes,
                req.desired_usable_bytes,
                req.max_simultaneous_failures,
                req.block_size,
            ) {
                Ok(plan) => write_json(&mut stream, 200, "OK", &plan),
                Err(err) => write_json(
                    &mut stream,
                    400,
                    "Bad Request",
                    &serde_json::json!({"error": err.to_string()}),
                ),
            }
        }
        ("POST", "/api/v1/obr2/optimize") => {
            let req: Obr2OptimizeRequest = match serde_json::from_slice(&body) {
                Ok(r) => r,
                Err(e) => {
                    return write_json(
                        &mut stream,
                        400,
                        "Bad Request",
                        &serde_json::json!({"error": format!("invalid optimize JSON: {e}")}),
                    );
                }
            };
            let Some(profile) = openbeyondraid::Obr2Profile::parse(&req.profile) else {
                return write_json(
                    &mut stream,
                    400,
                    "Bad Request",
                    &serde_json::json!({"error": format!("unknown profile '{}'", req.profile)}),
                );
            };
            let res = {
                let mut mgr = manager.lock().unwrap_or_else(|e| e.into_inner());
                mgr.obr2_optimize_pool(req.pool_index, profile, req.dry_run, req.force)
            };
            match res {
                Ok(payload) => write_json(&mut stream, 200, "OK", &payload),
                Err(err) => {
                    let (code, reason) = match &err {
                        ObrError::ReadOnly(_) | ObrError::PolicyBlocked(_) => (403, "Forbidden"),
                        ObrError::InvalidArgument(_) => (400, "Bad Request"),
                        _ => (500, "Internal Server Error"),
                    };
                    write_json(
                        &mut stream,
                        code,
                        reason,
                        &serde_json::json!({"error": err.to_string()}),
                    )
                }
            }
        }
        ("GET", "/api/v1/obr2/jobs") => {
            let jobs: Vec<Obr2JobStatus> = global_jobs()
                .lock()
                .unwrap_or_else(|e| e.into_inner())
                .values()
                .cloned()
                .collect();
            write_json(&mut stream, 200, "OK", &serde_json::json!({ "jobs": jobs }))
        }
        ("GET", p) if p.starts_with("/api/v1/obr2/jobs/") => {
            let id_str = &p["/api/v1/obr2/jobs/".len()..];
            let Ok(job_id) = id_str.parse::<u64>() else {
                return write_json(
                    &mut stream,
                    400,
                    "Bad Request",
                    &serde_json::json!({"error": "invalid job id"}),
                );
            };
            let found = global_jobs()
                .lock()
                .unwrap_or_else(|e| e.into_inner())
                .get(&job_id)
                .cloned();
            match found {
                Some(j) => write_json(&mut stream, 200, "OK", &j),
                None => write_json(
                    &mut stream,
                    404,
                    "Not Found",
                    &serde_json::json!({"error": format!("job {job_id} not found")}),
                ),
            }
        }
        ("POST", "/api/v1/obr2/jobs") => {
            let req: Obr2JobRequest = match serde_json::from_slice(&body) {
                Ok(r) => r,
                Err(e) => {
                    return write_json(
                        &mut stream,
                        400,
                        "Bad Request",
                        &serde_json::json!({"error": format!("invalid job JSON: {e}")}),
                    );
                }
            };
            let job_id = next_job_id();
            let initial = Obr2JobStatus {
                job_id,
                pool_index: req.pool_index,
                job_kind: req.job_kind.clone(),
                state: Obr2JobState::Queued,
                result_json: None,
                error: None,
            };
            global_jobs()
                .lock()
                .unwrap_or_else(|e| e.into_inner())
                .insert(job_id, initial.clone());
            let mgr_bg = Arc::clone(manager);
            thread::spawn(move || {
                if let Some(j) = global_jobs()
                    .lock()
                    .unwrap_or_else(|e| e.into_inner())
                    .get_mut(&job_id)
                {
                    j.state = Obr2JobState::Running;
                }
                let outcome = {
                    let mut mgr = mgr_bg.lock().unwrap_or_else(|e| e.into_inner());
                    mgr.obr2_execute_job(
                        req.pool_index,
                        &req.job_kind,
                        req.recompress,
                        req.coalesce_wide,
                    )
                };
                if let Some(j) = global_jobs()
                    .lock()
                    .unwrap_or_else(|e| e.into_inner())
                    .get_mut(&job_id)
                {
                    match outcome {
                        Ok(val) => {
                            j.state = Obr2JobState::Completed;
                            j.result_json = serde_json::to_string(&val).ok();
                        }
                        Err(err) => {
                            j.state = Obr2JobState::Failed;
                            j.error = Some(err.to_string());
                        }
                    }
                }
            });
            write_json(&mut stream, 202, "Accepted", &initial)
        }
        ("POST", "/api/v1/obr2/unlock") => {
            let req: Obr2UnlockRequest = match serde_json::from_slice(&body) {
                Ok(r) => r,
                Err(e) => {
                    return write_json(
                        &mut stream,
                        400,
                        "Bad Request",
                        &serde_json::json!({"error": format!("invalid unlock JSON: {e}")}),
                    );
                }
            };
            let key = if let Some(ref kf) = req.key_file {
                match KeyMaterial::from_key_file(std::path::Path::new(kf)) {
                    Ok(k) => Some(k),
                    Err(e) => {
                        return write_json(
                            &mut stream,
                            400,
                            "Bad Request",
                            &serde_json::json!({"error": e.to_string()}),
                        );
                    }
                }
            } else {
                req.passphrase.map(KeyMaterial::Passphrase)
            };
            let paths: Vec<PathBuf> = req.disks.iter().map(PathBuf::from).collect();
            let res = {
                let mut mgr = manager.lock().unwrap_or_else(|e| e.into_inner());
                mgr.attach_encrypted_obr2_pool(&paths, key, req.name, req.read_only)
            };
            match res {
                Ok((pool_index, pool_uuid, name)) => write_json(
                    &mut stream,
                    200,
                    "OK",
                    &Obr2UnlockResponse {
                        ok: true,
                        pool_index,
                        pool_uuid,
                        name,
                    },
                ),
                Err(err) => {
                    let (code, reason) = match &err {
                        ObrError::PolicyBlocked(_) => (403, "Forbidden"),
                        ObrError::InvalidArgument(_) => (400, "Bad Request"),
                        _ => (500, "Internal Server Error"),
                    };
                    write_json(
                        &mut stream,
                        code,
                        reason,
                        &serde_json::json!({"error": err.to_string()}),
                    )
                }
            }
        }
        ("POST", "/api/v1/action") => {
            let req: ActionRequest = match serde_json::from_slice(&body) {
                Ok(r) => r,
                Err(e) => {
                    return write_json(
                        &mut stream,
                        400,
                        "Bad Request",
                        &serde_json::json!({"error": format!("invalid action JSON: {e}")}),
                    );
                }
            };
            let (result, snapshot) = {
                let mut mgr = manager.lock().unwrap_or_else(|e| e.into_inner());
                let result = mgr.apply_checked(
                    req.pool_index,
                    req.expected_pool_uuid.as_deref(),
                    req.action,
                );
                let snapshot = mgr.snapshot_response();
                (result, snapshot)
            };
            match result {
                Ok(message) => {
                    let resp = ActionResponse {
                        ok: true,
                        message,
                        snapshot,
                    };
                    write_json(&mut stream, 200, "OK", &resp)
                }
                Err(err) => {
                    let (code, reason) = match &err {
                        ObrError::ReadOnly(_) | ObrError::PolicyBlocked(_) => (403, "Forbidden"),
                        ObrError::InvalidArgument(_) => (400, "Bad Request"),
                        _ => (500, "Internal Server Error"),
                    };
                    let resp = ActionResponse {
                        ok: false,
                        message: err.to_string(),
                        snapshot,
                    };
                    write_json(&mut stream, code, reason, &resp)
                }
            }
        }
        _ => write_json(
            &mut stream,
            404,
            "Not Found",
            &serde_json::json!({"error": format!("unknown route {method} {path}")}),
        ),
    }
}

fn write_text(
    stream: &mut TcpStream,
    code: u16,
    reason: &str,
    content_type: &str,
    body: &str,
) -> io::Result<()> {
    let header = format!(
        "HTTP/1.1 {code} {reason}\r\n\
         Content-Type: {content_type}\r\n\
         Content-Length: {}\r\n\
         Connection: close\r\n\r\n",
        body.len()
    );
    stream.write_all(header.as_bytes())?;
    stream.write_all(body.as_bytes())?;
    stream.flush()
}

const EMBEDDED_OBR2_WEB_UI: &str = r#"<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>OpenBeyondRAID v2 (OBR2) Console</title>
<style>
  :root{--bg:#0b1020;--card:#131b30;--border:#24304d;--fg:#e5ecff;--muted:#8fa2c9;--ok:#22c55e;--warn:#f59e0b;--bad:#ef4444;--accent:#38bdf8}
  body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.5 system-ui,Segoe UI,sans-serif;padding:20px}
  h1{margin:0 0 6px;font-size:20px;display:flex;align-items:center;gap:10px}
  .sub{color:var(--muted);margin-bottom:16px;font-size:13px}
  .bar{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:14px}
  input,button,select{background:#0f172a;color:var(--fg);border:1px solid var(--border);border-radius:8px;padding:6px 10px;font:inherit}
  button{background:#1d4ed8;border-color:#2563eb;cursor:pointer;font-weight:600}
  button.sec{background:#1e293b;border-color:#334155}
  button:hover{filter:brightness(1.12)}
  .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(370px,1fr));gap:14px}
  .card{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:14px}
  .card h2{margin:0 0 8px;font-size:15px;color:var(--accent);display:flex;justify-content:space-between}
  .pill{display:inline-block;padding:2px 8px;border-radius:999px;font-size:12px;font-weight:600;background:#1e293b}
  .ok{color:var(--ok)} .warn{color:var(--warn)} .bad{color:var(--bad)}
  .actions{display:flex;gap:6px;flex-wrap:wrap;margin:10px 0}
  pre{background:#0a0f1d;border:1px solid var(--border);border-radius:8px;padding:10px;overflow:auto;max-height:200px;font-size:12px}
</style>
</head>
<body>
<h1>OpenBeyondRAID v2 (OBR2) Management Console</h1>
<div class="sub">Datasets &amp; Quotas &bull; ARC Read Cache &bull; CoW Snapshots &amp; Clones &bull; AEAD Encryption &bull; SMART Predictive Health &bull; Multi-Vdev &bull; Prometheus <code>/metrics</code></div>
<div class="bar">
  <input id="tok" type="password" placeholder="Optional Bearer Token" style="min-width:220px">
  <button onclick="refreshAll()">Refresh All</button>
  <a href="/metrics" target="_blank" style="color:var(--accent);align-self:center;margin-left:8px">Prometheus /metrics &rarr;</a>
</div>
<div id="status" class="sub">Loading...</div>
<div class="grid" id="grid"></div>
<script>
function hdrs(json){const t=document.getElementById('tok').value.trim();const h={};if(t)h['Authorization']='Bearer '+t;if(json)h['Content-Type']='application/json';return h;}
async function getJson(u){const r=await fetch(u,{headers:hdrs(false)});if(!r.ok)throw new Error(u+': HTTP '+r.status);return r.json();}
async function postJson(u,b){const r=await fetch(u,{method:'POST',headers:hdrs(true),body:JSON.stringify(b)});const j=await r.json();if(!r.ok)throw new Error(j.error||('HTTP '+r.status));return j;}
async function uiAction(fn){const st=document.getElementById('status');try{const msg=await fn();st.textContent=msg;await refreshAll();}catch(e){st.textContent='Action failed: '+e.message;}}
async function createSnap(idx){const n=prompt('Snapshot name:','snap-'+Date.now());if(!n)return;await uiAction(async()=>{await postJson('/api/v1/obr2/snapshots',{pool_index:idx,op:'create',name:n});return 'Created snapshot '+n;});}
async function createDs(idx){const n=prompt('New dataset name:','vol-'+Date.now());if(!n)return;await uiAction(async()=>{await postJson('/api/v1/obr2/datasets',{pool_index:idx,op:'create',name:n,virtual_size:131072});return 'Created dataset '+n;});}
async function toggleComp(idx,cur){const next=cur==='None'?'zstd-balanced':'none';await uiAction(async()=>{await postJson('/api/v1/obr2/services',{pool_index:idx,compression:next});return 'Compression -> '+next;});}
async function runTick(idx){await uiAction(async()=>{const r=await postJson('/api/v1/obr2/policy/tick',{pool_index:idx});return 'Policy tick complete (gen '+r.final_generation+')';});}
async function runTrim(idx){await uiAction(async()=>{const r=await postJson('/api/v1/obr2/trim',{pool_index:idx});return 'Physical TRIM scanned '+r.free_chunks_scanned+' chunks ('+r.chunks_punched+' punched)';});}
async function runDefrag(idx){await uiAction(async()=>{const r=await postJson('/api/v1/obr2/defrag',{pool_index:idx,recompress:true,coalesce_wide:true});return 'Defrag moved '+r.stripes_defragged+' stripes (recompressed '+r.blocks_recompressed+')';});}
async function runSweep(idx){await uiAction(async()=>{const r=await postJson('/api/v1/obr2/dedup/sweep',{pool_index:idx});return 'Dedup sweep collapsed '+r.duplicate_stripes_collapsed+' stripes ('+r.bytes_reclaimed+' B freed)';});}
async function refreshAll(){
  const st=document.getElementById('status'), g=document.getElementById('grid');
  try{
    const [status,snaps,svcs,tiers,tel,ds,arc,smart]=await Promise.all([
      getJson('/api/v1/obr2/status'),getJson('/api/v1/obr2/snapshots'),
      getJson('/api/v1/obr2/services'),getJson('/api/v1/obr2/tiers'),
      getJson('/api/v1/obr2/telemetry'),getJson('/api/v1/obr2/datasets'),
      getJson('/api/v1/obr2/arc'),getJson('/api/v1/obr2/smart')
    ]);
    st.textContent='Connected — '+status.obr2_pools.length+' OBR2 pool(s) online';
    g.innerHTML=status.obr2_pools.map((p,i)=>{
      const sn=(snaps.pools[i]||{}).snapshots||[];
      const sv=(svcs.pools[i]||{}).services||{};
      const tl=(tel.pools[i]||{}).telemetry||{};
      const tr=(tiers.pools[i]||{}).tiers||{};
      const dsl=(ds.pools[i]||{}).datasets||[];
      const ar=(arc.pools[i]||{}).arc||{};
      const sm=(smart.pools[i]||{}).smart||{};
      const cls=p.health.state==='Healthy'?'ok':(p.health.state==='Degraded'?'warn':'bad');
      const scls=sm.overall_verdict==='Healthy'?'ok':(sm.overall_verdict==='Warning'?'warn':'bad');
      return `<div class="card"><h2><span>${p.name}</span><span class="pill ${cls}">${p.health.state}</span></h2>
        <div>Gen <b>${p.health.generation}</b> &bull; Redundancy <b>t=${p.health.configured_redundancy}</b> &bull; Disks <b>${p.health.present_disks}/${p.health.known_disks}</b> &bull; SMART <b class="${scls}">${sm.overall_verdict||'Healthy'}</b></div>
        <div>Compression: <b>${sv.compression||'None'}</b> &bull; Dedup: <b>${sv.dedup_enabled?'ON':'OFF'}</b> &bull; Encrypted: <b>${sv.encrypted?(sv.encryption_cipher||'YES'):'NO'}</b></div>
        <div>Datasets: <b>${dsl.length}</b> &bull; Snapshots: <b>${sn.length}</b> &bull; ARC Hit: <b>${((ar.hit_ratio_percent_x10||0)/10).toFixed(1)}%</b> (${ar.hits||0}/${(ar.hits||0)+(ar.misses||0)})</div>
        <div>Ops (R/W): <b>${tl.read_ops||0}/${tl.write_ops||0}</b> &bull; Read p99: <b>${tl.read_latency_p99_us||0} &micro;s</b> &bull; Fast/Cap: <b>${tr.fast_tier_stripes||0}/${tr.capacity_tier_stripes||0}</b></div>
        <div class="actions">
          <button onclick="createSnap(${p.pool_index})">+ Snapshot</button>
          <button onclick="createDs(${p.pool_index})">+ Dataset</button>
          <button class="sec" onclick="toggleComp(${p.pool_index},'${sv.compression||'None'}')">Toggle zstd</button>
          <button class="sec" onclick="runTick(${p.pool_index})">Policy Tick</button>
          <button class="sec" onclick="runTrim(${p.pool_index})">Physical TRIM</button>
          <button class="sec" onclick="runDefrag(${p.pool_index})">Defrag+Recompress</button>
          <button class="sec" onclick="runSweep(${p.pool_index})">Dedup Sweep</button>
        </div>
        <pre>${JSON.stringify({datasets:dsl.map(x=>x.name),snapshots:sn.map(x=>x.name),arc:ar},null,2)}</pre></div>`;
    }).join('');
  }catch(e){st.textContent='Auth required or error: '+e.message;}
}
refreshAll();
</script>
</body>
</html>"#;

fn write_json<T: serde::Serialize>(
    stream: &mut TcpStream,
    code: u16,
    reason: &str,
    payload: &T,
) -> io::Result<()> {
    let (status_code, status_reason, body) = match serde_json::to_vec(payload) {
        Ok(b) => (code, reason, b),
        Err(_) => (
            500,
            "Internal Server Error",
            br#"{"error":"response serialization failed"}"#.to_vec(),
        ),
    };
    let header = format!(
        "HTTP/1.1 {status_code} {status_reason}\r\n\
         Content-Type: application/json\r\n\
         Content-Length: {}\r\n\
         Connection: close\r\n\r\n",
        body.len()
    );
    stream.write_all(header.as_bytes())?;
    stream.write_all(&body)?;
    stream.flush()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::client::RemoteBenchClient;
    use openbeyondraid::{EncryptionCipher, KeyMaterial, Obr2Pool};
    use std::fs::File;

    #[test]
    fn async_job_queue_and_encrypted_pool_unlock_work_over_http() {
        let tmp = tempfile::tempdir().unwrap();
        let sandbox_dir = tmp.path().join("sandbox");
        let mgr = LiveBenchManager::open_sandbox(&sandbox_dir, true).unwrap();
        let shared = Arc::new(Mutex::new(mgr));
        let mut daemon = spawn_daemon("127.0.0.1:0", shared, Some("test-secret".into())).unwrap();
        let client = RemoteBenchClient::new(&daemon.base_url(), Some("test-secret".into())).unwrap();

        // 1. Submit async background scrub job on sandbox OBR2 pool (index 0) -> 202 Accepted
        let job = client
            .obr2_submit_job(&Obr2JobRequest {
                pool_index: 0,
                job_kind: "scrub".into(),
                recompress: false,
                coalesce_wide: false,
            })
            .unwrap();
        assert!(job.job_id >= 1);
        let mut final_state = job.state;
        for _ in 0..50 {
            let st = client.obr2_get_job(job.job_id).unwrap();
            final_state = st.state;
            if matches!(final_state, Obr2JobState::Completed | Obr2JobState::Failed) {
                assert_eq!(st.error, None);
                break;
            }
            thread::sleep(Duration::from_millis(20));
        }
        assert_eq!(final_state, Obr2JobState::Completed);

        // 2. Create an encrypted OBR2 pool on disk and unlock it at runtime over HTTP!
        let enc_dir = tempfile::tempdir().unwrap();
        let disks: Vec<PathBuf> = (0..3)
            .map(|i| {
                let p = enc_dir.path().join(format!("enc{i}.img"));
                let f = File::create(&p).unwrap();
                f.set_len(8 * 1024 * 1024).unwrap();
                p
            })
            .collect();
        let p = Obr2Pool::create_encrypted(
            &disks,
            1,
            4096,
            Some(1024 * 1024),
            false,
            EncryptionCipher::Aes256Gcm,
            &KeyMaterial::Passphrase("top-secret-42".into()),
            None,
        )
        .unwrap();
        let expected_uuid = p.pool_uuid().to_string();
        drop(p);

        let unlocked = client
            .obr2_unlock_pool(&Obr2UnlockRequest {
                disks: disks.iter().map(|d| d.display().to_string()).collect(),
                passphrase: Some("top-secret-42".into()),
                key_file: None,
                name: Some("Vault Pool".into()),
                read_only: false,
            })
            .unwrap();
        assert!(unlocked.ok);
        assert_eq!(unlocked.pool_uuid, expected_uuid);
        assert_eq!(unlocked.name, "Vault Pool");

        daemon.shutdown();
    }
}
