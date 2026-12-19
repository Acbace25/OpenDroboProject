//! PROTOTYPE — Variant A, "Hardware Bench".
//!
//! Tactile chassis on the left, inspector and action bench on the right. The
//! primary affordance is the hardware itself: click a bay to inspect it, work
//! its latch to pull or reinsert the drive. The lights behave like the real
//! front panel.

use std::time::Duration;

use gpui::{
    Animation, AnimationExt as _, AnyElement, App, BoxShadow, ClickEvent, Context, Div, ElementId,
    Entity, FocusHandle, Focusable, FontWeight, MouseButton, SharedString, Stateful, Window, div,
    linear_color_stop, linear_gradient, point, prelude::*, pulsating_between, px, relative, rgb,
    rgba,
};
use opendrobo_prototype_model::model::{
    Action, Bay, BayState, EventLevel, HealthLevel, Led, LedColor, OpenDroboPrototypeState, Pool,
    PoolMode, RebuildKind, format_gb, format_gb_f, redundancy_name,
};

use crate::Fonts;

// Warm, dark workshop palette.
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

pub struct VariantA {
    model: Entity<OpenDroboPrototypeState>,
    focus: FocusHandle,
    /// `(pool index, bay index)` so a selection never leaks across benches.
    selected: Option<(usize, usize)>,
    /// Outcome of the last action: `(succeeded, message)`.
    notice: Option<(bool, String)>,
}

impl VariantA {
    pub fn new(model: Entity<OpenDroboPrototypeState>, cx: &mut Context<Self>) -> Self {
        cx.observe(&model, |_, _, cx| cx.notify()).detach();
        VariantA {
            model,
            focus: cx.focus_handle(),
            selected: None,
            notice: None,
        }
    }

    fn run(&mut self, action: Action, cx: &mut Context<Self>) {
        let result = self.model.update(cx, |state, cx| {
            let result = state.apply(action);
            cx.notify();
            result
        });
        self.notice = Some(match result {
            Ok(message) => (true, message),
            Err(err) => (false, err.to_string()),
        });
        cx.notify();
    }
}

impl Focusable for VariantA {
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

/// A round panel light: black bezel ring, lens, and a glow when lit. A light
/// showing activity pulses smoothly instead of sitting still.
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

/// Small padlock drawn from two boxes, so it needs no icon font.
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
        PoolMode::LegacyReadOnly => (RED, "LEGACY · STRICT READ-ONLY"),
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
        HealthLevel::Working => BLUE,
        HealthLevel::Warning => AMBER,
        HealthLevel::Critical | HealthLevel::Offline => RED,
        HealthLevel::ReadOnly => 0x9aa4ff,
    }
}

/// What the latch on a bay does right now.
fn latch_for(bay: &Bay) -> (&'static str, Action, bool) {
    match bay.state {
        BayState::Empty => (
            "ADD 8TB",
            Action::AddDrive {
                bay: Some(bay.index),
                size_gb: 8000,
            },
            true,
        ),
        BayState::Missing if bay.drive.as_ref().is_some_and(|drive| !drive.dead) => {
            ("INSERT", Action::ReinsertBay(bay.index), true)
        }
        BayState::Missing => (
            "REPLACE",
            Action::ReplaceDrive {
                bay: bay.index,
                size_gb: bay.size_gb(),
            },
            true,
        ),
        _ => ("PULL", Action::PullBay(bay.index), false),
    }
}

/// A bench button. Locked buttons keep their place, lose their colour and
/// carry a padlock; clicking one only produces a guard line in the log.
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
                .when_some(mono, |value, mono| {
                    value.font_family(mono).text_size(px(11.))
                })
                .child(value),
        )
}

fn progress_strip(label: String, percent: u8, color: u32) -> Div {
    div()
        .flex()
        .flex_col()
        .gap(px(4.))
        .child(
            div()
                .flex()
                .justify_between()
                .text_size(px(11.))
                .text_color(rgb(MUTED))
                .child(label)
                .child(format!("{percent}%")),
        )
        .child(
            div()
                .h(px(4.))
                .w_full()
                .rounded_full()
                .bg(rgb(0x0e0d0b))
                .child(
                    div()
                        .h_full()
                        .w(relative(percent as f32 / 100.))
                        .rounded_full()
                        .bg(rgb(color))
                        .shadow(vec![glow(color, 0x77, 6., 0.)]),
                ),
        )
}

impl VariantA {
    // --- left: the bench ----------------------------------------------------

    fn render_tags(&self, state: &OpenDroboPrototypeState, cx: &mut Context<Self>) -> Div {
        div()
            .flex()
            .flex_wrap()
            .gap(px(8.))
            .children(state.pools.iter().enumerate().map(|(ix, pool)| {
                let selected = ix == state.selected;
                let health = pool.health();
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
                            .bg(rgb(health_hex(health.level)))
                            .shadow(vec![glow(health_hex(health.level), 0x66, 6., 0.)]),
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
                                    .child(pool.name),
                            )
                            .child(
                                div()
                                    .text_size(px(10.))
                                    .text_color(rgb(FAINT))
                                    .child(format!(
                                        "{}-bay · {}",
                                        pool.bay_count(),
                                        pool.mode.short()
                                    )),
                            ),
                    )
                    .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                        this.run(Action::SelectPool(ix), cx);
                        this.notice = None;
                    }))
            }))
    }

    fn render_bay(
        &self,
        pool: &Pool,
        bay: &Bay,
        compact: bool,
        blink_on: bool,
        mono: &SharedString,
        cx: &mut Context<Self>,
    ) -> AnyElement {
        let pool_ix = self.model.read(cx).selected;
        let index = bay.index;
        let selected = self.selected == Some((pool_ix, index));
        let locked = pool.mode.is_read_only();
        let present = !matches!(bay.state, BayState::Empty | BayState::Missing);
        let (latch_label, latch_action, latch_inviting) = latch_for(bay);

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
                this.selected = Some((pool_ix, index));
                this.run(latch_action.clone(), cx);
            }));

        let caption = match (&bay.drive, bay.state) {
            (_, BayState::Empty) => "empty bay".to_string(),
            (Some(drive), BayState::Missing) => format!("{} · pulled", format_gb(drive.size_gb)),
            (Some(drive), _) => drive.serial.clone(),
            (None, _) => String::new(),
        };
        let headline = match (&bay.drive, bay.state) {
            (_, BayState::Empty) => "—".to_string(),
            (_, BayState::Missing) => "no drive".to_string(),
            (Some(drive), _) => format_gb(drive.size_gb),
            (None, _) => String::new(),
        };

        // The carrier face: a brushed sled when a drive is seated, a dark
        // mouth when the bay is open.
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
                    .text_color(rgb(0x6c6c76))
                    .child(caption),
            );

        let light = led_light(
            ("bay-led", index),
            pool.bay_led(index),
            blink_on,
            if compact { 11. } else { 15. },
        );

        let body = if compact {
            // Rack sled: light on top, latch underneath.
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
                            // Three ribs: the grip of the sled.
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
                this.selected = Some((pool_ix, index));
                cx.notify();
            }))
            .into_any_element()
    }

    fn render_chassis(
        &self,
        pool: &Pool,
        blink_on: bool,
        mono: &SharedString,
        cx: &mut Context<Self>,
    ) -> Div {
        let (cols, rows) = pool.chassis.kind.bezel_grid();
        let compact = cols >= 4;
        let width = match cols {
            1 => 452.,
            2 => 730.,
            _ => 724.,
        };
        let locked = pool.mode.is_read_only();
        let lit = pool.capacity_leds();

        let grid = div()
            .flex()
            .flex_col()
            .gap(px(if compact { 10. } else { 8. }))
            .children((0..rows).map(|row| {
                div()
                    .flex()
                    .gap(px(if compact { 10. } else { 18. }))
                    .children((0..cols).map(|col| {
                        // Bays fill column by column on tall units, row by row on the rack.
                        let index = if compact {
                            row * cols + col
                        } else {
                            col * rows + row
                        };
                        self.render_bay(pool, &pool.bays[index], compact, blink_on, mono, cx)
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
                            .child(pool.chassis.model),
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
                                    .child(format!("PMU {}", pool.chassis.pmu)),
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

    fn render_legend(&self, pool: &Pool) -> Div {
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
            .child(swatch(Some(AMBER), "rebuilding / warning"))
            .child(swatch(Some(RED), "failed / missing"))
            .child(swatch(None, "empty"))
            .child(swatch(Some(BLUE), "capacity, 10 segments"))
            .child(div().text_color(rgb(FAINT)).child(format!(
                "{} · {}",
                pool.chassis.kind.family(),
                pool.mode.label()
            )))
    }

    // --- right: inspector and action bench ----------------------------------

    fn render_capacity(&self, pool: &Pool) -> Div {
        let layout = pool.layout();
        let raw = layout.raw_gb.max(1) as f32;
        let used = pool.used_gb.min(layout.usable_gb);
        let free = layout.usable_gb - used;
        let part = |gb: u64, color: u32| div().h_full().w(relative(gb as f32 / raw)).bg(rgb(color));
        let row = |color: u32, label: &'static str, gb: u64| {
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
                .child(div().text_color(rgb(INK)).child(format_gb(gb)))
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
                    .child(part(used, BLUE))
                    .child(part(free, 0x1e3a5f))
                    .child(part(layout.parity_gb, 0x7a5cc4))
                    .child(part(layout.unprotected_gb, 0x4a4338)),
            )
            .child(
                div()
                    .grid()
                    .grid_cols(2)
                    .gap_x(px(18.))
                    .gap_y(px(4.))
                    .child(row(BLUE, "Used", used))
                    .child(row(0x7a5cc4, "Parity", layout.parity_gb))
                    .child(row(0x1e3a5f, "Free", free))
                    .child(row(0x4a4338, "Beyond reach", layout.unprotected_gb)),
            )
    }

    fn render_selection(
        &self,
        pool: &Pool,
        pool_ix: usize,
        mono: &SharedString,
        cx: &mut Context<Self>,
    ) -> Div {
        let locked = pool.mode.is_read_only();
        let bay = self
            .selected
            .filter(|(selected_pool, _)| *selected_pool == pool_ix)
            .and_then(|(_, bay)| pool.bays.get(bay));
        let Some(bay) = bay else {
            return div()
                .flex()
                .flex_col()
                .gap(px(6.))
                .child(section_title("NO BAY SELECTED"))
                .child(
                    div()
                        .text_size(px(12.))
                        .text_color(rgb(MUTED))
                        .child("Click a bay on the chassis to inspect its drive. The latch on each bay pulls or reinserts it."),
                );
        };

        let index = bay.index;
        let state_color = match bay.state {
            BayState::Healthy => GREEN,
            BayState::Warning | BayState::Rebuilding { .. } => AMBER,
            BayState::Failed | BayState::Missing => RED,
            BayState::Empty => FAINT,
        };
        let mut rows: Vec<Div> = vec![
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
                        .child(bay.state_label()),
                ),
        ];
        if let Some(drive) = &bay.drive {
            rows.push(property("Drive", drive.product.to_string(), None));
            rows.push(property("Serial", drive.serial.clone(), Some(mono.clone())));
            rows.push(property("Size", format_gb(drive.size_gb), None));
            let members = pool.member_bays();
            if let Some(position) = members.iter().position(|&member| member == index) {
                let share = &pool.layout().per_drive[position];
                rows.push(property(
                    "Holds",
                    format!(
                        "{} data · {} parity",
                        format_gb_f(share.data_gb),
                        format_gb_f(share.parity_gb)
                    ),
                    None,
                ));
                if share.unprotected_gb > 0.5 {
                    rows.push(property(
                        "Beyond reach",
                        format!(
                            "{} at {}",
                            format_gb_f(share.unprotected_gb),
                            redundancy_name(pool.redundancy)
                        ),
                        None,
                    ));
                }
            }
            rows.push(property(
                "Repairs by scrub",
                format!("{} blocks", drive.healed_blocks),
                None,
            ));
        }

        let mut actions: Vec<Stateful<Div>> = Vec::new();
        let mut push =
            |id: &'static str, label: &'static str, accent: u32, action: Action, this: &Self| {
                let _ = this;
                actions.push(
                    bench_button((id, index), label, None, accent, locked).on_click(
                        cx.listener(move |this, _: &ClickEvent, _, cx| {
                            this.run(action.clone(), cx)
                        }),
                    ),
                );
            };
        match bay.state {
            BayState::Empty => {
                for (id, label, size_gb) in [
                    ("add-4", "Add 4 TB", 4000),
                    ("add-8", "Add 8 TB", 8000),
                    ("add-16", "Add 16 TB", 16000),
                ] {
                    push(
                        id,
                        label,
                        BRASS,
                        Action::AddDrive {
                            bay: Some(index),
                            size_gb,
                        },
                        self,
                    );
                }
            }
            BayState::Missing => {
                if bay.drive.as_ref().is_some_and(|drive| !drive.dead) {
                    push(
                        "reinsert",
                        "Reinsert drive",
                        BRASS,
                        Action::ReinsertBay(index),
                        self,
                    );
                }
                push(
                    "replace",
                    "Replace with new",
                    BLUE,
                    Action::ReplaceDrive {
                        bay: index,
                        size_gb: bay.size_gb(),
                    },
                    self,
                );
            }
            BayState::Failed => {
                push("pull", "Pull drive", AMBER, Action::PullBay(index), self);
                push(
                    "replace",
                    "Replace with new",
                    BLUE,
                    Action::ReplaceDrive {
                        bay: index,
                        size_gb: bay.size_gb(),
                    },
                    self,
                );
            }
            BayState::Rebuilding { .. } => {
                push("pull", "Pull drive", AMBER, Action::PullBay(index), self);
            }
            BayState::Healthy | BayState::Warning => {
                push("pull", "Pull drive", AMBER, Action::PullBay(index), self);
                push(
                    "rot",
                    "Bit-rot test here",
                    0xc58bff,
                    Action::InjectBitRot {
                        bay: Some(index),
                        blocks: 3,
                    },
                    self,
                );
                push(
                    "fail",
                    "Simulate failure",
                    RED,
                    Action::FailBay(index),
                    self,
                );
                if bay.state == BayState::Warning {
                    push(
                        "replace",
                        "Replace with new",
                        BLUE,
                        Action::ReplaceDrive {
                            bay: index,
                            size_gb: bay.size_gb(),
                        },
                        self,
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

    fn render_bench(&self, pool: &Pool, cx: &mut Context<Self>) -> Div {
        let locked = pool.mode.is_read_only();
        let max_t = if locked {
            2
        } else {
            pool.mode.max_redundancy()
        };
        let has_empty = pool.bays.iter().any(|bay| bay.state == BayState::Empty);

        let scrub = bench_button(
            "bench-scrub",
            "Scrub & self-heal",
            Some(match pool.scrub {
                Some(scrub) => format!("running · {} found", scrub.found),
                None if locked => "no checksums on legacy".to_string(),
                None => format!("last run {} d ago", pool.days_since_scrub),
            }),
            GREEN,
            locked,
        )
        .on_click(cx.listener(|this, _: &ClickEvent, _, cx| this.run(Action::StartScrub, cx)));

        let rot = bench_button(
            "bench-rot",
            "Bit-rot test",
            Some(if locked {
                "no per-block checksums".to_string()
            } else {
                format!(
                    "{} found · {} healed",
                    pool.counters.rot_detected, pool.counters.rot_healed
                )
            }),
            0xc58bff,
            locked,
        )
        .on_click(cx.listener(|this, _: &ClickEvent, _, cx| {
            this.run(
                Action::InjectBitRot {
                    bay: None,
                    blocks: 3,
                },
                cx,
            )
        }));

        let trim = bench_button(
            "bench-trim",
            "TRIM",
            Some(format!("{} pending", format_gb(pool.pending_trim_gb))),
            BLUE,
            locked,
        )
        .on_click(cx.listener(|this, _: &ClickEvent, _, cx| this.run(Action::Trim, cx)));

        let add = bench_button(
            "bench-add",
            "Add bay",
            Some(if has_empty {
                "8 TB into first empty".to_string()
            } else {
                "every bay is full".to_string()
            }),
            BRASS,
            locked,
        )
        .on_click(cx.listener(|this, _: &ClickEvent, _, cx| {
            this.run(
                Action::AddDrive {
                    bay: None,
                    size_gb: 8000,
                },
                cx,
            )
        }));

        let relayout = div().flex().gap(px(5.)).children((1..=4u8).map(|t| {
            let current = t == pool.redundancy;
            let target = pool.relayout.is_some_and(|relayout| relayout.to == t);
            let layout = pool.layout_at(t);
            let reachable = t <= max_t && layout.supported && pool.used_gb <= layout.usable_gb;
            div()
                .id(("relayout", t as usize))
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
                        .border_color(rgb(if target { BLUE } else { HAIRLINE }))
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
                        } else if reachable && !locked {
                            INK
                        } else {
                            FAINT
                        }))
                        .child(redundancy_name(t)),
                )
                .child(
                    div()
                        .text_size(px(10.))
                        .text_color(rgb(if reachable { MUTED } else { FAINT }))
                        .child(if t > max_t {
                            "n/a".to_string()
                        } else if !layout.supported {
                            format!("needs {} drives", t + 1)
                        } else {
                            format_gb(layout.usable_gb)
                        }),
                )
                .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                    this.run(Action::SetRedundancy(t), cx)
                }))
        }));

        let mut running: Vec<Div> = Vec::new();
        if let Some(scrub) = pool.scrub {
            running.push(progress_strip(
                format!("Scrub: {} found, {} healed", scrub.found, scrub.healed),
                scrub.percent,
                GREEN,
            ));
        }
        if let Some(relayout) = pool.relayout {
            running.push(progress_strip(
                format!(
                    "Relayout {} to {}, staging",
                    redundancy_name(relayout.from),
                    redundancy_name(relayout.to)
                ),
                relayout.percent,
                BRASS,
            ));
        }
        for bay in &pool.bays {
            if let BayState::Rebuilding { percent, kind } = bay.state {
                running.push(progress_strip(
                    format!(
                        "Bay {} {}",
                        bay.index,
                        if kind == RebuildKind::Resync {
                            "rebuilding"
                        } else {
                            "joining the pool"
                        }
                    ),
                    percent,
                    AMBER,
                ));
            }
        }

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
                    .child(trim)
                    .child(add),
            )
            .child(
                div()
                    .flex()
                    .justify_between()
                    .text_size(px(11.))
                    .text_color(rgb(MUTED))
                    .child("Live relayout")
                    .child(
                        div()
                            .text_color(rgb(FAINT))
                            .child("usable space at each level"),
                    ),
            )
            .child(relayout)
            .children(running)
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

    fn render_log(&self, pool: &Pool, mono: &SharedString) -> Div {
        div()
            .flex()
            .flex_col()
            .flex_1()
            .flex_shrink_0()
            .min_h(px(104.))
            .gap(px(6.))
            .child(section_title("LIVE LOG"))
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
                            EventLevel::Info => MUTED,
                            EventLevel::Ok => GREEN,
                            EventLevel::Warn => AMBER,
                            EventLevel::Error | EventLevel::Guard => RED,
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
                                    .w(px(62.))
                                    .font_family(mono.clone())
                                    .text_size(px(10.))
                                    .text_color(rgb(color))
                                    .child(event.tag),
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

impl Render for VariantA {
    fn render(&mut self, _window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let state = self.model.read(cx).clone();
        let Fonts { ui, mono, .. } = cx.global::<Fonts>().clone();
        let pool = state.pool();
        let pool_ix = state.selected;
        let blink_on = state.ticks.is_multiple_of(2);
        let health = pool.health();

        let bench = div()
            .id("bench-surface")
            .flex()
            .flex_col()
            .flex_1()
            .min_w_0()
            .h_full()
            .px(px(26.))
            .pt(px(20.))
            .pb(px(70.))
            .bg(linear_gradient(
                180.,
                linear_color_stop(rgb(BENCH_TOP), 0.),
                linear_color_stop(rgb(BENCH_BOTTOM), 1.),
            ))
            .child(self.render_tags(&state, cx))
            .child(
                div()
                    .flex()
                    .flex_1()
                    .min_h_0()
                    .items_center()
                    .justify_center()
                    .child(self.render_chassis(pool, blink_on, &mono, cx)),
            )
            .child(self.render_legend(pool))
            // Clicking the bench itself puts the bay down.
            .on_mouse_down(
                MouseButton::Left,
                cx.listener(|this, _, _, cx| {
                    if this.selected.take().is_some() {
                        cx.notify();
                    }
                }),
            );

        let inspector = div()
            .flex()
            .flex_none()
            .flex_col()
            .w(px(400.))
            .h_full()
            .gap(px(14.))
            .px(px(20.))
            .pt(px(20.))
            .pb(px(70.))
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
                                    .child(pool.name),
                            )
                            .child(mode_badge(pool.mode)),
                    )
                    .child(
                        div()
                            .text_size(px(11.))
                            .text_color(rgb(MUTED))
                            .child(format!(
                                "{} · {} · {} (t={}) · {}",
                                pool.chassis.model,
                                pool.filesystem,
                                redundancy_name(pool.redundancy),
                                pool.redundancy,
                                pool.mode.backend_label()
                            )),
                    )
                    .child(
                        div()
                            .flex()
                            .items_start()
                            .gap(px(7.))
                            .text_size(px(12.))
                            .text_color(rgb(health_hex(health.level)))
                            .child(
                                div()
                                    .flex_none()
                                    .mt(px(5.))
                                    .size(px(7.))
                                    .rounded_full()
                                    .bg(rgb(health_hex(health.level))),
                            )
                            .child(div().flex_1().min_w_0().child(health.headline)),
                    ),
            )
            // Everything above the log scrolls as one block when the window
            // is short, so the log never gets squeezed out.
            .child(
                div()
                    .id("inspector-scroll")
                    .flex()
                    .flex_col()
                    .min_h_0()
                    .gap(px(14.))
                    .overflow_y_scroll()
                    .child(self.render_capacity(pool))
                    .child(div().flex_none().h(px(1.)).bg(rgb(HAIRLINE)))
                    .child(self.render_selection(pool, pool_ix, &mono, cx))
                    .child(div().flex_none().h(px(1.)).bg(rgb(HAIRLINE)))
                    .child(self.render_bench(pool, cx)),
            )
            .child(div().flex_none().h(px(1.)).bg(rgb(HAIRLINE)))
            .child(self.render_log(pool, &mono));

        div()
            .id("variant-a")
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
