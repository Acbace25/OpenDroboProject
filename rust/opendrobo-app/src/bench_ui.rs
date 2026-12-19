//! OpenDrobo Hardware Bench — Variant A native GPUI desktop interface backed by live `OBR1`/`OBR2` pools.

use std::time::Duration;

use gpui::{
    Animation, AnimationExt as _, AnyElement, App, BoxShadow, ClickEvent, Context, Div, ElementId,
    Entity, FocusHandle, Focusable, FontWeight, MouseButton, SharedString, Stateful, Window,
    WindowControlArea, div, linear_color_stop, linear_gradient, point, prelude::*,
    pulsating_between, px, relative, rgb, rgba,
};
use opendrobo_app_core::store::{BenchStore, ConnectionState};
use opendrobo_app_core::theme::{ALL_THEMES, Theme, ThemeGroup, persist_theme};
use opendrobo_proto::{
    BaySlot, BayStatus, BenchAction, HealthLevel, Led, LedColor, LogLevel, PoolMode, PoolSnapshot,
    format_bytes, redundancy_name,
};

use crate::Fonts;

// Physical anodized-black Drobo hardware chassis tones (invariant across desk themes).
const CHASSIS: u32 = 0x0b0b0d;
const SLOT: u32 = 0x151518;
const STEEL: u32 = 0x2c2c32;

pub struct HardwareBenchView {
    store: Entity<BenchStore>,
    focus: FocusHandle,
    window_title: String,
    theme: &'static Theme,
    theme_menu_open: bool,
    selected_bay: Option<(usize, usize)>,
    notice: Option<(bool, String)>,
    remote_action_in_flight: bool,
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

    fn select_theme(&mut self, theme: &'static Theme, cx: &mut Context<Self>) {
        self.theme = theme;
        self.theme_menu_open = false;
        persist_theme(theme);
        cx.notify();
    }

    fn dispatch(&mut self, action: BenchAction, cx: &mut Context<Self>) {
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
        let Some(client) = self.store.read(cx).remote_client() else {
            return;
        };
        let target_ix = self.store.read(cx).selected;
        let store = self.store.clone();
        self.remote_action_in_flight = true;
        self.notice = Some((true, "Sending action to remote daemon…".into()));
        cx.notify();

        cx.spawn(async move |this, cx| {
            let res = cx
                .background_executor()
                .spawn(async move {
                    let t0 = std::time::Instant::now();
                    client.send_action(Some(target_ix), action).map(|resp| {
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

fn glow(color: u32, alpha: u32, blur: f32, spread: f32) -> BoxShadow {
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

fn led_light(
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

fn padlock(color: u32) -> Div {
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

fn health_hex(level: HealthLevel, t: &Theme) -> u32 {
    match level {
        HealthLevel::Good => t.green,
        HealthLevel::Warning => t.amber,
        HealthLevel::Critical => t.red,
        HealthLevel::ReadOnly => t.read_only_text,
    }
}

fn latch_for(bay: &BaySlot) -> (&'static str, BenchAction, bool) {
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

fn bench_button(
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

fn section_title(title: &'static str, t: &Theme) -> Div {
    div()
        .text_size(px(10.))
        .font_weight(FontWeight::BOLD)
        .text_color(rgb(t.faint))
        .child(title)
}

fn property(label: &'static str, value: String, mono: Option<SharedString>, t: &Theme) -> Div {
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

impl HardwareBenchView {
    fn render_titlebar(&self, mono: &SharedString, cx: &mut Context<Self>) -> Div {
        let t = self.theme;
        let is_open = self.theme_menu_open;
        let left_pad = if cfg!(target_os = "macos") { 80. } else { 14. };

        let theme_btn = div()
            .id("theme-menu-toggle")
            .flex()
            .flex_none()
            .items_center()
            .gap(px(7.))
            .h(px(24.))
            .px(px(10.))
            .rounded(px(6.))
            .border_1()
            .cursor_pointer()
            .bg(rgb(if is_open { t.panel_hover } else { t.panel_raised }))
            .border_color(rgb(if is_open { t.accent } else { t.hairline }))
            .hover(move |s| s.border_color(rgb(t.accent)).bg(rgb(t.panel_hover)))
            .child(
                div()
                    .flex()
                    .items_center()
                    .gap(px(3.))
                    .child(div().size(px(6.)).rounded_full().bg(rgb(t.accent)))
                    .child(div().size(px(6.)).rounded_full().bg(rgb(t.blue)))
                    .child(div().size(px(6.)).rounded_full().bg(rgb(t.green))),
            )
            .child(
                div()
                    .text_size(px(11.))
                    .font_weight(FontWeight::MEDIUM)
                    .text_color(rgb(t.ink))
                    .child(t.name),
            )
            .child(
                div()
                    .text_size(px(10.))
                    .text_color(rgb(t.muted))
                    .child(if is_open { "▴" } else { "▾" }),
            )
            .on_mouse_down(MouseButton::Left, |_, _, cx| cx.stop_propagation())
            .on_click(cx.listener(|this, _: &ClickEvent, _, cx| {
                cx.stop_propagation();
                this.theme_menu_open = !this.theme_menu_open;
                cx.notify();
            }));

        div()
            .flex()
            .flex_none()
            .items_center()
            .justify_between()
            .w_full()
            .h(px(36.))
            .pl(px(left_pad))
            .pr(px(12.))
            .bg(rgb(t.titlebar))
            .border_b_1()
            .border_color(rgb(t.hairline))
            .child(
                div()
                    .flex()
                    .flex_1()
                    .h_full()
                    .items_center()
                    .gap(px(8.))
                    .window_control_area(WindowControlArea::Drag)
                    .child(
                        div()
                            .text_size(px(12.))
                            .font_weight(FontWeight::SEMIBOLD)
                            .text_color(rgb(t.muted))
                            .child(self.window_title.clone()),
                    )
                    .child(
                        div()
                            .text_size(px(10.))
                            .font_family(mono.clone())
                            .text_color(rgb(t.faint))
                            .child("· GPUI"),
                    ),
            )
            .child(theme_btn)
    }

    fn render_theme_menu(&self, cx: &mut Context<Self>) -> Stateful<Div> {
        let t = self.theme;
        let groups = [ThemeGroup::Catppuccin, ThemeGroup::Zed, ThemeGroup::Studio];

        let mut list = div()
            .id("theme-picker-popover")
            .absolute()
            .top(px(40.))
            .right(px(12.))
            .w(px(268.))
            .max_h(px(540.))
            .overflow_y_scroll()
            .flex()
            .flex_col()
            .gap(px(4.))
            .p(px(8.))
            .rounded(px(10.))
            .border_1()
            .border_color(rgb(t.hairline))
            .bg(rgb(t.panel))
            .shadow(vec![BoxShadow {
                color: rgba(0x00000099).into(),
                offset: point(px(0.), px(14.)),
                blur_radius: px(28.),
                spread_radius: px(-4.),
            }])
            .on_mouse_down(MouseButton::Left, |_, _, cx| cx.stop_propagation());

        for (g_ix, group) in groups.iter().enumerate() {
            if g_ix > 0 {
                list = list.child(div().h(px(1.)).my(px(4.)).bg(rgb(t.hairline_subtle)));
            }
            list = list.child(
                div()
                    .px(px(8.))
                    .py(px(3.))
                    .text_size(px(9.))
                    .font_weight(FontWeight::BOLD)
                    .text_color(rgb(t.faint))
                    .child(group.label()),
            );
            for (c_ix, candidate) in ALL_THEMES
                .iter()
                .enumerate()
                .filter(|(_, th)| th.group == *group)
            {
                let active = candidate.id == t.id;
                let accent = t.accent;
                let raised = t.panel_raised;
                let hover = t.panel_hover;
                list = list.child(
                    div()
                        .id(("theme-choice", c_ix))
                        .flex()
                        .items_center()
                        .justify_between()
                        .gap(px(8.))
                        .px(px(8.))
                        .py(px(6.))
                        .rounded(px(6.))
                        .border_1()
                        .cursor_pointer()
                        .when(active, move |row| {
                            row.bg(rgb(raised)).border_color(rgb(accent))
                        })
                        .when(!active, move |row| {
                            row.border_color(rgba(0x00000000))
                                .hover(move |s| s.bg(rgb(hover)))
                        })
                        .child(
                            div()
                                .flex()
                                .items_center()
                                .gap(px(8.))
                                .child(
                                    div()
                                        .flex()
                                        .items_center()
                                        .justify_center()
                                        .gap(px(2.))
                                        .px(px(5.))
                                        .py(px(4.))
                                        .rounded(px(4.))
                                        .border_1()
                                        .border_color(rgb(candidate.hairline))
                                        .bg(rgb(candidate.bench_top))
                                        .child(
                                            div()
                                                .size(px(5.))
                                                .rounded_full()
                                                .bg(rgb(candidate.accent)),
                                        )
                                        .child(
                                            div()
                                                .size(px(5.))
                                                .rounded_full()
                                                .bg(rgb(candidate.green)),
                                        )
                                        .child(
                                            div()
                                                .size(px(5.))
                                                .rounded_full()
                                                .bg(rgb(candidate.blue)),
                                        ),
                                )
                                .child(
                                    div()
                                        .text_size(px(12.))
                                        .font_weight(if active {
                                            FontWeight::SEMIBOLD
                                        } else {
                                            FontWeight::NORMAL
                                        })
                                        .text_color(rgb(if active { t.ink } else { t.muted }))
                                        .child(candidate.name),
                                ),
                        )
                        .child(
                            div()
                                .text_size(px(10.))
                                .font_weight(FontWeight::BOLD)
                                .text_color(rgb(if active { t.accent } else { t.faint }))
                                .child(if active {
                                    "✓"
                                } else if candidate.is_light {
                                    "light"
                                } else {
                                    ""
                                }),
                        )
                        .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                            cx.stop_propagation();
                            this.select_theme(candidate, cx);
                        })),
                );
            }
        }
        list
    }

    fn render_tags(
        &self,
        selected_ix: usize,
        conn: &ConnectionState,
        pools: &[PoolSnapshot],
        mono: &SharedString,
        cx: &mut Context<Self>,
    ) -> Div {
        let t = self.theme;
        let conn_pill = match conn {
            ConnectionState::Local { host } => (t.faint, format!("LOCAL · {host}")),
            ConnectionState::RemoteConnected { host, rtt_ms, .. } => {
                (t.green, format!("REMOTE · {host} · {rtt_ms} ms"))
            }
            ConnectionState::RemoteError { url, .. } => {
                (t.amber, format!("RECONNECTING · {url}"))
            }
        };
        let unselected_bg = if t.is_light { 0x0000000a } else { 0xffffff08 };
        let unselected_border = if t.is_light { 0x00000018 } else { 0xffffff14 };
        let unselected_hover = if t.is_light { 0x00000014 } else { 0xffffff12 };

        div()
            .flex()
            .items_center()
            .justify_between()
            .gap(px(12.))
            .child(
                div()
                    .flex()
                    .flex_wrap()
                    .gap(px(8.))
                    .children(pools.iter().enumerate().map(|(ix, pool)| {
                        let selected = ix == selected_ix;
                        let hcolor = health_hex(pool.health.level, t);
                        div()
                            .id(("bench-tag", ix))
                            .flex()
                            .items_center()
                            .gap(px(9.))
                            .pl(px(10.))
                            .pr(px(12.))
                            .py(px(7.))
                            .rounded(px(8.))
                            .border_1()
                            .cursor_pointer()
                            .when(selected, |tag| {
                                tag.bg(rgb(t.panel_raised))
                                    .border_color(rgb(t.accent))
                                    .shadow(vec![BoxShadow {
                                        color: rgba(if t.is_light { 0x00000022 } else { 0x00000088 })
                                            .into(),
                                        offset: point(px(0.), px(4.)),
                                        blur_radius: px(10.),
                                        spread_radius: px(0.),
                                    }])
                            })
                            .when(!selected, |tag| {
                                tag.bg(rgba(unselected_bg))
                                    .border_color(rgba(unselected_border))
                                    .hover(move |style| style.bg(rgba(unselected_hover)))
                            })
                            .child(
                                div()
                                    .flex_none()
                                    .size(px(8.))
                                    .rounded_full()
                                    .bg(rgb(hcolor))
                                    .shadow(vec![glow(hcolor, 0x66, 6., 0.)]),
                            )
                            .child(
                                div()
                                    .flex()
                                    .flex_col()
                                    .child(
                                        div()
                                            .text_size(px(13.))
                                            .font_weight(FontWeight::SEMIBOLD)
                                            .text_color(rgb(if selected { t.ink } else { t.muted }))
                                            .child(pool.name.clone()),
                                    )
                                    .child(
                                        div()
                                            .text_size(px(10.))
                                            .text_color(rgb(t.faint))
                                            .child(if pool.mode == PoolMode::PhysicalReadOnly {
                                                format!(
                                                    "{}-bay · {} · poll #{}",
                                                    pool.bays.len(),
                                                    pool.mode.short(),
                                                    pool.summary.generation
                                                )
                                            } else {
                                                format!(
                                                    "{}-bay · {} · gen {}",
                                                    pool.bays.len(),
                                                    pool.mode.short(),
                                                    pool.summary.generation
                                                )
                                            }),
                                    ),
                            )
                            .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                                this.dispatch(BenchAction::SelectPool(ix), cx);
                                this.notice = None;
                            }))
                    })),
            )
            .child(
                div()
                    .flex()
                    .flex_none()
                    .items_center()
                    .gap(px(6.))
                    .px(px(10.))
                    .py(px(5.))
                    .rounded(px(6.))
                    .border_1()
                    .border_color(rgba((conn_pill.0 << 8) | 0x55))
                    .bg(rgba((conn_pill.0 << 8) | 0x16))
                    .text_size(px(10.))
                    .font_family(mono.clone())
                    .font_weight(FontWeight::BOLD)
                    .text_color(rgb(conn_pill.0))
                    .child(div().size(px(6.)).rounded_full().bg(rgb(conn_pill.0)))
                    .child(conn_pill.1),
            )
    }

    fn render_bay(
        &self,
        pool_ix: usize,
        pool: &PoolSnapshot,
        bay: &BaySlot,
        compact: bool,
        blink_on: bool,
        mono: &SharedString,
        cx: &mut Context<Self>,
    ) -> AnyElement {
        let t = self.theme;
        let index = bay.index;
        let selected = self.selected_bay == Some((pool_ix, index));
        let locked = pool.mode.is_read_only();
        let present = matches!(bay.status, BayStatus::Healthy | BayStatus::Warning);
        let (mut latch_label, latch_action, latch_inviting) = latch_for(bay);
        if pool.mode == PoolMode::PhysicalReadOnly {
            latch_label = match bay.status {
                BayStatus::Empty => "EMPTY",
                _ => "LOCKED",
            };
        }

        let latch = div()
            .id(("latch", index))
            .flex()
            .flex_none()
            .items_center()
            .justify_center()
            .gap(px(5.))
            .h(px(26.))
            .px(px(9.))
            .rounded(px(5.))
            .border_1()
            .text_size(px(9.))
            .font_weight(FontWeight::BOLD)
            .when(locked, |latch| {
                latch
                    .cursor_not_allowed()
                    .bg(rgb(0x121214))
                    .border_color(rgb(0x26262b))
                    .text_color(rgb(0x5b5b63))
                    .child(padlock(0x5b5b63))
            })
            .when(!locked && latch_inviting, |latch| {
                let accent = t.accent;
                latch
                    .cursor_pointer()
                    .bg(rgba((accent << 8) | 0x26))
                    .border_color(rgb(accent))
                    .text_color(rgb(accent))
                    .hover(move |style| style.bg(rgba((accent << 8) | 0x55)))
                    .active(move |style| style.bg(rgba((accent << 8) | 0x80)))
            })
            .when(!locked && !latch_inviting, |latch| {
                latch
                    .cursor_pointer()
                    .bg(linear_gradient(
                        180.,
                        linear_color_stop(rgb(0x3b3b42), 0.),
                        linear_color_stop(rgb(0x222226), 1.),
                    ))
                    .border_color(rgb(0x4a4a52))
                    .text_color(rgb(0xc9c9d1))
                    .hover(|style| style.border_color(rgb(0x9a9aa6)))
                    .active(|style| style.bg(rgb(0x18181b)))
            })
            .child(latch_label)
            .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                cx.stop_propagation();
                this.selected_bay = Some((pool_ix, index));
                this.dispatch(latch_action.clone(), cx);
            }));

        let headline = match bay.status {
            BayStatus::Empty => "—".to_string(),
            BayStatus::Pulled => "pulled".to_string(),
            BayStatus::Healthy | BayStatus::Warning => format_bytes(bay.size_bytes),
        };
        let caption = match bay.status {
            BayStatus::Empty => "empty bay".to_string(),
            BayStatus::Pulled => format!("{} · offline", format_bytes(bay.size_bytes)),
            BayStatus::Warning => format!("{} · {} bit-rot!", bay.short_uuid(), bay.bitrot_chunks),
            BayStatus::Healthy if bay.total_chunks == 0 => bay.short_uuid(),
            BayStatus::Healthy => format!(
                "{} · {}/{} ch",
                bay.short_uuid(),
                bay.used_chunks,
                bay.total_chunks
            ),
        };

        let face = div()
            .flex()
            .flex_1()
            .min_w_0()
            .rounded(px(7.))
            .border_1()
            .when(present, |face| {
                face.bg(linear_gradient(
                    180.,
                    linear_color_stop(rgb(0x232328), 0.),
                    linear_color_stop(rgb(SLOT), 1.),
                ))
                .border_color(rgb(0x34343b))
            })
            .when(!present, |face| {
                face.bg(rgb(0x050506))
                    .border_color(rgb(0x1f1f24))
                    .border_dashed()
            })
            .when(selected, |face| {
                face.border_color(rgb(t.accent))
                    .shadow(vec![glow(t.accent, 0x55, 10., 0.)])
            });

        let number = div()
            .flex_none()
            .w(px(16.))
            .text_size(px(10.))
            .font_family(mono.clone())
            .text_color(rgb(0x5d5d66))
            .child(format!("{index}"));

        let text = div()
            .flex()
            .flex_col()
            .flex_1()
            .min_w_0()
            .child(
                div()
                    .text_size(px(if compact { 14. } else { 17. }))
                    .font_weight(FontWeight::BOLD)
                    .text_color(rgb(if present { 0xe9e9ee } else { 0x55555d }))
                    .child(headline),
            )
            .child(
                div()
                    .truncate()
                    .text_size(px(9.))
                    .font_family(mono.clone())
                    .text_color(rgb(if bay.status == BayStatus::Warning {
                        t.amber
                    } else {
                        0x6c6c76
                    }))
                    .child(caption),
            );

        let light = led_light(
            ("bay-led", index),
            pool.bay_led(index),
            blink_on,
            if compact { 11. } else { 15. },
            t,
        );

        let body = if compact {
            face.flex_col()
                .gap(px(7.))
                .p(px(9.))
                .child(
                    div()
                        .flex()
                        .items_center()
                        .gap(px(4.))
                        .child(number)
                        .child(text)
                        .child(light),
                )
                .child(latch)
                .into_any_element()
        } else {
            div()
                .flex()
                .flex_1()
                .min_w_0()
                .items_center()
                .gap(px(10.))
                .child(
                    face.items_center()
                        .gap(px(9.))
                        .h(px(60.))
                        .pl(px(12.))
                        .pr(px(10.))
                        .child(number)
                        .child(
                            div()
                                .flex()
                                .flex_none()
                                .gap(px(2.))
                                .children((0..3).map(|_| {
                                    div()
                                        .w(px(2.))
                                        .h(px(26.))
                                        .rounded(px(1.))
                                        .bg(rgb(if present { 0x3c3c44 } else { 0x141417 }))
                                })),
                        )
                        .child(text)
                        .child(latch),
                )
                .child(light)
                .into_any_element()
        };

        div()
            .id(("bay", index))
            .flex()
            .flex_1()
            .min_w_0()
            .cursor_pointer()
            .child(body)
            .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                cx.stop_propagation();
                this.selected_bay = Some((pool_ix, index));
                cx.notify();
            }))
            .into_any_element()
    }

    fn render_chassis(
        &self,
        pool_ix: usize,
        pool: &PoolSnapshot,
        blink_on: bool,
        mono: &SharedString,
        cx: &mut Context<Self>,
    ) -> Div {
        let t = self.theme;
        let (cols, rows) = pool.chassis.bezel_grid();
        let compact = cols >= 4;
        let width = match cols {
            1 => 468.,
            2 => 740.,
            _ => 724.,
        };
        let locked = pool.mode.is_read_only();
        let lit = pool.capacity_leds;

        let grid = div()
            .flex()
            .flex_col()
            .gap(px(if compact { 10. } else { 8. }))
            .children((0..rows).map(|row| {
                div()
                    .flex()
                    .gap(px(if compact { 10. } else { 18. }))
                    .children((0..cols).map(|col| {
                        let index = if compact {
                            row * cols + col
                        } else {
                            col * rows + row
                        };
                        let fallback_bay = BaySlot {
                            index,
                            disk_uuid: None,
                            drive_model: None,
                            size_bytes: 0,
                            total_chunks: 0,
                            used_chunks: 0,
                            status: BayStatus::Empty,
                            bitrot_chunks: 0,
                            healed_chunks: 0,
                        };
                        let bay = pool.bays.get(index).unwrap_or(&fallback_bay);
                        self.render_bay(
                            pool_ix,
                            pool,
                            bay,
                            compact,
                            blink_on,
                            mono,
                            cx,
                        )
                    }))
            }));

        let header = div()
            .flex()
            .items_center()
            .justify_between()
            .child(
                div()
                    .flex()
                    .items_baseline()
                    .gap(px(10.))
                    .child(
                        div()
                            .text_size(px(21.))
                            .font_weight(FontWeight::BOLD)
                            .text_color(rgb(0xd9d9df))
                            .child("opendrobo"),
                    )
                    .child(
                        div()
                            .text_size(px(10.))
                            .font_family(mono.clone())
                            .text_color(rgb(0x5d5d66))
                            .child(pool.model_name.clone()),
                    ),
            )
            .when(locked, |header| {
                let red = if t.is_light { 0xff4b3e } else { t.red };
                header.child(
                    div()
                        .flex()
                        .items_center()
                        .gap(px(7.))
                        .px(px(9.))
                        .py(px(4.))
                        .rounded(px(4.))
                        .border_1()
                        .border_color(rgb(red))
                        .bg(rgba((red << 8) | 0x22))
                        .text_size(px(10.))
                        .font_weight(FontWeight::BOLD)
                        .text_color(rgb(red))
                        .child(padlock(red))
                        .child("STRICT READ-ONLY"),
                )
            });

        let cap_blue = if t.is_light { 0x2f8dff } else { t.blue };
        let footer = div()
            .flex()
            .items_center()
            .gap(px(14.))
            .child(
                div()
                    .flex()
                    .items_center()
                    .gap(px(7.))
                    .child(led_light("power-led", pool.power_led(), blink_on, 9., t))
                    .child(
                        div()
                            .flex()
                            .flex_col()
                            .child(
                                div()
                                    .text_size(px(9.))
                                    .font_weight(FontWeight::BOLD)
                                    .text_color(rgb(0x6c6c76))
                                    .child("PWR"),
                            )
                            .child(
                                div()
                                    .text_size(px(8.))
                                    .font_family(mono.clone())
                                    .text_color(rgb(0x4d4d55))
                                    .child(format!("PMU {}", pool.pmu_name)),
                            ),
                    ),
            )
            .child(
                div()
                    .flex()
                    .flex_1()
                    .justify_end()
                    .gap(px(5.))
                    .children((0..10).map(|ix| {
                        let on = ix < lit;
                        div()
                            .w(px(if compact { 26. } else { 17. }))
                            .h(px(8.))
                            .rounded(px(2.))
                            .when(on, |segment| {
                                segment
                                    .bg(rgb(cap_blue))
                                    .shadow(vec![glow(cap_blue, 0x99, 8., 1.)])
                            })
                            .when(!on, |segment| {
                                segment
                                    .bg(rgb(0x0f1116))
                                    .border_1()
                                    .border_color(rgb(0x20232b))
                            })
                    })),
            );

        div()
            .w(px(width))
            .flex()
            .flex_col()
            .gap(px(16.))
            .p(px(22.))
            .rounded(px(26.))
            .border_1()
            .border_color(rgb(0x2e2e34))
            .bg(linear_gradient(
                180.,
                linear_color_stop(rgb(0x1a1a1e), 0.),
                linear_color_stop(rgb(CHASSIS), 0.22),
            ))
            .shadow(vec![
                BoxShadow {
                    color: rgba(0x000000cc).into(),
                    offset: point(px(0.), px(34.)),
                    blur_radius: px(60.),
                    spread_radius: px(-12.),
                },
                BoxShadow {
                    color: rgba(0xffffff10).into(),
                    offset: point(px(0.), px(-1.)),
                    blur_radius: px(0.),
                    spread_radius: px(0.),
                },
            ])
            .child(header)
            .child(grid)
            .child(div().h(px(1.)).bg(rgb(0x202025)))
            .child(footer)
    }

    fn render_legend(&self, pool: &PoolSnapshot) -> Div {
        let t = self.theme;
        let swatch = |color: Option<u32>, label: &'static str| {
            div()
                .flex()
                .items_center()
                .gap(px(6.))
                .child(
                    div()
                        .size(px(8.))
                        .rounded_full()
                        .when_some(color, |dot, color| dot.bg(rgb(color)))
                        .when(color.is_none(), |dot| {
                            dot.border_1().border_color(rgb(t.faint))
                        }),
                )
                .child(label)
        };
        div()
            .flex()
            .flex_wrap()
            .items_center()
            .justify_center()
            .gap_x(px(18.))
            .gap_y(px(4.))
            .text_size(px(11.))
            .text_color(rgb(t.muted))
            .child(swatch(Some(t.green), "healthy"))
            .child(swatch(Some(t.amber), "bit-rot warning"))
            .child(swatch(Some(t.red), "pulled / offline"))
            .child(swatch(None, "empty"))
            .child(swatch(Some(t.blue), "capacity"))
            .child(div().text_color(rgb(t.faint)).child(format!(
                "{} · live Rust {} core",
                pool.chassis.family(),
                pool.mode.short()
            )))
    }

    fn render_capacity(&self, pool: &PoolSnapshot, mono: &SharedString) -> Div {
        let t = self.theme;
        let cap = pool.capacity;
        let raw = cap.raw_bytes.max(1) as f32;
        let part = |bytes: u64, color: u32| div().h_full().w(relative(bytes as f32 / raw)).bg(rgb(color));
        let row = |color: u32, label: &'static str, bytes: u64| {
            div()
                .flex()
                .items_center()
                .gap(px(7.))
                .text_size(px(11.))
                .child(
                    div()
                        .flex_none()
                        .size(px(7.))
                        .rounded(px(2.))
                        .bg(rgb(color)),
                )
                .child(div().flex_1().text_color(rgb(t.muted)).child(label))
                .child(div().text_color(rgb(t.ink)).child(format_bytes(bytes)))
        };

        let meta_line = match pool.mode {
            PoolMode::Obr2Native => format!(
                "gen {} · {} stripes · zstd meta {}",
                pool.summary.generation,
                pool.summary.allocated_stripes,
                format_bytes(pool.summary.metadata_bytes as u64)
            ),
            PoolMode::Obr1Compatible | PoolMode::ReadOnly => format!(
                "gen {} · {} stripes · JSON {} / 64 KiB",
                pool.summary.generation,
                pool.summary.allocated_stripes,
                format_bytes(pool.summary.metadata_bytes as u64)
            ),
            PoolMode::PhysicalReadOnly => pool
                .telemetry_summary
                .clone()
                .unwrap_or_else(|| format!("SCSI Mode Page 0x3A · {}", pool.dir_display)),
        };

        div()
            .flex()
            .flex_col()
            .gap(px(8.))
            .child(
                div()
                    .flex()
                    .h(px(10.))
                    .w_full()
                    .rounded(px(3.))
                    .overflow_hidden()
                    .bg(rgb(t.cap_track))
                    .child(part(cap.used_bytes, t.blue))
                    .child(part(cap.free_bytes, t.cap_free))
                    .child(part(cap.parity_bytes, t.cap_parity))
                    .child(part(cap.beyond_reach_bytes, t.cap_beyond)),
            )
            .child(
                div()
                    .grid()
                    .grid_cols(2)
                    .gap_x(px(18.))
                    .gap_y(px(4.))
                    .child(row(t.blue, "Used", cap.used_bytes))
                    .child(row(t.cap_parity, "Parity", cap.parity_bytes))
                    .child(row(t.cap_free, "Free", cap.free_bytes))
                    .child(row(t.cap_beyond, "Beyond reach", cap.beyond_reach_bytes)),
            )
            .child(
                div()
                    .text_size(px(10.))
                    .font_family(mono.clone())
                    .text_color(rgb(t.faint))
                    .child(meta_line),
            )
    }

    fn render_selection(
        &self,
        pool: &PoolSnapshot,
        pool_ix: usize,
        mono: &SharedString,
        cx: &mut Context<Self>,
    ) -> Div {
        let t = self.theme;
        let locked = pool.mode.is_read_only();
        let bay = self
            .selected_bay
            .filter(|(p, _)| *p == pool_ix)
            .and_then(|(_, b)| pool.bays.get(b));
        let Some(bay) = bay else {
            let hint = if pool.mode == PoolMode::PhysicalReadOnly {
                "Click a bay on the chassis to inspect its physical drive model, firmware revision, and capacity. Hardware telemetry is strictly read-only."
            } else {
                "Click a bay on the chassis to inspect its real disk image, chunk usage, and UUID. Use each bay's latch to pull, reinsert, or add a drive."
            };
            return div()
                .flex()
                .flex_col()
                .gap(px(6.))
                .child(section_title("NO BAY SELECTED", t))
                .child(
                    div()
                        .text_size(px(12.))
                        .text_color(rgb(t.muted))
                        .child(hint),
                );
        };

        let index = bay.index;
        let state_color = match bay.status {
            BayStatus::Healthy => t.green,
            BayStatus::Warning => t.amber,
            BayStatus::Pulled => t.red,
            BayStatus::Empty => t.faint,
        };
        let mut rows = vec![
            div()
                .flex()
                .justify_between()
                .text_size(px(12.))
                .child(div().text_color(rgb(t.muted)).child("State"))
                .child(
                    div()
                        .flex()
                        .items_center()
                        .gap(px(6.))
                        .text_color(rgb(state_color))
                        .font_weight(FontWeight::SEMIBOLD)
                        .child(div().size(px(7.)).rounded_full().bg(rgb(state_color)))
                        .child(bay.status.label()),
                ),
        ];

        if let Some(ref model) = bay.drive_model {
            rows.push(property("Drive model", model.clone(), Some(mono.clone()), t));
        }
        if let Some(ref du) = bay.disk_uuid {
            if pool.mode == PoolMode::PhysicalReadOnly {
                rows.push(property("Drive info", du.clone(), Some(mono.clone()), t));
            } else {
                rows.push(property(
                    "Disk UUID",
                    du[..du.len().min(16)].to_string(),
                    Some(mono.clone()),
                    t,
                ));
            }
        }
        if bay.size_bytes > 0 {
            rows.push(property("Capacity", format_bytes(bay.size_bytes), None, t));
        }
        if bay.total_chunks > 0 {
            rows.push(property(
                "Chunks",
                format!("{} used / {} total", bay.used_chunks, bay.total_chunks),
                Some(mono.clone()),
                t,
            ));
            rows.push(property(
                "Bit-rot / healed",
                format!("{} active · {} healed", bay.bitrot_chunks, bay.healed_chunks),
                None,
                t,
            ));
        }

        let mut actions: Vec<Stateful<Div>> = Vec::new();
        if pool.mode != PoolMode::PhysicalReadOnly {
            let mut push = |id: &'static str, label: &'static str, accent: u32, action: BenchAction| {
                actions.push(
                    bench_button((id, index), label, None, accent, locked, t).on_click(cx.listener(
                        move |this, _: &ClickEvent, _, cx| this.dispatch(action.clone(), cx),
                    )),
                );
            };
            match bay.status {
                BayStatus::Empty => {
                    push(
                        "add-1m",
                        "Add 1 MiB drive",
                        t.accent,
                        BenchAction::AddBay {
                            bay: Some(index),
                            size_kb: 1024,
                        },
                    );
                    push(
                        "add-2m",
                        "Add 2 MiB drive",
                        t.accent,
                        BenchAction::AddBay {
                            bay: Some(index),
                            size_kb: 2048,
                        },
                    );
                }
                BayStatus::Pulled => {
                    push("reinsert", "Reinsert & rebuild", t.accent, BenchAction::ReinsertBay(index));
                }
                BayStatus::Healthy | BayStatus::Warning => {
                    push("pull", "Pull drive", t.amber, BenchAction::PullBay(index));
                    push(
                        "rot-here",
                        "Bit-rot test here",
                        t.purple,
                        BenchAction::InjectBitRot { bay: Some(index) },
                    );
                }
            }
        }

        div()
            .flex()
            .flex_col()
            .gap(px(8.))
            .child(
                div()
                    .flex()
                    .items_baseline()
                    .justify_between()
                    .child(section_title("SELECTED BAY", t))
                    .child(
                        div()
                            .text_size(px(15.))
                            .font_weight(FontWeight::BOLD)
                            .text_color(rgb(t.ink))
                            .child(format!("Bay {index}")),
                    ),
            )
            .child(div().flex().flex_col().gap(px(4.)).children(rows))
            .child(div().flex().flex_wrap().gap(px(6.)).children(actions))
    }

    fn render_bench(&self, pool: &PoolSnapshot, cx: &mut Context<Self>) -> Div {
        let t = self.theme;
        let locked = pool.mode.is_read_only();
        let has_empty = pool.bays.iter().any(|b| b.status == BayStatus::Empty);

        let scrub = bench_button(
            "bench-scrub",
            "Scrub & self-heal",
            Some(if locked {
                "read-only pool locked".to_string()
            } else if pool.last_scrub_chunks > 0 {
                format!("last: {} chunks checked", pool.last_scrub_chunks)
            } else {
                "verify every CRC32C".to_string()
            }),
            t.green,
            locked,
            t,
        )
        .on_click(cx.listener(|this, _: &ClickEvent, _, cx| {
            this.dispatch(BenchAction::ScrubAndHeal, cx)
        }));

        let rot = bench_button(
            "bench-rot",
            "Bit-rot test",
            Some(if locked {
                "writes locked off".to_string()
            } else {
                format!(
                    "{} found · {} healed",
                    pool.total_rot_detected, pool.total_rot_healed
                )
            }),
            t.purple,
            locked,
            t,
        )
        .on_click(cx.listener(|this, _: &ClickEvent, _, cx| {
            this.dispatch(BenchAction::InjectBitRot { bay: None }, cx)
        }));

        let is_physical = pool.mode == PoolMode::PhysicalReadOnly;

        let write_btn = bench_button(
            "bench-write",
            "Write +4 stripes",
            Some(if is_physical {
                "writes locked off".to_string()
            } else {
                format!("{} allocated", pool.summary.allocated_stripes)
            }),
            t.blue,
            locked,
            t,
        )
        .on_click(cx.listener(|this, _: &ClickEvent, _, cx| {
            this.dispatch(BenchAction::WriteSampleData, cx)
        }));

        let trim_or_add = if has_empty {
            bench_button(
                "bench-add",
                "Add bay (+2 MiB)",
                Some(if is_physical {
                    "physical chassis locked".to_string()
                } else {
                    "expand & rebalance".to_string()
                }),
                t.accent,
                locked,
                t,
            )
            .on_click(cx.listener(|this, _: &ClickEvent, _, cx| {
                this.dispatch(
                    BenchAction::AddBay {
                        bay: None,
                        size_kb: 2048,
                    },
                    cx,
                )
            }))
        } else {
            bench_button(
                "bench-trim",
                "TRIM stripes",
                Some(if is_physical {
                    "physical chassis locked".to_string()
                } else {
                    "reclaim CoW chunks".to_string()
                }),
                t.accent,
                locked,
                t,
            )
            .on_click(cx.listener(|this, _: &ClickEvent, _, cx| {
                this.dispatch(BenchAction::TrimSampleData, cx)
            }))
        };

        let relayout = div()
            .flex()
            .gap(px(5.))
            .children(pool.relayout_options.iter().map(|&(red_t, cap)| {
                let current = red_t == pool.summary.configured_redundancy;
                let max_t = pool.mode.max_redundancy();
                let reachable = !locked && red_t <= max_t && cap.supported;
                let accent = t.accent;
                div()
                    .id(("relayout", red_t))
                    .flex()
                    .flex_1()
                    .flex_col()
                    .items_center()
                    .gap(px(1.))
                    .py(px(7.))
                    .rounded(px(7.))
                    .border_1()
                    .when(current, |cell| {
                        cell.bg(rgba((accent << 8) | 0x22)).border_color(rgb(accent))
                    })
                    .when(!current && !locked, |cell| {
                        cell.cursor_pointer()
                            .bg(rgb(t.panel_raised))
                            .border_color(rgb(t.hairline))
                            .hover(move |style| style.border_color(rgb(accent)))
                    })
                    .when(!current && locked, |cell| {
                        cell.cursor_not_allowed()
                            .border_color(rgb(t.hairline_subtle))
                            .border_dashed()
                    })
                    .child(
                        div()
                            .text_size(px(12.))
                            .font_weight(FontWeight::BOLD)
                            .text_color(rgb(if current {
                                t.accent
                            } else if reachable {
                                t.ink
                            } else {
                                t.faint
                            }))
                            .child(redundancy_name(red_t)),
                    )
                    .child(
                        div()
                            .text_size(px(10.))
                            .text_color(rgb(if reachable || current { t.muted } else { t.faint }))
                            .child(if is_physical && !current {
                                "read-only".to_string()
                            } else if red_t > max_t && !locked {
                                "OBR2 only".to_string()
                            } else if !cap.supported {
                                format!("needs {}", red_t + 1)
                            } else {
                                format_bytes(cap.usable_bytes)
                            }),
                    )
                    .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                        this.dispatch(BenchAction::SetRedundancy(red_t), cx)
                    }))
            }));

        div()
            .flex()
            .flex_col()
            .gap(px(8.))
            .child(
                div()
                    .flex()
                    .items_center()
                    .justify_between()
                    .child(section_title("ACTION BENCH", t))
                    .when(locked, |row| {
                        row.child(
                            div()
                                .flex()
                                .items_center()
                                .gap(px(6.))
                                .text_size(px(10.))
                                .font_weight(FontWeight::BOLD)
                                .text_color(rgb(t.red))
                                .child(padlock(t.red))
                                .child("WRITES LOCKED OFF"),
                        )
                    }),
            )
            .child(
                div()
                    .grid()
                    .grid_cols(2)
                    .gap(px(6.))
                    .child(scrub)
                    .child(rot)
                    .child(write_btn)
                    .child(trim_or_add),
            )
            .child(
                div()
                    .flex()
                    .justify_between()
                    .text_size(px(11.))
                    .text_color(rgb(t.muted))
                    .child(if is_physical {
                        "Hardware redundancy"
                    } else {
                        "Atomic live relayout"
                    })
                    .child(div().text_color(rgb(t.faint)).child(if is_physical {
                        "locked read-only"
                    } else {
                        "single CoW generation"
                    })),
            )
            .child(relayout)
            .when_some(self.notice.clone(), |bench, (ok, message)| {
                let ncolor = if ok { t.green } else { t.red };
                let ntext = if ok {
                    t.notice_ok_text
                } else {
                    t.notice_err_text
                };
                bench.child(
                    div()
                        .px(px(10.))
                        .py(px(7.))
                        .rounded(px(6.))
                        .border_1()
                        .border_color(rgba((ncolor << 8) | 0x66))
                        .bg(rgba((ncolor << 8) | 0x14))
                        .text_size(px(11.))
                        .text_color(rgb(ntext))
                        .child(message),
                )
            })
    }

    fn render_log(&self, pool: &PoolSnapshot, mono: &SharedString) -> Div {
        let t = self.theme;
        div()
            .flex()
            .flex_col()
            .flex_1()
            .flex_shrink_0()
            .min_h(px(120.))
            .gap(px(6.))
            .child(section_title("LIVE ENGINE LOG", t))
            .child(
                div()
                    .id("bench-log")
                    .flex()
                    .flex_col()
                    .flex_1()
                    .min_h_0()
                    .overflow_y_scroll()
                    .gap(px(5.))
                    .pr(px(4.))
                    .children(pool.events.iter().rev().take(60).map(|event| {
                        let color = match event.level {
                            LogLevel::Info => t.muted,
                            LogLevel::Ok => t.green,
                            LogLevel::Warn => t.amber,
                            LogLevel::Error => t.red,
                        };
                        div()
                            .flex()
                            .gap(px(8.))
                            .text_size(px(11.))
                            .child(
                                div()
                                    .flex_none()
                                    .font_family(mono.clone())
                                    .text_size(px(10.))
                                    .text_color(rgb(t.faint))
                                    .child(event.time.clone()),
                            )
                            .child(
                                div()
                                    .flex_none()
                                    .w(px(64.))
                                    .font_family(mono.clone())
                                    .text_size(px(10.))
                                    .text_color(rgb(color))
                                    .child(event.tag.clone()),
                            )
                            .child(
                                div()
                                    .flex_1()
                                    .min_w_0()
                                    .text_color(rgb(t.log_body))
                                    .child(event.message.clone()),
                            )
                    })),
            )
    }
}

impl Render for HardwareBenchView {
    fn render(&mut self, _window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let t = self.theme;
        let (raw_ix, ticks, conn, pools) = self.store.read(cx).snapshots();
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
            .child(self.render_tags(pool_ix, &conn, &pools, &mono, cx))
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
