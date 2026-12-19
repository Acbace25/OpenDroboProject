//! Minimal, hardened stdlib HTTP/1.1 JSON server exposing `LiveBenchManager` over loopback or Tailscale.

use std::io::{self, BufRead, BufReader, Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread::{self, JoinHandle};
use std::time::Duration;

use openbeyondraid::ObrError;
use opendrobo_proto::{ActionRequest, ActionResponse, HealthResponse};

use crate::manager::LiveBenchManager;

const MAX_HEADER_BYTES: usize = 16 * 1024;
const MAX_BODY_BYTES: usize = 64 * 1024;
const IO_TIMEOUT: Duration = Duration::from_secs(5);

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
    let listener = TcpListener::bind(addr)?;
    let local_addr = listener.local_addr()?;
    let stop = Arc::new(AtomicBool::new(false));
    let stop_bg = Arc::clone(&stop);

    let join = thread::spawn(move || {
        for incoming in listener.incoming() {
            if stop_bg.load(Ordering::SeqCst) {
                break;
            }
            let Ok(stream) = incoming else {
                continue;
            };
            let mgr = Arc::clone(&manager);
            let tok = bearer_token.clone();
            thread::spawn(move || {
                let _ = handle_connection(stream, &mgr, tok.as_deref());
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
    for incoming in listener.incoming() {
        let Ok(stream) = incoming else {
            continue;
        };
        let mgr = Arc::clone(&manager);
        let tok = bearer_token.clone();
        thread::spawn(move || {
            let _ = handle_connection(stream, &mgr, tok.as_deref());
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

fn handle_connection(
    mut stream: TcpStream,
    manager: &Arc<Mutex<LiveBenchManager>>,
    expected_token: Option<&str>,
) -> io::Result<()> {
    stream.set_read_timeout(Some(IO_TIMEOUT))?;
    stream.set_write_timeout(Some(IO_TIMEOUT))?;

    let mut reader = BufReader::new(stream.try_clone()?);
    let mut req_line = String::new();
    if reader.read_line(&mut req_line)? == 0 {
        return Ok(());
    }
    let parts: Vec<&str> = req_line.trim().split_whitespace().collect();
    if parts.len() < 2 {
        return write_json(&mut stream, 400, "Bad Request", &serde_json::json!({"error": "malformed request line"}));
    }
    let method = parts[0];
    let path = parts[1].split('?').next().unwrap_or(parts[1]);

    let mut header_bytes = req_line.len();
    let mut auth_header: Option<String> = None;
    let mut content_length: usize = 0;

    loop {
        let mut line = String::new();
        let n = reader.read_line(&mut line)?;
        if n == 0 {
            break;
        }
        header_bytes += n;
        if header_bytes > MAX_HEADER_BYTES {
            return write_json(&mut stream, 413, "Payload Too Large", &serde_json::json!({"error": "headers too large"}));
        }
        let trimmed = line.trim();
        if trimmed.is_empty() {
            break;
        }
        if let Some((k, v)) = trimmed.split_once(':') {
            let key = k.trim().to_ascii_lowercase();
            let val = v.trim();
            if key == "authorization" {
                auth_header = Some(val.to_string());
            } else if key == "content-length" {
                content_length = val.parse().unwrap_or(usize::MAX);
            }
        }
    }

    if content_length > MAX_BODY_BYTES {
        return write_json(&mut stream, 413, "Payload Too Large", &serde_json::json!({"error": "body exceeds 64 KiB"}));
    }

    let mut body = vec![0u8; content_length];
    if content_length > 0 {
        reader.read_exact(&mut body)?;
    }

    // Enforce bearer token on EVERY endpoint when configured.
    if let Some(expected) = expected_token {
        let provided = auth_header
            .as_deref()
            .and_then(|h| h.strip_prefix("Bearer "))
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

    match (method, path) {
        ("GET", "/api/v1/health") => {
            let mgr = manager.lock().unwrap();
            let resp = HealthResponse {
                status: "ok".into(),
                host: mgr.host.clone(),
                version: env!("CARGO_PKG_VERSION").into(),
                pool_count: mgr.pools.len(),
            };
            write_json(&mut stream, 200, "OK", &resp)
        }
        ("GET", "/api/v1/snapshot") => {
            let mut mgr = manager.lock().unwrap();
            let resp = mgr.snapshot_response();
            write_json(&mut stream, 200, "OK", &resp)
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
            let mut mgr = manager.lock().unwrap();
            let result = mgr.apply(req.pool_index, req.action);
            let snapshot = mgr.snapshot_response();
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
                        ObrError::Fenced(_) => (403, "Forbidden"),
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

fn write_json<T: serde::Serialize>(
    stream: &mut TcpStream,
    code: u16,
    reason: &str,
    payload: &T,
) -> io::Result<()> {
    let body = serde_json::to_vec(payload).unwrap_or_else(|_| b"{}".to_vec());
    let header = format!(
        "HTTP/1.1 {code} {reason}\r\n\
         Content-Type: application/json\r\n\
         Content-Length: {}\r\n\
         Connection: close\r\n\r\n",
        body.len()
    );
    stream.write_all(header.as_bytes())?;
    stream.write_all(&body)?;
    stream.flush()
}
