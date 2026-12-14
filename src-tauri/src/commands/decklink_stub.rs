//! Base-build stubs for the DeckLink command surface.
//!
//! The public 2.0.0 build compiles the real module out. These stubs keep the
//! Tauri handler list stable so the frontend gets a clear error instead of an
//! "unknown command" panic if a Pro control is ever reached.

use serde_json::Value;

const MESSAGE: &str = "LoaderFlow Pro feature: DeckLink is not available in this build.";

fn unsupported<T>() -> Result<T, String> {
    Err(MESSAGE.to_string())
}

#[tauri::command]
pub fn decklink_list_devices() -> Result<Value, String> {
    unsupported()
}

#[tauri::command]
pub fn decklink_start() -> Result<Value, String> {
    unsupported()
}

#[tauri::command]
pub fn decklink_stop() -> Result<Value, String> {
    unsupported()
}

#[tauri::command]
pub fn decklink_play() -> Result<Value, String> {
    unsupported()
}

#[tauri::command]
pub fn decklink_pause() -> Result<Value, String> {
    unsupported()
}

#[tauri::command]
pub fn decklink_seek() -> Result<Value, String> {
    unsupported()
}

#[tauri::command]
pub fn decklink_speed() -> Result<Value, String> {
    unsupported()
}

#[tauri::command]
pub fn decklink_sync() -> Result<Value, String> {
    unsupported()
}

#[tauri::command]
pub fn decklink_update_grade() -> Result<Value, String> {
    unsupported()
}

#[tauri::command]
pub fn decklink_send_transport() -> Result<Value, String> {
    unsupported()
}

#[tauri::command]
pub fn decklink_push_frame() -> Result<Value, String> {
    unsupported()
}

#[tauri::command]
pub fn decklink_get_status() -> Result<Value, String> {
    unsupported()
}

#[tauri::command]
pub fn open_native_quick_cdl() -> Result<Value, String> {
    unsupported()
}
