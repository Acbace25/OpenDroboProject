//! One verified endpoint and its bearer token, stored as one Keychain password.
//! Never derive Debug for credentials or forward server error bodies to the UI.
use crate::store::BenchStore;

pub struct Connection {
    address: String,
    token: String,
}

pub fn endpoint(input: &str) -> Result<String, &'static str> {
    const INVALID: &str = "Enter a host or IP and optional port, without a path or credentials.";
    let input = input.trim().to_ascii_lowercase();
    if input.starts_with("https://") {
        return Err("HTTPS isn't supported. Use the daemon's Tailscale address over HTTP.");
    }
    let host = input.strip_prefix("http://").unwrap_or(&input);
    let host = host.strip_suffix('/').unwrap_or(host);
    let (name, port) = if host.starts_with('[') {
        let (ip, suffix) = host.split_once(']').ok_or(INVALID)?;
        ip[1..].parse::<std::net::Ipv6Addr>().map_err(|_| INVALID)?;
        (
            &host[..=ip.len()],
            if suffix.is_empty() {
                None
            } else {
                Some(suffix.strip_prefix(':').ok_or(INVALID)?)
            },
        )
    } else {
        let (name, port) = host
            .split_once(':')
            .map_or((host, None), |(h, p)| (h, Some(p)));
        if name.is_empty()
            || name.len() > 253
            || name.split('.').any(|label| {
                label.is_empty()
                    || label.len() > 63
                    || label.starts_with('-')
                    || label.ends_with('-')
                    || !label
                        .bytes()
                        .all(|b| b.is_ascii_alphanumeric() || b == b'-')
            })
        {
            return Err(INVALID);
        }
        (name, port)
    };
    let port = port.unwrap_or("9085");
    let port = port
        .parse::<u16>()
        .ok()
        .filter(|&n| n != 0 && !port.starts_with('+'))
        .ok_or(INVALID)?;
    Ok(format!("http://{name}:{port}"))
}

impl Connection {
    pub fn new(address: &str, token: String) -> Result<Self, &'static str> {
        let address = endpoint(address)?;
        if token.is_empty()
            || token.len() > 4096
            || token.chars().any(char::is_control)
            || token.trim() != token
        {
            return Err("Enter a bearer token without surrounding whitespace or line breaks.");
        }
        Ok(Self { address, token })
    }

    pub fn address(&self) -> &str {
        &self.address
    }

    pub fn decode(value: &[u8]) -> Result<Self, &'static str> {
        let (address, token) = std::str::from_utf8(value)
            .ok()
            .and_then(|s| s.split_once('\n'))
            .ok_or("The saved connection is invalid. Please enter it again.")?;
        Self::new(address, token.to_owned())
    }

    /// A blank field retries the saved connection, never redirects its secret.
    pub fn retry(self, address: &str) -> Result<BenchStore, &'static str> {
        if endpoint(address)? != self.address {
            return Err("Enter a new token when changing the daemon address.");
        }
        self.connect()
    }

    pub fn connect(self) -> Result<BenchStore, &'static str> {
        BenchStore::connect_remote(&self.address, Some(self.token)).map_err(|e| {
            if e.starts_with("unauthorized ") {
                "The daemon rejected the token. Check it and try again."
            } else {
                "Can't reach the daemon. Check the address, Tailscale and daemon status."
            }
        })
    }

    pub fn connect_and_save(
        self,
        save: impl FnOnce(&[u8]) -> Result<(), &'static str>,
    ) -> Result<BenchStore, &'static str> {
        let record = format!("{}\n{}", self.address, self.token);
        let store = self.connect()?;
        save(record.as_bytes())?;
        Ok(store)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use opendrobo_daemon::{LiveBenchManager, spawn_daemon};
    use std::sync::{Arc, Mutex};

    #[test]
    fn validates_before_using_a_secret() {
        assert_eq!(
            endpoint(" HTTP://Server.TS.net/ "),
            Ok("http://server.ts.net:9085".into())
        );
        assert_eq!(endpoint("http://[::1]:123"), Ok("http://[::1]:123".into()));
        for bad in [
            "",
            ":123",
            "http://",
            "https://a",
            "a:0",
            "a:65536",
            "a/b",
            "a@b",
            "a?x",
            "a#x",
            "a\nb",
            "a:80:81",
            "[::1]x",
        ] {
            assert!(endpoint(bad).is_err(), "{bad}");
        }
        for bad in ["", " ", "secret\nheader", "secret\r", "\0"] {
            assert!(Connection::new("server", bad.into()).is_err());
        }
        for broken in [
            &b"server"[..],
            b"server\n",
            b"server\nsecret\nextra",
            b"server\n\xff",
        ] {
            assert!(Connection::decode(broken).is_err());
        }
    }

    #[test]
    fn only_a_verified_connection_replaces_the_saved_pair() {
        let mut daemon = spawn_daemon(
            "127.0.0.1:0",
            Arc::new(Mutex::new(LiveBenchManager::empty())),
            Some("test-token".into()),
        )
        .unwrap();
        let url = daemon.base_url();
        let profile = || Connection::new(&url, "test-token".into()).unwrap();
        let mut saved = Vec::new();
        assert!(
            profile()
                .connect_and_save(|bytes| {
                    saved = bytes.to_vec();
                    Ok(())
                })
                .unwrap()
                .is_remote()
        );
        let bad = Connection::new(&url, "wrong-token".into()).unwrap();
        assert!(bad.connect_and_save(|_| panic!("must not save")).is_err());
        assert_eq!(
            profile().connect_and_save(|_| Err("denied")).err(),
            Some("denied")
        );
        assert!(
            Connection::decode(&saved)
                .unwrap()
                .retry(&url)
                .unwrap()
                .is_remote()
        );
        for other in ["other-host", "127.0.0.1:1"] {
            assert_eq!(
                Connection::decode(&saved).unwrap().retry(other).err(),
                Some("Enter a new token when changing the daemon address.")
            );
        }
        daemon.shutdown();
    }
}
