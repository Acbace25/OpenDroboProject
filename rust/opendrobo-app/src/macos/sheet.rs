//! AppKit owns text editing, secure input and keyboard navigation. A sheet
//! completes asynchronously; never run a nested event loop inside GPUI.
use super::Request;
use block2::RcBlock;
use futures_channel::oneshot;
use objc2::{MainThreadMarker, MainThreadOnly};
use objc2_app_kit::{
    NSAlert, NSAlertFirstButtonReturn, NSAlertStyle, NSAlertThirdButtonReturn, NSApplication,
    NSSecureTextField, NSTextField, NSView,
};
use objc2_foundation::{NSPoint, NSRect, NSSize, NSString};
use std::cell::Cell;

pub(super) fn present(
    address: &str,
    saved: bool,
    can_forget: bool,
    error: Option<&str>,
) -> Option<oneshot::Receiver<Request>> {
    let mtm = MainThreadMarker::new()?;
    let app = NSApplication::sharedApplication(mtm);
    // SAFETY: Access the app's sole main window on the main thread, even if
    // it stopped being key while the connection was pending.
    let parent = app.keyWindow().or_else(|| unsafe { app.mainWindow() })?;
    let (tx, rx) = oneshot::channel();
    let frame = |y, height| NSRect::new(NSPoint::new(0., y), NSSize::new(358., height));
    let hint = "Use a trusted Tailscale address. HTTP alone isn't encrypted. After a successful connection, OpenDrobo replaces the saved connection in Keychain and reconnects on launch.";
    let info = match error {
        Some(message) => format!("{message}\n\n{hint}"),
        None => hint.to_owned(),
    };
    // SAFETY: All AppKit objects are initialized and used on the main thread.
    // AppKit retains the sheet and copies the completion block until dismissal.
    // The block owns the two fields, and only sends owned Rust strings to GPUI.
    unsafe {
        let alert = NSAlert::new(mtm);
        alert.setAlertStyle(NSAlertStyle::Informational);
        alert.setMessageText(&NSString::from_str("Connection settings"));
        alert.setInformativeText(&NSString::from_str(&info));
        let form = NSView::initWithFrame(NSView::alloc(mtm), frame(0., 124.));
        for (text, y) in [("Daemon address", 103.), ("Bearer token", 44.)] {
            let label = NSTextField::labelWithString(&NSString::from_str(text), mtm);
            label.setFrame(frame(y, 19.));
            form.addSubview(&label);
        }
        let host = NSTextField::initWithFrame(NSTextField::alloc(mtm), frame(75., 26.));
        host.setUsesSingleLineMode(true);
        host.setPlaceholderString(Some(&NSString::from_str("server.tailnet.ts.net:9085")));
        host.setStringValue(&NSString::from_str(address));
        let token =
            NSSecureTextField::initWithFrame(NSSecureTextField::alloc(mtm), frame(16., 26.));
        token.setUsesSingleLineMode(true);
        token.setPlaceholderString(Some(&NSString::from_str(if saved {
            "Leave blank to reuse for the same address"
        } else {
            "Paste your daemon token"
        })));
        form.addSubview(&host);
        form.addSubview(&token);
        host.setNextKeyView(Some(&token));
        alert.setAccessoryView(Some(&form));
        alert.addButtonWithTitle(&NSString::from_str("Connect & Save"));
        alert
            .addButtonWithTitle(&NSString::from_str("Cancel"))
            .setKeyEquivalent(&NSString::from_str("\u{1b}"));
        if can_forget {
            alert
                .addButtonWithTitle(&NSString::from_str("Forget & Use Local"))
                .setHasDestructiveAction(true);
        }
        alert.window().setInitialFirstResponder(Some(&host));
        let tx = Cell::new(Some(tx));
        let callback = RcBlock::new(move |response: isize| {
            let Some(tx) = tx.take() else { return };
            if response == NSAlertFirstButtonReturn {
                let _ = tx.send(Request::Connect(
                    host.stringValue().to_string(),
                    token.stringValue().to_string(),
                ));
            } else if can_forget && response == NSAlertThirdButtonReturn {
                let _ = tx.send(Request::Forget);
            }
        });
        alert.beginSheetModalForWindow_completionHandler(&parent, Some(&callback));
    }
    Some(rx)
}
