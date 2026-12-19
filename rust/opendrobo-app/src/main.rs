//! OpenDrobo Hardware Bench — native GPUI desktop application powered by `openbeyondraid`.

mod bench_ui;

use std::path::PathBuf;
use std::time::Duration;

use gpui::{
    App, Application, Bounds, Context, Entity, Focusable, Global, KeyBinding, SharedString, Task,
    TitlebarOptions, Window, WindowBounds, WindowOptions, actions, font, prelude::*, px, size,
};
use opendrobo_app_core::engine::{BenchAction, LiveBenchManager};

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
    fn new(manager: Entity<LiveBenchManager>, window: &mut Window, cx: &mut Context<Self>) -> Self {
        let bench = cx.new(|cx| HardwareBenchView::new(manager.clone(), cx));
        let ticker = cx.spawn(async move |_, cx| {
            loop {
                cx.background_executor().timer(TICK).await;
                let alive = manager.update(cx, |mgr, cx| {
                    mgr.tick();
                    cx.notify();
                });
                if alive.is_err() {
                    break;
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
    workspace: PathBuf,
    reset: bool,
    pool: Option<usize>,
    open_disks: Vec<PathBuf>,
    read_only: bool,
    size: (f32, f32),
}

fn parse_args() -> CliArgs {
    let mut args = CliArgs {
        workspace: std::env::temp_dir().join("opendrobo-live-bench"),
        reset: false,
        pool: None,
        open_disks: Vec::new(),
        read_only: false,
        size: (1440., 900.),
    };
    let mut argv = std::env::args().skip(1);
    while let Some(arg) = argv.next() {
        let (flag, inline) = match arg.split_once('=') {
            Some((f, v)) => (f.to_string(), Some(v.to_string())),
            None => (arg, None),
        };
        let mut value = || inline.clone().or_else(|| argv.next()).unwrap_or_default();
        match flag.as_str() {
            "--workspace" | "-w" => args.workspace = PathBuf::from(value()),
            "--reset" => args.reset = true,
            "--pool" | "-p" => args.pool = value().parse().ok(),
            "--read-only" => args.read_only = true,
            "--open" => {
                args.open_disks.push(PathBuf::from(value()));
            }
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
                    "OpenDrobo Hardware Bench (GPUI + live Rust OBR1/OBR2 engine)\n\n\
                     USAGE:\n\
                     \topendrobo-app [--workspace DIR] [--reset] [--pool 0-3] [--size 1440x900]\n\
                     \topendrobo-app --open disk0.img --open disk1.img ... [--read-only]"
                );
                std::process::exit(0);
            }
            other if !other.starts_with('-') => args.open_disks.push(PathBuf::from(other)),
            other => eprintln!("ignoring unknown argument \"{other}\""),
        }
    }
    args
}

fn main() {
    let args = parse_args();

    let mut mgr = if !args.open_disks.is_empty() {
        LiveBenchManager::open_custom_disks(&args.open_disks, args.read_only)
            .expect("failed to open OBR1/OBR2 disk images")
    } else {
        LiveBenchManager::open_sandbox(&args.workspace, args.reset)
            .expect("failed to initialize live OBR1/OBR2 sandbox")
    };

    if let Some(ix) = args.pool {
        if let Err(err) = mgr.apply(BenchAction::SelectPool(ix)) {
            eprintln!("--pool: {err}");
        }
    }

    Application::new().run(move |cx: &mut App| {
        cx.set_global(Fonts::detect(cx));
        cx.bind_keys([
            KeyBinding::new("cmd-q", Quit, None),
            KeyBinding::new("ctrl-q", Quit, None),
        ]);
        cx.on_action(|_: &Quit, cx| cx.quit());

        let manager = cx.new(|_| mgr);
        let bounds = Bounds::centered(None, size(px(args.size.0), px(args.size.1)), cx);
        cx.open_window(
            WindowOptions {
                window_bounds: Some(WindowBounds::Windowed(bounds)),
                window_min_size: Some(size(px(1180.), px(760.))),
                titlebar: Some(TitlebarOptions {
                    title: Some("OpenDrobo — Hardware Bench (Live OBR1 / OBR2)".into()),
                    ..Default::default()
                }),
                ..Default::default()
            },
            |window, cx| cx.new(|cx| AppRoot::new(manager, window, cx)),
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
