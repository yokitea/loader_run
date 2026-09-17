use serde_json::Value as JsonValue;

#[tauri::command]
pub fn decklink_list_devices() -> Result<JsonValue, String> {
    vf_decklink::list_devices()
}

#[tauri::command]
pub fn decklink_start(
    device_index: i32,
    display_mode: String,
    video_path: Option<String>,
    time: Option<f64>,
) -> Result<(), String> {
    vf_decklink::start_playout(
        device_index,
        &display_mode,
        video_path.as_deref(),
        time.unwrap_or(0.0),
        9099,
        true,
    )
}

#[tauri::command]
pub fn decklink_stop() -> Result<(), String> {
    vf_decklink::stop_playout()
}

#[tauri::command]
pub fn decklink_update_grade(grade_payload: JsonValue) -> Result<(), String> {
    vf_decklink::send_grade_update(&grade_payload)
}

#[tauri::command]
pub fn decklink_send_transport(payload: JsonValue) -> Result<(), String> {
    vf_decklink::send_transport(&payload)
}

#[tauri::command]
pub fn decklink_push_frame(frame_bytes: Vec<u8>) -> Result<(), String> {
    vf_decklink::push_frame(&frame_bytes)
}

#[tauri::command]
pub fn decklink_get_status() -> Result<JsonValue, String> {
    Ok(vf_decklink::get_playout_status())
}
