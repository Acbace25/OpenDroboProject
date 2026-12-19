//! A single generic password avoids ever pairing a saved token with a host
//! from a separate, editable preferences file.
use opendrobo_app_core::connection::Connection;
use security_framework::passwords::{
    delete_generic_password, get_generic_password, set_generic_password,
};
use security_framework_sys::base::errSecItemNotFound;

const SERVICE: &str = "org.opendroboproject.OpenDrobo.connection";
const ACCOUNT: &str = "default";

pub(super) fn load() -> Result<Option<Connection>, &'static str> {
    match get_generic_password(SERVICE, ACCOUNT) {
        Ok(data) => Connection::decode(&data).map(Some),
        Err(e) if e.code() == errSecItemNotFound => Ok(None),
        Err(_) => Err("Couldn't read Keychain. Unlock it and allow OpenDrobo access, then retry."),
    }
}

pub(super) fn save(data: &[u8]) -> Result<(), &'static str> {
    set_generic_password(SERVICE, ACCOUNT, data)
        .map_err(|_| "The daemon responded, but Keychain didn't save the connection. Check access and try again.")
}

pub(super) fn forget() -> Result<(), &'static str> {
    match delete_generic_password(SERVICE, ACCOUNT) {
        Ok(()) => Ok(()),
        Err(e) if e.code() == errSecItemNotFound => Ok(()),
        Err(_) => Err("Couldn't remove the saved connection. Check Keychain access and try again."),
    }
}
