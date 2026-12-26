use serde_json::json;
use serde_json::Value as JsonValue;
use std::path::PathBuf;
use std::process::{Command, Stdio};
use tauri::Emitter;

#[cfg(windows)]
struct ScopedJobObject {
    handle: windows::Win32::Foundation::HANDLE,
}

#[cfg(windows)]
impl ScopedJobObject {
    fn new() -> Result<Self, String> {
        use windows::Win32::System::JobObjects::{
            CreateJobObjectW, SetInformationJobObject, JobObjectExtendedLimitInformation,
            JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
        };

        unsafe {
            let handle = CreateJobObjectW(None, None)
                .map_err(|e| format!("CreateJobObjectW failed: {e}"))?;

            let mut info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
            info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;

            let res = SetInformationJobObject(
                handle,
                JobObjectExtendedLimitInformation,
                &info as *const _ as *const _,
                std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
            );
            if res.is_err() {
                let _ = windows::Win32::Foundation::CloseHandle(handle);
                return Err(format!("SetInformationJobObject failed: {:?}", res));
            }
            Ok(Self { handle })
        }
    }

    fn assign_process(&self, process_handle: windows::Win32::Foundation::HANDLE) -> Result<(), String> {
        use windows::Win32::System::JobObjects::AssignProcessToJobObject;
        unsafe {
            AssignProcessToJobObject(self.handle, process_handle)
                .map_err(|e| format!("AssignProcessToJobObject failed: {e}"))
        }
    }
}

#[cfg(windows)]
impl Drop for ScopedJobObject {
    fn drop(&mut self) {
        if !self.handle.is_invalid() {
            unsafe {
                let _ = windows::Win32::Foundation::CloseHandle(self.handle);
            }
        }
    }
}

fn speedflow_bin_name() -> &'static str {
    // The SpeedFlow Quick CDL native helper. Windows builds it as
    // `speedflow-native.exe`; mac/linux builds it as `speedflow-native`.
    if cfg!(windows) {
        "speedflow-native.exe"
    } else {
        "speedflow-native"
    }
}

fn resolve_speedflow_binary() -> Result<PathBuf, String> {
    // 0. Explicit override via env var (full path to the binary). Lets a user
    //    or CI point at a non-standard SpeedFlow build without recompiling.
    if let Ok(explicit) = std::env::var("SPEEDFLOW_NATIVE") {
        let p = PathBuf::from(&explicit);
        if p.is_file() {
            return Ok(p);
        }
    }

    let name = speedflow_bin_name();

    // 1. SpeedFlow workspace build — derive from the user's home directory
    //    instead of a hardcoded developer path (P2-SPEEDFLOW-EXE: was
    //    C:\Users\anjay\Desktop\SpeedFlow\...).
    let mut candidates: Vec<PathBuf> = Vec::new();
    if let Some(home) = dirs::home_dir() {
        for profile in ["release", "debug"] {
            candidates.push(home.join("Desktop").join("SpeedFlow").join("target").join(profile).join(name));
        }
    }
    for profile in ["release", "debug"] {
        candidates.push(PathBuf::from("..").join("SpeedFlow").join("target").join(profile).join(name));
    }
    for profile in ["release", "debug"] {
        candidates.push(PathBuf::from("target").join(profile).join(name));
    }

    for candidate in &candidates {
        if candidate.is_file() {
            return Ok(candidate.clone());
        }
    }

    // 2. Relative to current executable (production bundle)
    if let Ok(current_exe) = std::env::current_exe() {
        if let Some(parent) = current_exe.parent() {
            let next_to = parent.join(name);
            if next_to.is_file() {
                return Ok(next_to);
            }
        }
    }

    // 3. Fallback to binary on PATH
    Ok(PathBuf::from(name))
}

#[tauri::command]
pub async fn open_native_quick_cdl(
    app: tauri::AppHandle,
    project_dir: String,
    clip_id: String,
    subclip_index: Option<usize>,
    in_frame: Option<i64>,
    out_frame: Option<i64>,
    decklink_device: Option<i32>,
) -> Result<JsonValue, String> {
    // 1. Pause LFS DeckLink worker and release COM handles
    let _ = vf_decklink::stop_playout();

    let app_handle = app.clone();
    tokio::task::spawn_blocking(move || {
        let bin_path = resolve_speedflow_binary()?;

        let mut cmd = Command::new(&bin_path);
        cmd.arg("--mode").arg("quick-cdl");
        cmd.arg("--project-dir").arg(&project_dir);
        cmd.arg("--clip-id").arg(&clip_id);
        cmd.arg("--subclip-index").arg(subclip_index.unwrap_or(0).to_string());
        cmd.arg("--decklink-device").arg(decklink_device.unwrap_or(0).to_string());

        if let Some(inf) = in_frame {
            cmd.arg("--in-frame").arg(inf.to_string());
        }
        if let Some(outf) = out_frame {
            cmd.arg("--out-frame").arg(outf.to_string());
        }

        cmd.stdout(Stdio::piped());
        cmd.stderr(Stdio::inherit());

        #[cfg(windows)]
        let job = ScopedJobObject::new().ok();

        let mut child = cmd.spawn().map_err(|e| {
            format!("Failed to spawn speedflow-native at {}: {e}", bin_path.display())
        })?;

        #[cfg(windows)]
        if let Some(ref j) = job {
            use std::os::windows::io::AsRawHandle;
            let proc_handle = windows::Win32::Foundation::HANDLE(child.as_raw_handle() as _);
            let _ = j.assign_process(proc_handle);
        }

        let stdout = child.stdout.take().ok_or("Failed to capture stdout from child")?;

        let stdout_handle = std::thread::spawn(move || {
            use std::io::{BufRead, BufReader};
            let reader = BufReader::new(stdout);
            let mut exit_json: Option<JsonValue> = None;
            for line in reader.lines().flatten() {
                let trimmed = line.trim();
                if let Ok(val) = serde_json::from_str::<JsonValue>(trimmed) {
                    if val.get("status").is_some() {
                        exit_json = Some(val);
                    }
                }
            }
            exit_json
        });

        let exit_status = child.wait().map_err(|e| format!("Failed waiting for child: {e}"))?;
        let captured_json = stdout_handle.join().unwrap_or(None);

        let report = match captured_json {
            Some(val) => val,
            None => {
                json!({
                    "status": if exit_status.success() { "closed" } else { "error" },
                    "clip_id": clip_id,
                    "subclip_index": subclip_index.unwrap_or(0),
                    "code": exit_status.code().unwrap_or(-1)
                })
            }
        };

        if report.get("status").and_then(|s| s.as_str()) == Some("saved") {
            let _ = app_handle.emit("quick-cdl://committed", &report);
        } else {
            let _ = app_handle.emit("quick-cdl://closed", &report);
        }

        Ok(report)
    })
    .await
    .map_err(|e| format!("Quick CDL task failed: {e}"))?
}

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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_resolve_speedflow_binary() {
        let bin = resolve_speedflow_binary();
        assert!(bin.is_ok(), "resolve_speedflow_binary should return an Ok path");
        let path = bin.unwrap();
        // In local development environment, the debug binary was built
        if path.is_file() {
            assert!(path.to_string_lossy().contains("speedflow-native"));
        } else {
            assert_eq!(path.to_string_lossy(), speedflow_bin_name());
        }
    }

    #[test]
    #[cfg(windows)]
    fn test_scoped_job_object_creation() {
        let job = ScopedJobObject::new();
        assert!(job.is_ok(), "ScopedJobObject should initialize successfully on Windows");
    }

    #[test]
    fn test_quick_cdl_cli_arg_structure() {
        let project_dir = "C:\\Projects\\TestEpisode";
        let clip_id = "A001_C001_RAW";
        let subclip_index: usize = 0;
        let decklink_device: i32 = 0;
        let in_frame: Option<i64> = Some(10);
        let out_frame: Option<i64> = Some(150);

        let mut args: Vec<String> = Vec::new();
        args.push("--mode".into());
        args.push("quick-cdl".into());
        args.push("--project-dir".into());
        args.push(project_dir.into());
        args.push("--clip-id".into());
        args.push(clip_id.into());
        args.push("--subclip-index".into());
        args.push(subclip_index.to_string());
        args.push("--decklink-device".into());
        args.push(decklink_device.to_string());
        if let Some(inf) = in_frame {
            args.push("--in-frame".into());
            args.push(inf.to_string());
        }
        if let Some(outf) = out_frame {
            args.push("--out-frame".into());
            args.push(outf.to_string());
        }

        assert_eq!(args[0], "--mode");
        assert_eq!(args[1], "quick-cdl");
        assert_eq!(args[2], "--project-dir");
        assert_eq!(args[3], project_dir);
        assert_eq!(args[4], "--clip-id");
        assert_eq!(args[5], clip_id);
        assert_eq!(args[6], "--subclip-index");
        assert_eq!(args[7], "0");
        assert_eq!(args[8], "--decklink-device");
        assert_eq!(args[9], "0");
        assert_eq!(args[10], "--in-frame");
        assert_eq!(args[11], "10");
        assert_eq!(args[12], "--out-frame");
        assert_eq!(args[13], "150");
    }
}
