//! OpenDrobo Hardware Bench — Variant A native GPUI desktop interface backed by live `OBR1`/`OBR2` pools.

use std::time::Duration;

use gpui::{
    Animation, AnimationExt as _, AnyElement, App, BoxShadow, ClickEvent, Context, Div, ElementId,
    Entity, FocusHandle, Focusable, FontWeight, MouseButton, SharedString, Stateful, Window, div,
    linear_color_stop, linear_gradient, point, prelude::*, pulsating_between, px, relative, rgb,
    rgba,
};
use opendrobo_app_core::store::{BenchStore, ConnectionState};
use opendrobo_proto::{
    BaySlot, BayStatus, BenchAction, HealthLevel, Led, LedColor, LogLevel, PoolMode, PoolSnapshot,
    format_bytes, redundancy_name,
};

use crate::Fonts;

// Warm dark workshop palette (Variant A: Hardware Bench).
const BENCH_TOP: u32 = 0x211e1a;
const BENCH_BOTTOM: u32 = 0x100f0d;
const PANEL: u32 = 0x1a1815;
const PANEL_RAISED: u32 = 0x24211c;
const HAIRLINE: u32 = 0x35302a;
const INK: u32 = 0xede6d8;
const MUTED: u32 = 0x9a917f;
const FAINT: u32 = 0x6b6455;
const BRASS: u32 = 0xdaa53c;
const GREEN: u32 = 0x3df08a;
const AMBER: u32 = 0xffb02e;
const RED: u32 = 0xff4b3e;
const BLUE: u32 = 0x2f8dff;
const CHASSIS: u32 = 0x0b0b0d;
const SLOT: u32 = 0x151518;
const STEEL: u32 = 0x2c2c32;

pub struct HardwareBenchView {
    store: Entity<BenchStore>,
    focus: FocusHandle,
    selected_bay: Option<(usize, usize)>,
    notice: Option<(bool, String)>,
}

impl HardwareBenchView {
    pub fn new(store: Entity<BenchStore>, cx: &mut Context<Self>) -> Self {
        cx.observe(&store, |_, _, cx| cx.notify()).detach();
        Self {
            store,
            focus: cx.focus_handle(),
            selected_bay: None,
            notice: None,
        }
    }

    fn dispatch(&mut self, action: BenchAction, cx: &mut Context<Self>) {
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

fn led_hex(color: LedColor) -> Option<u32> {
    match color {
        LedColor::Off => None,
        LedColor::Green => Some(GREEN),
        LedColor::Amber => Some(AMBER),
        LedColor::Red => Some(RED),
    }
}

fn led_light(id: impl Into<ElementId>, led: Led, blink_on: bool, diameter: f32) -> Div {
    let shown = if led.blink && !blink_on {
        led.alternate
    } else {
        led.color
    };
    let lit = led_hex(shown);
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

fn mode_badge(mode: PoolMode) -> Div {
    let (color, label) = match mode {
        PoolMode::Obr2Native => (GREEN, "OBR2 NATIVE R/W"),
        PoolMode::Obr1Compatible => (BLUE, "OBR1 COMPATIBLE"),
        PoolMode::ReadOnly => (RED, "STRICT READ-ONLY"),
        PoolMode::PhysicalReadOnly => (RED, "PHYSICAL 5D · READ-ONLY"),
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

fn health_hex(level: HealthLevel) -> u32 {
    match level {
        HealthLevel::Good => GREEN,
        HealthLevel::Warning => AMBER,
        HealthLevel::Critical => RED,
        HealthLevel::ReadOnly => 0x9aa4ff,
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
) -> Stateful<Div> {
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
                .bg(rgb(PANEL_RAISED))
                .border_color(rgb(HAIRLINE))
                .hover(move |style| style.border_color(rgb(accent)).bg(rgb(0x2c2822)))
                .active(|style| style.bg(rgb(0x1d1a16)))
        })
        .when(locked, |button| {
            button
                .cursor_not_allowed()
                .bg(rgb(0x171512))
                .border_color(rgb(0x2a2621))
                .border_dashed()
        })
        .child(
            div()
                .flex()
                .items_center()
                .gap(px(7.))
                .text_size(px(12.))
                .font_weight(FontWeight::SEMIBOLD)
                .text_color(rgb(if locked { FAINT } else { INK }))
                .when(locked, |row| row.child(padlock(FAINT)))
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
                    .text_color(rgb(if locked { FAINT } else { MUTED }))
                    .child(detail),
            )
        })
}

fn section_title(title: &'static str) -> Div {
    div()
        .text_size(px(10.))
        .font_weight(FontWeight::BOLD)
        .text_color(rgb(FAINT))
        .child(title)
}

fn property(label: &'static str, value: String, mono: Option<SharedString>) -> Div {
    div()
        .flex()
        .justify_between()
        .gap(px(12.))
        .text_size(px(12.))
        .child(div().flex_none().text_color(rgb(MUTED)).child(label))
        .child(
            div()
                .text_color(rgb(INK))
                .truncate()
                .when_some(mono, |v, mono| v.font_family(mono).text_size(px(11.)))
                .child(value),
        )
}

impl HardwareBenchView {
    fn render_tags(
        &self,
        selected_ix: usize,
        conn: &ConnectionState,
        pools: &[PoolSnapshot],
        mono: &SharedString,
        cx: &mut Context<Self>,
    ) -> Div {
        let conn_pill = match conn {
            ConnectionState::Local { host } => (FAINT, format!("LOCAL · {host}")),
            ConnectionState::RemoteConnected { host, rtt_ms, .. } => {
                (GREEN, format!("REMOTE · {host} · {rtt_ms} ms"))
            }
            ConnectionState::RemoteError { url, .. } => {
                (AMBER, format!("RECONNECTING · {url}"))
            }
        };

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
                        let hcolor = health_hex(pool.health.level);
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
                                tag.bg(rgb(PANEL_RAISED))
                                    .border_color(rgb(BRASS))
                                    .shadow(vec![BoxShadow {
                                        color: rgba(0x00000088).into(),
                                        offset: point(px(0.), px(4.)),
                                        blur_radius: px(10.),
                                        spread_radius: px(0.),
                                    }])
                            })
                            .when(!selected, |tag| {
                                tag.bg(rgba(0xffffff08))
                                    .border_color(rgba(0xffffff14))
                                    .hover(|style| style.bg(rgba(0xffffff12)))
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
                                            .text_color(rgb(if selected { INK } else { MUTED }))
                                            .child(pool.name.clone()),
                                    )
                                    .child(
                                        div()
                                            .text_size(px(10.))
                                            .text_color(rgb(FAINT))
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
                latch
                    .cursor_pointer()
                    .bg(rgba((BRASS << 8) | 0x26))
                    .border_color(rgb(BRASS))
                    .text_color(rgb(BRASS))
                    .hover(|style| style.bg(rgba((BRASS << 8) | 0x55)))
                    .active(|style| style.bg(rgba((BRASS << 8) | 0x80)))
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
                face.border_color(rgb(BRASS))
                    .shadow(vec![glow(BRASS, 0x55, 10., 0.)])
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
                        AMBER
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
                        self.render_bay(
                            pool_ix,
                            pool,
                            &pool.bays[index],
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
                header.child(
                    div()
                        .flex()
                        .items_center()
                        .gap(px(7.))
                        .px(px(9.))
                        .py(px(4.))
                        .rounded(px(4.))
                        .border_1()
                        .border_color(rgb(RED))
                        .bg(rgba((RED << 8) | 0x22))
                        .text_size(px(10.))
                        .font_weight(FontWeight::BOLD)
                        .text_color(rgb(RED))
                        .child(padlock(RED))
                        .child("STRICT READ-ONLY"),
                )
            });

        let footer = div()
            .flex()
            .items_center()
            .gap(px(14.))
            .child(
                div()
                    .flex()
                    .items_center()
                    .gap(px(7.))
                    .child(led_light("power-led", pool.power_led(), blink_on, 9.))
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
                                segment.bg(rgb(BLUE)).shadow(vec![glow(BLUE, 0x99, 8., 1.)])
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
                            dot.border_1().border_color(rgb(FAINT))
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
            .text_color(rgb(MUTED))
            .child(swatch(Some(GREEN), "healthy"))
            .child(swatch(Some(AMBER), "bit-rot warning"))
            .child(swatch(Some(RED), "pulled / offline"))
            .child(swatch(None, "empty"))
            .child(swatch(Some(BLUE), "capacity"))
            .child(div().text_color(rgb(FAINT)).child(format!(
                "{} · live Rust {} core",
                pool.chassis.family(),
                pool.mode.short()
            )))
    }

    fn render_capacity(&self, pool: &PoolSnapshot, mono: &SharedString) -> Div {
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
                .child(div().flex_1().text_color(rgb(MUTED)).child(label))
                .child(div().text_color(rgb(INK)).child(format_bytes(bytes)))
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
                    .bg(rgb(0x0e0d0b))
                    .child(part(cap.used_bytes, BLUE))
                    .child(part(cap.free_bytes, 0x1e3a5f))
                    .child(part(cap.parity_bytes, 0x7a5cc4))
                    .child(part(cap.beyond_reach_bytes, 0x4a4338)),
            )
            .child(
                div()
                    .grid()
                    .grid_cols(2)
                    .gap_x(px(18.))
                    .gap_y(px(4.))
                    .child(row(BLUE, "Used", cap.used_bytes))
                    .child(row(0x7a5cc4, "Parity", cap.parity_bytes))
                    .child(row(0x1e3a5f, "Free", cap.free_bytes))
                    .child(row(0x4a4338, "Beyond reach", cap.beyond_reach_bytes)),
            )
            .child(
                div()
                    .text_size(px(10.))
                    .font_family(mono.clone())
                    .text_color(rgb(FAINT))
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
                .child(section_title("NO BAY SELECTED"))
                .child(
                    div()
                        .text_size(px(12.))
                        .text_color(rgb(MUTED))
                        .child(hint),
                );
        };

        let index = bay.index;
        let state_color = match bay.status {
            BayStatus::Healthy => GREEN,
            BayStatus::Warning => AMBER,
            BayStatus::Pulled => RED,
            BayStatus::Empty => FAINT,
        };
        let mut rows = vec![
            div()
                .flex()
                .justify_between()
                .text_size(px(12.))
                .child(div().text_color(rgb(MUTED)).child("State"))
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
            rows.push(property("Drive model", model.clone(), Some(mono.clone())));
        }
        if let Some(ref du) = bay.disk_uuid {
            if pool.mode == PoolMode::PhysicalReadOnly {
                rows.push(property("Drive info", du.clone(), Some(mono.clone())));
            } else {
                rows.push(property(
                    "Disk UUID",
                    du[..du.len().min(16)].to_string(),
                    Some(mono.clone()),
                ));
            }
        }
        if bay.size_bytes > 0 {
            rows.push(property("Capacity", format_bytes(bay.size_bytes), None));
        }
        if bay.total_chunks > 0 {
            rows.push(property(
                "Chunks",
                format!("{} used / {} total", bay.used_chunks, bay.total_chunks),
                Some(mono.clone()),
            ));
            rows.push(property(
                "Bit-rot / healed",
                format!("{} active · {} healed", bay.bitrot_chunks, bay.healed_chunks),
                None,
            ));
        }

        let mut actions: Vec<Stateful<Div>> = Vec::new();
        if pool.mode != PoolMode::PhysicalReadOnly {
            let mut push = |id: &'static str, label: &'static str, accent: u32, action: BenchAction| {
                actions.push(
                    bench_button((id, index), label, None, accent, locked).on_click(cx.listener(
                        move |this, _: &ClickEvent, _, cx| this.dispatch(action.clone(), cx),
                    )),
                );
            };
            match bay.status {
                BayStatus::Empty => {
                    push(
                        "add-1m",
                        "Add 1 MiB drive",
                        BRASS,
                        BenchAction::AddBay {
                            bay: Some(index),
                            size_kb: 1024,
                        },
                    );
                    push(
                        "add-2m",
                        "Add 2 MiB drive",
                        BRASS,
                        BenchAction::AddBay {
                            bay: Some(index),
                            size_kb: 2048,
                        },
                    );
                }
                BayStatus::Pulled => {
                    push("reinsert", "Reinsert & rebuild", BRASS, BenchAction::ReinsertBay(index));
                }
                BayStatus::Healthy | BayStatus::Warning => {
                    push("pull", "Pull drive", AMBER, BenchAction::PullBay(index));
                    push(
                        "rot-here",
                        "Bit-rot test here",
                        0xc58bff,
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
                    .child(section_title("SELECTED BAY"))
                    .child(
                        div()
                            .text_size(px(15.))
                            .font_weight(FontWeight::BOLD)
                            .text_color(rgb(INK))
                            .child(format!("Bay {index}")),
                    ),
            )
            .child(div().flex().flex_col().gap(px(4.)).children(rows))
            .child(div().flex().flex_wrap().gap(px(6.)).children(actions))
    }

    fn render_bench(&self, pool: &PoolSnapshot, cx: &mut Context<Self>) -> Div {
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
            GREEN,
            locked,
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
            0xc58bff,
            locked,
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
            BLUE,
            locked,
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
                BRASS,
                locked,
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
                BRASS,
                locked,
            )
            .on_click(cx.listener(|this, _: &ClickEvent, _, cx| {
                this.dispatch(BenchAction::TrimSampleData, cx)
            }))
        };

        let relayout = div()
            .flex()
            .gap(px(5.))
            .children(pool.relayout_options.iter().map(|&(t, cap)| {
                let current = t == pool.summary.configured_redundancy;
                let max_t = pool.mode.max_redundancy();
                let reachable = !locked && t <= max_t && cap.supported;
                div()
                    .id(("relayout", t))
                    .flex()
                    .flex_1()
                    .flex_col()
                    .items_center()
                    .gap(px(1.))
                    .py(px(7.))
                    .rounded(px(7.))
                    .border_1()
                    .when(current, |cell| {
                        cell.bg(rgba((BRASS << 8) | 0x22)).border_color(rgb(BRASS))
                    })
                    .when(!current && !locked, |cell| {
                        cell.cursor_pointer()
                            .bg(rgb(PANEL_RAISED))
                            .border_color(rgb(HAIRLINE))
                            .hover(|style| style.border_color(rgb(BRASS)))
                    })
                    .when(!current && locked, |cell| {
                        cell.cursor_not_allowed()
                            .border_color(rgb(0x2a2621))
                            .border_dashed()
                    })
                    .child(
                        div()
                            .text_size(px(12.))
                            .font_weight(FontWeight::BOLD)
                            .text_color(rgb(if current {
                                BRASS
                            } else if reachable {
                                INK
                            } else {
                                FAINT
                            }))
                            .child(redundancy_name(t)),
                    )
                    .child(
                        div()
                            .text_size(px(10.))
                            .text_color(rgb(if reachable || current { MUTED } else { FAINT }))
                            .child(if is_physical && !current {
                                "read-only".to_string()
                            } else if t > max_t && !locked {
                                "OBR2 only".to_string()
                            } else if !cap.supported {
                                format!("needs {}", t + 1)
                            } else {
                                format_bytes(cap.usable_bytes)
                            }),
                    )
                    .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                        this.dispatch(BenchAction::SetRedundancy(t), cx)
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
                    .child(section_title("ACTION BENCH"))
                    .when(locked, |row| {
                        row.child(
                            div()
                                .flex()
                                .items_center()
                                .gap(px(6.))
                                .text_size(px(10.))
                                .font_weight(FontWeight::BOLD)
                                .text_color(rgb(RED))
                                .child(padlock(RED))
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
                    .text_color(rgb(MUTED))
                    .child(if is_physical {
                        "Hardware redundancy"
                    } else {
                        "Atomic live relayout"
                    })
                    .child(div().text_color(rgb(FAINT)).child(if is_physical {
                        "locked read-only"
                    } else {
                        "single CoW generation"
                    })),
            )
            .child(relayout)
            .when_some(self.notice.clone(), |bench, (ok, message)| {
                bench.child(
                    div()
                        .px(px(10.))
                        .py(px(7.))
                        .rounded(px(6.))
                        .border_1()
                        .border_color(rgba(((if ok { GREEN } else { RED }) << 8) | 0x66))
                        .bg(rgba(((if ok { GREEN } else { RED }) << 8) | 0x14))
                        .text_size(px(11.))
                        .text_color(rgb(if ok { 0xb9f5d2 } else { 0xffc2bb }))
                        .child(message),
                )
            })
    }

    fn render_log(&self, pool: &PoolSnapshot, mono: &SharedString) -> Div {
        div()
            .flex()
            .flex_col()
            .flex_1()
            .flex_shrink_0()
            .min_h(px(120.))
            .gap(px(6.))
            .child(section_title("LIVE ENGINE LOG"))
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
                            LogLevel::Info => MUTED,
                            LogLevel::Ok => GREEN,
                            LogLevel::Warn => AMBER,
                            LogLevel::Error => RED,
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
                                    .text_color(rgb(FAINT))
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
                                    .text_color(rgb(0xcfc8ba))
                                    .child(event.message.clone()),
                            )
                    })),
            )
    }
}

impl Render for HardwareBenchView {
    fn render(&mut self, _window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let (pool_ix, ticks, conn, pools) = self.store.read(cx).snapshots();
        let Fonts { ui, mono } = cx.global::<Fonts>().clone();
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
                linear_color_stop(rgb(BENCH_TOP), 0.),
                linear_color_stop(rgb(BENCH_BOTTOM), 1.),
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
                    if this.selected_bay.take().is_some() {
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
            .bg(rgb(PANEL))
            .border_l_1()
            .border_color(rgb(HAIRLINE))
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
                                    .text_color(rgb(INK))
                                    .child(pool.name.clone()),
                            )
                            .child(mode_badge(pool.mode)),
                    )
                    .child(
                        div()
                            .text_size(px(11.))
                            .text_color(rgb(MUTED))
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
                            .text_color(rgb(health_hex(pool.health.level)))
                            .child(
                                div()
                                    .flex_none()
                                    .mt(px(5.))
                                    .size(px(7.))
                                    .rounded_full()
                                    .bg(rgb(health_hex(pool.health.level))),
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
                    .child(div().flex_none().h(px(1.)).bg(rgb(HAIRLINE)))
                    .child(self.render_selection(pool, pool_ix, &mono, cx))
                    .child(div().flex_none().h(px(1.)).bg(rgb(HAIRLINE)))
                    .child(self.render_bench(pool, cx)),
            )
            .child(div().flex_none().h(px(1.)).bg(rgb(HAIRLINE)))
            .child(self.render_log(pool, &mono));

        div()
            .id("opendrobo-hardware-bench")
            .key_context("HardwareBench")
            .track_focus(&self.focus)
            .flex()
            .size_full()
            .font_family(ui)
            .text_color(rgb(INK))
            .child(bench)
            .child(inspector)
    }
}
