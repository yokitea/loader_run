mod vaccine;

#[tauri::command]
fn vaccine_stamp(file_path: String) -> Result<String, String> {
    vaccine::stamp(&file_path)
}

#[tauri::command]
fn vaccine_restore(file_path: String, parity_path: String) -> Result<String, String> {
    vaccine::restore(&file_path, &parity_path)
}

#[tauri::command]
fn greet(name: &str) -> String {
    format!("Hello, {}! You've been greeted from Rust!", name)
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .invoke_handler(tauri::generate_handler![greet, vaccine_stamp, vaccine_restore])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
