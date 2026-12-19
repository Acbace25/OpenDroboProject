//! PROTOTYPE — Variant C, "Storage Flow".
//!
//! A calm, light, single-column studio. One question per screen, picked from a
//! slim mode rail: how is the pool (Overview), what could it survive (Capacity
//! & What-If), what is on a dead chassis' disks (Recovery Browser), and what
//! happens if things break (Lab). The primary affordance is one sentence and
//! one button.

use std::collections::BTreeSet;

use gpui::{
    AnyElement, App, BoxShadow, ClickEvent, Context, Div, Entity, FocusHandle, Focusable,
    FontWeight, SharedString, Stateful, Window, div, point, prelude::*, px, relative, rgb, rgba,
};
use opendrobo_prototype_model::model::{
    Action, BayState, EventLevel, HealthLevel, NextStep, OpenDroboPrototypeState, Pool, PoolMode,
    RebuildKind, Verdict, format_bytes, format_gb, mock_sha256, redundancy_long_name,
    redundancy_name,
};

use crate::Fonts;

// Paper-and-ink palette.
const PAPER: u32 = 0xf5f1ea;
const SURFACE: u32 = 0xfffdf8;
const WELL: u32 = 0xebe5da;
const INK: u32 = 0x1c1a17;
const BODY: u32 = 0x4a463f;
const MUTED: u32 = 0x857f74;
const HAIR: u32 = 0xddd5c7;
const GOOD: u32 = 0x2e7d52;
const WARN: u32 = 0xb8770f;
const BAD: u32 = 0xb5392c;
const LOCK: u32 = 0x3d4a8f;
const USED: u32 = 0x2f6fd0;
const FREE: u32 = 0xa9c5ee;
const PARITY: u32 = 0x8a6fd1;
const BEYOND: u32 = 0xcfc5b3;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum FlowMode {
    Overview,
    Capacity,
    Recovery,
    Lab,
}

impl FlowMode {
    const ALL: [FlowMode; 4] = [
        FlowMode::Overview,
        FlowMode::Capacity,
        FlowMode::Recovery,
        FlowMode::Lab,
    ];

    fn label(self) -> &'static str {
        match self {
            FlowMode::Overview => "Overview",
            FlowMode::Capacity => "Capacity & What-If",
            FlowMode::Recovery => "Recovery Browser",
            FlowMode::Lab => "Lab",
        }
    }
}

pub struct VariantC {
    model: Entity<OpenDroboPrototypeState>,
    focus: FocusHandle,
    mode: FlowMode,
    /// Redundancy being previewed on the capacity screen: `(pool, t)`.
    preview: Option<(usize, u8)>,
    /// Folders folded shut in the recovery tree.
    collapsed: BTreeSet<String>,
    /// Outcome of the last action: `(succeeded, message)`.
    note: Option<(bool, String)>,
}

impl VariantC {
    pub fn new(model: Entity<OpenDroboPrototypeState>, cx: &mut Context<Self>) -> Self {
        cx.observe(&model, |_, _, cx| cx.notify()).detach();
        VariantC {
            model,
            focus: cx.focus_handle(),
            mode: FlowMode::Overview,
            preview: None,
            collapsed: [
                "/Photos/2021-Family",
                "/Projects/client-archive",
                "/TimeMachine",
                "/Video",
            ]
            .into_iter()
            .map(String::from)
            .collect(),
            note: None,
        }
    }

    fn run(&mut self, action: Action, cx: &mut Context<Self>) {
        let result = self.model.update(cx, |state, cx| {
            let result = state.apply(action);
            cx.notify();
            result
        });
        self.note = Some(match result {
            Ok(message) => (true, message),
            Err(err) => (false, err.to_string()),
        });
        cx.notify();
    }
}

impl Focusable for VariantC {
    fn focus_handle(&self, _: &App) -> FocusHandle {
        self.focus.clone()
    }
}

fn level_hex(level: HealthLevel) -> u32 {
    match level {
        HealthLevel::Good => GOOD,
        HealthLevel::Working => USED,
        HealthLevel::Warning => WARN,
        HealthLevel::Critical | HealthLevel::Offline => BAD,
        HealthLevel::ReadOnly => LOCK,
    }
}

fn bay_hex(state: BayState) -> u32 {
    match state {
        BayState::Healthy => GOOD,
        BayState::Warning | BayState::Rebuilding { .. } => WARN,
        BayState::Failed | BayState::Missing => BAD,
        BayState::Empty => HAIR,
    }
}

fn plural(count: usize, one: &str, many: &str) -> String {
    format!("{count} {}", if count == 1 { one } else { many })
}

fn eyebrow(text: String) -> Div {
    div()
        .text_size(px(11.))
        .font_weight(FontWeight::BOLD)
        .text_color(rgb(MUTED))
        .child(text)
}

/// Small padlock drawn from two boxes.
fn padlock(color: u32) -> Div {
    div()
        .flex()
        .flex_none()
        .flex_col()
        .items_center()
        .child(
            div()
                .w(px(9.))
                .h(px(6.))
                .border_2()
                .border_b_0()
                .border_color(rgb(color))
                .rounded_t(px(5.)),
        )
        .child(div().w(px(14.)).h(px(10.)).rounded(px(2.)).bg(rgb(color)))
}

fn soft_shadow() -> Vec<BoxShadow> {
    vec![BoxShadow {
        color: rgba(0x3a2f1a1f).into(),
        offset: point(px(0.), px(6.)),
        blur_radius: px(18.),
        spread_radius: px(-6.),
    }]
}

/// Filled, ink-coloured button: the one primary action on a screen. A locked
/// button turns into a dashed outline with a padlock.
fn primary_button(id: impl Into<gpui::ElementId>, label: String, locked: bool) -> Stateful<Div> {
    div()
        .id(id)
        .flex()
        .flex_none()
        .items_center()
        .gap(px(10.))
        .px(px(22.))
        .py(px(13.))
        .rounded(px(12.))
        .text_size(px(15.))
        .font_weight(FontWeight::SEMIBOLD)
        .when(!locked, |button| {
            button
                .cursor_pointer()
                .bg(rgb(INK))
                .text_color(rgb(PAPER))
                .shadow(soft_shadow())
                .hover(|style| style.bg(rgb(0x38332c)))
                .active(|style| style.bg(rgb(0x000000)))
        })
        .when(locked, |button| {
            button
                .cursor_not_allowed()
                .border_1()
                .border_dashed()
                .border_color(rgb(LOCK))
                .text_color(rgb(LOCK))
                .child(padlock(LOCK))
        })
        .child(label)
}

/// Outlined secondary button.
fn quiet_button(id: impl Into<gpui::ElementId>, label: String, locked: bool) -> Stateful<Div> {
    div()
        .id(id)
        .flex()
        .flex_none()
        .items_center()
        .gap(px(8.))
        .px(px(14.))
        .py(px(8.))
        .rounded(px(9.))
        .border_1()
        .text_size(px(13.))
        .font_weight(FontWeight::MEDIUM)
        .when(!locked, |button| {
            button
                .cursor_pointer()
                .bg(rgb(SURFACE))
                .border_color(rgb(HAIR))
                .text_color(rgb(INK))
                .hover(|style| style.border_color(rgb(INK)))
                .active(|style| style.bg(rgb(WELL)))
        })
        .when(locked, |button| {
            button
                .cursor_not_allowed()
                .border_dashed()
                .border_color(rgb(HAIR))
                .text_color(rgb(MUTED))
                .child(padlock(MUTED))
        })
        .child(label)
}

fn capacity_bar(parts: Vec<(u64, u32)>, height: f32) -> Div {
    let total = parts.iter().map(|(gb, _)| *gb).sum::<u64>().max(1) as f32;
    div()
        .flex()
        .w_full()
        .h(px(height))
        .rounded_full()
        .overflow_hidden()
        .bg(rgb(WELL))
        .children(
            parts
                .into_iter()
                .filter(|(gb, _)| *gb > 0)
                .map(move |(gb, color)| {
                    div().h_full().w(relative(gb as f32 / total)).bg(rgb(color))
                }),
        )
}

fn read_only_banner(detail: &'static str) -> Div {
    div()
        .flex()
        .items_center()
        .gap(px(14.))
        .px(px(18.))
        .py(px(14.))
        .rounded(px(14.))
        .bg(rgb(0xe9ebf7))
        .border_1()
        .border_color(rgb(LOCK))
        .child(padlock(LOCK))
        .child(
            div()
                .flex()
                .flex_col()
                .gap(px(2.))
                .child(
                    div()
                        .text_size(px(12.))
                        .font_weight(FontWeight::BOLD)
                        .text_color(rgb(LOCK))
                        .child("STRICT READ-ONLY"),
                )
                .child(
                    div()
                        .text_size(px(13.))
                        .text_color(rgb(0x2c3566))
                        .child(detail),
                ),
        )
}

impl VariantC {
    fn render_rail(
        &self,
        state: &OpenDroboPrototypeState,
        serif: &SharedString,
        cx: &mut Context<Self>,
    ) -> Div {
        let modes = div()
            .flex()
            .flex_none()
            .gap(px(2.))
            .p(px(3.))
            .rounded_full()
            .bg(rgb(WELL))
            .children(FlowMode::ALL.into_iter().enumerate().map(|(ix, mode)| {
                let active = mode == self.mode;
                div()
                    .id(("flow-mode", ix))
                    .px(px(16.))
                    .py(px(6.))
                    .rounded_full()
                    .text_size(px(13.))
                    .cursor_pointer()
                    .when(active, |segment| {
                        segment
                            .bg(rgb(SURFACE))
                            .text_color(rgb(INK))
                            .font_weight(FontWeight::SEMIBOLD)
                            .shadow(soft_shadow())
                    })
                    .when(!active, |segment| {
                        segment
                            .text_color(rgb(MUTED))
                            .hover(|style| style.bg(rgba(0xfffdf899)))
                    })
                    .child(mode.label())
                    .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                        this.mode = mode;
                        this.note = None;
                        cx.notify();
                    }))
            }));

        let pools = div()
            .flex()
            .flex_1()
            .flex_basis(px(0.))
            .justify_end()
            .gap(px(16.))
            .children(state.pools.iter().enumerate().map(|(ix, pool)| {
                let active = ix == state.selected;
                div()
                    .id(("flow-pool", ix))
                    .flex()
                    .items_center()
                    .gap(px(6.))
                    .py(px(4.))
                    .border_b_2()
                    .text_size(px(13.))
                    .cursor_pointer()
                    .when(active, |link| {
                        link.border_color(rgb(INK))
                            .text_color(rgb(INK))
                            .font_weight(FontWeight::SEMIBOLD)
                    })
                    .when(!active, |link| {
                        link.border_color(rgba(0x00000000))
                            .text_color(rgb(MUTED))
                            .hover(|style| style.border_color(rgb(HAIR)))
                    })
                    .child(
                        div()
                            .size(px(6.))
                            .rounded_full()
                            .bg(rgb(level_hex(pool.health().level))),
                    )
                    .child(pool.name)
                    .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                        this.run(Action::SelectPool(ix), cx);
                        this.note = None;
                    }))
            }));

        div()
            .flex()
            .flex_none()
            .items_center()
            .h(px(60.))
            .px(px(28.))
            .border_b_1()
            .border_color(rgb(HAIR))
            .child(
                div()
                    .flex()
                    .flex_1()
                    .flex_basis(px(0.))
                    .items_baseline()
                    .gap(px(8.))
                    .child(
                        div()
                            .font_family(serif.clone())
                            .text_size(px(19.))
                            .font_weight(FontWeight::BOLD)
                            .text_color(rgb(INK))
                            .child("OpenDrobo"),
                    )
                    .child(
                        div()
                            .text_size(px(11.))
                            .text_color(rgb(MUTED))
                            .child("mock data"),
                    ),
            )
            .child(modes)
            .child(pools)
    }

    // --- Overview -----------------------------------------------------------

    fn render_overview(&self, pool: &Pool, serif: &SharedString, cx: &mut Context<Self>) -> Div {
        let health = pool.health();
        let color = level_hex(health.level);
        let locked = pool.mode.is_read_only();

        // Twelve chips share the row on a rack unit, so they drop the detail.
        let compact = pool.bay_count() > 8;
        let drives = div()
            .flex()
            .gap(px(8.))
            .children(pool.bays.iter().map(|bay| {
                let present = !matches!(bay.state, BayState::Empty | BayState::Missing);
                div()
                    .flex()
                    .flex_1()
                    .flex_col()
                    .min_w_0()
                    .gap(px(2.))
                    .px(px(10.))
                    .pt(px(9.))
                    .pb(px(8.))
                    .rounded(px(10.))
                    .border_1()
                    .border_color(rgb(HAIR))
                    .when(present, |chip| chip.bg(rgb(SURFACE)))
                    .when(!present, |chip| chip.border_dashed())
                    .child(
                        div()
                            .truncate()
                            .text_size(px(14.))
                            .font_weight(FontWeight::SEMIBOLD)
                            .text_color(rgb(if present { INK } else { MUTED }))
                            .child(match bay.state {
                                BayState::Empty => "empty".to_string(),
                                BayState::Missing => "out".to_string(),
                                _ if compact => format!("{:.0} TB", bay.size_gb() as f64 / 1000.0),
                                _ => format_gb(bay.size_gb()),
                            }),
                    )
                    .child(
                        div()
                            .truncate()
                            .text_size(px(11.))
                            .text_color(rgb(MUTED))
                            .child(if compact {
                                format!("bay {}", bay.index)
                            } else {
                                format!("bay {} · {}", bay.index, bay.state_label().to_lowercase())
                            }),
                    )
                    .child(
                        div()
                            .mt(px(4.))
                            .h(px(3.))
                            .rounded_full()
                            .bg(rgb(bay_hex(bay.state))),
                    )
            }));

        let action: AnyElement =
            match health.next.clone() {
                NextStep::Run(action) => {
                    primary_button("overview-next", health.next_label.clone(), false)
                        .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                            this.run(action.clone(), cx)
                        }))
                        .into_any_element()
                }
                NextStep::OpenRecoveryBrowser => {
                    primary_button("overview-next", health.next_label.clone(), false)
                        .on_click(cx.listener(|this, _: &ClickEvent, _, cx| {
                            this.mode = FlowMode::Recovery;
                            cx.notify();
                        }))
                        .into_any_element()
                }
                NextStep::Nothing => div()
                    .flex()
                    .flex_none()
                    .items_center()
                    .gap(px(9.))
                    .px(px(18.))
                    .py(px(12.))
                    .rounded(px(12.))
                    .bg(rgb(WELL))
                    .text_size(px(15.))
                    .text_color(rgb(BODY))
                    .child(div().size(px(8.)).rounded_full().bg(rgb(color)))
                    .child(health.next_label.clone())
                    .into_any_element(),
            };

        let stat = |value: String, label: String| {
            div()
                .flex()
                .flex_1()
                .flex_col()
                .gap(px(4.))
                .child(
                    div()
                        .font_family(serif.clone())
                        .text_size(px(30.))
                        .line_height(relative(1.1))
                        .text_color(rgb(INK))
                        .child(value),
                )
                .child(div().text_size(px(13.)).text_color(rgb(MUTED)).child(label))
        };
        let third = if locked {
            stat(
                pool.filesystem.to_string(),
                "filesystem found on the pack".to_string(),
            )
        } else if pool.scrub.is_some() {
            stat(
                "now".to_string(),
                "a scrub is reading every block".to_string(),
            )
        } else {
            stat(
                plural(pool.days_since_scrub as usize, "day", "days"),
                "since the last scrub".to_string(),
            )
        };

        div()
            .flex()
            .flex_col()
            .child(
                div()
                    .flex()
                    .items_center()
                    .gap(px(9.))
                    .child(div().size(px(9.)).rounded_full().bg(rgb(color)))
                    .child(eyebrow(format!(
                        "{} · {} · {}",
                        pool.name.to_uppercase(),
                        pool.chassis.model.to_uppercase(),
                        pool.mode.label().to_uppercase()
                    )))
                    .when(locked, |row| row.child(padlock(LOCK))),
            )
            .child(
                div()
                    .mt(px(18.))
                    .font_family(serif.clone())
                    .text_size(px(48.))
                    .line_height(relative(1.08))
                    .text_color(rgb(INK))
                    .child(health.headline.clone()),
            )
            .child(
                div()
                    .mt(px(16.))
                    .text_size(px(18.))
                    .line_height(relative(1.45))
                    .text_color(rgb(BODY))
                    .child(health.detail.clone()),
            )
            .child(div().mt(px(34.)).child(drives))
            .child(
                div()
                    .mt(px(28.))
                    .flex()
                    .items_center()
                    .gap(px(24.))
                    .p(px(24.))
                    .rounded(px(18.))
                    .bg(rgb(SURFACE))
                    .border_1()
                    .border_color(rgb(HAIR))
                    .shadow(soft_shadow())
                    .child(
                        div()
                            .flex()
                            .flex_1()
                            .flex_col()
                            .min_w_0()
                            .gap(px(5.))
                            .child(eyebrow("NEXT STEP".to_string()))
                            .child(
                                div()
                                    .text_size(px(15.))
                                    .line_height(relative(1.4))
                                    .text_color(rgb(BODY))
                                    .child(health.next_reason.clone()),
                            ),
                    )
                    .child(action),
            )
            .child(
                div()
                    .mt(px(34.))
                    .flex()
                    .gap(px(28.))
                    .child(
                        div()
                            .flex()
                            .flex_1()
                            .flex_col()
                            .gap(px(4.))
                            .child(
                                div()
                                    .font_family(serif.clone())
                                    .text_size(px(30.))
                                    .line_height(relative(1.1))
                                    .text_color(rgb(INK))
                                    .child(format_gb(pool.used_gb)),
                            )
                            .child(
                                div()
                                    .text_size(px(13.))
                                    .text_color(rgb(MUTED))
                                    .child(format!(
                                        "used of {} usable",
                                        format_gb(pool.usable_gb())
                                    )),
                            )
                            .child(div().mt(px(6.)).child(capacity_bar(
                                vec![(pool.used_gb, USED), (pool.free_gb(), FREE)],
                                6.,
                            ))),
                    )
                    .child(div().w(px(1.)).bg(rgb(HAIR)))
                    .child(stat(
                        redundancy_name(pool.redundancy).to_string(),
                        format!(
                            "{}: any {} can fail",
                            redundancy_long_name(pool.redundancy),
                            plural(pool.redundancy as usize, "drive", "drives")
                        ),
                    ))
                    .child(div().w(px(1.)).bg(rgb(HAIR)))
                    .child(third),
            )
    }

    // --- Capacity & What-If -------------------------------------------------

    fn render_capacity(
        &self,
        pool: &Pool,
        pool_ix: usize,
        serif: &SharedString,
        cx: &mut Context<Self>,
    ) -> Div {
        let outcome = pool.survivability();
        let down = outcome.failed_bays.len();
        let t = pool.redundancy;
        let locked = pool.mode.is_read_only();
        let name = pool.name;

        let (verdict_color, headline) = match outcome.verdict {
            Verdict::FullyProtected => (
                GOOD,
                format!(
                    "{name} is built to lose any {}. Click drives to fail them.",
                    plural(t as usize, "drive", "drives")
                ),
            ),
            Verdict::Degraded => (
                WARN,
                format!(
                    "With {} down, {name} keeps running. It can lose {} more.",
                    plural(down, "drive", "drives"),
                    outcome.headroom
                ),
            ),
            Verdict::NoHeadroom => (
                BAD,
                format!(
                    "With {} down, {name} keeps running, with nothing left in reserve.",
                    plural(down, "drive", "drives")
                ),
            ),
            Verdict::DataLoss => (
                BAD,
                format!(
                    "With {} down, data is lost. {} covers {}.",
                    plural(down, "drive", "drives"),
                    redundancy_name(t),
                    t
                ),
            ),
        };
        let aftermath = if down == 0 {
            format!(
                "{} across {}, {} stored.",
                redundancy_long_name(t),
                plural(pool.member_bays().len(), "drive", "drives"),
                format_gb(pool.used_gb)
            )
        } else if !outcome.survives {
            "Stripes need more columns than are left. Nothing can rebuild them.".to_string()
        } else if outcome.can_self_heal {
            format!(
                "The survivors could rebuild full {} on their own: {} usable for {} of data.",
                redundancy_name(t),
                format_gb(outcome.usable_after_gb),
                format_gb(pool.used_gb)
            )
        } else {
            format!(
                "The survivors cannot restore full {} alone ({} usable for {} of data). A replacement drive is needed.",
                redundancy_name(t),
                format_gb(outcome.usable_after_gb),
                format_gb(pool.used_gb)
            )
        };

        // Drive tiles: the thing you click. Up to six share a row.
        let per_row = match pool.bay_count() {
            0..=6 => pool.bay_count().max(1),
            8 => 4,
            _ => 6,
        };
        let tile_width = ((880. - (per_row as f32 - 1.) * 12.) / per_row as f32).floor();
        let tiles = div()
            .flex()
            .flex_wrap()
            .gap(px(12.))
            .children(pool.bays.iter().map(|bay| {
                let index = bay.index;
                let simulated = pool.what_if.contains(&index);
                let really_out = bay.is_member() && !bay.is_online();
                let empty = !bay.is_member();
                let caption = if simulated {
                    "failed (what-if)".to_string()
                } else if really_out {
                    format!("{} (real)", bay.state_label().to_lowercase())
                } else if empty {
                    "empty bay".to_string()
                } else {
                    "click to fail".to_string()
                };
                div()
                    .id(("what-if-tile", index))
                    .flex()
                    .flex_col()
                    .justify_between()
                    .w(px(tile_width))
                    .h(px(116.))
                    .p(px(14.))
                    .rounded(px(14.))
                    .border_1()
                    .when(simulated, |tile| {
                        tile.cursor_pointer()
                            .bg(rgb(0xfbe9e5))
                            .border_color(rgb(BAD))
                    })
                    .when(really_out, |tile| {
                        tile.bg(rgb(WELL)).border_color(rgb(BAD)).border_dashed()
                    })
                    .when(empty, |tile| tile.border_color(rgb(HAIR)).border_dashed())
                    .when(!simulated && !really_out && !empty, |tile| {
                        tile.cursor_pointer()
                            .bg(rgb(SURFACE))
                            .border_color(rgb(HAIR))
                            .shadow(soft_shadow())
                            .hover(|style| style.border_color(rgb(INK)))
                    })
                    .child(
                        div()
                            .flex()
                            .items_center()
                            .justify_between()
                            .text_size(px(11.))
                            .text_color(rgb(MUTED))
                            .child(format!("Bay {index}"))
                            .child(div().size(px(8.)).rounded_full().bg(rgb(if simulated {
                                BAD
                            } else {
                                bay_hex(bay.state)
                            }))),
                    )
                    .child(
                        div()
                            .font_family(serif.clone())
                            .text_size(px(25.))
                            .whitespace_nowrap()
                            .text_color(rgb(if simulated || really_out {
                                BAD
                            } else if empty {
                                MUTED
                            } else {
                                INK
                            }))
                            .when(simulated, |size| size.line_through())
                            .child(if empty {
                                "—".to_string()
                            } else {
                                format_gb(bay.size_gb())
                            }),
                    )
                    .child(
                        div()
                            .text_size(px(11.))
                            .text_color(rgb(if simulated || really_out { BAD } else { MUTED }))
                            .child(caption),
                    )
                    .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                        if !empty && !really_out {
                            this.run(Action::ToggleWhatIf(index), cx);
                        }
                    }))
            }));

        // Headroom: one pip per failure the layout absorbs.
        let spent = down.min(t as usize);
        let over = down.saturating_sub(t as usize);
        let pips = div()
            .flex()
            .items_center()
            .gap(px(8.))
            .children((0..t as usize).map(|ix| {
                let used = ix < spent;
                div()
                    .size(px(22.))
                    .rounded_full()
                    .border_2()
                    .border_color(rgb(if used { BAD } else { GOOD }))
                    .when(used, |pip| pip.bg(rgb(BAD)))
                    .when(!used, |pip| pip.bg(rgb(0xdff0e6)))
            }))
            .children((0..over).map(|_| {
                div()
                    .flex()
                    .items_center()
                    .justify_center()
                    .size(px(22.))
                    .rounded_full()
                    .border_2()
                    .border_dashed()
                    .border_color(rgb(BAD))
                    .text_size(px(12.))
                    .font_weight(FontWeight::BOLD)
                    .text_color(rgb(BAD))
                    .child("×")
            }));

        // Redundancy explorer: a preview, applied only by the button.
        let preview_t = self
            .preview
            .filter(|(pool, _)| *pool == pool_ix)
            .map_or(t, |(_, t)| t);
        let preview = pool.layout_at(preview_t);
        let max_t = if locked {
            2
        } else {
            pool.mode.max_redundancy()
        };
        let cards = div().flex().gap(px(12.)).children((1..=4u8).map(|level| {
            let layout = pool.layout_at(level);
            let current = level == t;
            let selected = level == preview_t;
            let note = if level > max_t {
                format!("not in {}", pool.mode.short())
            } else if !layout.supported {
                format!("needs {} drives", level + 1)
            } else if pool.used_gb > layout.usable_gb {
                "stored data won't fit".to_string()
            } else if current {
                "current".to_string()
            } else {
                format!("survives {level}")
            };
            div()
                .id(("flow-level", level as usize))
                .flex()
                .flex_1()
                .flex_col()
                .gap(px(6.))
                .p(px(14.))
                .rounded(px(14.))
                .border_1()
                .cursor_pointer()
                .when(selected, |card| {
                    card.bg(rgb(SURFACE))
                        .border_color(rgb(INK))
                        .shadow(soft_shadow())
                })
                .when(!selected, |card| {
                    card.border_color(rgb(HAIR))
                        .hover(|style| style.bg(rgb(SURFACE)))
                })
                .child(
                    div()
                        .flex()
                        .items_baseline()
                        .justify_between()
                        .child(
                            div()
                                .font_family(serif.clone())
                                .text_size(px(22.))
                                .text_color(rgb(INK))
                                .child(redundancy_name(level)),
                        )
                        .child(
                            div()
                                .text_size(px(11.))
                                .text_color(rgb(if current { GOOD } else { MUTED }))
                                .child(note),
                        ),
                )
                .child(capacity_bar(
                    vec![
                        (layout.usable_gb, USED),
                        (layout.parity_gb, PARITY),
                        (layout.unprotected_gb, BEYOND),
                    ],
                    6.,
                ))
                .child(
                    div()
                        .text_size(px(13.))
                        .text_color(rgb(BODY))
                        .child(format!("{} usable", format_gb(layout.usable_gb))),
                )
                .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                    this.preview = Some((pool_ix, level));
                    cx.notify();
                }))
        }));

        let fits = preview.supported && pool.used_gb <= preview.usable_gb && preview_t <= max_t;
        let relayout: AnyElement = if locked {
            primary_button(
                "flow-relayout",
                "Relayout is locked on a read-only pack".to_string(),
                true,
            )
            .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                this.run(Action::SetRedundancy(preview_t), cx)
            }))
            .into_any_element()
        } else if preview_t == t {
            div()
                .text_size(px(13.))
                .text_color(rgb(MUTED))
                .child("Pick another level to preview a relayout.")
                .into_any_element()
        } else {
            primary_button(
                "flow-relayout",
                format!(
                    "Relayout {} to {}",
                    redundancy_name(t),
                    redundancy_name(preview_t)
                ),
                false,
            )
            .when(!fits, |button| button.opacity(0.45))
            .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                this.run(Action::SetRedundancy(preview_t), cx)
            }))
            .into_any_element()
        };
        let legend = |color: u32, label: String| {
            div()
                .flex()
                .items_center()
                .gap(px(7.))
                .text_size(px(13.))
                .text_color(rgb(BODY))
                .child(div().size(px(9.)).rounded(px(3.)).bg(rgb(color)))
                .child(label)
        };

        div()
            .flex()
            .flex_col()
            .child(eyebrow(format!(
                "CAPACITY & WHAT-IF · {}",
                name.to_uppercase()
            )))
            .child(
                div()
                    .mt(px(14.))
                    .font_family(serif.clone())
                    .text_size(px(34.))
                    .line_height(relative(1.15))
                    .text_color(rgb(INK))
                    .child(headline),
            )
            .child(
                div()
                    .mt(px(10.))
                    .text_size(px(16.))
                    .line_height(relative(1.45))
                    .text_color(rgb(BODY))
                    .child(aftermath),
            )
            .child(div().mt(px(26.)).child(tiles))
            .child(
                div()
                    .mt(px(22.))
                    .flex()
                    .items_center()
                    .gap(px(16.))
                    .child(
                        div()
                            .text_size(px(13.))
                            .text_color(rgb(MUTED))
                            .child("Redundancy headroom"),
                    )
                    .child(pips)
                    .child(
                        div()
                            .text_size(px(14.))
                            .font_weight(FontWeight::SEMIBOLD)
                            .text_color(rgb(verdict_color))
                            .child(if outcome.survives {
                                format!("{} of {} left", outcome.headroom, t)
                            } else {
                                format!("{} too many", plural(over, "failure", "failures"))
                            }),
                    )
                    .child(div().flex_1())
                    .when(!pool.what_if.is_empty(), |row| {
                        row.child(
                            quiet_button("flow-clear", "Clear simulation".to_string(), false)
                                .on_click(cx.listener(|this, _: &ClickEvent, _, cx| {
                                    this.run(Action::ClearWhatIf, cx)
                                })),
                        )
                    }),
            )
            .child(div().mt(px(34.)).h(px(1.)).bg(rgb(HAIR)))
            .child(
                div()
                    .mt(px(28.))
                    .font_family(serif.clone())
                    .text_size(px(22.))
                    .text_color(rgb(INK))
                    .child("The same drives at another redundancy"),
            )
            .child(div().mt(px(14.)).child(cards))
            .child(
                div()
                    .mt(px(18.))
                    .flex()
                    .flex_col()
                    .gap(px(10.))
                    .child(capacity_bar(
                        vec![
                            (pool.used_gb.min(preview.usable_gb), USED),
                            (preview.usable_gb.saturating_sub(pool.used_gb), FREE),
                            (preview.parity_gb, PARITY),
                            (preview.unprotected_gb, BEYOND),
                        ],
                        14.,
                    ))
                    .child(
                        div()
                            .flex()
                            .flex_wrap()
                            .gap_x(px(20.))
                            .gap_y(px(4.))
                            .child(legend(USED, format!("{} stored", format_gb(pool.used_gb))))
                            .child(legend(
                                FREE,
                                format!(
                                    "{} free",
                                    format_gb(preview.usable_gb.saturating_sub(pool.used_gb))
                                ),
                            ))
                            .child(legend(
                                PARITY,
                                format!("{} parity", format_gb(preview.parity_gb)),
                            ))
                            .child(legend(
                                BEYOND,
                                format!(
                                    "{} beyond reach of {}",
                                    format_gb(preview.unprotected_gb),
                                    redundancy_name(preview_t)
                                ),
                            )),
                    ),
            )
            .child(div().mt(px(20.)).flex().child(relayout))
    }

    // --- Recovery Browser ---------------------------------------------------

    fn render_recovery(
        &self,
        state: &OpenDroboPrototypeState,
        pool: &Pool,
        serif: &SharedString,
        mono: &SharedString,
        cx: &mut Context<Self>,
    ) -> Div {
        let Some(volume) = &pool.recovery else {
            let legacy = state
                .pools
                .iter()
                .position(|pool| pool.mode == PoolMode::LegacyReadOnly);
            return div()
                .flex()
                .flex_col()
                .items_start()
                .child(eyebrow(format!("RECOVERY BROWSER · {}", pool.name.to_uppercase())))
                .child(
                    div()
                        .mt(px(14.))
                        .font_family(serif.clone())
                        .text_size(px(34.))
                        .text_color(rgb(INK))
                        .child("Nothing to recover here."),
                )
                .child(div().mt(px(10.)).text_size(px(16.)).line_height(relative(1.45)).text_color(rgb(BODY)).child(format!(
                    "{} is a live {}. The recovery browser opens the disks of a dead chassis, strictly read-only, and lets you copy files off them.",
                    pool.name,
                    pool.mode.label()
                )))
                .when_some(legacy, |empty, legacy| {
                    let name = state.pools[legacy].name;
                    empty.child(
                        div().mt(px(24.)).child(
                            primary_button("flow-open-legacy", format!("Open {name}"), false).on_click(
                                cx.listener(move |this, _: &ClickEvent, _, cx| {
                                    this.run(Action::SelectPool(legacy), cx);
                                    this.note = None;
                                }),
                            ),
                        ),
                    )
                });
        };

        let present = pool.bays.iter().filter(|bay| bay.is_online()).count();
        let rows = volume.rows(&self.collapsed);
        let tree = div()
            .flex()
            .flex_col()
            .rounded(px(14.))
            .bg(rgb(SURFACE))
            .border_1()
            .border_color(rgb(HAIR))
            .overflow_hidden()
            .child(
                div()
                    .flex()
                    .items_center()
                    .h(px(34.))
                    .px(px(16.))
                    .gap(px(12.))
                    .bg(rgb(0xf8f4ec))
                    .border_b_1()
                    .border_color(rgb(HAIR))
                    .text_size(px(11.))
                    .font_weight(FontWeight::BOLD)
                    .text_color(rgb(MUTED))
                    .child(div().flex_1().child("NAME"))
                    .child(div().w(px(90.)).flex().justify_end().child("SIZE"))
                    .child(div().w(px(214.)).child("SHA-256"))
                    .child(div().w(px(96.)).flex().justify_end().child("COPY OUT")),
            )
            .children(rows.iter().enumerate().map(|(ix, row)| {
                let path = row.path.clone();
                let node = row.node;
                let verified = volume.verified.contains(&path);
                let recovered = volume.recovered.contains(&path);
                let folded = self.collapsed.contains(&path);

                let name = div()
                    .flex()
                    .flex_1()
                    .min_w_0()
                    .items_center()
                    .gap(px(8.))
                    .pl(px(row.depth as f32 * 22.))
                    .child(
                        div()
                            .flex_none()
                            .w(px(12.))
                            .text_size(px(11.))
                            .text_color(rgb(MUTED))
                            .child(if !node.is_dir {
                                ""
                            } else if folded {
                                "▸"
                            } else {
                                "▾"
                            }),
                    )
                    .child(
                        div()
                            .truncate()
                            .text_size(px(14.))
                            .text_color(rgb(INK))
                            .when(node.is_dir, |name| name.font_weight(FontWeight::SEMIBOLD))
                            .child(if node.is_dir {
                                format!("{}/", node.name)
                            } else {
                                node.name.to_string()
                            }),
                    )
                    .when(node.is_dir, |name| {
                        name.child(
                            div()
                                .flex_none()
                                .text_size(px(11.))
                                .text_color(rgb(MUTED))
                                .child(plural(node.file_count(), "file", "files")),
                        )
                    });

                let digest: AnyElement = if node.is_dir {
                    div().w(px(214.)).into_any_element()
                } else if verified {
                    div()
                        .w(px(214.))
                        .flex()
                        .child(
                            div()
                                .flex()
                                .items_center()
                                .gap(px(6.))
                                .px(px(8.))
                                .py(px(3.))
                                .rounded_full()
                                .bg(rgb(0xdff0e6))
                                .text_size(px(11.))
                                .text_color(rgb(GOOD))
                                .child(div().font_weight(FontWeight::BOLD).child("✓ verified"))
                                .child(
                                    div()
                                        .font_family(mono.clone())
                                        .child(format!("{}…", &mock_sha256(&path)[..12])),
                                ),
                        )
                        .into_any_element()
                } else {
                    let path = path.clone();
                    div()
                        .w(px(214.))
                        .flex()
                        .child(
                            div()
                                .id(("flow-verify", ix))
                                .px(px(8.))
                                .py(px(3.))
                                .rounded_full()
                                .border_1()
                                .border_color(rgb(HAIR))
                                .text_size(px(11.))
                                .text_color(rgb(BODY))
                                .cursor_pointer()
                                .hover(|style| style.border_color(rgb(INK)))
                                .child("Verify SHA-256")
                                .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                                    cx.stop_propagation();
                                    this.run(Action::VerifySha256(path.clone()), cx)
                                })),
                        )
                        .into_any_element()
                };

                let copy: AnyElement = if recovered {
                    div()
                        .w(px(96.))
                        .flex()
                        .justify_end()
                        .text_size(px(12.))
                        .text_color(rgb(GOOD))
                        .child("copied (mock)")
                        .into_any_element()
                } else {
                    let path = path.clone();
                    div()
                        .w(px(96.))
                        .flex()
                        .justify_end()
                        .child(
                            div()
                                .id(("flow-recover", ix))
                                .text_size(px(12.))
                                .font_weight(FontWeight::SEMIBOLD)
                                .px(px(8.))
                                .py(px(3.))
                                .rounded_full()
                                .text_color(rgb(LOCK))
                                .cursor_pointer()
                                .hover(|style| style.bg(rgb(0xe9ebf7)))
                                .child("Recover")
                                .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                                    cx.stop_propagation();
                                    this.run(Action::RecoverPath(path.clone()), cx)
                                })),
                        )
                        .into_any_element()
                };

                let toggle_path = path.clone();
                let is_dir = node.is_dir;
                div()
                    .id(("flow-row", ix))
                    .flex()
                    .items_center()
                    .h(px(38.))
                    .px(px(16.))
                    .gap(px(12.))
                    .border_b_1()
                    .border_color(rgb(0xefe9dd))
                    .when(is_dir, |row| {
                        row.cursor_pointer().hover(|style| style.bg(rgb(0xfaf6ee)))
                    })
                    .child(name)
                    .child(
                        div()
                            .w(px(90.))
                            .flex()
                            .justify_end()
                            .text_size(px(12.))
                            .font_family(mono.clone())
                            .text_color(rgb(BODY))
                            .child(format_bytes(node.total_bytes())),
                    )
                    .child(digest)
                    .child(copy)
                    .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                        if is_dir {
                            if !this.collapsed.remove(&toggle_path) {
                                this.collapsed.insert(toggle_path.clone());
                            }
                            cx.notify();
                        }
                    }))
            }));

        div()
            .flex()
            .flex_col()
            .child(read_only_banner(
                "Dead-chassis recovery pack. The disk images are opened read-only; nothing on this screen can write to them.",
            ))
            .child(div().mt(px(26.)).child(eyebrow(format!("RECOVERY BROWSER · {}", pool.name.to_uppercase()))))
            .child(
                div()
                    .mt(px(12.))
                    .font_family(serif.clone())
                    .text_size(px(34.))
                    .text_color(rgb(INK))
                    .child(volume.label),
            )
            .child(div().mt(px(8.)).text_size(px(15.)).text_color(rgb(BODY)).child(format!(
                "{} · block size {} · {} of {} disks present · {} · {} · {} verified",
                volume.fs_kind,
                volume.block_size,
                present,
                pool.member_bays().len(),
                plural(volume.root.file_count(), "file", "files"),
                format_bytes(volume.root.total_bytes()),
                volume.verified.len()
            )))
            .child(div().mt(px(20.)).child(tree))
            .child(div().mt(px(12.)).text_size(px(12.)).text_color(rgb(MUTED)).child(
                "Digests are computed from the reconstructed file data. \"Recover\" copies a file or folder to a local disk; in this prototype nothing is written.",
            ))
    }

    // --- Lab ----------------------------------------------------------------

    fn render_lab(
        &self,
        pool: &Pool,
        serif: &SharedString,
        mono: &SharedString,
        cx: &mut Context<Self>,
    ) -> Div {
        let locked = pool.mode.is_read_only();
        let experiment =
            |number: &'static str, title: &'static str, text: &'static str, body: Div| {
                div()
                    .flex()
                    .gap(px(22.))
                    .py(px(24.))
                    .border_t_1()
                    .border_color(rgb(HAIR))
                    .child(
                        div()
                            .flex_none()
                            .w(px(44.))
                            .font_family(serif.clone())
                            .text_size(px(28.))
                            .text_color(rgb(BEYOND))
                            .child(number),
                    )
                    .child(
                        div()
                            .flex()
                            .flex_1()
                            .flex_col()
                            .min_w_0()
                            .gap(px(6.))
                            .child(
                                div()
                                    .text_size(px(17.))
                                    .font_weight(FontWeight::SEMIBOLD)
                                    .text_color(rgb(INK))
                                    .child(title),
                            )
                            .child(
                                div()
                                    .text_size(px(14.))
                                    .line_height(relative(1.45))
                                    .text_color(rgb(BODY))
                                    .child(text),
                            )
                            .child(div().mt(px(10.)).child(body)),
                    )
            };
        let reading = |value: String, label: &'static str, color: u32| {
            div()
                .flex()
                .flex_col()
                .w(px(112.))
                .child(
                    div()
                        .font_family(serif.clone())
                        .text_size(px(26.))
                        .text_color(rgb(color))
                        .child(value),
                )
                .child(div().text_size(px(11.)).text_color(rgb(MUTED)).child(label))
        };

        // 01: bit-rot and scrub.
        let counters = pool.counters;
        let rot = div()
            .flex()
            .flex_col()
            .gap(px(14.))
            .child(
                div()
                    .flex()
                    .gap(px(10.))
                    .child(
                        quiet_button("lab-rot", "Flip bits in 3 blocks".to_string(), locked)
                            .on_click(cx.listener(|this, _: &ClickEvent, _, cx| {
                                this.run(
                                    Action::InjectBitRot {
                                        bay: None,
                                        blocks: 3,
                                    },
                                    cx,
                                )
                            })),
                    )
                    .child(
                        quiet_button(
                            "lab-scrub",
                            match pool.scrub {
                                Some(scrub) => format!("Scrubbing… {}%", scrub.percent),
                                None => "Scrub & self-heal".to_string(),
                            },
                            locked,
                        )
                        .on_click(cx.listener(
                            |this, _: &ClickEvent, _, cx| this.run(Action::StartScrub, cx),
                        )),
                    ),
            )
            .child(
                div()
                    .flex()
                    .gap(px(8.))
                    .child(reading(
                        if locked {
                            "?".to_string()
                        } else {
                            format!("{}", pool.latent_rot_blocks())
                        },
                        "hidden (only the lab can see these)",
                        if pool.latent_rot_blocks() > 0 {
                            WARN
                        } else {
                            INK
                        },
                    ))
                    .child(reading(
                        format!("{}", counters.rot_detected),
                        "found by scrubs",
                        INK,
                    ))
                    .child(reading(
                        format!("{}", counters.rot_healed),
                        "healed from parity",
                        GOOD,
                    ))
                    .child(reading(
                        format!("{}", counters.rot_unrecoverable),
                        "lost: no parity left",
                        if counters.rot_unrecoverable > 0 {
                            BAD
                        } else {
                            INK
                        },
                    )),
            );

        // 02: pull and reinsert.
        let latches = div()
            .flex()
            .flex_wrap()
            .gap(px(8.))
            .children(pool.bays.iter().map(|bay| {
                let index = bay.index;
                let (label, action) = match bay.state {
                    BayState::Empty => (format!("Bay {index}: empty"), None),
                    BayState::Missing if bay.drive.as_ref().is_some_and(|drive| !drive.dead) => (
                        format!("Reinsert bay {index}"),
                        Some(Action::ReinsertBay(index)),
                    ),
                    BayState::Missing | BayState::Failed => (
                        format!("Replace bay {index}"),
                        Some(Action::ReplaceDrive {
                            bay: index,
                            size_gb: bay.size_gb(),
                        }),
                    ),
                    BayState::Rebuilding { percent, kind } => (
                        format!(
                            "Bay {index}: {} {percent}%",
                            if kind == RebuildKind::Resync {
                                "rebuilding"
                            } else {
                                "joining"
                            }
                        ),
                        None,
                    ),
                    _ => (
                        format!("Pull bay {index} · {}", format_gb(bay.size_gb())),
                        Some(Action::PullBay(index)),
                    ),
                };
                match action {
                    Some(action) => quiet_button(("lab-latch", index), label, locked)
                        .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                            this.run(action.clone(), cx)
                        }))
                        .into_any_element(),
                    None => div()
                        .px(px(14.))
                        .py(px(8.))
                        .rounded(px(9.))
                        .bg(rgb(WELL))
                        .text_size(px(13.))
                        .text_color(rgb(MUTED))
                        .child(label)
                        .into_any_element(),
                }
            }));

        // 03: grow, reshape, reclaim.
        let has_empty = pool.bays.iter().any(|bay| bay.state == BayState::Empty);
        let reshape = div()
            .flex()
            .flex_col()
            .gap(px(10.))
            .child(
                div()
                    .flex()
                    .flex_wrap()
                    .items_center()
                    .gap(px(8.))
                    .child(
                        div()
                            .w(px(84.))
                            .text_size(px(12.))
                            .text_color(rgb(MUTED))
                            .child("Add a drive"),
                    )
                    .children([4000u64, 8000, 16000].into_iter().map(|size_gb| {
                        quiet_button(("lab-add", size_gb as usize), format_gb(size_gb), locked)
                            .when(!has_empty && !locked, |button| button.opacity(0.45))
                            .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                                this.run(Action::AddDrive { bay: None, size_gb }, cx)
                            }))
                    }))
                    .when(!has_empty, |row| {
                        row.child(
                            div()
                                .text_size(px(12.))
                                .text_color(rgb(MUTED))
                                .child("every bay is full"),
                        )
                    }),
            )
            .child(
                div()
                    .flex()
                    .flex_wrap()
                    .items_center()
                    .gap(px(8.))
                    .child(
                        div()
                            .w(px(84.))
                            .text_size(px(12.))
                            .text_color(rgb(MUTED))
                            .child("Relayout"),
                    )
                    .children((1..=4u8).map(|t| {
                        let current = t == pool.redundancy;
                        quiet_button(
                            ("lab-t", t as usize),
                            format!(
                                "{} · {}",
                                redundancy_name(t),
                                format_gb(pool.layout_at(t).usable_gb)
                            ),
                            locked,
                        )
                        .when(current, |button| {
                            button.border_color(rgb(INK)).bg(rgb(WELL))
                        })
                        .on_click(cx.listener(
                            move |this, _: &ClickEvent, _, cx| {
                                this.run(Action::SetRedundancy(t), cx)
                            },
                        ))
                    }))
                    .when_some(pool.relayout, |row, relayout| {
                        row.child(
                            div()
                                .text_size(px(12.))
                                .text_color(rgb(WARN))
                                .child(format!(
                                    "staging {} to {}: {}%",
                                    redundancy_name(relayout.from),
                                    redundancy_name(relayout.to),
                                    relayout.percent
                                )),
                        )
                    }),
            )
            .child(
                div()
                    .flex()
                    .items_center()
                    .gap(px(8.))
                    .child(
                        div()
                            .w(px(84.))
                            .text_size(px(12.))
                            .text_color(rgb(MUTED))
                            .child("Reclaim"),
                    )
                    .child(
                        quiet_button(
                            "lab-trim",
                            format!("TRIM {}", format_gb(pool.pending_trim_gb)),
                            locked,
                        )
                        .on_click(
                            cx.listener(|this, _: &ClickEvent, _, cx| this.run(Action::Trim, cx)),
                        ),
                    )
                    .child(
                        div()
                            .text_size(px(12.))
                            .text_color(rgb(MUTED))
                            .child(format!(
                                "{} used of {}",
                                format_gb(pool.used_gb),
                                format_gb(pool.usable_gb())
                            )),
                    ),
            );

        let log =
            div()
                .flex()
                .flex_col()
                .gap(px(7.))
                .children(pool.events.iter().rev().take(7).map(|event| {
                    let color = match event.level {
                        EventLevel::Info => MUTED,
                        EventLevel::Ok => GOOD,
                        EventLevel::Warn => WARN,
                        EventLevel::Error => BAD,
                        EventLevel::Guard => LOCK,
                    };
                    div()
                        .flex()
                        .gap(px(12.))
                        .text_size(px(13.))
                        .child(
                            div()
                                .flex_none()
                                .font_family(mono.clone())
                                .text_size(px(11.))
                                .text_color(rgb(MUTED))
                                .child(event.time.clone()),
                        )
                        .child(
                            div()
                                .flex_none()
                                .mt(px(5.))
                                .size(px(7.))
                                .rounded_full()
                                .bg(rgb(color)),
                        )
                        .child(
                            div()
                                .flex_1()
                                .min_w_0()
                                .text_color(rgb(BODY))
                                .child(event.message.clone()),
                        )
                }));

        div()
            .flex()
            .flex_col()
            .child(eyebrow(format!("LAB · {}", pool.name.to_uppercase())))
            .child(
                div()
                    .mt(px(14.))
                    .font_family(serif.clone())
                    .text_size(px(34.))
                    .text_color(rgb(INK))
                    .child("Break it on purpose."),
            )
            .child(div().mt(px(10.)).mb(px(22.)).text_size(px(16.)).line_height(relative(1.45)).text_color(rgb(BODY)).child(
                "Every experiment runs against an in-memory mock of this pool. No disk is touched.",
            ))
            .when(locked, |lab| {
                lab.child(div().mb(px(22.)).child(read_only_banner(
                    "Experiments write to the pack, and this pack is read-only. Every control below is locked off; pressing one only logs the refusal.",
                )))
            })
            .child(experiment(
                "01",
                "Silent bit-rot, then a scrub",
                "Flip bits on a drive. No light changes and no error appears. Then let a scrub read every block back and repair what it finds.",
                rot,
            ))
            .child(experiment(
                "02",
                "Pull a drive, put it back",
                "Pull more drives than the redundancy covers and the pool goes offline until one returns.",
                latches,
            ))
            .child(experiment(
                "03",
                "Grow, reshape, reclaim",
                "Add a drive to an empty bay, change redundancy while the pool stays online, or hand deleted space back.",
                reshape,
            ))
            .child(
                div()
                    .flex()
                    .flex_col()
                    .gap(px(12.))
                    .py(px(24.))
                    .border_t_1()
                    .border_color(rgb(HAIR))
                    .child(eyebrow("WHAT JUST HAPPENED".to_string()))
                    .child(log),
            )
    }
}

impl Render for VariantC {
    fn render(&mut self, _window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let state = self.model.read(cx).clone();
        let Fonts { ui, mono, serif } = cx.global::<Fonts>().clone();
        let pool = state.pool();
        let pool_ix = state.selected;

        let screen = match self.mode {
            FlowMode::Overview => self.render_overview(pool, &serif, cx),
            FlowMode::Capacity => self.render_capacity(pool, pool_ix, &serif, cx),
            FlowMode::Recovery => self.render_recovery(&state, pool, &serif, &mono, cx),
            FlowMode::Lab => self.render_lab(pool, &serif, &mono, cx),
        };

        // The outcome of the last action, pinned under the rail so it is
        // visible wherever the screen is scrolled to.
        let note = self.note.clone().map(|(ok, message)| {
            let color = if ok {
                GOOD
            } else if pool.mode.is_read_only() {
                LOCK
            } else {
                BAD
            };
            div()
                .flex()
                .flex_none()
                .items_center()
                .justify_center()
                .gap(px(10.))
                .min_h(px(36.))
                .px(px(28.))
                .py(px(8.))
                .bg(rgb(SURFACE))
                .border_b_1()
                .border_color(rgb(HAIR))
                .text_size(px(13.))
                .text_color(rgb(color))
                .child(div().flex_none().size(px(7.)).rounded_full().bg(rgb(color)))
                .child(message)
        });

        div()
            .id("variant-c")
            .key_context("StorageFlow")
            .track_focus(&self.focus)
            .flex()
            .flex_col()
            .size_full()
            .bg(rgb(PAPER))
            .text_color(rgb(INK))
            .font_family(ui)
            .child(self.render_rail(&state, &serif, cx))
            .children(note)
            .child(
                div()
                    .id("flow-scroll")
                    .flex()
                    .flex_1()
                    .min_h_0()
                    .justify_center()
                    .overflow_y_scroll()
                    .child(
                        div()
                            .flex()
                            .flex_col()
                            .w(px(880.))
                            .flex_shrink_0()
                            .pt(px(52.))
                            // Room for the floating prototype switcher.
                            .pb(px(110.))
                            .child(screen),
                    ),
            )
    }
}
