//! Pool selector tags, physical Drobo chassis bezel, bay latches, LEDs, and legend.

use gpui::{
    AnyElement, BoxShadow, ClickEvent, Context, Div, FontWeight, SharedString, div,
    linear_color_stop, linear_gradient, point, prelude::*, px, rgb, rgba,
};
use opendrobo_app_core::store::ConnectionState;
use opendrobo_proto::{BaySlot, BayStatus, BenchAction, PoolMode, PoolSnapshot, format_bytes};

use crate::bench_ui::{
    CHASSIS, HardwareBenchView, SLOT, glow, health_hex, latch_for, led_light, padlock,
};

impl HardwareBenchView {
    pub(crate) fn render_tags(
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

    pub(crate) fn render_bay(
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
        let latch_disabled = pool.mode.is_read_only() || !pool.allow_demo_actions;
        let present = matches!(bay.status, BayStatus::Healthy | BayStatus::Warning);
        let (mut latch_label, latch_action, latch_inviting) = latch_for(bay);
        if latch_disabled {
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
            .when(latch_disabled, |latch| {
                latch
                    .cursor_not_allowed()
                    .bg(rgb(0x121214))
                    .border_color(rgb(0x26262b))
                    .text_color(rgb(0x5b5b63))
                    .child(padlock(0x5b5b63))
            })
            .when(!latch_disabled && latch_inviting, |latch| {
                let accent = t.accent;
                latch
                    .cursor_pointer()
                    .bg(rgba((accent << 8) | 0x26))
                    .border_color(rgb(accent))
                    .text_color(rgb(accent))
                    .hover(move |style| style.bg(rgba((accent << 8) | 0x55)))
                    .active(move |style| style.bg(rgba((accent << 8) | 0x80)))
            })
            .when(!latch_disabled && !latch_inviting, |latch| {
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
            .when(!latch_disabled, |latch| {
                latch.on_click(cx.listener(move |this, _: &ClickEvent, _, cx| {
                    cx.stop_propagation();
                    this.selected_bay = Some((pool_ix, index));
                    this.dispatch(latch_action.clone(), cx);
                }))
            });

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

    pub(crate) fn render_chassis(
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
                        self.render_bay(pool_ix, pool, bay, compact, blink_on, mono, cx)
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

    pub(crate) fn render_legend(&self, pool: &PoolSnapshot) -> Div {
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
}
