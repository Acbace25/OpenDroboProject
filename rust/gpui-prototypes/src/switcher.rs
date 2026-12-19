//! PROTOTYPE — the floating variant switcher.
//!
//! A loud yellow-on-black pill pinned to the bottom centre of the window. It
//! is deliberately styled unlike all three variants so nobody mistakes it for
//! part of a design under evaluation.

use gpui::{
    App, BoxShadow, FontWeight, IntoElement, MouseButton, SharedString, Window, actions, div,
    point, prelude::*, px, rgb, rgba,
};

actions!(
    prototype,
    [
        NextVariant,
        PrevVariant,
        ShowVariantA,
        ShowVariantB,
        ShowVariantC,
        Quit
    ]
);

/// Key context of the prototype root. The switcher's bindings live here.
pub const ROOT_CONTEXT: &str = "OpenDroboPrototypes";
/// Key context of any focused text field. Switcher keys stand down inside it.
pub const TEXT_ENTRY_CONTEXT: &str = "TextEntry";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Variant {
    A,
    B,
    C,
}

impl Variant {
    pub const ALL: [Variant; 3] = [Variant::A, Variant::B, Variant::C];

    pub fn key(self) -> &'static str {
        match self {
            Variant::A => "A",
            Variant::B => "B",
            Variant::C => "C",
        }
    }

    pub fn name(self) -> &'static str {
        match self {
            Variant::A => "Hardware Bench",
            Variant::B => "Command Deck",
            Variant::C => "Storage Flow",
        }
    }

    pub fn next(self) -> Variant {
        match self {
            Variant::A => Variant::B,
            Variant::B => Variant::C,
            Variant::C => Variant::A,
        }
    }

    pub fn prev(self) -> Variant {
        match self {
            Variant::A => Variant::C,
            Variant::B => Variant::A,
            Variant::C => Variant::B,
        }
    }

    /// Parse `a`, `B`, `3`, `hardware-bench`, ... from the command line.
    pub fn from_arg(arg: &str) -> Option<Variant> {
        match arg.trim().to_lowercase().as_str() {
            "a" | "1" | "bench" | "hardware-bench" => Some(Variant::A),
            "b" | "2" | "deck" | "command-deck" => Some(Variant::B),
            "c" | "3" | "flow" | "storage-flow" => Some(Variant::C),
            _ => None,
        }
    }
}

const YELLOW: u32 = 0xffe14a;
const BLACK: u32 = 0x0a0a0a;

fn arrow(id: &'static str, glyph: &'static str, forward: bool) -> impl IntoElement {
    div()
        .id(id)
        .flex()
        .items_center()
        .justify_center()
        .w(px(34.))
        .h(px(30.))
        .rounded(px(15.))
        .text_size(px(17.))
        .text_color(rgb(YELLOW))
        .cursor_pointer()
        // Hover changes fill only: GPUI lays text out with the base style, so
        // a hover refinement cannot recolour the glyph.
        .hover(|style| style.bg(rgba(0xffe14a38)))
        .active(|style| style.bg(rgba(0xffe14a66)))
        .child(glyph)
        .on_click(move |_, window: &mut Window, cx: &mut App| {
            if forward {
                window.dispatch_action(Box::new(NextVariant), cx);
            } else {
                window.dispatch_action(Box::new(PrevVariant), cx);
            }
        })
}

/// The pill itself. `mono` is the monospace family picked at startup.
pub fn switcher_pill(active: Variant, mono: SharedString) -> impl IntoElement {
    let pill = div()
        .flex()
        .items_center()
        .gap(px(4.))
        .p(px(4.))
        .rounded(px(22.))
        .bg(rgb(BLACK))
        .border_2()
        .border_color(rgb(YELLOW))
        .shadow(vec![
            BoxShadow {
                color: rgba(0x000000aa).into(),
                offset: point(px(0.), px(10.)),
                blur_radius: px(28.),
                spread_radius: px(0.),
            },
            BoxShadow {
                color: rgba(0xffe14a40).into(),
                offset: point(px(0.), px(0.)),
                blur_radius: px(0.),
                spread_radius: px(4.),
            },
        ])
        .font_family(mono)
        // Swallow clicks so the design underneath never sees them.
        .occlude()
        .on_mouse_down(MouseButton::Left, |_, _, cx| cx.stop_propagation())
        .child(
            div()
                .px(px(9.))
                .h(px(30.))
                .flex()
                .items_center()
                .rounded(px(15.))
                .bg(rgb(YELLOW))
                .text_color(rgb(BLACK))
                .text_size(px(10.))
                .font_weight(FontWeight::BOLD)
                .child("PROTOTYPE"),
        )
        .child(arrow("switcher-prev", "←", false))
        .child(
            div()
                .w(px(206.))
                .flex()
                .justify_center()
                .text_size(px(14.))
                .font_weight(FontWeight::BOLD)
                .text_color(rgb(YELLOW))
                .child(format!("{}: {}", active.key(), active.name())),
        )
        .child(arrow("switcher-next", "→", true))
        .child(div().flex().gap(px(2.)).pr(px(4.)).children(
            Variant::ALL.into_iter().enumerate().map(|(ix, variant)| {
                let is_active = variant == active;
                div()
                    .id(("switcher-key", ix))
                    .w(px(22.))
                    .h(px(22.))
                    .flex()
                    .items_center()
                    .justify_center()
                    .rounded(px(5.))
                    .text_size(px(11.))
                    .font_weight(FontWeight::BOLD)
                    .cursor_pointer()
                    .border_1()
                    .border_color(rgb(YELLOW))
                    .when(is_active, |el| el.bg(rgb(YELLOW)).text_color(rgb(BLACK)))
                    .when(!is_active, |el| {
                        el.text_color(rgb(YELLOW))
                            .hover(|style| style.bg(rgba(0xffe14a33)))
                    })
                    .child(format!("{}", ix + 1))
                    .on_click(move |_, window: &mut Window, cx: &mut App| match variant {
                        Variant::A => window.dispatch_action(Box::new(ShowVariantA), cx),
                        Variant::B => window.dispatch_action(Box::new(ShowVariantB), cx),
                        Variant::C => window.dispatch_action(Box::new(ShowVariantC), cx),
                    })
            }),
        ));

    // Full-width, zero-interaction row that only centres the pill.
    div()
        .absolute()
        .left_0()
        .right_0()
        .bottom(px(16.))
        .flex()
        .justify_center()
        .child(pill)
}
