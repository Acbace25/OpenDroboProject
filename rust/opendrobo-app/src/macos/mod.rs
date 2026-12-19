//! The window owns one session at a time. Each successful switch replaces the
//! entire bench, so late polls can't update the new daemon or its selections.
mod keychain;
mod sheet;

use crate::{AppRoot, Quit};
use gpui::{
    App, Context, Entity, FocusHandle, Focusable, KeyBinding, Menu, MenuItem, OsAction, Window,
    actions, div, prelude::*, px, rgb,
};
use opendrobo_app_core::{connection::Connection, store::BenchStore, theme::Theme};
use std::io::{IsTerminal, Read};

actions!(opendrobo_app, [Settings, Cut, Copy, Paste, SelectAll]);

pub(super) fn install_menu(cx: &mut App) {
    cx.bind_keys([
        KeyBinding::new("cmd-,", Settings, None),
        KeyBinding::new("cmd-x", Cut, None),
        KeyBinding::new("cmd-c", Copy, None),
        KeyBinding::new("cmd-v", Paste, None),
        KeyBinding::new("cmd-a", SelectAll, None),
    ]);
    cx.set_menus(vec![
        Menu {
            name: "OpenDrobo".into(),
            items: vec![
                MenuItem::action("Connection Settings…", Settings),
                MenuItem::separator(),
                MenuItem::action("Quit OpenDrobo", Quit),
            ],
        },
        Menu {
            name: "Edit".into(),
            items: vec![
                MenuItem::os_action("Cut", Cut, OsAction::Cut),
                MenuItem::os_action("Copy", Copy, OsAction::Copy),
                MenuItem::os_action("Paste", Paste, OsAction::Paste),
                MenuItem::os_action("Select All", SelectAll, OsAction::SelectAll),
            ],
        },
    ]);
}

/// For provisioning from a pipe: don't pass the token on the command line or
/// read an existing OPENDROBO_TOKEN intended for a different host.
pub(super) fn save_from_stdin(address: Option<&str>) -> Result<(), &'static str> {
    let address = address.ok_or("Specify a daemon with --remote.")?;
    if std::io::stdin().is_terminal() {
        return Err("Pipe the token on stdin or use Connection Settings in the app.");
    }
    let mut token = String::new();
    std::io::stdin()
        .take(4099)
        .read_to_string(&mut token)
        .map_err(|_| "Couldn't read token.")?;
    if token.ends_with('\n') {
        token.pop();
        if token.ends_with('\r') {
            token.pop();
        }
    }
    Connection::new(address, token)?.connect_and_save(keychain::save)?;
    Ok(())
}

enum Request {
    Restore,
    LocalOnce,
    Connect(String, String),
    Forget,
}

fn local() -> Result<BenchStore, &'static str> {
    BenchStore::open_local_sandbox(&opendrobo_daemon::default_sandbox_dir("app"), false).map_err(
        |_| "Couldn't open the sandbox. Check whether another OpenDrobo window is using it.",
    )
}

impl Request {
    // None keeps the existing session and its exclusive sandbox locks.
    fn run(self, already_local: bool) -> Result<Option<BenchStore>, &'static str> {
        match self {
            Self::LocalOnce => local().map(Some),
            Self::Restore => match keychain::load()? {
                None => local().map(Some),
                Some(profile) => profile.connect().map(Some),
            },
            Self::Connect(address, token) if token.is_empty() => keychain::load()?
                .ok_or("Enter the daemon's bearer token.")?
                .retry(&address)
                .map(Some),
            Self::Connect(address, token) => Connection::new(&address, token.trim().to_owned())?
                .connect_and_save(keychain::save)
                .map(Some),
            Self::Forget => {
                let store = if already_local {
                    None
                } else {
                    Some(local().map_err(|_| "Couldn't open the local sandbox. The saved connection was kept. Close other sandbox windows and try again.")?)
                };
                keychain::forget()?;
                Ok(store)
            }
        }
    }
}

pub(super) struct MacRoot {
    session: Option<Entity<AppRoot>>,
    theme: &'static Theme,
    focus: FocusHandle,
    draft: Option<String>,
    busy: bool,
    editing: bool,
    error: Option<&'static str>,
}

impl MacRoot {
    pub(super) fn new(
        store: Option<BenchStore>,
        title: String,
        theme: &'static Theme,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) -> Self {
        let mut root = Self {
            session: None,
            theme,
            focus: cx.focus_handle(),
            draft: None,
            busy: false,
            editing: false,
            error: None,
        };
        if let Some(store) = store {
            root.install(store, title, window, cx);
        } else {
            window.focus(&root.focus);
            root.start(Request::Restore, window, cx);
        }
        root
    }

    fn install(
        &mut self,
        store: BenchStore,
        title: String,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) {
        let store = cx.new(|_| store);
        window.set_window_title(&title);
        self.session = Some(cx.new(|cx| AppRoot::new(store, title, self.theme, window, cx)));
    }

    fn ready(&self, cx: &mut Context<Self>) -> bool {
        if self.busy || self.editing {
            return false;
        }
        if let Some(session) = &self.session {
            let view = session.read(cx).bench.clone();
            if view.read(cx).remote_action_in_flight {
                view.update(cx, |v, cx| {
                    v.notice = Some((
                        false,
                        "Wait for the current action to finish before switching connections."
                            .into(),
                    ));
                    cx.notify();
                });
                return false;
            }
        }
        true
    }

    fn settings(&mut self, _: &Settings, window: &mut Window, cx: &mut Context<Self>) {
        if !self.ready(cx) {
            return;
        }
        if let Some(session) = &self.session {
            self.theme = session.read(cx).bench.read(cx).theme;
        }
        let draft = self.draft.clone();
        let error = self.error;
        self.editing = true;
        // Read fresh metadata only when the user opens Settings (including
        // from a CLI session). Never populate the secure field from Keychain.
        cx.spawn_in(window, async move |this, cx| {
            let saved = cx
                .background_executor()
                .spawn(async { keychain::load().map(|item| item.map(|c| c.address().to_owned())) })
                .await;
            let (address, can_forget, error) = match saved {
                Ok(address) => {
                    let exists = address.is_some();
                    (address, exists, error)
                }
                Err(message) => (None, true, Some(message)),
            };
            let answer = match sheet::present(
                draft.as_deref().or(address.as_deref()).unwrap_or_default(),
                address.is_some(),
                can_forget,
                error,
            ) {
                Some(reply) => reply.await.ok(),
                None => None,
            };
            let _ = this.update_in(cx, |root, window, cx| {
                root.editing = false;
                if let Some(request) = answer {
                    root.start(request, window, cx);
                } else {
                    root.draft = None;
                    if root.session.is_some() {
                        root.error = None;
                    }
                }
            });
        })
        .detach();
    }

    fn start(&mut self, request: Request, window: &mut Window, cx: &mut Context<Self>) {
        // A remote action may have started while the Keychain read was pending.
        if !self.ready(cx) {
            return;
        }
        self.busy = true;
        self.error = None;
        let already_local = self
            .session
            .as_ref()
            .is_some_and(|session| !session.read(cx).bench.read(cx).is_remote(cx));
        // Remember a valid attempted address after a failed authentication,
        // but not arbitrary invalid input (which might include credentials).
        self.draft = match &request {
            Request::Connect(address, _) => opendrobo_app_core::connection::endpoint(address).ok(),
            _ => None,
        };
        cx.notify();
        cx.spawn_in(window, async move |this, cx| {
            let result = cx
                .background_executor()
                .spawn(async move { request.run(already_local) })
                .await;
            let _ = this.update_in(cx, |root, window, cx| {
                root.busy = false;
                if result.is_ok() {
                    root.draft = None;
                }
                match result {
                    Ok(None) => {
                        if let Some(session) = &root.session {
                            let view = session.read(cx).bench.clone();
                            window.focus(&view.focus_handle(cx));
                            view.update(cx, |v, cx| {
                                v.notice = Some((
                                    true,
                                    "Removed the saved connection from Keychain.".into(),
                                ));
                                cx.notify();
                            });
                        }
                    }
                    Ok(Some(store)) => {
                        let mut title = "OpenDrobo — Hardware Bench".to_string();
                        if let Some(client) = store.remote_client() {
                            title.push_str(&format!(" ({})", client.base_url));
                        }
                        root.install(store, title, window, cx);
                    }
                    Err(message) => {
                        root.error = Some(message);
                        if let Some(session) = &root.session {
                            let view = session.read(cx).bench.clone();
                            window.focus(&view.focus_handle(cx));
                            view.update(cx, |v, cx| {
                                v.notice = Some((false, message.into()));
                                cx.notify();
                            });
                            root.settings(&Settings, window, cx);
                        }
                    }
                }
                cx.notify();
            });
        })
        .detach();
    }
}

impl Render for MacRoot {
    fn render(&mut self, _: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let root = div()
            .size_full()
            .track_focus(&self.focus)
            .on_action(cx.listener(Self::settings));
        if !self.busy {
            if let Some(session) = &self.session {
                return root.child(session.clone());
            }
        }
        let t = self.theme;
        root.flex()
            .flex_col()
            .items_center()
            .justify_center()
            .gap(px(16.))
            .bg(rgb(t.bench_top))
            .text_color(rgb(t.ink))
            .child(div().text_xl().child("OpenDrobo"))
            .child(self.error.unwrap_or("Opening connection…"))
            .when(self.error.is_some(), |root| {
                root.child(
                    div()
                        .flex()
                        .gap(px(18.))
                        .child(
                            div()
                                .id("retry")
                                .cursor_pointer()
                                .text_color(rgb(t.accent))
                                .child("Retry")
                                .on_click(cx.listener(|this, _, window, cx| {
                                    this.start(Request::Restore, window, cx)
                                })),
                        )
                        .child(
                            div()
                                .id("local-once")
                                .cursor_pointer()
                                .text_color(rgb(t.accent))
                                .child("Use local sandbox once")
                                .on_click(cx.listener(|this, _, window, cx| {
                                    this.start(Request::LocalOnce, window, cx)
                                })),
                        )
                        .child(
                            div()
                                .id("edit")
                                .cursor_pointer()
                                .text_color(rgb(t.accent))
                                .child("Connection settings…")
                                .on_click(cx.listener(|this, _, window, cx| {
                                    this.settings(&Settings, window, cx)
                                })),
                        ),
                )
            })
    }
}
