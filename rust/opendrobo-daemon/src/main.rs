//! `opendrobo-daemon` — headless Rust HTTP/JSON daemon serving live `OBR1`/`OBR2` pools
//! and strictly read-only physical Drobo DAS telemetry (`SG_IO` Mode Page `0x3A`).

use std::net::SocketAddr;
use std::path::PathBuf;
use std::sync::{Arc, Mutex};

use opendrobo_daemon::{
    LiveBenchManager, MockDrobo5dTransport, PhysicalDrobo5dProvider, discover_linux_drobo_sg,
    serve_blocking,
};

fn usage() -> ! {
    eprintln!(
        "opendrobo-daemon — remote OpenDrobo storage & read-only Drobo 5D daemon\n\n\
         USAGE:\n\
         \topendrobo-daemon [--bind 127.0.0.1:9085] [--token SECRET] [--workspace DIR] [--reset]\n\
         \topendrobo-daemon --bind <tailscale-ip>:9085 --token SECRET --discover-das [--no-sandbox]\n\
         \topendrobo-daemon --bind <tailscale-ip>:9085 --token SECRET --drobo-sg /dev/sg2 [--no-sandbox]\n\
         \topendrobo-daemon --bind 127.0.0.1:9085 --demo-5d\n\n\
         SAFETY:\n\
         \t- Physical Drobo DAS providers open /dev/sg* strictly O_RDONLY and compile ZERO write/reset opcodes.\n\
         \t- Defaults to loopback 127.0.0.1:9085; non-loopback binds require --token / OPENDROBO_TOKEN.\n\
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
    let mut drobo_sgs: Vec<PathBuf> = Vec::new();
    let mut discover_das = false;
    let mut demo_5d = false;
    let mut no_sandbox = false;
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
            "--drobo-sg" => drobo_sgs.push(PathBuf::from(value())),
            "--discover-das" => discover_das = true,
            "--demo-5d" => demo_5d = true,
            "--no-sandbox" => no_sandbox = true,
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
    let canonical_ip = parsed.ip().to_canonical();
    if canonical_ip.is_unspecified() && !allow_wildcard {
        eprintln!(
            "Refusing wildcard bind '{bind}'. Bind specifically to 127.0.0.1 or your Tailscale IP (or pass --allow-wildcard-bind)."
        );
        std::process::exit(2);
    }
    if !canonical_ip.is_loopback() && token.is_none() && !allow_unauth {
        eprintln!(
            "Refusing non-loopback bind '{bind}' without a bearer token. Pass --token <secret> or set OPENDROBO_TOKEN."
        );
        std::process::exit(2);
    }

    let mut mgr = if !open_disks.is_empty() {
        LiveBenchManager::open_custom_disks(&open_disks, read_only).unwrap_or_else(|e| {
            eprintln!("error: failed to open OBR1/OBR2 disk images: {e}");
            std::process::exit(1);
        })
    } else if no_sandbox {
        LiveBenchManager::empty()
    } else {
        LiveBenchManager::open_sandbox(&workspace, reset).unwrap_or_else(|e| {
            eprintln!("error: failed to initialize OBR1/OBR2 sandbox: {e}");
            std::process::exit(1);
        })
    };

    if demo_5d {
        eprintln!("Attaching offline synthetic Drobo 5D Mode Page 0x3A responder (read-only)");
        mgr.attach_physical_5d(PhysicalDrobo5dProvider::new(Box::new(
            MockDrobo5dTransport::sample_5d(),
        )));
    }

    if discover_das {
        let found = discover_linux_drobo_sg();
        if found.is_empty() {
            eprintln!("--discover-das: no Drobo /dev/sg* devices found in /sys/class/scsi_generic");
        }
        for dev in found {
            if !dev.readable {
                eprintln!(
                    "--discover-das: found {} ({} {}) but current user lacks O_RDONLY permission (add user to disk/sg udev rule or check permissions)",
                    dev.path.display(),
                    dev.vendor,
                    dev.model
                );
                continue;
            }
            drobo_sgs.push(dev.path);
        }
    }

    #[cfg(target_os = "linux")]
    for sg_path in drobo_sgs {
        match opendrobo_daemon::LinuxSgIoReadOnly::new(&sg_path) {
            Ok(transport) => {
                eprintln!(
                    "Attached physical Drobo DAS {} strictly O_RDONLY (SG_IO INQUIRY + Mode Sense 0x3A)",
                    sg_path.display()
                );
                mgr.attach_physical_5d(PhysicalDrobo5dProvider::new(Box::new(transport)));
            }
            Err(err) => {
                eprintln!(
                    "Failed to open {} strictly O_RDONLY: {err}",
                    sg_path.display()
                );
            }
        }
    }
    #[cfg(not(target_os = "linux"))]
    if !drobo_sgs.is_empty() {
        eprintln!("--drobo-sg is supported on Linux hosts only.");
    }

    if mgr.pools.is_empty() {
        eprintln!("No pools or physical Drobo devices attached! Remove --no-sandbox or pass --drobo-sg / --demo-5d.");
        std::process::exit(1);
    }

    let host = mgr.host.clone();
    let pool_count = mgr.pools.len();
    let auth_state = if token.is_some() {
        "bearer token enabled"
    } else {
        "no token (loopback)"
    };
    eprintln!(
        "opendrobo-daemon listening on http://{bind} (host={host}, pools={pool_count}, {auth_state})"
    );
    eprintln!(
        "Connect from Mac: cargo run -p opendrobo-app -- --remote http://{bind}{}",
        if token.is_some() { " --token <token>" } else { "" }
    );

    if let Err(e) = serve_blocking(&bind, Arc::new(Mutex::new(mgr)), token) {
        eprintln!("error: daemon server failed: {e}");
        std::process::exit(1);
    }
}
