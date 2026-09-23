use std::env;

use serde_json::{json, Value};

fn arg_value(args: &[String], name: &str) -> Option<String> {
    args.iter()
        .position(|a| a == name)
        .and_then(|i| args.get(i + 1))
        .cloned()
}

fn arg_flag(args: &[String], name: &str) -> bool {
    args.iter().any(|a| a == name)
}

fn print_json(label: &str, v: &Value) {
    println!(
        "{} {}",
        label,
        serde_json::to_string(v).unwrap_or_else(|_| v.to_string())
    );
}

fn base_payload(device: i64, mode: &str) -> Value {
    json!({
        "device_index": device,
        "display_mode": mode,
        "start_time": 0.0,
        "is_paused": true,
        "loop": true,
        "view_mode": "lut1",
        "bypass": false,
        "zebra_mode": "highlights",
        "log_format": "sony_slog3",
        "exposure": 0.0,
        "contrast": 1.0,
        "pivot": 0.18,
        "temperature": 0.0,
        "tint": 0.0,
        "highlights": 0.0,
        "shadows": 0.0,
        "cdl_slope": [1.0, 1.0, 1.0],
        "cdl_offset": [0.0, 0.0, 0.0],
        "cdl_power": [1.0, 1.0, 1.0],
        "cdl_saturation": 1.0,
        "lut_path": null,
        "lut_mix": 1.0,
        "curves": null,
        "bgra_native": true,
        "sync_offset_frames": 0.0,
    })
}

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    let want_devices = arg_flag(&args, "--devices");
    let want_status = arg_flag(&args, "--status");
    let want_start_still = arg_flag(&args, "--start-still");
    let want_start_video = arg_flag(&args, "--start-video");
    let want_grade = arg_flag(&args, "--grade");
    let want_stop = arg_flag(&args, "--stop");

    if want_devices || want_status {
        if want_devices {
            print_json("DEVICES", &vf_decklink::list_devices_session());
        }
        if want_status {
            print_json("STATUS", &vf_decklink::get_status());
        }
        return;
    }

    if want_start_still || want_start_video {
        let device: i64 = arg_value(&args, "--device")
            .and_then(|s| s.parse().ok())
            .unwrap_or(0);
        let mode = arg_value(&args, "--mode").unwrap_or_else(|| "1080p25".to_string());
        let path = arg_value(&args, "--path").unwrap_or_default();
        let mut payload = base_payload(device, &mode);
        if want_start_video {
            payload["video_path"] = json!(path);
            payload["is_paused"] = json!(arg_flag(&args, "--paused"));
        } else {
            payload["still_path"] = json!(path);
        }
        match vf_decklink::start_playout_full(&payload) {
            Ok(resp) => print_json("START", &resp),
            Err(e) => println!("START_ERR {}", e),
        }
        if arg_flag(&args, "--one-shot") {
            std::thread::sleep(std::time::Duration::from_secs(3));
            print_json("STATUS", &vf_decklink::get_status());
            if arg_flag(&args, "--controls") {
                std::thread::sleep(std::time::Duration::from_millis(800));
                print_json("PAUSE", &vf_decklink::pause(&json!({})));
                std::thread::sleep(std::time::Duration::from_millis(200));
                print_json("PLAY", &vf_decklink::play(&json!({})));
                std::thread::sleep(std::time::Duration::from_millis(200));
                print_json("SPEED", &vf_decklink::speed(&json!({"speed": 0.5})));
                std::thread::sleep(std::time::Duration::from_millis(200));
                print_json(
                    "SYNC",
                    &vf_decklink::sync(&json!({"time": 1.0, "sync_offset_frames": 2.0})),
                );
                std::thread::sleep(std::time::Duration::from_millis(200));
                print_json(
                    "GRADE",
                    &vf_decklink::update_grade(&json!({
                        "cdl_slope": [1.1, 1.0, 0.9],
                        "cdl_offset": [0.0, 0.0, 0.0],
                        "cdl_power": [1.0, 1.0, 1.0],
                        "cdl_saturation": 1.0,
                        "view_mode": "lut1",
                        "bypass": false,
                    })),
                );
            }
            std::thread::sleep(std::time::Duration::from_millis(500));
            match vf_decklink::stop_playout() {
                Ok(()) => println!("STOP ok"),
                Err(e) => println!("STOP_ERR {}", e),
            }
        }
        return;
    }

    if want_grade {
        let raw = arg_value(&args, "--grade").unwrap_or_default();
        let payload: Value = serde_json::from_str(&raw).unwrap_or(Value::Null);
        print_json("GRADE", &vf_decklink::update_grade(&payload));
        return;
    }

    if want_stop {
        match vf_decklink::stop_playout() {
            Ok(()) => println!("STOP ok"),
            Err(e) => println!("STOP_ERR {}", e),
        }
        return;
    }

    println!("{}", json!({"error": "pass --devices, --status, --start-still <path>, --start-video <path>, --grade <json>, or --stop"}));
}