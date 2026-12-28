//! Minimal, hardened stdlib HTTP/1.1 JSON server exposing `LiveBenchManager` over loopback or Tailscale.

use std::io::{self, BufRead, BufReader, Read, Write};
use std::net::{IpAddr, SocketAddr, TcpListener, TcpStream};
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

use openbeyondraid::ObrError;
use opendrobo_proto::{ActionRequest, ActionResponse, HealthResponse};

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
            #[derive(serde::Deserialize)]
            struct SnapReq {
                pool_index: usize,
                op: String,
                name: String,
                #[serde(default)]
                to: Option<String>,
            }
            let req: SnapReq = match serde_json::from_slice(&body) {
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
            #[derive(serde::Deserialize)]
            struct SvcReq {
                pool_index: usize,
                #[serde(default)]
                compression: Option<String>,
                #[serde(default)]
                dedup: Option<bool>,
                #[serde(default)]
                queue_depth: Option<u16>,
            }
            let req: SvcReq = match serde_json::from_slice(&body) {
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
            #[derive(serde::Deserialize)]
            struct PlanReq {
                disk_sizes_bytes: Vec<u64>,
                #[serde(default)]
                desired_usable_bytes: Option<u64>,
                #[serde(default)]
                max_simultaneous_failures: Option<usize>,
                #[serde(default)]
                block_size: Option<u32>,
            }
            let req: PlanReq = match serde_json::from_slice(&body) {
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
            #[derive(serde::Deserialize)]
            struct OptReq {
                pool_index: usize,
                profile: String,
                #[serde(default)]
                dry_run: bool,
                #[serde(default)]
                force: bool,
            }
            let req: OptReq = match serde_json::from_slice(&body) {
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
  .sub{color:var(--muted);margin-bottom:18px;font-size:13px}
  .bar{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:16px}
  input,button,select{background:#0f172a;color:var(--fg);border:1px solid var(--border);border-radius:8px;padding:7px 10px;font:inherit}
  button{background:#1d4ed8;border-color:#2563eb;cursor:pointer;font-weight:600}
  button:hover{filter:brightness(1.12)}
  .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(330px,1fr));gap:14px}
  .card{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:14px}
  .card h2{margin:0 0 8px;font-size:15px;color:var(--accent)}
  .pill{display:inline-block;padding:2px 8px;border-radius:999px;font-size:12px;font-weight:600;background:#1e293b}
  .ok{color:var(--ok)} .warn{color:var(--warn)} .bad{color:var(--bad)}
  pre{background:#0a0f1d;border:1px solid var(--border);border-radius:8px;padding:10px;overflow:auto;max-height:220px;font-size:12px}
</style>
</head>
<body>
<h1>OpenBeyondRAID v2 (OBR2) Management Console</h1>
<div class="sub">CoW Snapshots &bull; AEAD Encryption &bull; Tiered Storage &bull; Compression/Dedup &bull; Prometheus <code>/metrics</code></div>
<div class="bar">
  <input id="tok" type="password" placeholder="Optional Bearer Token" style="min-width:240px">
  <button onclick="refreshAll()">Refresh Telemetry</button>
  <a href="/metrics" target="_blank" style="color:var(--accent);align-self:center;margin-left:8px">Open Prometheus /metrics &rarr;</a>
</div>
<div id="status" class="sub">Loading...</div>
<div class="grid" id="grid"></div>
<script>
function hdrs(){const t=document.getElementById('tok').value.trim();return t?{'Authorization':'Bearer '+t}:{};}
async function getJson(u){const r=await fetch(u,{headers:hdrs()});if(!r.ok)throw new Error(u+': HTTP '+r.status);return r.json();}
async function refreshAll(){
  const st=document.getElementById('status'), g=document.getElementById('grid');
  try{
    const [status,snaps,svcs,tiers,tel]=await Promise.all([
      getJson('/api/v1/obr2/status'),getJson('/api/v1/obr2/snapshots'),
      getJson('/api/v1/obr2/services'),getJson('/api/v1/obr2/tiers'),getJson('/api/v1/obr2/telemetry')
    ]);
    st.textContent='Connected — '+status.obr2_pools.length+' OBR2 pool(s) online';
    g.innerHTML=status.obr2_pools.map((p,i)=>{
      const sn=(snaps.pools[i]||{}).snapshots||[];
      const sv=(svcs.pools[i]||{}).services||{};
      const tl=(tel.pools[i]||{}).telemetry||{};
      const tr=(tiers.pools[i]||{}).tiers||{};
      const cls=p.health.state==='Healthy'?'ok':(p.health.state==='Degraded'?'warn':'bad');
      return `<div class="card"><h2>${p.name} <span class="pill ${cls}">${p.health.state}</span></h2>
        <div>Gen <b>${p.health.generation}</b> &bull; Redundancy <b>t=${p.health.configured_redundancy}</b> (eff ${p.health.effective_redundancy}) &bull; Disks <b>${p.health.present_disks}/${p.health.known_disks}</b></div>
        <div>Compression: <b>${sv.compression||'None'}</b> &bull; Dedup: <b>${sv.dedup_enabled?'ON':'OFF'}</b> &bull; Encrypted: <b>${sv.encrypted?(sv.encryption_cipher||'YES'):'NO'}</b></div>
        <div>Snapshots: <b>${sn.length}</b> &bull; Fast/Cap Stripes: <b>${tr.fast_tier_stripes||0}/${tr.capacity_tier_stripes||0}</b></div>
        <div>Ops (R/W): <b>${tl.read_ops||0}/${tl.write_ops||0}</b> &bull; Read p99: <b>${tl.read_latency_p99_us||0} &micro;s</b></div>
        <pre>${JSON.stringify({snapshots:sn.map(x=>x.name),services:sv},null,2)}</pre></div>`;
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
