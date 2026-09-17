mod commands;

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_process::init())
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
