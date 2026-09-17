mod commands;

#[cfg(target_os = "macos")]
extern "C" {
    fn init_native_viewport(ns_window_ptr: *mut std::ffi::c_void);
    fn update_native_viewport_rect(x: f64, y: f64, width: f64, height: f64);
    fn get_native_viewport_frame(out_rgb: *mut u8, out_w: i32, out_h: i32, out_frame_idx: *mut u64) -> bool;
}

#[tauri::command]
fn update_viewport_rect_command(x: f64, y: f64, width: f64, height: f64) -> Result<(), String> {
    #[cfg(target_os = "macos")]
    unsafe {
        update_native_viewport_rect(x, y, width, height);
    }
    #[cfg(not(target_os = "macos"))]
    {
        let _ = (x, y, width, height);
    }
    Ok(())
}

#[tauri::command]
fn get_active_telemetry_frame_command(width: Option<i32>, height: Option<i32>) -> Result<serde_json::Value, String> {
    let w = width.unwrap_or(240).clamp(16, 1920);
    let h = height.unwrap_or(135).clamp(9, 1080);
    let total_bytes = (w * h * 3) as usize;
    let mut buf = vec![0u8; total_bytes];
    let mut frame_idx: u64 = 0;

    #[cfg(target_os = "macos")]
    {
        unsafe {
            if get_native_viewport_frame(buf.as_mut_ptr(), w, h, &mut frame_idx) {
                return Ok(serde_json::json!({
                    "width": w,
                    "height": h,
                    "frameIndex": frame_idx,
                    "rgb": buf
                }));
            }
        }
    }

    Err("No active native hardware frame available".to_string())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_process::init())
        .setup(|app| {
            #[cfg(target_os = "macos")]
            {
                use tauri::Manager;
                if let Some(window) = app.get_webview_window("main") {
                    if let Ok(ns_win) = window.ns_window() {
                        unsafe {
                            init_native_viewport(ns_win);
                        }
                        println!("[LoaderFlow Native] Initialized CAMetalLayer Viewport on NSWindow: {:?}", ns_win);
                    }
                }
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            // Metadata & Project commands
            commands::metadata::load_metadata,
            commands::metadata::save_metadata,
            commands::metadata::get_clip_cdl,
            commands::metadata::update_clip_cdl,
            // Native Filesystem commands
            commands::filesystem::list_directory,
            commands::filesystem::scan_root,
            // vf-color commands
            commands::color::list_luts,
            commands::color::open_lut_folder,
            commands::color::apply_cdl_preview,
            commands::color::parse_lut_info,
            // vf-decklink SDI hardware commands
            commands::decklink::decklink_list_devices,
            commands::decklink::decklink_start,
            commands::decklink::decklink_stop,
            commands::decklink::decklink_update_grade,
            commands::decklink::decklink_send_transport,
            commands::decklink::decklink_push_frame,
            commands::decklink::decklink_get_status,
            // vf-io fast hashing & MHL commands
            commands::io::hash_file_checksum,
            commands::io::generate_mhl,
            // Native Metal Viewport commands
            update_viewport_rect_command,
            get_active_telemetry_frame_command,
        ])
        .on_window_event(|_window, event| {
            if let tauri::WindowEvent::CloseRequested { .. } | tauri::WindowEvent::Destroyed = event {
                // Ensure DeckLink SDI hardware blanks out on window close
                let _ = vf_decklink::stop_playout();
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building tauri application");

    app.run(|_app_handle, event| {
        if let tauri::RunEvent::ExitRequested { .. } | tauri::RunEvent::Exit = event {
            let _ = vf_decklink::stop_playout();
        }
    });
}
