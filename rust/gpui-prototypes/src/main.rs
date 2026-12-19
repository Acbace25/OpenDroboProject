//! PROTOTYPE — three throwaway GPUI variants of an OpenDrobo desktop UI.
//!
//! Question: what should the OpenDrobo desktop app look like? Three
//! structurally different answers share one in-memory mock and are switched
//! from a floating pill (`←` / `→`, `1` / `2` / `3`, or `--variant a|b|c`).
//!
//! Nothing here touches a disk, a mount or a block device. See `model.rs`.

mod switcher;
mod variant_a;
mod variant_b;
mod variant_c;

use std::time::Duration;

use gpui::{
    App, Application, Bounds, Context, Entity, Focusable, Global, KeyBinding, SharedString, Task,
    TitlebarOptions, Window, WindowBounds, WindowOptions, div, font, prelude::*, px, size,
};
use opendrobo_prototype_model::model::{Action, OpenDroboPrototypeState};

use switcher::{
    NextVariant, PrevVariant, Quit, ROOT_CONTEXT, ShowVariantA, ShowVariantB, ShowVariantC,
    TEXT_ENTRY_CONTEXT, Variant, switcher_pill,
};
use variant_a::VariantA;
use variant_b::VariantB;
use variant_c::VariantC;

/// Font families resolved once at startup from what the machine has.
#[derive(Clone)]
pub struct Fonts {
    pub ui: SharedString,
    pub mono: SharedString,
    pub serif: SharedString,
}

impl Global for Fonts {}

impl Fonts {
    fn detect(cx: &App) -> Self {
        // `all_font_names` also lists GPUI's own fallback stack, installed or
        // not, so ask the text system to resolve each candidate instead: a
        // family that resolves to the same face as a nonsense name is missing.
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
        Fonts {
            // Naming a real family matters on Linux: weights are lost when GPUI
            // has to fall back from a family it cannot find.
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
            serif: pick(&[
                "New York",
                "Charter",
                "Iowan Old Style",
                "Georgia",
                "Bitstream Charter",
                "Source Serif 4",
                "Noto Serif",
                "DejaVu Serif",
                "Liberation Serif",
                "Times New Roman",
            ]),
        }
    }
}

/// Mock clock period. Rebuilds, scrubs, relayouts and LEDs advance on it.
const TICK: Duration = Duration::from_millis(500);

struct PrototypeRoot {
    active: Variant,
    variant_a: Entity<VariantA>,
    variant_b: Entity<VariantB>,
    variant_c: Entity<VariantC>,
    _ticker: Task<()>,
}

impl PrototypeRoot {
    fn new(
        initial: Variant,
        model: Entity<OpenDroboPrototypeState>,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) -> Self {
        let variant_a = cx.new(|cx| VariantA::new(model.clone(), cx));
        let variant_b = cx.new(|cx| VariantB::new(model.clone(), cx));
        let variant_c = cx.new(|cx| VariantC::new(model.clone(), cx));

        let ticker = cx.spawn(async move |_, cx| {
            loop {
                cx.background_executor().timer(TICK).await;
                let alive = model.update(cx, |state, cx| {
                    state.tick();
                    cx.notify();
                });
                if alive.is_err() {
                    break;
                }
            }
        });

        let root = PrototypeRoot {
            active: initial,
            variant_a,
            variant_b,
            variant_c,
            _ticker: ticker,
        };
        root.focus_active(window, cx);
        root
    }

    /// Keyboard focus always sits inside the visible variant, so its own
    /// bindings work and the switcher's bindings bubble up to the root.
    fn focus_active(&self, window: &mut Window, cx: &mut Context<Self>) {
        let handle = match self.active {
            Variant::A => self.variant_a.focus_handle(cx),
            Variant::B => self.variant_b.focus_handle(cx),
            Variant::C => self.variant_c.focus_handle(cx),
        };
        window.focus(&handle);
    }

    fn show(&mut self, variant: Variant, window: &mut Window, cx: &mut Context<Self>) {
        self.active = variant;
        self.focus_active(window, cx);
        cx.notify();
    }
}

impl Render for PrototypeRoot {
    fn render(&mut self, _window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let mono = cx.global::<Fonts>().mono.clone();
        div()
            .id("opendrobo-prototypes")
            .key_context(ROOT_CONTEXT)
            .relative()
            .size_full()
            .on_action(cx.listener(|this, _: &NextVariant, window, cx| {
                this.show(this.active.next(), window, cx)
            }))
            .on_action(cx.listener(|this, _: &PrevVariant, window, cx| {
                this.show(this.active.prev(), window, cx)
            }))
            .on_action(
                cx.listener(|this, _: &ShowVariantA, window, cx| this.show(Variant::A, window, cx)),
            )
            .on_action(
                cx.listener(|this, _: &ShowVariantB, window, cx| this.show(Variant::B, window, cx)),
            )
            .on_action(
                cx.listener(|this, _: &ShowVariantC, window, cx| this.show(Variant::C, window, cx)),
            )
            .child(match self.active {
                Variant::A => self.variant_a.clone().into_any_element(),
                Variant::B => self.variant_b.clone().into_any_element(),
                Variant::C => self.variant_c.clone().into_any_element(),
            })
            .child(switcher_pill(self.active, mono))
    }
}

struct Args {
    variant: Variant,
    pool: Option<usize>,
    /// Window size in pixels, e.g. `--size 1180x760`.
    size: (f32, f32),
}

fn parse_args() -> Args {
    let mut args = Args {
        variant: Variant::A,
        pool: None,
        size: (1440., 900.),
    };
    let mut argv = std::env::args().skip(1);
    while let Some(arg) = argv.next() {
        let (flag, inline) = match arg.split_once('=') {
            Some((flag, value)) => (flag.to_string(), Some(value.to_string())),
            None => (arg.clone(), None),
        };
        let mut value = || inline.clone().or_else(|| argv.next()).unwrap_or_default();
        match flag.as_str() {
            "--variant" | "-v" => {
                let raw = value();
                match Variant::from_arg(&raw) {
                    Some(variant) => args.variant = variant,
                    None => eprintln!("unknown variant \"{raw}\"; expected a, b or c"),
                }
            }
            "--pool" | "-p" => args.pool = value().parse().ok(),
            "--size" => {
                let raw = value();
                match raw
                    .split_once('x')
                    .map(|(w, h)| (w.parse::<f32>(), h.parse::<f32>()))
                {
                    Some((Ok(width), Ok(height))) => {
                        args.size = (width.max(1180.), height.max(760.))
                    }
                    _ => eprintln!("--size expects WIDTHxHEIGHT, got \"{raw}\""),
                }
            }
            "--help" | "-h" => {
                println!(
                    "OpenDrobo GPUI prototypes (throwaway, in-memory mock)\n\n\
                     USAGE: cargo run -- [--variant a|b|c] [--pool 0-4] [--size 1440x900]\n\n\
                     In the window: left/right arrows or 1/2/3 switch variants."
                );
                std::process::exit(0);
            }
            other => eprintln!("ignoring unknown argument \"{other}\""),
        }
    }
    args
}

fn main() {
    let args = parse_args();

    Application::new().run(move |cx: &mut App| {
        let fonts = Fonts::detect(cx);
        cx.set_global(fonts);

        // Switcher keys stand down while a text field has focus.
        let outside_text = format!("{ROOT_CONTEXT} && !{TEXT_ENTRY_CONTEXT}");
        let outside_text = Some(outside_text.as_str());
        cx.bind_keys([
            KeyBinding::new("right", NextVariant, outside_text),
            KeyBinding::new("left", PrevVariant, outside_text),
            KeyBinding::new("1", ShowVariantA, outside_text),
            KeyBinding::new("2", ShowVariantB, outside_text),
            KeyBinding::new("3", ShowVariantC, outside_text),
            KeyBinding::new("cmd-q", Quit, None),
            KeyBinding::new("ctrl-q", Quit, None),
        ]);
        variant_b::bind_keys(cx);
        cx.on_action(|_: &Quit, cx| cx.quit());

        let mut state = OpenDroboPrototypeState::demo();
        if let Some(pool) = args.pool
            && let Err(err) = state.apply(Action::SelectPool(pool))
        {
            eprintln!("--pool: {err}");
        }
        let model = cx.new(|_| state);

        let bounds = Bounds::centered(None, size(px(args.size.0), px(args.size.1)), cx);
        cx.open_window(
            WindowOptions {
                window_bounds: Some(WindowBounds::Windowed(bounds)),
                window_min_size: Some(size(px(1180.), px(760.))),
                titlebar: Some(TitlebarOptions {
                    title: Some("OpenDrobo — GPUI prototypes (throwaway, mock data)".into()),
                    ..Default::default()
                }),
                ..Default::default()
            },
            |window, cx| cx.new(|cx| PrototypeRoot::new(args.variant, model, window, cx)),
        )
        .expect("failed to open the prototype window");
        cx.on_window_closed(|cx| {
            if cx.windows().is_empty() {
                cx.quit();
            }
        })
        .detach();
        cx.activate(true);
    });
}
