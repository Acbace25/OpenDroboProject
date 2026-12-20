//! OpenDrobo Hardware Bench — native GPUI desktop app (local OBR1/OBR2 + remote `opendrobo-daemon`).

mod bench_ui;
mod chassis;
mod inspector;
#[cfg(target_os = "macos")]
mod macos;
mod titlebar;

use std::path::PathBuf;
use std::time::Duration;

use gpui::{
    App, Application, Bounds, Context, Entity, Focusable, Global, KeyBinding, SharedString, Task,
    TitlebarOptions, Window, WindowBounds, WindowOptions, actions, font, point, prelude::*, px,
    size,
};
use opendrobo_app_core::store::BenchStore;
use opendrobo_app_core::theme::{ALL_THEMES, Theme, load_initial_theme};
use opendrobo_proto::BenchAction;

use bench_ui::HardwareBenchView;

actions!(opendrobo_app, [Quit]);

#[derive(Clone)]
pub struct Fonts {
    pub ui: SharedString,
    pub mono: SharedString,
}

impl Global for Fonts {}

impl Fonts {
    fn detect(cx: &App) -> Self {
        let text_system = cx.text_system();
        let fallback = text_system.resolve_font(&font("OpenDrobo No Such Font"));
        let pick = |candidates: &[&'static str]| -> SharedString {
            candidates
                .iter()
                .copied()
                .find(|&name| text_system.resolve_font(&font(name)) != fallback)
                .unwrap_or(candidates[candidates.len() - 1])
                .into()
        };
        Self {
            ui: pick(&[
                #[cfg(target_os = "macos")]
                ".SystemUIFont",
                "Inter",
                "Segoe UI",
                "IBM Plex Sans",
                "Ubuntu",
                "Cantarell",
                "Noto Sans",
                "Lato",
                "DejaVu Sans",
                "Liberation Sans",
            ]),
            mono: pick(&[
                "Berkeley Mono",
                "JetBrains Mono",
                "SF Mono",
                "Menlo",
                "Cascadia Mono",
                "Consolas",
                "DejaVu Sans Mono",
                "Liberation Mono",
                "Noto Sans Mono",
                "Courier New",
            ]),
        }
    }
}

const TICK: Duration = Duration::from_millis(500);

struct AppRoot {
    bench: Entity<HardwareBenchView>,
    _ticker: Task<()>,
}

impl AppRoot {
    fn new(
        store: Entity<BenchStore>,
        window_title: String,
        initial_theme: &'static Theme,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) -> Self {
        let bench =
            cx.new(|cx| HardwareBenchView::new(store.clone(), window_title, initial_theme, cx));
        let ticker = cx.spawn(async move |_, cx| {
            let mut tick_count: u64 = 0;
            loop {
                cx.background_executor().timer(TICK).await;
                tick_count = tick_count.wrapping_add(1);
                let poll_opt = store.update(cx, |s, cx| {
                    s.tick();
                    cx.notify();
                    if tick_count.is_multiple_of(4) {
                        s.begin_remote_poll()
                    } else {
                        None
                    }
                });
                let Ok(maybe_poll) = poll_opt else {
                    break;
                };
                if let Some((epoch, client)) = maybe_poll {
                    let poll_res = cx
                        .background_executor()
                        .spawn(async move {
                            let t0 = std::time::Instant::now();
                            client.fetch_snapshot().map(|snap| {
                                let ms = (t0.elapsed().as_secs_f64() * 1000.0).round() as u32;
                                (snap, ms)
                            })
                        })
                        .await;
                    let alive = store.update(cx, |s, cx| {
                        if s.apply_remote_poll(epoch, poll_res) {
                            cx.notify();
                        }
                    });
                    if alive.is_err() {
                        break;
                    }
                }
            }
        });
        let handle = bench.focus_handle(cx);
        window.focus(&handle);
        Self {
            bench,
            _ticker: ticker,
        }
    }
}

impl Render for AppRoot {
    fn render(&mut self, _window: &mut Window, _cx: &mut Context<Self>) -> impl IntoElement {
        self.bench.clone()
    }
}

struct CliArgs {
    workspace: Option<PathBuf>,
    #[cfg(target_os = "macos")]
    save_connection: bool,
    reset: bool,
    pool: Option<usize>,
    open_disks: Vec<PathBuf>,
    read_only: bool,
    remote: Option<String>,
    token: Option<String>,
    theme: Option<String>,
    size: (f32, f32),
}

fn parse_args() -> CliArgs {
    let mut args = CliArgs {
        workspace: None,
        #[cfg(target_os = "macos")]
        save_connection: false,
        reset: false,
        pool: None,
        open_disks: Vec::new(),
        read_only: false,
        remote: None,
        token: std::env::var("OPENDROBO_TOKEN")
            .ok()
            .filter(|s| !s.is_empty()),
        theme: None,
        size: (1440., 900.),
    };
    let mut argv = std::env::args().skip(1);
    while let Some(arg) = argv.next() {
        let (flag, inline) = if arg.starts_with("--") {
            match arg.split_once('=') {
                Some((f, v)) => (f.to_string(), Some(v.to_string())),
                None => (arg, None),
            }
        } else {
            (arg, None)
        };
        let mut value = || inline.clone().or_else(|| argv.next()).unwrap_or_default();
        match flag.as_str() {
            "--remote" | "-r" => args.remote = Some(value()).filter(|s| !s.is_empty()),
            "--token" | "-t" => args.token = Some(value()).filter(|s| !s.is_empty()),
            "--theme" => args.theme = Some(value()).filter(|s| !s.is_empty()),
            "--list-themes" => {
                for t in ALL_THEMES {
                    println!("{:<22} ({})", t.id, t.name);
                }
                std::process::exit(0);
            }
            "--workspace" | "-w" => args.workspace = Some(PathBuf::from(value())),
            #[cfg(target_os = "macos")]
            "--save-connection" => args.save_connection = true,
            "--reset" => args.reset = true,
            "--pool" | "-p" => args.pool = value().parse().ok(),
            "--read-only" => args.read_only = true,
            "--open" => args.open_disks.push(PathBuf::from(value())),
            "--size" => {
                let raw = value();
                if let Some((Ok(w), Ok(h))) = raw
                    .split_once('x')
                    .map(|(w, h)| (w.parse::<f32>(), h.parse::<f32>()))
                {
                    args.size = (w.max(1180.), h.max(760.));
                }
            }
            "--help" | "-h" => {
                println!(
                    "OpenDrobo Hardware Bench (GPUI + local/remote Rust OBR1/OBR2)\n\n\
                     USAGE:\n\
                     \topendrobo-app [--theme ID] [--list-themes] [--workspace DIR] [--reset] [--pool 0-3] [--size 1440x900]\n\
                     \topendrobo-app --remote http://<tailscale-ip>:9085 [--token SECRET] [--theme catppuccin-mocha]\n\
                     \topendrobo-app --open disk0.img --open disk1.img ... [--read-only]"
                );
                #[cfg(target_os = "macos")]
                println!(
                    "\topendrobo-app --remote http://<tailscale-ip>:9085 --save-connection < token-file (verify and save in Keychain, then exit)"
                );
                std::process::exit(0);
            }
            other if !other.starts_with('-') => args.open_disks.push(PathBuf::from(other)),
            other => {
                eprintln!("error: unknown argument \"{other}\" (run with --help for usage)");
                std::process::exit(2);
            }
        }
    }
    #[cfg(target_os = "macos")]
    if args.save_connection {
        return args;
    }
    if args.remote.is_none() {
        args.remote = std::env::var("OPENDROBO_REMOTE")
            .ok()
            .filter(|s| !s.is_empty());
    }
    args
}

fn open_explicit(args: &CliArgs) -> BenchStore {
    let mut store = if let Some(ref url) = args.remote {
        BenchStore::connect_remote(url, args.token.clone()).unwrap_or_else(|e| {
            eprintln!("error: failed to connect to remote daemon at {url}: {e}");
            std::process::exit(1);
        })
    } else if !args.open_disks.is_empty() {
        BenchStore::open_local_disks(&args.open_disks, args.read_only).unwrap_or_else(|e| {
            eprintln!("error: failed to open OBR1/OBR2 disk images: {e}");
            std::process::exit(1);
        })
    } else {
        let workspace = args
            .workspace
            .clone()
            .unwrap_or_else(|| opendrobo_daemon::default_sandbox_dir("app"));
        BenchStore::open_local_sandbox(&workspace, args.reset).unwrap_or_else(|e| {
            eprintln!("error: failed to initialize live OBR1/OBR2 sandbox: {e}");
            std::process::exit(1);
        })
    };

    if let Some(ix) = args.pool {
        if let Err(err) = store.apply(BenchAction::SelectPool(ix)) {
            eprintln!("--pool: {err}");
        }
    }

    store
}

fn main() {
    let args = parse_args();
    #[cfg(target_os = "macos")]
    if args.save_connection {
        if let Err(message) = macos::save_from_stdin(args.remote.as_deref()) {
            eprintln!("{message}");
            std::process::exit(1);
        }
        return;
    }
    // Explicit CLI sessions never consult or overwrite the saved connection.
    let restore = cfg!(target_os = "macos")
        && args.remote.is_none()
        && args.open_disks.is_empty()
        && args.workspace.is_none()
        && !args.reset
        && !args.read_only
        && args.pool.is_none();
    let store = (!restore).then(|| open_explicit(&args));
    let initial_theme = load_initial_theme(args.theme.as_deref());
    let window_title = if let Some(ref url) = args.remote {
        format!("OpenDrobo — Hardware Bench ({url})")
    } else {
        "OpenDrobo — Hardware Bench".to_string()
    };

    Application::new().run(move |cx: &mut App| {
        cx.set_global(Fonts::detect(cx));
        cx.bind_keys([
            KeyBinding::new("cmd-q", Quit, None),
            KeyBinding::new("ctrl-q", Quit, None),
        ]);
        cx.on_action(|_: &Quit, cx| cx.quit());

        #[cfg(target_os = "macos")]
        macos::install_menu(cx);
        let bounds = Bounds::centered(None, size(px(args.size.0), px(args.size.1)), cx);
        let title_for_view = window_title.clone();
        cx.open_window(
            WindowOptions {
                window_bounds: Some(WindowBounds::Windowed(bounds)),
                window_min_size: Some(size(px(1180.), px(760.))),
                titlebar: Some(TitlebarOptions {
                    title: Some(window_title.into()),
                    appears_transparent: true,
                    traffic_light_position: Some(point(px(12.), px(11.))),
                }),
                ..Default::default()
            },
            move |window, cx| {
                #[cfg(target_os = "macos")]
                {
                    cx.new(|cx| {
                        macos::MacRoot::new(store, title_for_view, initial_theme, window, cx)
                    })
                }
                #[cfg(not(target_os = "macos"))]
                {
                    let store_entity = cx.new(|_| store.expect("non-Mac sessions are explicit"));
                    cx.new(|cx| {
                        AppRoot::new(store_entity, title_for_view, initial_theme, window, cx)
                    })
                }
            },
        )
        .expect("failed to open Hardware Bench window");

        cx.on_window_closed(|cx| {
            if cx.windows().is_empty() {
                cx.quit();
            }
        })
        .detach();
        cx.activate(true);
    });
}
