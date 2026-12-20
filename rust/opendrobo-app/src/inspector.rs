//! Right-hand inspector panel: capacity breakdown, selected bay details, action bench, and engine log.

use gpui::{
    ClickEvent, Context, Div, FontWeight, SharedString, Stateful, div, prelude::*, px, relative,
    rgb, rgba,
};
use opendrobo_proto::{
    BayStatus, BenchAction, LogLevel, PoolMode, PoolSnapshot, format_bytes, redundancy_name,
};

use crate::bench_ui::{HardwareBenchView, bench_button, padlock, property, section_title};

impl HardwareBenchView {
    pub(crate) fn render_capacity(&self, pool: &PoolSnapshot, mono: &SharedString) -> Div {
        let t = self.theme;
        let cap = pool.capacity;
        let raw = cap.raw_bytes.max(1) as f32;
        let part =
            |bytes: u64, color: u32| div().h_full().w(relative(bytes as f32 / raw)).bg(rgb(color));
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

    pub(crate) fn render_selection(
        &self,
        pool: &PoolSnapshot,
        pool_ix: usize,
        mono: &SharedString,
        cx: &mut Context<Self>,
    ) -> Div {
        let t = self.theme;
        let demo_locked = pool.mode.is_read_only() || !pool.allow_demo_actions;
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
                let short_du: String = du.chars().take(16).collect();
                rows.push(property("Disk UUID", short_du, Some(mono.clone()), t));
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
            let mut push =
                |id: &'static str, label: &'static str, accent: u32, action: BenchAction| {
                    let btn = bench_button((id, index), label, None, accent, demo_locked, t).when(
                        !demo_locked,
                        |btn| {
                            btn.on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                                this.dispatch(action.clone(), cx)
                            }))
                        },
                    );
                    actions.push(btn);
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
                    push(
                        "reinsert",
                        "Reinsert & rebuild",
                        t.accent,
                        BenchAction::ReinsertBay(index),
                    );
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

    pub(crate) fn render_bench(&self, pool: &PoolSnapshot, cx: &mut Context<Self>) -> Div {
        let t = self.theme;
        let locked = pool.mode.is_read_only();
        let demo_locked = locked || !pool.allow_demo_actions;
        let has_empty = pool.bays.iter().any(|b| b.status == BayStatus::Empty);
        let is_physical = pool.mode == PoolMode::PhysicalReadOnly;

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
        .when(!locked, |btn| {
            btn.on_click(cx.listener(|this, _: &ClickEvent, _, cx| {
                this.dispatch(BenchAction::ScrubAndHeal, cx)
            }))
        });

        let rot = bench_button(
            "bench-rot",
            "Bit-rot test",
            Some(if locked {
                "writes locked off".to_string()
            } else if !pool.allow_demo_actions {
                "sandbox bench only".to_string()
            } else {
                format!(
                    "{} found · {} healed",
                    pool.total_rot_detected, pool.total_rot_healed
                )
            }),
            t.purple,
            demo_locked,
            t,
        )
        .when(!demo_locked, |btn| {
            btn.on_click(cx.listener(|this, _: &ClickEvent, _, cx| {
                this.dispatch(BenchAction::InjectBitRot { bay: None }, cx)
            }))
        });

        let write_btn = bench_button(
            "bench-write",
            "Write +4 stripes",
            Some(if is_physical {
                "writes locked off".to_string()
            } else if !pool.allow_demo_actions && !locked {
                "sandbox bench only".to_string()
            } else {
                format!("{} allocated", pool.summary.allocated_stripes)
            }),
            t.blue,
            demo_locked,
            t,
        )
        .when(!demo_locked, |btn| {
            btn.on_click(cx.listener(|this, _: &ClickEvent, _, cx| {
                this.dispatch(BenchAction::WriteSampleData, cx)
            }))
        });

        let trim_or_add = if has_empty {
            bench_button(
                "bench-add",
                "Add bay (+2 MiB)",
                Some(if is_physical {
                    "physical chassis locked".to_string()
                } else if !pool.allow_demo_actions && !locked {
                    "sandbox bench only".to_string()
                } else {
                    "expand & rebalance".to_string()
                }),
                t.accent,
                demo_locked,
                t,
            )
            .when(!demo_locked, |btn| {
                btn.on_click(cx.listener(|this, _: &ClickEvent, _, cx| {
                    this.dispatch(
                        BenchAction::AddBay {
                            bay: None,
                            size_kb: 2048,
                        },
                        cx,
                    )
                }))
            })
        } else {
            bench_button(
                "bench-trim",
                "TRIM stripes",
                Some(if is_physical {
                    "physical chassis locked".to_string()
                } else if !pool.allow_demo_actions && !locked {
                    "sandbox bench only".to_string()
                } else {
                    "reclaim CoW chunks".to_string()
                }),
                t.accent,
                demo_locked,
                t,
            )
            .when(!demo_locked, |btn| {
                btn.on_click(cx.listener(|this, _: &ClickEvent, _, cx| {
                    this.dispatch(BenchAction::TrimSampleData, cx)
                }))
            })
        };

        let relayout = div()
            .flex()
            .gap(px(5.))
            .children(pool.relayout_options.iter().map(|&(red_t, cap)| {
                let current = red_t == pool.summary.configured_redundancy;
                let max_t = pool.mode.max_redundancy();
                let reachable = !locked && red_t <= max_t && cap.supported;
                let clickable = reachable && !current;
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
                    .when(clickable, |cell| {
                        cell.cursor_pointer()
                            .bg(rgb(t.panel_raised))
                            .border_color(rgb(t.hairline))
                            .hover(move |style| style.border_color(rgb(accent)))
                    })
                    .when(!current && !clickable, |cell| {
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
                    .when(clickable, |cell| {
                        cell.on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                            this.dispatch(BenchAction::SetRedundancy(red_t), cx)
                        }))
                    })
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

    pub(crate) fn render_log(&self, pool: &PoolSnapshot, mono: &SharedString) -> Div {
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
