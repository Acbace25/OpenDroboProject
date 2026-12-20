//! Seamless themed titlebar and Catppuccin / Zed theme switcher popover.

use gpui::{
    BoxShadow, ClickEvent, Context, Div, FontWeight, MouseButton, SharedString, Stateful,
    WindowControlArea, div, point, prelude::*, px, rgb, rgba,
};
use opendrobo_app_core::theme::{ALL_THEMES, ThemeGroup};

use crate::bench_ui::HardwareBenchView;

impl HardwareBenchView {
    pub(crate) fn render_titlebar(&self, mono: &SharedString, cx: &mut Context<Self>) -> Div {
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
            .bg(rgb(if is_open {
                t.panel_hover
            } else {
                t.panel_raised
            }))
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
            .map(|row| {
                #[cfg(target_os = "macos")]
                let row = row.child(
                    div()
                        .id("connection-settings")
                        .mr(px(8.))
                        .px(px(10.))
                        .h(px(24.))
                        .flex()
                        .items_center()
                        .rounded(px(6.))
                        .border_1()
                        .border_color(rgb(t.hairline))
                        .bg(rgb(t.panel_raised))
                        .text_size(px(11.))
                        .text_color(rgb(t.ink))
                        .cursor_pointer()
                        .hover(move |s| s.border_color(rgb(t.accent)).bg(rgb(t.panel_hover)))
                        .child("Connection…")
                        .on_mouse_down(MouseButton::Left, |_, _, cx| cx.stop_propagation())
                        .on_click(cx.listener(|this, _, window, cx| {
                            this.theme_menu_open = false;
                            cx.notify();
                            window.dispatch_action(Box::new(crate::macos::Settings), cx);
                        })),
                );
                row
            })
            .child(theme_btn)
    }

    pub(crate) fn render_theme_menu(&self, cx: &mut Context<Self>) -> Stateful<Div> {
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
}
