use std::io::Write;
use std::net::UdpSocket;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use lazy_static::lazy_static;
use serde::{Deserialize, Serialize};

/// Display mode string representation for Blackmagic DeckLink SDI
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub enum DeckLinkDisplayMode {
    Hd1080p2398,
    Hd1080p24,
    Hd1080p25,
    Hd1080p2997,
    Hd1080p30,
    Hd1080p50,
    Hd1080p5994,
    Hd1080p60,
    Hd1080i50,
    Hd1080i5994,
    Uhd4k2398,
    Uhd4k24,
    Uhd4k25,
    Uhd4k2997,
    Uhd4k30,
    Uhd4k50,
    Uhd4k5994,
    Uhd4k60,
    Custom(String),
}

impl DeckLinkDisplayMode {
    pub fn as_str(&self) -> &str {
        match self {
            Self::Hd1080p2398 => "1080p2398",
            Self::Hd1080p24 => "1080p24",
            Self::Hd1080p25 => "1080p25",
            Self::Hd1080p2997 => "1080p2997",
            Self::Hd1080p30 => "1080p30",
            Self::Hd1080p50 => "1080p50",
            Self::Hd1080p5994 => "1080p5994",
            Self::Hd1080p60 => "1080p60",
            Self::Hd1080i50 => "1080i50",
            Self::Hd1080i5994 => "1080i5994",
            Self::Uhd4k2398 => "2160p2398",
            Self::Uhd4k24 => "2160p24",
            Self::Uhd4k25 => "2160p25",
            Self::Uhd4k2997 => "2160p2997",
            Self::Uhd4k30 => "2160p30",
            Self::Uhd4k50 => "2160p50",
            Self::Uhd4k5994 => "2160p5994",
            Self::Uhd4k60 => "2160p60",
            Self::Custom(s) => s.as_str(),
        }
    }

    pub fn from_str(s: &str) -> Self {
        match s {
            "1080p2398" | "1080p23.98" => Self::Hd1080p2398,
            "1080p24" => Self::Hd1080p24,
            "1080p25" => Self::Hd1080p25,
            "1080p2997" | "1080p29.97" => Self::Hd1080p2997,
            "1080p30" => Self::Hd1080p30,
            "1080p50" => Self::Hd1080p50,
            "1080p5994" | "1080p59.94" => Self::Hd1080p5994,
            "1080p60" => Self::Hd1080p60,
            "1080i50" => Self::Hd1080i50,
            "1080i5994" | "1080i59.94" => Self::Hd1080i5994,
            "2160p2398" | "2160p23.98" => Self::Uhd4k2398,
            "2160p24" => Self::Uhd4k24,
            "2160p25" => Self::Uhd4k25,
            "2160p2997" | "2160p29.97" => Self::Uhd4k2997,
            "2160p30" => Self::Uhd4k30,
            "2160p50" => Self::Uhd4k50,
            "2160p5994" | "2160p59.94" => Self::Uhd4k5994,
            "2160p60" => Self::Uhd4k60,
            other => Self::Custom(other.to_string()),
        }
    }
}

/// DeckLink Playout engine state
#[derive(Default)]
pub struct DeckLinkPlayoutState {
    pub process: Option<Child>,
    pub active_device: i32,
    pub active_mode: String,
    pub is_streaming: bool,
    pub current_video: Option<String>,
    pub udp_port: u16,
}

#[derive(Default)]
struct SeekThrottleState {
    last_sent: Option<Instant>,
    pending: Option<(u16, serde_json::Value)>,
    timer_active: bool,
}

lazy_static! {
    pub static ref GLOBAL_DECKLINK_STATE: Arc<Mutex<DeckLinkPlayoutState>> =
        Arc::new(Mutex::new(DeckLinkPlayoutState {
            udp_port: 9099,
            ..Default::default()
        }));

    static ref SEEK_THROTTLE: Arc<Mutex<SeekThrottleState>> =
        Arc::new(Mutex::new(SeekThrottleState::default()));

    static ref SHARED_UDP_SOCKET: Option<UdpSocket> = {
        match UdpSocket::bind("127.0.0.1:0") {
            Ok(sock) => {
                let _ = sock.set_nonblocking(true);
                Some(sock)
            }
            Err(e) => {
                eprintln!("[vf-decklink] Warning: Failed to bind shared UDP socket: {}", e);
                None
            }
        }
    };
}

/// Candidate paths to locate `decklink_output_engine`
pub fn get_engine_candidates() -> Vec<PathBuf> {
    let mut candidates = Vec::new();

    // 1. Current executable directory (when packaged)
    if let Ok(exe_path) = std::env::current_exe() {
        if let Some(exe_dir) = exe_path.parent() {
            candidates.push(exe_dir.join("decklink_output_engine.exe"));
            candidates.push(exe_dir.join("bin").join("decklink_output_engine.exe"));
            candidates.push(exe_dir.join("bin").join("decklink_output_engine-x86_64-pc-windows-msvc.exe"));
            candidates.push(exe_dir.join("decklink_output_engine"));
            candidates.push(exe_dir.join("bin").join("decklink_output_engine"));
            candidates.push(exe_dir.join("bin").join("decklink_output_engine_mac"));
            candidates.push(exe_dir.join("bin").join("decklink_output_engine_linux"));
            candidates.push(exe_dir.join("bin").join("decklink_output_engine-x86_64-unknown-linux-gnu"));
        }
    }

    // 2. Workspace-relative locations. Resolved from CARGO_MANIFEST_DIR so the
    //    engine is found whether the crate is built from the monorepo or linked
    //    transitively by the Tauri sidecar — and contains NO developer-specific
    //    absolute paths (K3 fix).
    let manifest_dir = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    let workspace_root = manifest_dir
        .parent()
        .and_then(|p| p.parent())
        .unwrap_or(&manifest_dir)
        .to_path_buf();
    candidates.extend([
        // Shipped next to the app bundle (Windows & POSIX)
        workspace_root.join("native").join("decklink").join("decklink_output_engine.exe"),
        workspace_root.join("src-tauri").join("bin").join("decklink_output_engine.exe"),
        workspace_root.join("src-tauri").join("bin").join("decklink_output_engine-x86_64-pc-windows-msvc.exe"),
        workspace_root.join("native").join("decklink").join("decklink_output_engine"),
        workspace_root.join("src-tauri").join("bin").join("decklink_output_engine"),
        workspace_root.join("src-tauri").join("bin").join("decklink_output_engine_mac"),
        workspace_root.join("src-tauri").join("bin").join("decklink_output_engine_linux"),
        workspace_root.join("src-tauri").join("bin").join("decklink_output_engine-x86_64-unknown-linux-gnu"),
        // Legacy dev-tree locations (relative only)
        workspace_root.join("native_decklink").join("decklink_output_engine.exe"),
        workspace_root.join("native_decklink").join("decklink_output_engine"),
        PathBuf::from("native/decklink/decklink_output_engine.exe"),
        PathBuf::from("native/decklink/decklink_output_engine"),
        PathBuf::from("src-tauri/bin/decklink_output_engine.exe"),
        PathBuf::from("src-tauri/bin/decklink_output_engine-x86_64-pc-windows-msvc.exe"),
        PathBuf::from("src-tauri/bin/decklink_output_engine"),
        PathBuf::from("src-tauri/bin/decklink_output_engine_linux"),
        PathBuf::from("src-tauri/bin/decklink_output_engine-x86_64-unknown-linux-gnu"),
    ]);

    candidates
}

/// Locate valid DeckLink engine binary
pub fn find_engine_path() -> PathBuf {
    for candidate in get_engine_candidates() {
        if candidate.exists() {
            return candidate;
        }
    }
    PathBuf::from("decklink_output_engine")
}

/// Discovered DeckLink device info
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DeckLinkDeviceInfo {
    pub index: i32,
    pub name: String,
    pub model: String,
    pub supports_input: bool,
    pub supports_output: bool,
}

/// Query connected DeckLink hardware devices
pub fn list_devices() -> Result<serde_json::Value, String> {
    let engine_path = find_engine_path();
    if !engine_path.exists() {
        // Return empty mock list for offline/development machines without DeckLink PCIe cards
        return Ok(serde_json::json!({
            "devices": [],
            "engine_path": engine_path.to_string_lossy(),
            "found": false,
            "message": "DeckLink engine binary not found or no hardware present"
        }));
    }

    let output = Command::new(&engine_path)
        .arg("--list")
        .output()
        .map_err(|e| format!("Failed to execute {:?}: {}", engine_path, e))?;

    if !output.status.success() {
        let err_str = String::from_utf8_lossy(&output.stderr);
        return Err(format!("DeckLink list command failed: {}", err_str));
    }

    let stdout_str = String::from_utf8_lossy(&output.stdout);
    let parsed: serde_json::Value = serde_json::from_str(&stdout_str)
        .map_err(|e| format!("Failed to parse device JSON: {} (raw: {})", e, stdout_str))?;

    Ok(parsed)
}

/// Start DeckLink Playout process
/// `is_native` — true for FFmpeg-native file playback (C++ decodes video, applies CDL, outputs SDI).
/// false for WebSocket-push mode (frontend streams WebGL-rendered frames, C++ does passthrough).
pub fn start_playout(
    device_index: i32,
    display_mode: &str,
    video_path: Option<&str>,
    time: f64,
    udp_port: u16,
    is_native: bool,
) -> Result<(), String> {
    let mut state = GLOBAL_DECKLINK_STATE.lock().unwrap();
    if state.is_streaming {
        // Stop any running instance cleanly
        if let Some(mut proc) = state.process.take() {
            let _ = proc.kill();
            let _ = proc.wait();
        }
        state.is_streaming = false;
    }

    let engine_path = find_engine_path();
    let mode = if display_mode.is_empty() { "1080p25" } else { display_mode };

    let mut cmd = Command::new(&engine_path);
    cmd.arg("--stream")
        .arg(device_index.to_string())
        .arg(mode);

    // --noflip: C++ engine reads FFmpeg BGRA frames top-to-bottom and applies CDL itself.
    // Without --noflip: C++ does pure RGBA→BGRA passthrough — used for WebGL canvas push.
    if is_native {
        cmd.arg("--noflip");
    }

    cmd.arg("--udp-port")
       .arg(udp_port.to_string());

    if let Some(vpath) = video_path {
        if !vpath.is_empty() && Path::new(vpath).exists() {
            cmd.arg("--video").arg(vpath).arg("--time").arg(time.to_string());
        }
    }

    let child = cmd
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::inherit())
        .spawn()
        .map_err(|e| format!("Failed to start DeckLink engine {:?}: {}", engine_path, e))?;

    state.process = Some(child);
    state.active_device = device_index;
    state.active_mode = mode.to_string();
    state.is_streaming = true;
    state.current_video = video_path.map(|s| s.to_string());
    state.udp_port = udp_port;

    log::info!(
        "[vf-decklink] Started engine process on device {} mode {} udp {} ({})",
        device_index,
        mode,
        udp_port,
        if is_native { "ffmpeg_native" } else { "websocket_push" }
    );
    Ok(())
}

/// Stop DeckLink Playout process and blackout hardware
pub fn stop_playout() -> Result<(), String> {
    let udp_port = {
        let state = GLOBAL_DECKLINK_STATE.lock().unwrap();
        state.udp_port
    };

    // 1. Send UDP stop command for immediate SDI hardware blackout
    let _ = send_transport_to_port(udp_port, &serde_json::json!({"action": "stop"}));

    let mut state = GLOBAL_DECKLINK_STATE.lock().unwrap();
    if let Some(mut proc) = state.process.take() {
        drop(proc.stdin.take());

        #[cfg(unix)]
        {
            let pid = proc.id();
            let _ = Command::new("kill").arg("-TERM").arg(pid.to_string()).status();
        }
        #[cfg(not(unix))]
        {
            let _ = proc.kill();
        }

        let start = std::time::Instant::now();
        loop {
            match proc.try_wait() {
                Ok(Some(_)) => break,
                Ok(None) => {
                    if start.elapsed() > std::time::Duration::from_millis(500) {
                        let _ = proc.kill();
                        let _ = proc.wait();
                        break;
                    }
                    std::thread::sleep(std::time::Duration::from_millis(20));
                }
                Err(_) => break,
            }
        }
    }
    state.is_streaming = false;
    state.current_video = None;

    #[cfg(unix)]
    {
        let _ = Command::new("killall").arg("-TERM").arg("decklink_output_engine").status();
        let _ = Command::new("pkill").arg("-TERM").arg("-f").arg("decklink_output_engine").status();
    }
    #[cfg(windows)]
    {
        let _ = Command::new("taskkill")
            .args(["/F", "/IM", "decklink_output_engine.exe"])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status();
    }

    log::info!("[vf-decklink] Stopped engine process cleanly with blackout");
    Ok(())
}

/// Send live ASC-CDL grade and 3D LUT update over UDP
pub fn send_grade_update(grade_json: &serde_json::Value) -> Result<(), String> {
    let port = {
        let state = GLOBAL_DECKLINK_STATE.lock().unwrap();
        state.udp_port
    };
    send_udp_packet(port, grade_json)
}

/// Send transport command (seek, play, pause, shuttle)
pub fn send_transport(payload: &serde_json::Value) -> Result<(), String> {
    let port = {
        let state = GLOBAL_DECKLINK_STATE.lock().unwrap();
        state.udp_port
    };
    send_transport_to_port(port, payload)
}

/// Send transport to a specific UDP port with payload validation and seek coalescing
pub fn send_transport_to_port(port: u16, payload: &serde_json::Value) -> Result<(), String> {
    // 1. Validation: check finite time
    if let Some(t) = payload.get("time").and_then(|v| v.as_f64()) {
        if !t.is_finite() || t < 0.0 {
            return Err(format!("Invalid transport time: {}", t));
        }
    }

    let is_seek = payload
        .get("action")
        .and_then(|a| a.as_str())
        .map_or(false, |act| act == "seek" || act == "scrub");

    if is_seek {
        let mut throttle = SEEK_THROTTLE.lock().unwrap();
        let now = Instant::now();
        let should_send_now = match throttle.last_sent {
            Some(last) => now.duration_since(last) >= Duration::from_millis(10),
            None => true,
        };

        if should_send_now {
            throttle.last_sent = Some(now);
            throttle.pending = None;
            drop(throttle);
            return send_udp_packet(port, payload);
        } else {
            throttle.pending = Some((port, payload.clone()));
            if !throttle.timer_active {
                throttle.timer_active = true;
                let throttle_arc = Arc::clone(&SEEK_THROTTLE);
                std::thread::spawn(move || {
                    std::thread::sleep(Duration::from_millis(10));
                    let mut st = throttle_arc.lock().unwrap();
                    st.timer_active = false;
                    if let Some((p, pl)) = st.pending.take() {
                        st.last_sent = Some(Instant::now());
                        drop(st);
                        let _ = send_udp_packet(p, &pl);
                    }
                });
            }
            return Ok(());
        }
    } else {
        // Non-seek action (play, pause, blank, flush_pipe) cancels any pending stale seek and sends immediately
        let mut throttle = SEEK_THROTTLE.lock().unwrap();
        throttle.pending = None;
        drop(throttle);
        send_udp_packet(port, payload)
    }
}

fn send_udp_packet(port: u16, payload: &serde_json::Value) -> Result<(), String> {
    let bytes = serde_json::to_vec(payload)
        .map_err(|e| format!("Failed to serialize JSON: {}", e))?;
    let target = format!("127.0.0.1:{}", port);

    if let Some(ref socket) = *SHARED_UDP_SOCKET {
        socket
            .send_to(&bytes, &target)
            .map_err(|e| format!("Failed to send UDP packet via shared socket: {}", e))?;
    } else {
        let socket = UdpSocket::bind("127.0.0.1:0")
            .map_err(|e| format!("Failed to bind fallback UDP socket: {}", e))?;
        socket
            .send_to(&bytes, &target)
            .map_err(|e| format!("Failed to send UDP packet: {}", e))?;
    }
    Ok(())
}

/// Push raw YUV/RGB video frame directly to DeckLink stdin
pub fn push_frame(raw_bytes: &[u8]) -> Result<(), String> {
    let mut state = GLOBAL_DECKLINK_STATE.lock().unwrap();
    if !state.is_streaming {
        return Ok(());
    }

    if let Some(ref mut proc) = state.process {
        if let Some(ref mut stdin) = proc.stdin {
            stdin
                .write_all(raw_bytes)
                .map_err(|e| format!("Failed to write frame to DeckLink stdin: {}", e))?;
            let _ = stdin.flush();
        }
    }
    Ok(())
}

/// Retrieve current DeckLink playout status
pub fn get_playout_status() -> serde_json::Value {
    let state = GLOBAL_DECKLINK_STATE.lock().unwrap();
    serde_json::json!({
        "is_active": state.is_streaming,
        "device_index": state.active_device,
        "display_mode": state.active_mode,
        "current_video": state.current_video,
        "udp_port": state.udp_port
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_display_mode_conversions() {
        let mode = DeckLinkDisplayMode::Hd1080p25;
        assert_eq!(mode.as_str(), "1080p25");
        assert_eq!(DeckLinkDisplayMode::from_str("1080p25"), DeckLinkDisplayMode::Hd1080p25);
        assert_eq!(DeckLinkDisplayMode::from_str("1080p23.98"), DeckLinkDisplayMode::Hd1080p2398);
        assert_eq!(DeckLinkDisplayMode::from_str("2160p50"), DeckLinkDisplayMode::Uhd4k50);
    }

    #[test]
    fn test_playout_status_serialization() {
        let status = get_playout_status();
        assert!(status.get("is_active").is_some());
        assert!(status.get("udp_port").is_some());
    }

    #[test]
    fn test_udp_transport_serialization() {
        let cmd = serde_json::json!({
            "action": "seek",
            "time": 12.5,
            "pause": true
        });
        let bytes = serde_json::to_vec(&cmd).unwrap();
        assert!(!bytes.is_empty());
    }

    #[test]
    fn test_transport_validation_rejects_invalid_time() {
        let invalid_nan = serde_json::json!({
            "action": "seek",
            "time": -1.0
        });
        let res = send_transport_to_port(9099, &invalid_nan);
        assert!(res.is_err());
    }
}
