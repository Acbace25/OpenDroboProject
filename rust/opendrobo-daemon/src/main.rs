//! `opendrobo-daemon` — headless Rust HTTP/JSON daemon serving live `OBR1`/`OBR2` pools
//! for remote Hardware Bench clients over Tailscale or localhost.

use std::net::SocketAddr;
use std::path::PathBuf;
use std::sync::{Arc, Mutex};

use opendrobo_daemon::{LiveBenchManager, serve_blocking};

fn usage() -> ! {
    eprintln!(
        "opendrobo-daemon — remote OpenDrobo storage daemon\n\n\
         USAGE:\n\
         \topendrobo-daemon [--bind 127.0.0.1:9085] [--token SECRET] [--workspace DIR] [--reset]\n\
         \topendrobo-daemon --bind <tailscale-ip>:9085 --token SECRET --open d0.img --open d1.img ...\n\n\
         SECURITY:\n\
         \t- Defaults to loopback 127.0.0.1:9085.\n\
         \t- Non-loopback binds require --token (or OPENDROBO_TOKEN) unless --allow-unauthenticated is set.\n\
         \t- Wildcard binds (0.0.0.0 / ::) are rejected unless --allow-wildcard-bind is explicitly passed."
    );
    std::process::exit(2);
}

fn main() {
    let mut bind = "127.0.0.1:9085".to_string();
    let mut token = std::env::var("OPENDROBO_TOKEN").ok().filter(|s| !s.is_empty());
    let mut workspace = std::env::temp_dir().join("opendrobo-daemon-bench");
    let mut reset = false;
    let mut open_disks: Vec<PathBuf> = Vec::new();
    let mut read_only = false;
    let mut allow_unauth = false;
    let mut allow_wildcard = false;

    let mut argv = std::env::args().skip(1);
    while let Some(arg) = argv.next() {
        let (flag, inline) = match arg.split_once('=') {
            Some((f, v)) => (f.to_string(), Some(v.to_string())),
            None => (arg, None),
        };
        let mut value = || inline.clone().or_else(|| argv.next()).unwrap_or_default();
        match flag.as_str() {
            "--bind" | "-b" => bind = value(),
            "--token" | "-t" => token = Some(value()).filter(|s| !s.is_empty()),
            "--workspace" | "-w" => workspace = PathBuf::from(value()),
            "--reset" => reset = true,
            "--open" => open_disks.push(PathBuf::from(value())),
            "--read-only" => read_only = true,
            "--allow-unauthenticated" => allow_unauth = true,
            "--allow-wildcard-bind" => allow_wildcard = true,
            "--help" | "-h" => usage(),
            other => {
                eprintln!("unknown argument: {other}");
                usage();
            }
        }
    }

    let parsed: SocketAddr = bind.parse().unwrap_or_else(|e| {
        eprintln!("Invalid --bind address '{bind}': {e}");
        std::process::exit(2);
    });
    if parsed.ip().is_unspecified() && !allow_wildcard {
        eprintln!(
            "Refusing wildcard bind '{bind}'. Bind specifically to 127.0.0.1 or your Tailscale IP (or pass --allow-wildcard-bind)."
        );
        std::process::exit(2);
    }
    if !parsed.ip().is_loopback() && token.is_none() && !allow_unauth {
        eprintln!(
            "Refusing non-loopback bind '{bind}' without a bearer token. Pass --token <secret> or set OPENDROBO_TOKEN."
        );
        std::process::exit(2);
    }

    let mgr = if !open_disks.is_empty() {
        LiveBenchManager::open_custom_disks(&open_disks, read_only)
            .expect("failed to open OBR1/OBR2 disk images")
    } else {
        LiveBenchManager::open_sandbox(&workspace, reset)
            .expect("failed to initialize OBR1/OBR2 sandbox")
    };

    let host = mgr.host.clone();
    let pool_count = mgr.pools.len();
    let auth_state = if token.is_some() {
        "bearer token enabled"
    } else {
        "no token (loopback)"
    };
    eprintln!("opendrobo-daemon listening on http://{bind} (host={host}, pools={pool_count}, {auth_state})");
    eprintln!(
        "Connect from Mac: cargo run -p opendrobo-app -- --remote http://{bind}{}",
        if token.is_some() { " --token <token>" } else { "" }
    );

    serve_blocking(&bind, Arc::new(Mutex::new(mgr)), token).expect("daemon server failed");
}
