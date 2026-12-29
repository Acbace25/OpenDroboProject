//! Lightweight stdlib HTTP/1.1 JSON client for connecting `opendrobo-app` to a remote `opendrobo-daemon`.

use std::io::{self, BufRead, BufReader, Read, Write};
use std::net::{TcpStream, ToSocketAddrs};
use std::time::{Duration, Instant};

use opendrobo_proto::{
    ActionRequest, ActionResponse, BenchAction, BenchSnapshotResponse, HealthResponse,
    Obr2JobRequest, Obr2JobStatus, Obr2UnlockRequest, Obr2UnlockResponse,
};

const CONNECT_TIMEOUT: Duration = Duration::from_secs(3);
const IO_TIMEOUT: Duration = Duration::from_secs(15);

/// Socket reader enforcing a single absolute wall-clock deadline across response headers and body.
struct ClientDeadlineReader {
    stream: TcpStream,
    deadline: Instant,
}

impl Read for ClientDeadlineReader {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        let Some(rem) = self.deadline.checked_duration_since(Instant::now()) else {
            return Err(io::Error::new(
                io::ErrorKind::TimedOut,
                "remote response deadline exceeded",
            ));
        };
        self.stream
            .set_read_timeout(Some(rem.max(Duration::from_millis(1))))?;
        match self.stream.read(buf) {
            Err(e) if matches!(e.kind(), io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut) => {
                Err(io::Error::new(
                    io::ErrorKind::TimedOut,
                    "remote response deadline exceeded",
                ))
            }
            other => other,
        }
    }
}

#[derive(Clone)]
pub struct RemoteBenchClient {
    pub base_url: String,
    host_port: String,
    bearer_token: Option<String>,
}

impl std::fmt::Debug for RemoteBenchClient {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("RemoteBenchClient")
            .field("base_url", &self.base_url)
            .field("host_port", &self.host_port)
            .field(
                "bearer_token",
                &self.bearer_token.as_ref().map(|_| "<redacted>"),
            )
            .finish()
    }
}

impl RemoteBenchClient {
    /// Parse `http://host:port` (or `host:port`, including bracketed IPv6 `[::1]:9085`) into a remote client.
    pub fn new(base_url: &str, bearer_token: Option<String>) -> Result<Self, String> {
        if base_url.bytes().any(|b| b == b'\r' || b == b'\n') {
            return Err("invalid remote address: contains CR/LF".into());
        }
        if let Some(ref tok) = bearer_token {
            if tok.bytes().any(|b| b == b'\r' || b == b'\n') {
                return Err("invalid bearer token: contains CR/LF".into());
            }
        }
        let trimmed = base_url.trim().trim_end_matches('/');
        let without_scheme = if let Some(rest) = trimmed.strip_prefix("http://") {
            rest
        } else if trimmed.starts_with("https://") {
            return Err("HTTPS direct client not yet enabled; connect over Tailscale http://<ip>:9085".into());
        } else {
            trimmed
        };
        let host_port = without_scheme
            .split('/')
            .next()
            .unwrap_or(without_scheme)
            .to_string();
        if host_port.is_empty() {
            return Err(format!("invalid remote address: {base_url}"));
        }
        let host_port = if host_port.starts_with('[') {
            if host_port.contains("]:") {
                host_port
            } else {
                format!("{host_port}:9085")
            }
        } else if host_port.contains(':') {
            host_port
        } else {
            format!("{host_port}:9085")
        };
        Ok(Self {
            base_url: format!("http://{host_port}"),
            host_port,
            bearer_token,
        })
    }

    pub fn health(&self) -> Result<HealthResponse, String> {
        let (status, body) = self.request("GET", "/api/v1/health", None)?;
        if status != 200 {
            return Err(format!("daemon health returned HTTP {status}: {}", String::from_utf8_lossy(&body)));
        }
        serde_json::from_slice(&body).map_err(|e| format!("bad health JSON: {e}"))
    }

    pub fn fetch_snapshot(&self) -> Result<BenchSnapshotResponse, String> {
        let (status, body) = self.request("GET", "/api/v1/snapshot", None)?;
        if status == 401 {
            return Err("unauthorized (check --token / OPENDROBO_TOKEN)".into());
        }
        if status != 200 {
            return Err(format!("snapshot returned HTTP {status}: {}", String::from_utf8_lossy(&body)));
        }
        serde_json::from_slice(&body).map_err(|e| format!("bad snapshot JSON: {e}"))
    }

    pub fn send_action(
        &self,
        pool_index: Option<usize>,
        action: BenchAction,
    ) -> Result<ActionResponse, String> {
        self.send_action_for_pool(pool_index, None, action)
    }

    pub fn send_action_for_pool(
        &self,
        pool_index: Option<usize>,
        expected_pool_uuid: Option<String>,
        action: BenchAction,
    ) -> Result<ActionResponse, String> {
        let req = ActionRequest {
            pool_index,
            expected_pool_uuid,
            action,
        };
        let payload = serde_json::to_vec(&req).map_err(|e| format!("encode action: {e}"))?;
        let (status, body) = self.request("POST", "/api/v1/action", Some(&payload))?;
        if status == 401 {
            return Err("unauthorized (check --token / OPENDROBO_TOKEN)".into());
        }
        serde_json::from_slice(&body)
            .map_err(|e| format!("HTTP {status} invalid action response ({e}): {}", String::from_utf8_lossy(&body)))
    }

    pub fn obr2_status(&self) -> Result<serde_json::Value, String> {
        let (status, body) = self.request("GET", "/api/v1/obr2/status", None)?;
        if status != 200 {
            return Err(format!("obr2 status HTTP {status}: {}", String::from_utf8_lossy(&body)));
        }
        serde_json::from_slice(&body).map_err(|e| format!("bad obr2 status JSON: {e}"))
    }

    pub fn obr2_submit_job(&self, req: &Obr2JobRequest) -> Result<Obr2JobStatus, String> {
        let payload = serde_json::to_vec(req).map_err(|e| format!("encode job: {e}"))?;
        let (status, body) = self.request("POST", "/api/v1/obr2/jobs", Some(&payload))?;
        if status != 202 && status != 200 {
            return Err(format!("obr2 job HTTP {status}: {}", String::from_utf8_lossy(&body)));
        }
        serde_json::from_slice(&body).map_err(|e| format!("bad job JSON: {e}"))
    }

    pub fn obr2_get_job(&self, job_id: u64) -> Result<Obr2JobStatus, String> {
        let (status, body) = self.request("GET", &format!("/api/v1/obr2/jobs/{job_id}"), None)?;
        if status != 200 {
            return Err(format!("obr2 get job HTTP {status}: {}", String::from_utf8_lossy(&body)));
        }
        serde_json::from_slice(&body).map_err(|e| format!("bad job JSON: {e}"))
    }

    pub fn obr2_unlock_pool(&self, req: &Obr2UnlockRequest) -> Result<Obr2UnlockResponse, String> {
        let payload = serde_json::to_vec(req).map_err(|e| format!("encode unlock: {e}"))?;
        let (status, body) = self.request("POST", "/api/v1/obr2/unlock", Some(&payload))?;
        if status != 200 {
            return Err(format!("obr2 unlock HTTP {status}: {}", String::from_utf8_lossy(&body)));
        }
        serde_json::from_slice(&body).map_err(|e| format!("bad unlock JSON: {e}"))
    }

    fn request(
        &self,
        method: &str,
        path: &str,
        body: Option<&[u8]>,
    ) -> Result<(u16, Vec<u8>), String> {
        let addr = self
            .host_port
            .to_socket_addrs()
            .map_err(|e| format!("resolve {}: {e}", self.host_port))?
            .next()
            .ok_or_else(|| format!("no address resolved for {}", self.host_port))?;

        let mut stream = TcpStream::connect_timeout(&addr, CONNECT_TIMEOUT)
            .map_err(|e| format!("connect {}: {e}", self.host_port))?;
        stream
            .set_read_timeout(Some(IO_TIMEOUT))
            .map_err(|e| e.to_string())?;
        stream
            .set_write_timeout(Some(IO_TIMEOUT))
            .map_err(|e| e.to_string())?;

        let payload = body.unwrap_or(&[]);
        let mut req = format!(
            "{method} {path} HTTP/1.1\r\n\
             Host: {}\r\n\
             Connection: close\r\n",
            self.host_port
        );
        if let Some(ref tok) = self.bearer_token {
            req.push_str(&format!("Authorization: Bearer {tok}\r\n"));
        }
        if body.is_some() {
            req.push_str("Content-Type: application/json\r\n");
            req.push_str(&format!("Content-Length: {}\r\n", payload.len()));
        }
        req.push_str("\r\n");

        stream
            .write_all(req.as_bytes())
            .map_err(|e| format!("write header: {e}"))?;
        if !payload.is_empty() {
            stream
                .write_all(payload)
                .map_err(|e| format!("write body: {e}"))?;
        }
        stream.flush().map_err(|e| format!("flush: {e}"))?;

        const MAX_RESPONSE_BYTES: usize = 16 * 1024 * 1024;
        const MAX_RESP_HEADER_BYTES: usize = 32 * 1024;

        let deadline = Instant::now() + IO_TIMEOUT;
        let mut reader = BufReader::new(ClientDeadlineReader { stream, deadline });
        let mut status_line = String::new();
        reader
            .by_ref()
            .take(4096)
            .read_line(&mut status_line)
            .map_err(|e| format!("read status: {e}"))?;
        let status: u16 = status_line
            .split_whitespace()
            .nth(1)
            .and_then(|s| s.parse().ok())
            .ok_or_else(|| format!("malformed HTTP response: {status_line:?}"))?;

        let mut content_length: Option<usize> = None;
        let mut header_total = status_line.len();
        loop {
            let mut line = String::new();
            let cap = MAX_RESP_HEADER_BYTES.saturating_sub(header_total).max(1);
            let n = reader
                .by_ref()
                .take(cap as u64)
                .read_line(&mut line)
                .map_err(|e| e.to_string())?;
            if n == 0 || line.trim().is_empty() {
                break;
            }
            header_total += n;
            if header_total > MAX_RESP_HEADER_BYTES {
                return Err("remote HTTP response headers exceed 32 KiB".into());
            }
            if let Some((k, v)) = line.trim().split_once(':') {
                if k.trim().eq_ignore_ascii_case("content-length") {
                    content_length = v.trim().parse().ok();
                }
            }
        }

        let mut resp_body = Vec::new();
        match content_length {
            Some(len) if len > MAX_RESPONSE_BYTES => {
                return Err(format!(
                    "remote HTTP response Content-Length ({len} B) exceeds {MAX_RESPONSE_BYTES} B cap"
                ));
            }
            Some(len) => {
                resp_body.resize(len, 0);
                reader
                    .read_exact(&mut resp_body)
                    .map_err(|e| format!("read body: {e}"))?;
            }
            None => {
                reader
                    .by_ref()
                    .take((MAX_RESPONSE_BYTES + 1) as u64)
                    .read_to_end(&mut resp_body)
                    .map_err(|e| format!("read body: {e}"))?;
                if resp_body.len() > MAX_RESPONSE_BYTES {
                    return Err(format!(
                        "remote HTTP response body exceeds {MAX_RESPONSE_BYTES} B cap"
                    ));
                }
            }
        }
        Ok((status, resp_body))
    }
}
