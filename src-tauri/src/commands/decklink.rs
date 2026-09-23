use serde_json::json;
use serde_json::Value as JsonValue;

#[tauri::command]
pub async fn decklink_list_devices() -> Result<JsonValue, String> {
    Ok(vf_decklink::list_devices_session())
}

#[tauri::command]
pub async fn decklink_start(payload: JsonValue) -> Result<JsonValue, String> {
    vf_decklink::start_playout_full(&payload)
}

#[tauri::command]
pub async fn decklink_stop() -> Result<JsonValue, String> {
    vf_decklink::stop_playout()?;
    Ok(json!({ "ok": true, "status": "stopped" }))
}

#[tauri::command]
pub async fn decklink_play(payload: JsonValue) -> Result<JsonValue, String> {
    Ok(vf_decklink::play(&payload))
}

#[tauri::command]
pub async fn decklink_pause(payload: JsonValue) -> Result<JsonValue, String> {
    Ok(vf_decklink::pause(&payload))
}

#[tauri::command]
pub async fn decklink_seek(payload: JsonValue) -> Result<JsonValue, String> {
    Ok(vf_decklink::seek(&payload))
}

#[tauri::command]
pub async fn decklink_speed(payload: JsonValue) -> Result<JsonValue, String> {
    Ok(vf_decklink::speed(&payload))
}

#[tauri::command]
pub async fn decklink_sync(payload: JsonValue) -> Result<JsonValue, String> {
    Ok(vf_decklink::sync(&payload))
}

#[tauri::command]
pub async fn decklink_update_grade(payload: JsonValue) -> Result<JsonValue, String> {
    Ok(vf_decklink::update_grade(&payload))
}

#[tauri::command]
pub async fn decklink_send_transport(payload: JsonValue) -> Result<JsonValue, String> {
    Ok(vf_decklink::send_transport_endpoint(&payload))
}

#[tauri::command]
pub async fn decklink_push_frame(frame_bytes: Vec<u8>) -> Result<(), String> {
    vf_decklink::push_frame(&frame_bytes)
}

#[tauri::command]
pub async fn decklink_get_status() -> Result<JsonValue, String> {
    Ok(vf_decklink::get_status())
}