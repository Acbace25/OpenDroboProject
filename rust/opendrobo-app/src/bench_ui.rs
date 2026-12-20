//! OpenDrobo Hardware Bench — root GPUI view, action dispatch, and shared UI primitives.
//!
//! Layout rendering is split across sibling modules:
//! - [`crate::titlebar`] — seamless drag titlebar and theme switcher popover
//! - [`crate::chassis`] — pool selector tags, anodized Drobo bezel, bays, LEDs, and legend
//! - [`crate::inspector`] — capacity bar, bay inspector, action bench, and live engine log

use std::time::Duration;

use gpui::{
    Animation, AnimationExt as _, App, BoxShadow, Context, Div, ElementId, Entity, FocusHandle,
    Focusable, FontWeight, MouseButton, SharedString, Stateful, Window, div, linear_color_stop,
    linear_gradient, point, prelude::*, pulsating_between, px, rgb, rgba,
};
use opendrobo_app_core::store::BenchStore;
use opendrobo_app_core::theme::{Theme, persist_theme};
use opendrobo_proto::{
    BaySlot, BayStatus, BenchAction, HealthLevel, Led, LedColor, PoolMode, redundancy_name,
};

use crate::Fonts;

// Physical anodized-black Drobo hardware chassis tones (invariant across desk themes).
pub(crate) const CHASSIS: u32 = 0x0b0b0d;
pub(crate) const SLOT: u32 = 0x151518;
pub(crate) const STEEL: u32 = 0x2c2c32;

pub struct HardwareBenchView {
    store: Entity<BenchStore>,
    focus: FocusHandle,
    pub(crate) window_title: String,
    pub(crate) theme: &'static Theme,
    pub(crate) theme_menu_open: bool,
    pub(crate) selected_bay: Option<(usize, usize)>,
    pub(crate) notice: Option<(bool, String)>,
    pub(crate) remote_action_in_flight: bool,
}

impl HardwareBenchView {
    pub fn new(
        store: Entity<BenchStore>,
        window_title: String,
        initial_theme: &'static Theme,
        cx: &mut Context<Self>,
    ) -> Self {
        cx.observe(&store, |_, _, cx| cx.notify()).detach();
        Self {
            store,
            focus: cx.focus_handle(),
            window_title,
            theme: initial_theme,
            theme_menu_open: false,
            selected_bay: None,
            notice: None,
            remote_action_in_flight: false,
        }
    }

    #[cfg(target_os = "macos")]
    pub(crate) fn is_remote(&self, cx: &App) -> bool {
        self.store.read(cx).is_remote()
    }

    pub(crate) fn select_theme(&mut self, theme: &'static Theme, cx: &mut Context<Self>) {
        self.theme = theme;
        self.theme_menu_open = false;
        persist_theme(theme);
        cx.notify();
    }

    pub(crate) fn dispatch(&mut self, action: BenchAction, cx: &mut Context<Self>) {
        // Handle pool switching or local mode synchronously; run remote HTTP actions off the UI thread.
        if matches!(action, BenchAction::SelectPool(_)) || !self.store.read(cx).is_remote() {
            let result = self.store.update(cx, |store, cx| {
                let res = store.apply(action);
                cx.notify();
                res
            });
            self.notice = Some(match result {
                Ok(msg) => (true, msg),
                Err(err) => (false, err),
            });
            cx.notify();
            return;
        }

        if self.remote_action_in_flight {
            return;
        }
        let target_ix = self.store.read(cx).selected;
        let Some((client, expected_uuid)) = self.store.update(cx, |s, _| s.begin_remote_action())
        else {
            return;
        };
        let store = self.store.clone();
        self.remote_action_in_flight = true;
        self.notice = Some((true, "Sending action to remote daemon…".into()));
        cx.notify();

        cx.spawn(async move |this, cx| {
            let res = cx
                .background_executor()
                .spawn(async move {
                    let t0 = std::time::Instant::now();
                    client
                        .send_action_for_pool(Some(target_ix), expected_uuid, action)
                        .map(|resp| {
                            let ms = (t0.elapsed().as_secs_f64() * 1000.0).round() as u32;
                            (resp, ms)
                        })
                })
                .await;
            let _ = this.update(cx, |view, cx| {
                view.remote_action_in_flight = false;
                let outcome = store.update(cx, |s, cx| {
                    let r = s.apply_remote_action_result(res);
                    cx.notify();
                    r
                });
                view.notice = Some(match outcome {
                    Ok(msg) => (true, msg),
                    Err(err) => (false, err),
                });
                cx.notify();
            });
        })
        .detach();
    }
}

impl Focusable for HardwareBenchView {
    fn focus_handle(&self, _: &App) -> FocusHandle {
        self.focus.clone()
    }
}

pub(crate) fn glow(color: u32, alpha: u32, blur: f32, spread: f32) -> BoxShadow {
    BoxShadow {
        color: rgba((color << 8) | alpha).into(),
        offset: point(px(0.), px(0.)),
        blur_radius: px(blur),
        spread_radius: px(spread),
    }
}

fn led_hex(color: LedColor, t: &Theme) -> Option<u32> {
    if t.is_light {
        // Keep physical bezel LEDs vibrant against the dark anodized chassis on light desk themes.
        match color {
            LedColor::Off => None,
            LedColor::Green => Some(0x3df08a),
            LedColor::Amber => Some(0xffb02e),
            LedColor::Red => Some(0xff4b3e),
        }
    } else {
        match color {
            LedColor::Off => None,
            LedColor::Green => Some(t.green),
            LedColor::Amber => Some(t.amber),
            LedColor::Red => Some(t.red),
        }
    }
}

pub(crate) fn led_light(
    id: impl Into<ElementId>,
    led: Led,
    blink_on: bool,
    diameter: f32,
    t: &Theme,
) -> Div {
    let shown = if led.blink && !blink_on {
        led.alternate
    } else {
        led.color
    };
    let lit = led_hex(shown, t);
    let lens = div()
        .size(px(diameter))
        .rounded_full()
        .bg(rgb(lit.unwrap_or(0x1b1b1f)))
        .border_1()
        .border_color(rgba(0xffffff1c))
        .when_some(lit, |lens, color| {
            if led.activity {
                lens.shadow(vec![
                    glow(color, 0xdd, 16., 4.),
                    glow(0xffffff, 0x55, 3., 0.),
                ])
            } else {
                lens.shadow(vec![glow(color, 0x88, 9., 1.)])
            }
        });
    div()
        .flex()
        .flex_none()
        .items_center()
        .justify_center()
        .size(px(diameter + 12.))
        .rounded_full()
        .bg(rgb(0x040405))
        .border_1()
        .border_color(rgb(STEEL))
        .map(|bezel| {
            if led.activity && lit.is_some() {
                bezel.child(
                    lens.with_animation(
                        id,
                        Animation::new(Duration::from_millis(900))
                            .repeat()
                            .with_easing(pulsating_between(0.55, 1.0)),
                        |lens, delta| lens.opacity(delta),
                    ),
                )
            } else {
                bezel.child(lens)
            }
        })
}

pub(crate) fn padlock(color: u32) -> Div {
    div()
        .flex()
        .flex_none()
        .flex_col()
        .items_center()
        .child(
            div()
                .w(px(8.))
                .h(px(5.))
                .border_2()
                .border_b_0()
                .border_color(rgb(color))
                .rounded_t(px(4.)),
        )
        .child(div().w(px(12.)).h(px(8.)).rounded(px(2.)).bg(rgb(color)))
}

fn mode_badge(mode: PoolMode, t: &Theme) -> Div {
    let (color, label) = match mode {
        PoolMode::Obr2Native => (t.green, "OBR2 NATIVE R/W"),
        PoolMode::Obr1Compatible => (t.blue, "OBR1 COMPATIBLE"),
        PoolMode::ReadOnly => (t.red, "STRICT READ-ONLY"),
        PoolMode::PhysicalReadOnly => (t.red, "PHYSICAL 5D · READ-ONLY"),
    };
    div()
        .flex()
        .flex_none()
        .items_center()
        .gap(px(6.))
        .px(px(8.))
        .py(px(3.))
        .rounded(px(4.))
        .border_1()
        .border_color(rgb(color))
        .bg(rgba((color << 8) | 0x1c))
        .text_size(px(10.))
        .font_weight(FontWeight::BOLD)
        .text_color(rgb(color))
        .when(mode.is_read_only(), |badge| badge.child(padlock(color)))
        .child(label)
}

pub(crate) fn health_hex(level: HealthLevel, t: &Theme) -> u32 {
    match level {
        HealthLevel::Good => t.green,
        HealthLevel::Warning => t.amber,
        HealthLevel::Critical => t.red,
        HealthLevel::ReadOnly => t.read_only_text,
    }
}

pub(crate) fn latch_for(bay: &BaySlot) -> (&'static str, BenchAction, bool) {
    match bay.status {
        BayStatus::Empty => (
            "ADD 2M",
            BenchAction::AddBay {
                bay: Some(bay.index),
                size_kb: 2048,
            },
            true,
        ),
        BayStatus::Pulled => ("INSERT", BenchAction::ReinsertBay(bay.index), true),
        BayStatus::Healthy | BayStatus::Warning => ("PULL", BenchAction::PullBay(bay.index), false),
    }
}

pub(crate) fn bench_button(
    id: impl Into<ElementId>,
    label: impl Into<SharedString>,
    detail: Option<String>,
    accent: u32,
    locked: bool,
    t: &Theme,
) -> Stateful<Div> {
    let panel_raised = t.panel_raised;
    let panel_hover = t.panel_hover;
    let panel_disabled = t.panel_disabled;
    let hairline = t.hairline;
    let hairline_subtle = t.hairline_subtle;
    let ink = t.ink;
    let muted = t.muted;
    let faint = t.faint;

    div()
        .id(id)
        .flex()
        .flex_col()
        .justify_center()
        .gap(px(1.))
        .min_h(px(if detail.is_some() { 40. } else { 30. }))
        .px(px(11.))
        .py(px(if detail.is_some() { 6. } else { 4. }))
        .rounded(px(7.))
        .border_1()
        .when(!locked, |button| {
            button
                .cursor_pointer()
                .bg(rgb(panel_raised))
                .border_color(rgb(hairline))
                .hover(move |style| style.border_color(rgb(accent)).bg(rgb(panel_hover)))
                .active(move |style| style.bg(rgb(panel_disabled)))
        })
        .when(locked, |button| {
            button
                .cursor_not_allowed()
                .bg(rgb(panel_disabled))
                .border_color(rgb(hairline_subtle))
                .border_dashed()
        })
        .child(
            div()
                .flex()
                .items_center()
                .gap(px(7.))
                .text_size(px(12.))
                .font_weight(FontWeight::SEMIBOLD)
                .text_color(rgb(if locked { faint } else { ink }))
                .when(locked, |row| row.child(padlock(faint)))
                .when(!locked, |row| {
                    row.child(
                        div()
                            .flex_none()
                            .size(px(6.))
                            .rounded_full()
                            .bg(rgb(accent)),
                    )
                })
                .child(label.into()),
        )
        .when_some(detail, |button, detail| {
            button.child(
                div()
                    .text_size(px(10.))
                    .text_color(rgb(if locked { faint } else { muted }))
                    .child(detail),
            )
        })
}

pub(crate) fn section_title(title: &'static str, t: &Theme) -> Div {
    div()
        .text_size(px(10.))
        .font_weight(FontWeight::BOLD)
        .text_color(rgb(t.faint))
        .child(title)
}

pub(crate) fn property(
    label: &'static str,
    value: String,
    mono: Option<SharedString>,
    t: &Theme,
) -> Div {
    div()
        .flex()
        .justify_between()
        .gap(px(12.))
        .text_size(px(12.))
        .child(div().flex_none().text_color(rgb(t.muted)).child(label))
        .child(
            div()
                .text_color(rgb(t.ink))
                .truncate()
                .when_some(mono, |v, mono| v.font_family(mono).text_size(px(11.)))
                .child(value),
        )
}

impl Render for HardwareBenchView {
    fn render(&mut self, _window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let t = self.theme;
        let (raw_ix, ticks, conn, snapshot) = self.store.read(cx).snapshots();
        let pools = &snapshot.pools;
        let Fonts { ui, mono } = cx.global::<Fonts>().clone();
        if pools.is_empty() {
            return div()
                .id("opendrobo-hardware-bench")
                .key_context("HardwareBench")
                .track_focus(&self.focus)
                .flex()
                .flex_col()
                .size_full()
                .font_family(ui)
                .text_color(rgb(t.ink))
                .bg(rgb(t.bench_top))
                .child(self.render_titlebar(&mono, cx))
                .child(
                    div()
                        .flex()
                        .flex_1()
                        .items_center()
                        .justify_center()
                        .text_color(rgb(t.muted))
                        .child("No pools available on this host."),
                );
        }
        let pool_ix = raw_ix.min(pools.len() - 1);
        let pool = &pools[pool_ix];
        let blink_on = ticks.is_multiple_of(2);

        let bench = div()
            .id("bench-surface")
            .flex()
            .flex_col()
            .flex_1()
            .min_w_0()
            .h_full()
            .px(px(26.))
            .pt(px(20.))
            .pb(px(22.))
            .bg(linear_gradient(
                180.,
                linear_color_stop(rgb(t.bench_top), 0.),
                linear_color_stop(rgb(t.bench_bottom), 1.),
            ))
            .child(self.render_tags(pool_ix, &conn, pools, &mono, cx))
            .child(
                div()
                    .flex()
                    .flex_1()
                    .min_h_0()
                    .items_center()
                    .justify_center()
                    .child(self.render_chassis(pool_ix, pool, blink_on, &mono, cx)),
            )
            .child(self.render_legend(pool))
            .on_mouse_down(
                MouseButton::Left,
                cx.listener(|this, _, _, cx| {
                    let mut changed = false;
                    if this.selected_bay.take().is_some() {
                        changed = true;
                    }
                    if this.theme_menu_open {
                        this.theme_menu_open = false;
                        changed = true;
                    }
                    if changed {
                        cx.notify();
                    }
                }),
            );

        let inspector = div()
            .flex()
            .flex_none()
            .flex_col()
            .w(px(412.))
            .h_full()
            .gap(px(14.))
            .px(px(20.))
            .pt(px(20.))
            .pb(px(20.))
            .bg(rgb(t.panel))
            .border_l_1()
            .border_color(rgb(t.hairline))
            .child(
                div()
                    .flex()
                    .flex_col()
                    .gap(px(6.))
                    .child(
                        div()
                            .flex()
                            .items_center()
                            .justify_between()
                            .gap(px(8.))
                            .child(
                                div()
                                    .text_size(px(20.))
                                    .font_weight(FontWeight::BOLD)
                                    .text_color(rgb(t.ink))
                                    .child(pool.name.clone()),
                            )
                            .child(mode_badge(pool.mode, t)),
                    )
                    .child(
                        div()
                            .text_size(px(11.))
                            .text_color(rgb(t.muted))
                            .child(if pool.mode == PoolMode::PhysicalReadOnly {
                                format!(
                                    "{} · {} (t={}) · SCSI SG_IO · read-only",
                                    pool.model_name,
                                    redundancy_name(pool.summary.configured_redundancy),
                                    pool.summary.configured_redundancy,
                                )
                            } else {
                                format!(
                                    "{} · {} (t={}) · block {} B · real disk I/O",
                                    pool.model_name,
                                    redundancy_name(pool.summary.configured_redundancy),
                                    pool.summary.configured_redundancy,
                                    pool.summary.block_size
                                )
                            }),
                    )
                    .child(
                        div()
                            .flex()
                            .items_start()
                            .gap(px(7.))
                            .text_size(px(12.))
                            .text_color(rgb(health_hex(pool.health.level, t)))
                            .child(
                                div()
                                    .flex_none()
                                    .mt(px(5.))
                                    .size(px(7.))
                                    .rounded_full()
                                    .bg(rgb(health_hex(pool.health.level, t))),
                            )
                            .child(div().flex_1().min_w_0().child(pool.health.headline.clone())),
                    ),
            )
            .child(
                div()
                    .id("inspector-scroll")
                    .flex()
                    .flex_col()
                    .min_h_0()
                    .gap(px(14.))
                    .overflow_y_scroll()
                    .child(self.render_capacity(pool, &mono))
                    .child(div().flex_none().h(px(1.)).bg(rgb(t.hairline)))
                    .child(self.render_selection(pool, pool_ix, &mono, cx))
                    .child(div().flex_none().h(px(1.)).bg(rgb(t.hairline)))
                    .child(self.render_bench(pool, cx)),
            )
            .child(div().flex_none().h(px(1.)).bg(rgb(t.hairline)))
            .child(self.render_log(pool, &mono));

        div()
            .id("opendrobo-hardware-bench")
            .key_context("HardwareBench")
            .track_focus(&self.focus)
            .relative()
            .flex()
            .flex_col()
            .size_full()
            .font_family(ui)
            .text_color(rgb(t.ink))
            .bg(rgb(t.titlebar))
            .on_mouse_down(
                MouseButton::Left,
                cx.listener(|this, _, _, cx| {
                    if this.theme_menu_open {
                        this.theme_menu_open = false;
                        cx.notify();
                    }
                }),
            )
            .child(self.render_titlebar(&mono, cx))
            .child(
                div()
                    .flex()
                    .flex_1()
                    .min_h_0()
                    .w_full()
                    .child(bench)
                    .child(inspector),
            )
            .when(self.theme_menu_open, |root| {
                root.child(self.render_theme_menu(cx))
            })
    }
}
