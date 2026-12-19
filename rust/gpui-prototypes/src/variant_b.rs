//! PROTOTYPE — Variant B, "Command Deck".
//!
//! A dense, flat, keyboard-first engineering workspace in one monospace face.
//! No picture of the hardware anywhere: the centre is a matrix of tiers by
//! drives that shows where every gigabyte of a mixed-size pack goes. The
//! primary affordance is the command bar (`/`), backed by single-key actions.

use gpui::{
    AnyElement, App, ClickEvent, Context, Div, Entity, FocusHandle, Focusable, FontWeight,
    KeyBinding, KeyDownEvent, SharedString, Window, actions, div, prelude::*, px, relative, rgb,
    rgba,
};
use opendrobo_prototype_model::model::{
    Action, BayState, COMMAND_HELP, EventLevel, HealthLevel, MetadataStats,
    OpenDroboPrototypeState, Pool, PoolMode, Verdict, format_gb, parse_command, redundancy_name,
    tier_geometry,
};

use crate::Fonts;
use crate::switcher::TEXT_ENTRY_CONTEXT;

actions!(
    command_deck,
    [
        FocusCommand,
        PoolUp,
        PoolDown,
        BayLeft,
        BayRight,
        Scrub,
        InjectRot,
        ToggleLatch,
        FailDrive,
        AddDrive,
        Trim,
        ToggleWhatIf,
        RedundancyUp,
        RedundancyDown,
        ToggleSidebar
    ]
);

const DECK_CONTEXT: &str = "CommandDeck";

const KEY_HELP: &[(&str, &str)] = &[
    ("/", "command bar"),
    ("j k", "pool up / down"),
    ("h l", "bay cursor"),
    ("p", "latch: pull / insert"),
    ("s", "scrub & self-heal"),
    ("r", "bit-rot on cursor bay"),
    ("f", "fail cursor bay"),
    ("a", "add 8 TB drive"),
    ("x", "trim"),
    ("w", "what-if cursor bay"),
    ("[ ]", "relayout t down / up"),
    ("ctrl-b", "sidebar"),
];

/// Single-key bindings. They stand down while the command bar has focus.
pub fn bind_keys(cx: &mut App) {
    let deck = format!("{DECK_CONTEXT} && !{TEXT_ENTRY_CONTEXT}");
    let deck = Some(deck.as_str());
    cx.bind_keys([
        KeyBinding::new("/", FocusCommand, deck),
        KeyBinding::new("ctrl-k", FocusCommand, Some(DECK_CONTEXT)),
        KeyBinding::new("cmd-k", FocusCommand, Some(DECK_CONTEXT)),
        KeyBinding::new("up", PoolUp, deck),
        KeyBinding::new("k", PoolUp, deck),
        KeyBinding::new("down", PoolDown, deck),
        KeyBinding::new("j", PoolDown, deck),
        KeyBinding::new("h", BayLeft, deck),
        KeyBinding::new("l", BayRight, deck),
        KeyBinding::new("s", Scrub, deck),
        KeyBinding::new("r", InjectRot, deck),
        KeyBinding::new("p", ToggleLatch, deck),
        KeyBinding::new("f", FailDrive, deck),
        KeyBinding::new("a", AddDrive, deck),
        KeyBinding::new("x", Trim, deck),
        KeyBinding::new("w", ToggleWhatIf, deck),
        KeyBinding::new("]", RedundancyUp, deck),
        KeyBinding::new("[", RedundancyDown, deck),
        KeyBinding::new("ctrl-b", ToggleSidebar, Some(DECK_CONTEXT)),
        KeyBinding::new("cmd-b", ToggleSidebar, Some(DECK_CONTEXT)),
    ]);
}

// Flat, cool, high-contrast palette.
const BG: u32 = 0x0d0f13;
const PANEL: u32 = 0x12151a;
const RAISED: u32 = 0x1a1e25;
const BORDER: u32 = 0x262b34;
const TEXT: u32 = 0xc9ced8;
const DIM: u32 = 0x7d8696;
const FAINT: u32 = 0x4c5361;
const ACCENT: u32 = 0x5ad1c0;
const USED: u32 = 0x4c9ffe;
const FREE: u32 = 0x1d3b63;
const PARITY: u32 = 0x9b7bf0;
const BEYOND: u32 = 0xc9a13a;
const GOOD: u32 = 0x7fd18b;
const WARN: u32 = 0xe6c15a;
const BAD: u32 = 0xf0706a;
const GUARD: u32 = 0xd08cf0;

pub struct VariantB {
    model: Entity<OpenDroboPrototypeState>,
    focus: FocusHandle,
    command_focus: FocusHandle,
    command: String,
    sidebar_open: bool,
    /// Bay under the keyboard cursor, clamped to the chassis on use.
    cursor_bay: usize,
    /// Outcome of the last action: `(succeeded, message)`.
    status: Option<(bool, String)>,
}

impl VariantB {
    pub fn new(model: Entity<OpenDroboPrototypeState>, cx: &mut Context<Self>) -> Self {
        cx.observe(&model, |_, _, cx| cx.notify()).detach();
        VariantB {
            model,
            focus: cx.focus_handle(),
            command_focus: cx.focus_handle(),
            command: String::new(),
            sidebar_open: true,
            cursor_bay: 0,
            status: None,
        }
    }

    fn run(&mut self, action: Action, cx: &mut Context<Self>) {
        let result = self.model.update(cx, |state, cx| {
            let result = state.apply(action);
            cx.notify();
            result
        });
        self.status = Some(match result {
            Ok(message) => (true, message),
            Err(err) => (false, err.to_string()),
        });
        cx.notify();
    }

    fn cursor(&self, pool: &Pool) -> usize {
        self.cursor_bay.min(pool.bay_count().saturating_sub(1))
    }

    fn move_pool(&mut self, delta: isize, cx: &mut Context<Self>) {
        let (count, selected) = {
            let state = self.model.read(cx);
            (state.pools.len() as isize, state.selected as isize)
        };
        let next = (selected + delta).rem_euclid(count) as usize;
        self.run(Action::SelectPool(next), cx);
    }

    fn move_bay(&mut self, delta: isize, cx: &mut Context<Self>) {
        let count = self.model.read(cx).pool().bay_count() as isize;
        let cursor = self.cursor_bay.min(count as usize - 1) as isize;
        self.cursor_bay = (cursor + delta).rem_euclid(count) as usize;
        cx.notify();
    }

    /// `p`: whatever the latch on the cursor bay would do.
    fn toggle_latch(&mut self, cx: &mut Context<Self>) {
        let pool = self.model.read(cx).pool().clone();
        let bay = &pool.bays[self.cursor(&pool)];
        let action = match bay.state {
            BayState::Empty => Action::AddDrive {
                bay: Some(bay.index),
                size_gb: 8000,
            },
            BayState::Missing if bay.drive.as_ref().is_some_and(|drive| !drive.dead) => {
                Action::ReinsertBay(bay.index)
            }
            BayState::Missing => Action::ReplaceDrive {
                bay: bay.index,
                size_gb: bay.size_gb(),
            },
            _ => Action::PullBay(bay.index),
        };
        self.run(action, cx);
    }

    fn step_redundancy(&mut self, delta: i8, cx: &mut Context<Self>) {
        let current = self.model.read(cx).pool().redundancy as i8;
        let target = (current + delta).clamp(1, 4) as u8;
        self.run(Action::SetRedundancy(target), cx);
    }

    fn on_command_key(
        &mut self,
        event: &KeyDownEvent,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) {
        let keystroke = &event.keystroke;
        match keystroke.key.as_str() {
            "enter" => {
                let line = std::mem::take(&mut self.command);
                if !line.trim().is_empty() {
                    match parse_command(&line) {
                        Ok(action) => self.run(action, cx),
                        Err(err) => self.status = Some((false, err)),
                    }
                }
            }
            "escape" => {
                self.command.clear();
                window.focus(&self.focus);
            }
            "backspace" => {
                self.command.pop();
            }
            _ => {
                let modifiers = keystroke.modifiers;
                if modifiers.control || modifiers.platform || modifiers.alt {
                    return;
                }
                match &keystroke.key_char {
                    Some(typed) => self.command.push_str(typed),
                    None => return,
                }
            }
        }
        cx.stop_propagation();
        cx.notify();
    }
}

impl Focusable for VariantB {
    fn focus_handle(&self, _: &App) -> FocusHandle {
        self.focus.clone()
    }
}

fn health_hex(level: HealthLevel) -> u32 {
    match level {
        HealthLevel::Good => GOOD,
        HealthLevel::Working => USED,
        HealthLevel::Warning => WARN,
        HealthLevel::Critical | HealthLevel::Offline => BAD,
        HealthLevel::ReadOnly => GUARD,
    }
}

fn mode_hex(mode: PoolMode) -> u32 {
    match mode {
        PoolMode::Obr2Native => GOOD,
        PoolMode::Obr1Compatible => USED,
        PoolMode::LegacyReadOnly => BAD,
    }
}

fn tb(gb: u64) -> String {
    format!("{:.1}", gb as f64 / 1000.0)
}

fn panel_header(title: &'static str, detail: String) -> Div {
    div()
        .flex()
        .flex_none()
        .items_center()
        .gap(px(10.))
        .h(px(28.))
        .px(px(12.))
        .border_b_1()
        .border_color(rgb(BORDER))
        .bg(rgb(PANEL))
        .child(
            div()
                .flex_none()
                .font_weight(FontWeight::BOLD)
                .text_color(rgb(TEXT))
                .child(title),
        )
        .child(
            div()
                .flex_1()
                .min_w_0()
                .truncate()
                .text_color(rgb(DIM))
                .child(detail),
        )
}

fn key_value(label: &'static str, value: String, color: u32) -> Div {
    div()
        .flex()
        .justify_between()
        .gap(px(8.))
        .child(div().flex_none().text_color(rgb(DIM)).child(label))
        .child(div().truncate().text_color(rgb(color)).child(value))
}

/// A proportion bar made of `(share, colour)` parts.
fn bar(parts: Vec<(f32, u32)>, height: f32) -> Div {
    let total: f32 = parts
        .iter()
        .map(|(share, _)| share)
        .sum::<f32>()
        .max(f32::EPSILON);
    div()
        .flex()
        .w_full()
        .h(px(height))
        .bg(rgb(0x090b0e))
        .children(
            parts
                .into_iter()
                .filter(|(share, _)| *share > 0.)
                .map(move |(share, color)| {
                    div().h_full().w(relative(share / total)).bg(rgb(color))
                }),
        )
}

fn legend(color: u32, label: &'static str) -> Div {
    div()
        .flex()
        .flex_none()
        .items_center()
        .gap(px(5.))
        .text_color(rgb(DIM))
        .child(div().size(px(8.)).bg(rgb(color)))
        .child(label)
}

impl VariantB {
    fn render_top_bar(
        &self,
        pool: &Pool,
        blink_on: bool,
        window: &Window,
        cx: &mut Context<Self>,
    ) -> Div {
        let focused = self.command_focus.is_focused(window);
        let preview: Option<(u32, String)> = if self.command.trim().is_empty() {
            None
        } else {
            Some(match parse_command(&self.command) {
                Ok(action) => (GOOD, format!("enter: {}", action.name())),
                Err(_) => (WARN, "not a command yet: filtering events".to_string()),
            })
        };

        let field = div()
            .id("command-bar")
            .key_context(TEXT_ENTRY_CONTEXT)
            .track_focus(&self.command_focus)
            .on_key_down(cx.listener(Self::on_command_key))
            .flex()
            .flex_1()
            .min_w_0()
            .items_center()
            .gap(px(8.))
            .h(px(26.))
            .px(px(10.))
            .bg(rgb(BG))
            .border_1()
            .border_color(rgb(if focused { ACCENT } else { BORDER }))
            .cursor_text()
            .child(div().flex_none().font_weight(FontWeight::BOLD).text_color(rgb(ACCENT)).child(">"))
            .child(
                div()
                    .flex()
                    .flex_1()
                    .min_w_0()
                    .items_center()
                    .when(self.command.is_empty() && !focused, |text| {
                        text.child(
                            div().truncate().text_color(rgb(FAINT)).child(
                                "scrub   pull 2   insert 2   t 3   add 8   rot 1 4   trim   whatif 0      press / to type; other text filters the event stream",
                            ),
                        )
                    })
                    .when(!self.command.is_empty() || focused, |text| {
                        text.child(div().text_color(rgb(TEXT)).child(self.command.clone())).when(
                            focused,
                            |text| {
                                text.child(
                                    div().w(px(7.)).h(px(15.)).ml(px(1.)).bg(rgb(if blink_on {
                                        ACCENT
                                    } else {
                                        BG
                                    })),
                                )
                            },
                        )
                    }),
            )
            .when_some(preview, |field, (color, text)| {
                field.child(div().flex_none().text_color(rgb(color)).child(text))
            })
            .when(focused && self.command.is_empty(), |field| {
                field.child(div().flex_none().text_color(rgb(FAINT)).child("enter run   esc leave"))
            });

        div()
            .flex()
            .flex_none()
            .items_center()
            .gap(px(12.))
            .h(px(40.))
            .px(px(10.))
            .border_b_1()
            .border_color(rgb(BORDER))
            .bg(rgb(PANEL))
            .child(
                div()
                    .id("sidebar-toggle")
                    .flex()
                    .flex_none()
                    .items_center()
                    .justify_center()
                    .size(px(24.))
                    .cursor_pointer()
                    .text_color(rgb(DIM))
                    .hover(|style| style.bg(rgb(RAISED)))
                    .child(if self.sidebar_open { "<<" } else { ">>" })
                    .on_click(cx.listener(|this, _: &ClickEvent, _, cx| {
                        this.sidebar_open = !this.sidebar_open;
                        cx.notify();
                    })),
            )
            .child(
                div()
                    .flex()
                    .flex_none()
                    .gap(px(6.))
                    .child(div().text_color(rgb(FAINT)).child("opendrobo /"))
                    .child(
                        div()
                            .font_weight(FontWeight::BOLD)
                            .text_color(rgb(TEXT))
                            .child(pool.name),
                    )
                    .child(div().text_color(rgb(FAINT)).child("/"))
                    .child(div().text_color(rgb(DIM)).child(pool.chassis.model)),
            )
            .child(field)
            .child(
                div()
                    .flex_none()
                    .px(px(8.))
                    .py(px(3.))
                    .border_1()
                    .border_color(rgb(mode_hex(pool.mode)))
                    .text_color(rgb(mode_hex(pool.mode)))
                    .font_weight(FontWeight::BOLD)
                    .child(if pool.mode.is_read_only() {
                        "[LOCK] LEGACY STRICT READ-ONLY"
                    } else {
                        pool.mode.short()
                    }),
            )
    }

    fn render_sidebar(&self, state: &OpenDroboPrototypeState, cx: &mut Context<Self>) -> Div {
        let open = self.sidebar_open;
        let groups = [
            PoolMode::Obr2Native,
            PoolMode::Obr1Compatible,
            PoolMode::LegacyReadOnly,
        ];
        let mut column = div()
            .flex()
            .flex_none()
            .flex_col()
            .w(px(if open { 244. } else { 46. }))
            .h_full()
            .bg(rgb(PANEL))
            .border_r_1()
            .border_color(rgb(BORDER));

        for mode in groups {
            let members: Vec<(usize, &Pool)> = state
                .pools
                .iter()
                .enumerate()
                .filter(|(_, pool)| pool.mode == mode)
                .collect();
            if open {
                column = column.child(
                    div()
                        .flex()
                        .justify_between()
                        .px(px(12.))
                        .pt(px(12.))
                        .pb(px(5.))
                        .text_size(px(10.))
                        .font_weight(FontWeight::BOLD)
                        .text_color(rgb(mode_hex(mode)))
                        .child(match mode {
                            PoolMode::Obr2Native => "OBR2 NATIVE R/W",
                            PoolMode::Obr1Compatible => "OBR1 COMPATIBLE",
                            PoolMode::LegacyReadOnly => "LEGACY RO [LOCK]",
                        })
                        .child(
                            div()
                                .text_color(rgb(FAINT))
                                .child(format!("{}", members.len())),
                        ),
                );
            } else {
                column = column.child(div().h(px(1.)).mt(px(8.)).mb(px(4.)).bg(rgb(BORDER)));
            }
            for (ix, pool) in members {
                let selected = ix == state.selected;
                let health = pool.health();
                let row = div()
                    .id(("deck-pool", ix))
                    .flex()
                    .items_center()
                    .gap(px(9.))
                    .h(px(if open { 42. } else { 30. }))
                    .pl(px(9.))
                    .pr(px(10.))
                    .border_l_2()
                    .cursor_pointer()
                    .when(selected, |row| {
                        row.bg(rgb(RAISED)).border_color(rgb(ACCENT))
                    })
                    .when(!selected, |row| {
                        row.border_color(rgb(PANEL))
                            .hover(|style| style.bg(rgb(0x161a20)))
                    })
                    .child(
                        div()
                            .flex_none()
                            .size(px(8.))
                            .bg(rgb(health_hex(health.level))),
                    )
                    .child(
                        div()
                            .flex_none()
                            .text_color(rgb(FAINT))
                            .child(format!("{ix}")),
                    )
                    .when(open, |row| {
                        row.child(
                            div()
                                .flex()
                                .flex_col()
                                .flex_1()
                                .min_w_0()
                                .child(
                                    div()
                                        .truncate()
                                        .font_weight(FontWeight::BOLD)
                                        .text_color(rgb(if selected { TEXT } else { DIM }))
                                        .child(pool.name),
                                )
                                .child(
                                    div()
                                        .truncate()
                                        .text_size(px(10.))
                                        .text_color(rgb(FAINT))
                                        .child(pool.chassis.model),
                                ),
                        )
                        .child(
                            div()
                                .flex()
                                .flex_none()
                                .flex_col()
                                .items_end()
                                .child(div().text_color(rgb(DIM)).child(format!(
                                    "{} t={}",
                                    redundancy_name(pool.redundancy),
                                    pool.redundancy
                                )))
                                .child(div().text_size(px(10.)).text_color(rgb(FAINT)).child(
                                    format!(
                                        "{:.0}% of {}",
                                        pool.used_fraction() * 100.,
                                        format_gb(pool.usable_gb())
                                    ),
                                )),
                        )
                    })
                    .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                        this.run(Action::SelectPool(ix), cx)
                    }));
                column = column.child(row);
            }
        }

        if open {
            column = column.child(div().flex_1()).child(
                div()
                    .flex()
                    .flex_col()
                    .gap(px(2.))
                    .px(px(12.))
                    .pb(px(12.))
                    .text_size(px(10.))
                    .text_color(rgb(FAINT))
                    .child(div().text_color(rgb(DIM)).child("KEYS"))
                    .children(KEY_HELP.iter().map(|(keys, what)| {
                        div()
                            .flex()
                            .gap(px(8.))
                            .child(
                                div()
                                    .flex_none()
                                    .w(px(46.))
                                    .text_color(rgb(ACCENT))
                                    .child(*keys),
                            )
                            .child(div().truncate().child(*what))
                    }))
                    .child(
                        div()
                            .pt(px(8.))
                            .text_color(rgb(DIM))
                            .child("COMMANDS  ( / )"),
                    )
                    .children(
                        COMMAND_HELP
                            .iter()
                            .map(|(usage, _)| div().truncate().child(*usage)),
                    ),
            );
        }
        column
    }

    fn render_matrix(&self, pool: &Pool, cx: &mut Context<Self>) -> Div {
        let layout = pool.layout();
        let members = pool.member_bays();
        let cursor = self.cursor(pool);
        let fill = pool.used_fraction();
        let outcome = pool.survivability();
        let t = pool.redundancy;

        const LABEL_W: f32 = 168.;
        const TOTAL_W: f32 = 178.;

        // One row per tier, widest tier at the bottom like a filling vessel.
        let mut rows = div()
            .flex()
            .flex_col_reverse()
            .flex_1()
            .min_h_0()
            .gap(px(2.));
        for (tier_ix, tier) in layout.tiers.iter().enumerate() {
            let width = tier.width();
            let data_share = if tier.protected {
                (width - t as usize) as f32 / width as f32
            } else {
                0.
            };

            let cells = members.iter().enumerate().map(|(position, &bay_ix)| {
                let reaches = tier.members.contains(&position);
                let bay = &pool.bays[bay_ix];
                let gone = !bay.is_online() || pool.what_if.contains(&bay_ix);
                let mut cell = div().flex().flex_1().min_w_0().h_full();
                if !reaches {
                    // The drive is too small to reach this tier.
                    return cell;
                }
                if tier.protected {
                    cell = cell
                        .child(div().h_full().w(relative(data_share * fill)).bg(rgb(USED)))
                        .child(
                            div()
                                .h_full()
                                .w(relative(data_share * (1. - fill)))
                                .bg(rgb(FREE)),
                        )
                        .child(div().h_full().flex_1().bg(rgb(PARITY)));
                } else {
                    cell = cell
                        .items_center()
                        .justify_center()
                        .bg(rgba((BEYOND << 8) | 0x24))
                        .border_1()
                        .border_dashed()
                        .border_color(rgb(BEYOND))
                        .text_size(px(10.))
                        .text_color(rgb(BEYOND))
                        .overflow_hidden()
                        .when(members.len() <= 8, |cell| cell.child("beyond reach"));
                }
                if gone {
                    cell = cell.opacity(0.28);
                }
                cell
            });

            let label = div()
                .flex()
                .flex_none()
                .flex_col()
                .justify_center()
                .w(px(LABEL_W))
                .pr(px(10.))
                .child(
                    div()
                        .flex()
                        .gap(px(8.))
                        .child(div().text_color(rgb(FAINT)).child(format!("T{tier_ix}")))
                        .child(
                            div()
                                .truncate()
                                .text_color(rgb(if tier.protected { TEXT } else { BEYOND }))
                                .child(tier_geometry(pool.mode, width, t)),
                        ),
                )
                .child(div().text_size(px(10.)).text_color(rgb(DIM)).child(format!(
                    "{}-{} TB x {} drive{}",
                    tb(tier.from_gb),
                    tb(tier.to_gb),
                    width,
                    if width == 1 { "" } else { "s" }
                )));

            let totals = div()
                .flex()
                .flex_none()
                .flex_col()
                .justify_center()
                .items_end()
                .w(px(TOTAL_W))
                .pl(px(10.))
                .text_size(px(11.))
                .when(tier.protected, |totals| {
                    totals
                        .child(
                            div()
                                .text_color(rgb(USED))
                                .child(format!("{} TB usable", tb(tier.data_gb))),
                        )
                        .child(
                            div()
                                .text_color(rgb(PARITY))
                                .child(format!("{} TB parity", tb(tier.parity_gb))),
                        )
                })
                .when(!tier.protected, |totals| {
                    totals.child(
                        div()
                            .text_color(rgb(BEYOND))
                            .child(format!("{} TB unprotected", tb(tier.unprotected_gb))),
                    )
                });

            let mut row = div()
                .flex()
                .flex_basis(px(0.))
                .min_h(px(30.))
                .child(label)
                .child(div().flex().flex_1().min_w_0().gap(px(6.)).children(cells))
                .child(totals);
            // Row height follows the tier's share of the tallest drive.
            row.style().flex_grow = Some(tier.height_gb() as f32);
            rows = rows.child(row);
        }

        // Column footers: one per member drive.
        let footers = members.iter().map(|&bay_ix| {
            let bay = &pool.bays[bay_ix];
            let what_if = pool.what_if.contains(&bay_ix);
            let (state_color, state_text) = if what_if {
                (BAD, "WHAT-IF DOWN".to_string())
            } else {
                match bay.state {
                    BayState::Healthy => (GOOD, "ok".to_string()),
                    BayState::Warning => (WARN, "warning".to_string()),
                    BayState::Rebuilding { .. } => (WARN, bay.state_label().to_lowercase()),
                    BayState::Failed => (BAD, "FAILED".to_string()),
                    BayState::Missing => (BAD, "MISSING".to_string()),
                    BayState::Empty => (FAINT, "empty".to_string()),
                }
            };
            let on_cursor = bay_ix == cursor;
            // Twelve columns leave no room for full words.
            let narrow = members.len() > 8;
            let state_text = match (narrow, state_text.as_str()) {
                (true, "WHAT-IF DOWN") => "W-IF".to_string(),
                (true, "MISSING") => "MISS".to_string(),
                (true, "FAILED") => "FAIL".to_string(),
                (true, "warning") => "warn".to_string(),
                (true, text) if text.starts_with("rebuilding") || text.starts_with("expanding") => {
                    "sync".to_string()
                }
                _ => state_text,
            };
            div()
                .id(("deck-bay", bay_ix))
                .flex()
                .flex_1()
                .flex_col()
                .min_w_0()
                .items_center()
                .py(px(4.))
                .border_t_2()
                .cursor_pointer()
                .when(on_cursor, |cell| {
                    cell.border_color(rgb(ACCENT)).bg(rgb(RAISED))
                })
                .when(!on_cursor, |cell| {
                    cell.border_color(rgb(BORDER))
                        .hover(|style| style.bg(rgb(0x161a20)))
                })
                .child(
                    div()
                        .font_weight(FontWeight::BOLD)
                        .whitespace_nowrap()
                        .text_color(rgb(if on_cursor { ACCENT } else { TEXT }))
                        .child(if narrow {
                            format!("b{bay_ix}")
                        } else {
                            format!("bay {bay_ix}")
                        }),
                )
                .child(
                    div()
                        .whitespace_nowrap()
                        .text_color(rgb(DIM))
                        .child(if narrow {
                            format!("{:.0}T", bay.size_gb() as f64 / 1000.0)
                        } else {
                            format_gb(bay.size_gb())
                        }),
                )
                .child(
                    div()
                        .truncate()
                        .text_size(px(10.))
                        .text_color(rgb(state_color))
                        .child(state_text),
                )
                .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                    this.cursor_bay = bay_ix;
                    cx.notify();
                }))
        });

        let empty: Vec<usize> = pool
            .bays
            .iter()
            .filter(|bay| bay.state == BayState::Empty)
            .map(|bay| bay.index)
            .collect();
        let sizes: Vec<String> = pool.member_sizes_gb().iter().map(|&gb| tb(gb)).collect();

        let (verdict_color, verdict) = match outcome.verdict {
            Verdict::FullyProtected => (GOOD, format!("headroom {0}/{0}", outcome.tolerance)),
            Verdict::Degraded => (
                WARN,
                format!("headroom {}/{}", outcome.headroom, outcome.tolerance),
            ),
            Verdict::NoHeadroom => (
                BAD,
                format!("headroom 0/{}: next failure loses data", outcome.tolerance),
            ),
            Verdict::DataLoss => (
                BAD,
                format!(
                    "DATA LOSS: {} down, t={}",
                    outcome.failed_bays.len(),
                    outcome.tolerance
                ),
            ),
        };

        div()
            .flex()
            .flex_col()
            .flex_1()
            .min_h_0()
            .child(
                panel_header(
                    "TIER CAPACITY MATRIX",
                    format!("{} t={}  {} TB", redundancy_name(t), t, sizes.join(" + ")),
                )
                .child(legend(USED, "used"))
                .child(legend(FREE, "free"))
                .child(legend(PARITY, "parity"))
                .child(legend(BEYOND, "beyond reach")),
            )
            .child(
                div()
                    .flex()
                    .flex_col()
                    .flex_1()
                    .min_h_0()
                    .px(px(12.))
                    .pt(px(12.))
                    .pb(px(8.))
                    .gap(px(6.))
                    .child(rows)
                    .child(
                        div()
                            .flex()
                            .flex_none()
                            .child(
                                div()
                                    .flex()
                                    .flex_none()
                                    .flex_col()
                                    .justify_center()
                                    .w(px(LABEL_W))
                                    .text_size(px(10.))
                                    .text_color(rgb(FAINT))
                                    .child("rows: tiers, widest first")
                                    .child("columns: member drives")
                                    .when(!empty.is_empty(), |hint| {
                                        hint.child(format!("empty bays: {empty:?}"))
                                    }),
                            )
                            .child(
                                div()
                                    .flex()
                                    .flex_1()
                                    .min_w_0()
                                    .gap(px(6.))
                                    .children(footers),
                            )
                            .child(
                                div()
                                    .flex()
                                    .flex_none()
                                    .flex_col()
                                    .justify_center()
                                    .items_end()
                                    .w(px(TOTAL_W))
                                    .text_size(px(11.))
                                    .child(div().text_color(rgb(TEXT)).child(format!(
                                        "{} / {} TB used",
                                        tb(pool.used_gb),
                                        tb(layout.usable_gb)
                                    )))
                                    .child(div().text_color(rgb(verdict_color)).child(verdict)),
                            ),
                    ),
            )
    }

    fn render_redundancy_strip(&self, pool: &Pool, cx: &mut Context<Self>) -> Div {
        let locked = pool.mode.is_read_only();
        let max_t = pool.mode.max_redundancy();
        div()
            .flex()
            .flex_none()
            .border_t_1()
            .border_color(rgb(BORDER))
            .children((1..=4u8).map(|t| {
                let layout = pool.layout_at(t);
                let current = t == pool.redundancy;
                let staging = pool.relayout.filter(|relayout| relayout.to == t);
                let (note_color, note) = if current {
                    (ACCENT, "CURRENT".to_string())
                } else if let Some(relayout) = staging {
                    (WARN, format!("staging {}%", relayout.percent))
                } else if locked {
                    (BAD, "[LOCK] read-only".to_string())
                } else if t > max_t {
                    (FAINT, format!("{} stops at t={max_t}", pool.mode.short()))
                } else if !layout.supported {
                    (FAINT, format!("needs {} drives", t + 1))
                } else if pool.used_gb > layout.usable_gb {
                    (WARN, format!("{} TB used won't fit", tb(pool.used_gb)))
                } else {
                    (DIM, "click or [ ] to relayout".to_string())
                };
                div()
                    .id(("deck-t", t as usize))
                    .flex()
                    .flex_1()
                    .flex_col()
                    .min_w_0()
                    .gap(px(4.))
                    .px(px(12.))
                    .py(px(8.))
                    .border_r_1()
                    .border_color(rgb(BORDER))
                    .when(current, |cell| cell.bg(rgb(RAISED)))
                    .when(!current, |cell| {
                        cell.cursor_pointer().hover(|style| style.bg(rgb(0x161a20)))
                    })
                    .child(
                        div()
                            .flex()
                            .justify_between()
                            .child(
                                div()
                                    .font_weight(FontWeight::BOLD)
                                    .text_color(rgb(if current { ACCENT } else { TEXT }))
                                    .child(format!("t={t} {}", redundancy_name(t))),
                            )
                            .child(
                                div()
                                    .truncate()
                                    .text_size(px(10.))
                                    .text_color(rgb(note_color))
                                    .child(note),
                            ),
                    )
                    .child(bar(
                        vec![
                            (layout.usable_gb as f32, USED),
                            (layout.parity_gb as f32, PARITY),
                            (layout.unprotected_gb as f32, BEYOND),
                        ],
                        6.,
                    ))
                    .child(
                        div()
                            .flex()
                            .gap(px(10.))
                            .text_size(px(10.))
                            .child(
                                div()
                                    .text_color(rgb(USED))
                                    .child(format!("{} usable", tb(layout.usable_gb))),
                            )
                            .child(
                                div()
                                    .text_color(rgb(PARITY))
                                    .child(format!("{} parity", tb(layout.parity_gb))),
                            )
                            .child(
                                div()
                                    .text_color(rgb(BEYOND))
                                    .child(format!("{} beyond", tb(layout.unprotected_gb))),
                            ),
                    )
                    .on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                        this.run(Action::SetRedundancy(t), cx)
                    }))
            }))
    }

    fn render_telemetry(&self, pool: &Pool) -> Div {
        let stripes = pool.stripe_health();
        let telemetry = pool.telemetry;
        let column = |title: &'static str| {
            div()
                .flex()
                .flex_1()
                .flex_col()
                .min_w_0()
                .gap(px(3.))
                .px(px(12.))
                .py(px(9.))
                .line_height(px(17.))
                .border_r_1()
                .border_color(rgb(BORDER))
                .child(
                    div()
                        .truncate()
                        .text_size(px(10.))
                        .font_weight(FontWeight::BOLD)
                        .text_color(rgb(FAINT))
                        .child(title),
                )
        };

        let stripe_column = column("STRIPES")
            .child(bar(
                vec![
                    (stripes.healthy as f32, GOOD),
                    (stripes.rebuilding as f32, WARN),
                    (stripes.degraded as f32, BEYOND),
                    (stripes.unreadable as f32, BAD),
                ],
                6.,
            ))
            .child(key_value("total", format!("{}", stripes.total), TEXT))
            .child(key_value("healthy", format!("{}", stripes.healthy), GOOD))
            .child(key_value(
                "degraded",
                format!("{}", stripes.degraded),
                if stripes.degraded > 0 { BEYOND } else { DIM },
            ))
            .child(key_value(
                "rebuilding",
                format!("{}", stripes.rebuilding),
                if stripes.rebuilding > 0 { WARN } else { DIM },
            ))
            .child(key_value(
                "unreadable",
                format!("{}", stripes.unreadable),
                if stripes.unreadable > 0 { BAD } else { DIM },
            ))
            .child(key_value(
                "rot found",
                if pool.mode.is_read_only() {
                    "undetectable".to_string()
                } else {
                    format!("{}", pool.counters.rot_detected)
                },
                if pool.counters.rot_detected > 0 {
                    WARN
                } else {
                    DIM
                },
            ))
            .child(key_value(
                "rot healed",
                if pool.mode.is_read_only() {
                    "n/a".to_string()
                } else {
                    format!("{}", pool.counters.rot_healed)
                },
                if pool.counters.rot_healed > 0 {
                    GOOD
                } else {
                    DIM
                },
            ))
            .child(key_value(
                "rot lost",
                if pool.mode.is_read_only() {
                    "n/a".to_string()
                } else {
                    format!("{}", pool.counters.rot_unrecoverable)
                },
                if pool.counters.rot_unrecoverable > 0 {
                    BAD
                } else {
                    DIM
                },
            ));

        let metadata_column = match pool.metadata_stats() {
            MetadataStats::JsonSuperblock {
                generation,
                json_bytes,
                slot_limit_bytes,
                active_slot,
            } => {
                let share = json_bytes as f32 / slot_limit_bytes as f32;
                column("METADATA: 64 KiB JSON")
                    .child(bar(
                        vec![
                            (share, if share > 0.8 { BAD } else { WARN }),
                            (1. - share, 0x20242c),
                        ],
                        6.,
                    ))
                    .child(key_value("format", "OBR1SB01 JSON".to_string(), TEXT))
                    .child(key_value("slot", format!("{active_slot} (A/B CoW)"), TEXT))
                    .child(key_value("generation", format!("{generation}"), TEXT))
                    .child(key_value("map size", format!("{json_bytes} B"), WARN))
                    .child(key_value(
                        "slot limit",
                        format!("{slot_limit_bytes} B"),
                        DIM,
                    ))
                    .child(key_value(
                        "headroom",
                        format!("{:.0}%", (1. - share) * 100.),
                        if share > 0.8 { BAD } else { WARN },
                    ))
                    .child(key_value("vs OBR2", "B-tree, no cap".to_string(), FAINT))
            }
            MetadataStats::BTree {
                generation,
                depth,
                nodes,
                zlib_ratio_percent,
            } => column("METADATA: B-TREE")
                .child(bar(vec![(1., GOOD)], 6.))
                .child(key_value("format", "CoW B-tree".to_string(), TEXT))
                .child(key_value("depth", format!("{depth}"), TEXT))
                .child(key_value("nodes", format!("{nodes}"), TEXT))
                .child(key_value("generation", format!("{generation}"), TEXT))
                .child(key_value(
                    "zlib",
                    format!("{zlib_ratio_percent}% of raw"),
                    DIM,
                ))
                .child(key_value("slot limit", "none".to_string(), GOOD))
                .child(key_value("vs OBR1", "64 KiB JSON cap".to_string(), FAINT)),
            MetadataStats::LegacyTables {
                active_zones,
                lun_count,
            } => column("METADATA: LEGACY RO")
                .child(bar(vec![(1., GUARD)], 6.))
                .child(key_value("format", "CAT + ZoneTabl".to_string(), TEXT))
                .child(key_value("active zones", format!("{active_zones}"), TEXT))
                .child(key_value("LUNs", format!("{lun_count}"), TEXT))
                .child(key_value("updates", "never from here".to_string(), DIM))
                .child(key_value("opened", "O_RDONLY".to_string(), GUARD))
                .child(key_value("writes", "[LOCK] disabled".to_string(), BAD)),
        };

        let io_scale = match pool.mode {
            PoolMode::Obr2Native => 2000.,
            _ => 200.,
        };
        let io_column = column("THROUGHPUT")
            .child(bar(
                vec![
                    (telemetry.read_mbps as f32, USED),
                    (telemetry.write_mbps as f32, PARITY),
                    (
                        (io_scale * 2. - (telemetry.read_mbps + telemetry.write_mbps) as f32)
                            .max(0.),
                        0x20242c,
                    ),
                ],
                6.,
            ))
            .child(key_value(
                "read",
                format!("{} MB/s", telemetry.read_mbps),
                USED,
            ))
            .child(key_value(
                "write",
                if pool.mode.is_read_only() {
                    "[LOCK] 0 MB/s".to_string()
                } else {
                    format!("{} MB/s", telemetry.write_mbps)
                },
                PARITY,
            ))
            .child(key_value("iops", format!("{}", telemetry.iops), TEXT))
            .child(key_value(
                "commit",
                if pool.mode.is_read_only() {
                    "n/a".to_string()
                } else {
                    format!("{} ms", telemetry.commit_ms)
                },
                TEXT,
            ))
            .child(key_value(
                "checksum",
                if pool.mode.is_read_only() {
                    "none".to_string()
                } else {
                    "CRC32C/block".to_string()
                },
                DIM,
            ))
            .child(key_value(
                "trim pending",
                format_gb(pool.pending_trim_gb),
                DIM,
            ))
            .child(key_value(
                "vs",
                match pool.mode {
                    PoolMode::Obr2Native => "OBR1 ~0.1 GB/s".to_string(),
                    PoolMode::Obr1Compatible => "OBR2 ~1.8 GB/s".to_string(),
                    PoolMode::LegacyReadOnly => "reads only".to_string(),
                },
                FAINT,
            ));

        div()
            .flex()
            .flex_col()
            .flex_1()
            .min_w_0()
            .border_r_1()
            .border_color(rgb(BORDER))
            .child(panel_header(
                "STRIPE HEALTH + TELEMETRY",
                pool.mode.metadata_label().to_string(),
            ))
            .child(
                div()
                    .flex()
                    .flex_1()
                    .min_h_0()
                    .child(stripe_column)
                    .child(metadata_column)
                    .child(io_column),
            )
    }

    fn render_events(&self, pool: &Pool) -> Div {
        // Text that parses as a command is about to be run, not searched for.
        let filter = if parse_command(&self.command).is_ok() {
            String::new()
        } else {
            self.command.trim().to_lowercase()
        };
        let matches: Vec<_> = pool
            .events
            .iter()
            .rev()
            .filter(|event| {
                filter.is_empty()
                    || event.message.to_lowercase().contains(&filter)
                    || event.tag.to_lowercase().contains(&filter)
            })
            .take(120)
            .collect();
        let detail = if filter.is_empty() {
            format!("{} events, newest first", pool.events.len())
        } else {
            format!(
                "filter \"{filter}\": {} of {}",
                matches.len(),
                pool.events.len()
            )
        };
        div()
            .flex()
            .flex_col()
            .flex_1()
            .min_w_0()
            .child(panel_header("EVENT STREAM", detail))
            .child(
                div()
                    .id("deck-events")
                    .flex()
                    .flex_col()
                    .flex_1()
                    .min_h_0()
                    .overflow_y_scroll()
                    .px(px(12.))
                    .py(px(8.))
                    .gap(px(3.))
                    .children(matches.into_iter().map(|event| {
                        let (color, level) = match event.level {
                            EventLevel::Info => (DIM, "info "),
                            EventLevel::Ok => (GOOD, "ok   "),
                            EventLevel::Warn => (WARN, "warn "),
                            EventLevel::Error => (BAD, "error"),
                            EventLevel::Guard => (GUARD, "guard"),
                        };
                        div()
                            .flex()
                            .gap(px(10.))
                            .child(
                                div()
                                    .flex_none()
                                    .text_color(rgb(FAINT))
                                    .child(event.time.clone()),
                            )
                            .child(
                                div()
                                    .flex_none()
                                    .w(px(40.))
                                    .text_color(rgb(color))
                                    .child(level),
                            )
                            .child(
                                div()
                                    .flex_none()
                                    .w(px(66.))
                                    .text_color(rgb(color))
                                    .child(event.tag),
                            )
                            .child(
                                div()
                                    .flex_1()
                                    .min_w_0()
                                    .text_color(rgb(TEXT))
                                    .child(event.message.clone()),
                            )
                    })),
            )
    }

    fn render_status_bar(&self, state: &OpenDroboPrototypeState, pool: &Pool) -> Div {
        let cursor = self.cursor(pool);
        let message: AnyElement = match &self.status {
            Some((ok, message)) => div()
                .flex_1()
                .min_w_0()
                .truncate()
                .text_color(rgb(if *ok { GOOD } else { BAD }))
                .child(format!(
                    "{} {message}",
                    if *ok { "ok:" } else { "refused:" }
                ))
                .into_any_element(),
            None => div()
                .flex_1()
                .min_w_0()
                .truncate()
                .text_color(rgb(FAINT))
                .child("last result shows here")
                .into_any_element(),
        };
        div()
            .flex()
            .flex_none()
            .items_center()
            .h(px(24.))
            .px(px(10.))
            .border_t_1()
            .border_color(rgb(BORDER))
            .bg(rgb(PANEL))
            .text_size(px(11.))
            .child(
                div()
                    .flex()
                    .flex_1()
                    .flex_basis(px(0.))
                    .min_w_0()
                    .gap(px(14.))
                    .child(
                        div()
                            .flex_none()
                            .text_color(rgb(DIM))
                            .child(format!("{}  bay {cursor}", state.clock())),
                    )
                    .child(message),
            )
            // Keep the middle clear: the prototype switcher floats there.
            .child(div().flex_none().w(px(480.)))
            .child(
                div()
                    .flex()
                    .flex_1()
                    .flex_basis(px(0.))
                    .min_w_0()
                    .justify_end()
                    .child(div().truncate().text_color(rgb(DIM)).child(format!(
                        "{}  {}  {}",
                        pool.mode.label(),
                        pool.mode.backend_label(),
                        pool.filesystem
                    ))),
            )
    }
}

impl Render for VariantB {
    fn render(&mut self, window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let state = self.model.read(cx).clone();
        let mono: SharedString = cx.global::<Fonts>().mono.clone();
        let pool = state.pool();
        let blink_on = state.ticks.is_multiple_of(2);

        div()
            .id("variant-b")
            .key_context(DECK_CONTEXT)
            .track_focus(&self.focus)
            .on_action(cx.listener(|this, _: &FocusCommand, window, cx| {
                window.focus(&this.command_focus);
                cx.notify();
            }))
            .on_action(cx.listener(|this, _: &PoolUp, _, cx| this.move_pool(-1, cx)))
            .on_action(cx.listener(|this, _: &PoolDown, _, cx| this.move_pool(1, cx)))
            .on_action(cx.listener(|this, _: &BayLeft, _, cx| this.move_bay(-1, cx)))
            .on_action(cx.listener(|this, _: &BayRight, _, cx| this.move_bay(1, cx)))
            .on_action(cx.listener(|this, _: &Scrub, _, cx| this.run(Action::StartScrub, cx)))
            .on_action(cx.listener(|this, _: &InjectRot, _, cx| {
                let bay = this.cursor(this.model.read(cx).pool());
                this.run(
                    Action::InjectBitRot {
                        bay: Some(bay),
                        blocks: 3,
                    },
                    cx,
                )
            }))
            .on_action(cx.listener(|this, _: &ToggleLatch, _, cx| this.toggle_latch(cx)))
            .on_action(cx.listener(|this, _: &FailDrive, _, cx| {
                let bay = this.cursor(this.model.read(cx).pool());
                this.run(Action::FailBay(bay), cx)
            }))
            .on_action(cx.listener(|this, _: &AddDrive, _, cx| {
                this.run(
                    Action::AddDrive {
                        bay: None,
                        size_gb: 8000,
                    },
                    cx,
                )
            }))
            .on_action(cx.listener(|this, _: &Trim, _, cx| this.run(Action::Trim, cx)))
            .on_action(cx.listener(|this, _: &ToggleWhatIf, _, cx| {
                let bay = this.cursor(this.model.read(cx).pool());
                this.run(Action::ToggleWhatIf(bay), cx)
            }))
            .on_action(cx.listener(|this, _: &RedundancyUp, _, cx| this.step_redundancy(1, cx)))
            .on_action(cx.listener(|this, _: &RedundancyDown, _, cx| this.step_redundancy(-1, cx)))
            .on_action(cx.listener(|this, _: &ToggleSidebar, _, cx| {
                this.sidebar_open = !this.sidebar_open;
                cx.notify();
            }))
            .flex()
            .flex_col()
            .size_full()
            .bg(rgb(BG))
            .text_color(rgb(TEXT))
            .font_family(mono)
            .text_size(px(12.))
            .child(self.render_top_bar(pool, blink_on, window, cx))
            .child(
                div()
                    .flex()
                    .flex_1()
                    .min_h_0()
                    .child(self.render_sidebar(&state, cx))
                    .child(
                        div()
                            .flex()
                            .flex_col()
                            .flex_1()
                            .min_w_0()
                            .child(self.render_matrix(pool, cx))
                            .child(self.render_redundancy_strip(pool, cx))
                            .child(
                                div()
                                    .flex()
                                    .flex_none()
                                    .h(px(268.))
                                    // Room for the floating prototype switcher.
                                    .pb(px(40.))
                                    .border_t_1()
                                    .border_color(rgb(BORDER))
                                    .child(self.render_telemetry(pool))
                                    .child(self.render_events(pool)),
                            ),
                    ),
            )
            .child(self.render_status_bar(&state, pool))
    }
}
