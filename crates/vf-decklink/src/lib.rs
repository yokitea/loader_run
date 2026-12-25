use std::io::{BufRead, BufReader, Read, Write};
use std::net::{TcpStream, UdpSocket};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use lazy_static::lazy_static;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

#[inline]
pub fn silent_command(program: impl AsRef<std::ffi::OsStr>) -> Command {
    let mut cmd = Command::new(program);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x08000000); // CREATE_NO_WINDOW
    }
    cmd
}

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

pub struct DeckLinkPlayoutState {
    pub process: Option<Child>,
    pub active_device: Option<i32>,
    pub active_mode: Option<String>,
    pub is_streaming: bool,
    pub current_video: Option<String>,
    pub udp_port: u16,
    pub video_path: Option<String>,
    pub still_path: Option<String>,
    pub split_mode: bool,
    pub split_left_path: Option<String>,
    pub split_right_path: Option<String>,
    pub split_pos: f64,
    pub loop_playback: bool,
    pub mark_in: Option<f64>,
    pub mark_out: Option<f64>,
    pub is_paused: bool,
    pub view_mode: String,
    pub bypass: bool,
    pub zebra_mode: String,
    pub log_format: String,
    pub exposure: f64,
    pub contrast: f64,
    pub pivot: f64,
    pub temperature: f64,
    pub tint: f64,
    pub highlights: f64,
    pub shadows: f64,
    pub cdl_slope: Option<Vec<f64>>,
    pub cdl_offset: Option<Vec<f64>>,
    pub cdl_power: Option<Vec<f64>>,
    pub cdl_saturation: Option<f64>,
    pub lut_path: Option<String>,
    pub lut_mix: f64,
    pub curves: Option<Value>,
    pub last_known_time: f64,
    pub last_known_frame: i64,
    pub play_start_offset: f64,
    pub frames_written: i64,
    pub fps: f64,
    pub bgra_native: bool,
pub sync_offset_frames: f64,
    pub speed: f64,
    pub mode: String,
    pub ctl_engaged: bool,
    pub ctl_anchor: Option<Instant>,
    pub ctl_pos_at_anchor: f64,
    pub ctl_last_target: f64,
}

impl Default for DeckLinkPlayoutState {
    fn default() -> Self {
        Self {
            process: None,
            active_device: None,
            active_mode: None,
            is_streaming: false,
            current_video: None,
            udp_port: 9099,
            video_path: None,
            still_path: None,
            split_mode: false,
            split_left_path: None,
            split_right_path: None,
            split_pos: 50.0,
            loop_playback: true,
            mark_in: None,
            mark_out: None,
            is_paused: false,
            view_mode: "lut1".into(),
            bypass: false,
            zebra_mode: "highlights".into(),
            log_format: "sony_slog3".into(),
            exposure: 0.0,
            contrast: 1.0,
            pivot: 0.18,
            temperature: 0.0,
            tint: 0.0,
            highlights: 0.0,
            shadows: 0.0,
            cdl_slope: None,
            cdl_offset: None,
            cdl_power: None,
            cdl_saturation: None,
            lut_path: None,
            lut_mix: 1.0,
            curves: None,
            last_known_time: 0.0,
            last_known_frame: 0,
            play_start_offset: 0.0,
            frames_written: 0,
            fps: 25.0,
            bgra_native: true,
sync_offset_frames: 1.0,
            speed: 1.0,
            mode: "idle".into(),
            ctl_engaged: false,
            ctl_anchor: None,
            ctl_pos_at_anchor: 0.0,
            ctl_last_target: 0.0,
        }
    }
}

#[derive(Default)]
struct SeekThrottleState {
    last_sent: Option<Instant>,
    pending: Option<(u16, Value)>,
    timer_active: bool,
}

lazy_static! {
    pub static ref GLOBAL_DECKLINK_STATE: Arc<Mutex<DeckLinkPlayoutState>> =
        Arc::new(Mutex::new(DeckLinkPlayoutState::default()));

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

#[derive(Debug, Clone)]
pub enum TransportEvent {
    TimeUpdate(f64),
    SeekAck(f64),
    Paused(f64),
    Ended(f64),
}

/// A native BGRA preview frame that was just pushed to the DeckLink engine
/// (identical bytes → SDI output, so GUI preview looks exactly like the
/// monitor, false color included). The WebSocket bridge (Tauri side)
/// subscribes to these and relays the raw BGRA to GUI clients so the canvas
/// preview follows reverse/shuttle frame-by-frame on the minimal Windows
/// engine instead of falling back to a blank HTML5 <video>.
#[derive(Debug, Clone)]
pub struct PreviewFrame {
    pub width: u16,
    pub height: u16,
    pub flip: bool,
    pub fmt: u8,
    pub pts_ms: i64,
    pub bgra: Vec<u8>,
}

lazy_static! {
    static ref PREVIEW_SUBS: Arc<Mutex<Vec<std::sync::mpsc::Sender<PreviewFrame>>>> =
        Arc::new(Mutex::new(Vec::new()));
}
// Most recent broadcast frame, kept so a `request_frame` client can receive
// the current SDI picture on demand (the minimal Windows engine has no
// request_frame action of its own).
lazy_static! {
    static ref LAST_PREVIEW: Mutex<Option<PreviewFrame>> = Mutex::new(None);
}

/// Subscribe to native preview frames (BGRA, already rendered to SDI). The
/// WebSocket 8765 bridge consumes these and forwards them as binary LFPV
/// frames so the GUI canvas stays live during reverse/shuttle on Windows.
pub fn subscribe_preview_frames() -> std::sync::mpsc::Receiver<PreviewFrame> {
    let (tx, rx) = std::sync::mpsc::channel();
    if let Ok(mut subs) = PREVIEW_SUBS.lock() {
        subs.push(tx);
    }
    rx
}

/// Broadcast a rendered BGRA frame to every preview subscriber. Cheap (clone
/// of the Arc-heap bytes); subscribers that are full simply drop the frame —
/// a newer one always follows.
pub fn broadcast_preview_frame(frame: PreviewFrame) {
    {
        let subs = PREVIEW_SUBS.lock().unwrap();
        for tx in subs.iter() {
            let _ = tx.send(frame.clone());
        }
    }
    // Cache the original (it used to be dropped here — no extra copy per frame)
    // so a later `request_frame` can re-send the current picture on demand.
    if let Ok(mut last) = LAST_PREVIEW.lock() {
        *last = Some(frame);
    }
}

/// Re-send the last frame pushed to SDI to every preview subscriber.
/// Returns false when nothing has been rendered yet (honest `request_frame`).
pub fn rebroadcast_last_preview() -> bool {
    let cached = LAST_PREVIEW.lock().ok().and_then(|g| g.clone());
    match cached {
        Some(f) => {
            broadcast_preview_frame(f);
            true
        }
        None => false,
    }
}

lazy_static! {
    static ref TRANSPORT_SUBS: Arc<Mutex<Vec<std::sync::mpsc::Sender<TransportEvent>>>> =
        Arc::new(Mutex::new(Vec::new()));
    static ref TRANSPORT_DRIVER_UP: AtomicBool = AtomicBool::new(false);
}

/// Subscribe to native transport timeline events (emitted by frame-step driver).
/// The WebSocket 8765 bridge (Tauri side) consumes these to mirror the mac/linux
/// engine protocol (timeupdate / seek_ack / paused / ended) for the GUI transport.
pub fn subscribe_transport_events() -> std::sync::mpsc::Receiver<TransportEvent> {
    let (tx, rx) = std::sync::mpsc::channel();
    TRANSPORT_SUBS.lock().unwrap().push(tx);
    rx
}

fn transport_emit(ev: TransportEvent) {
    let subs = TRANSPORT_SUBS.lock().unwrap();
    for tx in subs.iter() {
        let _ = tx.send(ev.clone());
    }
}

pub fn current_playback_time() -> f64 {
    GLOBAL_DECKLINK_STATE.lock().unwrap().last_known_time
}

pub fn current_fps() -> f64 {
    GLOBAL_DECKLINK_STATE.lock().unwrap().fps
}

/// Diagnostic transport log. The packaged GUI has no visible stdout on Windows,
/// so native transport activity (commands + driver ticks) is appended to
/// %TEMP%\loaderflow_transport.log for field debugging.
fn tlog(msg: &str) {
    use std::io::Write;
    if let Ok(ms) = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
    {
        if let Ok(mut f) = std::fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(std::env::temp_dir().join("loaderflow_transport.log"))
        {
            let _ = writeln!(f, "[{}] {}", ms.as_millis(), msg);
        }
    }
}

pub fn workspace_root() -> PathBuf {
    let manifest_dir = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    manifest_dir
        .parent()
        .and_then(|p| p.parent())
        .unwrap_or(&manifest_dir)
        .to_path_buf()
}

fn home_dir() -> PathBuf {
    if let Some(h) = std::env::var_os("USERPROFILE") {
        return PathBuf::from(h);
    }
    if let Some(h) = std::env::var_os("HOME") {
        return PathBuf::from(h);
    }
    PathBuf::new()
}

/// Windows PE engine names are only runnable on Windows. On macOS/Linux a
/// leftover `.exe` (e.g. `target/debug/decklink_output_engine.exe`) must never
/// win the first-existing race — executing it fails with "cannot execute binary
/// file" and leaves the UI with zero DeckLink devices ("GPU MODE (NO SDI)").
fn engine_name_candidates(base: &Path) -> Vec<PathBuf> {
    let mut names = Vec::new();
    if cfg!(windows) {
        names.push(base.join("decklink_output_engine.exe"));
        names.push(base.join("bin").join("decklink_output_engine.exe"));
        names.push(base.join("bin").join("decklink_output_engine-x86_64-pc-windows-msvc.exe"));
    }
    // Native (and Tauri externalBin triple) names first on non-Windows so the
    // Mach-O/ELF engine is preferred over any co-located Windows binary.
    if !cfg!(windows) {
        names.push(base.join("decklink_output_engine"));
        names.push(base.join("bin").join("decklink_output_engine"));
        names.push(base.join("bin").join("decklink_output_engine_mac"));
        names.push(base.join("bin").join("decklink_output_engine_linux"));
        names.push(base.join("bin").join("decklink_output_engine-x86_64-unknown-linux-gnu"));
        names.push(base.join("bin").join("decklink_output_engine-x86_64-apple-darwin"));
        names.push(base.join("bin").join("decklink_output_engine-aarch64-apple-darwin"));
        names.push(base.join("bin").join("decklink_output_engine-universal-apple-darwin"));
        names.push(base.join("decklink_output_engine-x86_64-apple-darwin"));
        names.push(base.join("decklink_output_engine-aarch64-apple-darwin"));
        names.push(base.join("decklink_output_engine-universal-apple-darwin"));
    }
    names
}

pub fn get_engine_candidates() -> Vec<PathBuf> {
    let mut candidates = Vec::new();

    if let Ok(exe_path) = std::env::current_exe() {
        if let Some(exe_dir) = exe_path.parent() {
            candidates.extend(engine_name_candidates(exe_dir));
            // Bundled resources layout: <exe dir>/native/decklink/<engine>
            candidates.extend(engine_name_candidates(&exe_dir.join("native").join("decklink")));
            // macOS .app bundle: sidecar may land in Contents/MacOS or Contents/Resources
            if let Some(parent) = exe_dir.parent() {
                let resources = parent.join("Resources");
                let macos_dir = exe_dir.to_path_buf();
                for base in [resources.clone(), resources.join("bin"), macos_dir.clone()] {
                    candidates.extend(engine_name_candidates(&base));
                    candidates.extend(engine_name_candidates(&base.join("native").join("decklink")));
                }
            }
            // Linux system install (DEB/RPM): binary in /usr/bin, resources in
            // /usr/lib/LoaderFlow — walking up from the exe dir never reaches it.
            #[cfg(not(any(target_os = "windows", target_os = "macos")))]
            {
                let sys_base = exe_dir.join("..").join("lib").join("LoaderFlow");
                candidates.extend(engine_name_candidates(&sys_base.join("native").join("decklink")));
                candidates.extend(engine_name_candidates(&PathBuf::from("/usr/lib/LoaderFlow/native/decklink")));
            }
        }
    }

    let workspace_root = workspace_root();
    for base in [
        workspace_root.join("native").join("decklink"),
        workspace_root.join("src-tauri").join("bin"),
        workspace_root.join("native_decklink"),
    ] {
        candidates.extend(engine_name_candidates(&base));
    }
    candidates.extend([
        workspace_root.join("native").join("decklink").join("build-x86_64").join("decklink_output_engine"),
        workspace_root.join("native").join("decklink").join("build-arm64").join("decklink_output_engine"),
        PathBuf::from("native/decklink/decklink_output_engine.exe"),
        PathBuf::from("native/decklink/decklink_output_engine"),
        PathBuf::from("src-tauri/bin/decklink_output_engine.exe"),
        PathBuf::from("src-tauri/bin/decklink_output_engine-x86_64-pc-windows-msvc.exe"),
        PathBuf::from("src-tauri/bin/decklink_output_engine"),
        PathBuf::from("src-tauri/bin/decklink_output_engine_linux"),
        PathBuf::from("src-tauri/bin/decklink_output_engine-x86_64-unknown-linux-gnu"),
        PathBuf::from("src-tauri/bin/decklink_output_engine-x86_64-apple-darwin"),
        PathBuf::from("src-tauri/bin/decklink_output_engine-aarch64-apple-darwin"),
        PathBuf::from("src-tauri/bin/decklink_output_engine-universal-apple-darwin"),
    ]);

    // Final guard: never hand a Windows PE path to exec on Unix even if a
    // relative-path candidate above ends with `.exe`.
    if !cfg!(windows) {
        candidates.retain(|p| {
            !p
                .extension()
                .map(|e| e.eq_ignore_ascii_case("exe"))
                .unwrap_or(false)
        });
    }

    candidates
}

pub fn find_engine_path() -> PathBuf {
    for candidate in get_engine_candidates() {
        if candidate.exists() {
            return candidate;
        }
    }
    PathBuf::from("decklink_output_engine")
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DeckLinkDeviceInfo {
    pub index: i32,
    pub name: String,
    pub model: String,
    pub supports_input: bool,
    pub supports_output: bool,
}

pub fn list_devices() -> Result<Value, String> {
    let engine_path = find_engine_path();
    if !engine_path.exists() {
        return Ok(json!({
            "devices": [],
            "engine_path": engine_path.to_string_lossy(),
            "found": false,
            "message": "DeckLink engine binary not found or no hardware present"
        }));
    }

    let output = silent_command(&engine_path)
        .arg("--list")
        .output()
        .map_err(|e| format!("Failed to execute {:?}: {}", engine_path, e))?;

    if !output.status.success() {
        let err_str = String::from_utf8_lossy(&output.stderr);
        return Err(format!("DeckLink list command failed: {}", err_str));
    }

    let stdout_str = String::from_utf8_lossy(&output.stdout);
    let parsed: Value = serde_json::from_str(&stdout_str)
        .map_err(|e| format!("Failed to parse device JSON: {} (raw: {})", e, stdout_str))?;

    Ok(parsed)
}

pub fn list_devices_session() -> Value {
    let engine_path = find_engine_path();
    if !engine_path.exists() {
        return json!({"ok": false, "error": "DeckLink engine binary not compiled.", "devices": []});
    }

    let output = silent_command(&engine_path)
        .arg("--list")
        .output()
        .map_err(|e| format!("Failed to execute {:?}: {}", engine_path, e));

    let devices = match output {
        Ok(out) if out.status.success() => {
            let stdout_str = String::from_utf8_lossy(&out.stdout);
            match serde_json::from_str::<Value>(&stdout_str) {
                Ok(v) => v,
                Err(e) => {
                    return json!({"ok": false, "error": format!("Failed to parse device JSON: {}", e), "devices": []});
                }
            }
        }
        Ok(out) => {
            return json!({"ok": false, "error": String::from_utf8_lossy(&out.stderr).trim().to_string(), "devices": []});
        }
        Err(e) => {
            return json!({"ok": false, "error": e, "devices": []});
        }
    };

    let st = GLOBAL_DECKLINK_STATE.lock().unwrap();
    let active_session = if st.is_streaming && st.active_device.is_some() && st.active_device.unwrap() >= 0 {
        json!({
            "is_streaming": st.is_streaming,
            "device_index": st.active_device,
            "display_mode": st.active_mode,
            "video_path": st.video_path,
            "is_paused": st.is_paused,
            "fps": display_mode_to_fps(st.active_mode.as_deref().unwrap_or("1080p25")),
            "bgra_native": st.bgra_native,
        })
    } else {
        Value::Null
    };
    let is_virtual = st.is_streaming && st.active_device.is_some() && st.active_device.unwrap() < 0;

    json!({
        "ok": true,
        "devices": devices,
        "active_session": active_session,
        "is_virtual": is_virtual,
    })
}

fn clean_fps_mode(mode: &str) -> String {
    let mut clean = mode.replace(' ', "").replace('_', "").replace('-', "").to_lowercase();
    if clean.ends_with("fps") {
        clean = clean[..clean.len() - 3].to_string();
        while clean.ends_with('.') {
            clean.pop();
        }
    }
    clean
}

pub fn display_mode_to_fps(mode: &str) -> String {
    let clean = clean_fps_mode(mode);
    let mapping = [
        ("720p50", "50"),
        ("720p5994", "60000/1001"),
        ("720p60", "60"),
        ("1080p2398", "24000/1001"),
        ("1080p24", "24"),
        ("1080p25", "25"),
        ("1080p2997", "30000/1001"),
        ("1080p30", "30"),
        ("1080p50", "50"),
        ("1080p5994", "60000/1001"),
        ("1080p60", "60"),
        ("1080i50", "25"),
        ("1080i5994", "30000/1001"),
        ("1080i60", "30"),
        ("2160p2398", "24000/1001"),
        ("2160p24", "24"),
        ("2160p25", "25"),
        ("2160p2997", "30000/1001"),
        ("2160p30", "30"),
        ("2160p50", "50"),
        ("2160p5994", "60000/1001"),
        ("2160p60", "60"),
    ];
    for (k, v) in mapping {
        if clean == k {
            return v.to_string();
        }
    }
    "25".to_string()
}

pub fn display_mode_to_fps_float(mode: &str) -> f64 {
    let fps_str = display_mode_to_fps(mode);
    if let Some((num, den)) = fps_str.split_once('/') {
        return num.parse::<f64>().unwrap_or(25.0) / den.parse::<f64>().unwrap_or(1.0);
    }
    fps_str.parse::<f64>().unwrap_or(25.0)
}

fn canonical_clean(p: &Path) -> String {
    let owned = std::fs::canonicalize(p)
        .unwrap_or_else(|_| p.to_path_buf())
        .to_string_lossy()
        .into_owned();
    owned
        .strip_prefix("\\\\?\\")
        .map(|r| r.to_string())
        .unwrap_or(owned)
}

pub fn resolve_media_path(path: Option<&str>) -> Option<String> {
    let clean = path.map(|s| s.trim()).unwrap_or("").to_string();
    if clean.is_empty() {
        return None;
    }
    if Path::new(&clean).exists() {
        return Some(canonical_clean(Path::new(&clean)));
    }
    Some(clean)
}

pub fn resolve_lut_path(path: Option<&str>) -> Option<String> {
    let clean = path.map(|s| s.trim()).unwrap_or("").to_string();
    if clean.is_empty() {
        return None;
    }
    let clean_fwd = clean.replace('\\', "/");
    let lower = clean_fwd.to_lowercase();
    let mut rel_sub: Option<String> = None;
    for marker in ["LoaderFlow_LUTs/", "loaderflow_luts/"] {
        if let Some(idx) = lower.find(&marker.to_lowercase()) {
            rel_sub = Some(clean_fwd[idx + marker.len()..].to_string());
            break;
        }
    }

    let search_dirs = vec![
        home_dir().join("Videos").join("LoaderFlow_LUTs"),
        home_dir().join("Movies").join("LoaderFlow_LUTs"),
        workspace_root().join("presets").join("LoaderFlow_LUTs"),
    ];

    for base in &search_dirs {
        if let Some(rs) = &rel_sub {
            let cand = base.join(rs.replace('/', std::path::MAIN_SEPARATOR_STR));
if cand.exists() {
                return Some(canonical_clean(&cand));
            }
        }
        let base_name = Path::new(&clean)
            .file_name()
            .map(|f| f.to_string_lossy().into_owned())
            .unwrap_or_default();
        let base_cand = base.join(&base_name);
if base_cand.exists() {
            return Some(canonical_clean(&base_cand));
        }
    }

    let target_name = Path::new(&clean)
        .file_name()
        .map(|f| f.to_string_lossy().to_lowercase())
        .unwrap_or_default();
    for base in &search_dirs {
        if !base.exists() {
            continue;
        }
        if let Ok(files) = walk_dir(base) {
            for fp in files {
                if Path::new(&fp)
                    .file_name()
                    .map(|f| f.to_string_lossy().to_lowercase() == target_name)
                    .unwrap_or(false)
                {
return Some(canonical_clean(Path::new(&fp)));
                }
            }
        }
    }

    Some(clean)
}

fn walk_dir(dir: &Path) -> std::io::Result<Vec<String>> {
    let mut out = Vec::new();
    let mut stack = vec![dir.to_path_buf()];
    while let Some(cur) = stack.pop() {
        let rd = std::fs::read_dir(&cur)?;
        for entry in rd.flatten() {
            let p = entry.path();
            if p.is_dir() {
                stack.push(p);
            } else {
                out.push(p.to_string_lossy().into_owned());
            }
        }
    }
    Ok(out)
}

fn get_ffmpeg() -> PathBuf {
    if let Some(appdata) = std::env::var_os("APPDATA") {
        let cfg = PathBuf::from(appdata).join("LoaderFlow").join("config.json");
        if let Ok(txt) = std::fs::read_to_string(&cfg) {
            if let Ok(v) = serde_json::from_str::<Value>(&txt) {
                if let Some(fp) = v
                    .get("engines")
                    .and_then(|e| e.get("ffmpeg"))
                    .and_then(|f| f.as_str())
                {
                    if !fp.is_empty() && Path::new(fp).exists() {
                        return PathBuf::from(fp);
                    }
                }
            }
        }
    }
    let root = workspace_root();
    for c in [
        root.join("ffmpeg").join("bin").join("ffmpeg.exe"),
        root.join("ffmpeg").join("bin").join("ffmpeg"),
        root.join("ffmpeg").join("ffmpeg"),
    ] {
        if c.exists() {
            return c;
        }
    }
    if let Some(p) = which("ffmpeg") {
        return p;
    }
    PathBuf::from("ffmpeg")
}

fn which(name: &str) -> Option<PathBuf> {
    let exe = if cfg!(windows) {
        format!("{}.exe", name)
    } else {
        name.to_string()
    };
    let path_var = std::env::var_os("PATH")?;
    for dir in std::env::split_paths(&path_var) {
        let cand = dir.join(&exe);
        if cand.exists() {
            return Some(cand);
        }
    }
    None
}

fn is_image_path(path: &str) -> bool {
    let lower = path.to_lowercase();
    lower.ends_with(".jpg")
        || lower.ends_with(".jpeg")
        || lower.ends_with(".png")
        || lower.ends_with(".webp")
        || lower.ends_with(".tif")
        || lower.ends_with(".tiff")
        || lower.ends_with(".bmp")
}

fn send_udp_packet(port: u16, payload: &Value) -> Result<(), String> {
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

pub fn send_transport_to_port(port: u16, payload: &Value) -> Result<(), String> {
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
        let mut throttle = SEEK_THROTTLE.lock().unwrap();
        throttle.pending = None;
        drop(throttle);
        send_udp_packet(port, payload)
    }
}

/// Apply loop / boundary rules to the raw transport position.
/// Returns (target, wrapped, ended):
///  - wrapped: the position jumped to the loop boundary (requires a seek/play to resync the engine)
///  - ended: playback reached a non-loop boundary (pause + ended event)
fn transport_step_bounds(st: &DeckLinkPlayoutState, mut target: f64) -> (f64, bool, bool) {
    if target < 0.0 {
        target = 0.0;
    }
    let looping = st.loop_playback;
    if let (Some(a), Some(b)) = (st.mark_in, st.mark_out) {
        if b > a {
            if target < a {
                return (if looping { b } else { a }, looping, !looping);
            }
            if target > b {
                return (if looping { a } else { b }, looping, !looping);
            }
            return (target, false, false);
        }
    }
    if let Some(a) = st.mark_in {
        if target < a {
            return (a, false, false);
        }
    }
    if let Some(b) = st.mark_out {
        if target > b {
            return (if looping { 0.0 } else { b }, looping, !looping);
        }
    }
    (target, false, false)
}

fn ensure_transport_driver() {
    if TRANSPORT_DRIVER_UP.swap(true, Ordering::SeqCst) {
        return;
    }
    std::thread::spawn(transport_driver_main);
}

/// Native transport driver (frame-step scheduler + timeline clock).
///
/// The minimal Windows engine only understands play / pause / seek over UDP:
///  - forward 1x  -> engine native play (smooth realtime), re-seek only on loop wrap
///  - else         -> engine paused, per-frame seek stepping at ~30 Hz implementing
///                    2x/4x/8x and reverse (-1/-2/-4/-8)
/// Every tick advances last_known_time and broadcasts a timeupdate so the GUI
/// playhead progresses and K-mid-shuttle resumes from the correct position.
fn transport_driver_main() {
    let mut tick = 0u32;
    loop {
        std::thread::sleep(Duration::from_millis(33));
        let mut st = GLOBAL_DECKLINK_STATE.lock().unwrap();
        if !st.is_streaming || st.process.is_none() || !st.ctl_engaged || st.is_paused {
            continue;
        }
        let vp = st
            .video_path
            .as_deref()
            .map(|p| p.replace('\\', "/"))
            .unwrap_or_default();
        if vp.is_empty() {
            continue;
        }
        let speed = st.speed;
        let port = st.udp_port;
        let fps = st.fps.max(1.0);
        let now = Instant::now();
        let dt = st
            .ctl_anchor
            .as_ref()
            .map(|a| now.duration_since(*a).as_secs_f64())
            .unwrap_or(0.0);
        let raw = st.ctl_pos_at_anchor + dt * speed;
        let (target, wrapped, ended) = transport_step_bounds(&st, raw);
        st.last_known_time = target;
        tick = tick.wrapping_add(1);
        if tick % 15 == 0 || wrapped || ended {
            tlog(&format!("DRV t={:.3} sp={} wrap={} end={}", target, speed, wrapped, ended));
        }

        if ended {
            st.is_paused = true;
            st.ctl_engaged = false;
            let _ = send_udp_packet(
                port,
                &json!({"action": "pause", "time": target, "video_path": vp}),
            );
            drop(st);
            transport_emit(TransportEvent::TimeUpdate(target));
            transport_emit(TransportEvent::Ended(target));
            continue;
        }

        let whole_step = 1.0 / fps;
        if speed.abs() > 0.0 {
            // Continuous native playback (both forward and reverse):
            // C++ engine drives itself smoothly via internal clock + RamFrameCache.
            // On loop wrap, re-issue play at target with speed and loop flags.
            if wrapped {
                let _ = send_udp_packet(
                    port,
                    &json!({
                        "action": "play",
                        "time": target,
                        "speed": speed,
                        "video_path": vp,
                        "loop": st.loop_playback
                    }),
                );
                st.ctl_pos_at_anchor = target;
                st.ctl_anchor = Some(Instant::now());
                st.ctl_last_target = target;
            }
        } else {
            // Stepping mode (speed == 0 / scrubbing): engine paused, seek per frame.
            let moved = (target - st.ctl_last_target).abs();
            if wrapped {
                st.ctl_pos_at_anchor = target;
                st.ctl_anchor = Some(Instant::now());
                st.ctl_last_target = target;
            } else if moved >= whole_step * 0.5 {
                st.ctl_last_target = target;
            }
            if wrapped || moved >= whole_step * 0.5 {
                let _ = send_udp_packet(
                    port,
                    &json!({"action": "seek", "time": target, "video_path": vp}),
                );
            }
        }
        transport_emit(TransportEvent::TimeUpdate(target));
    }
}

/// (Re)engage the native transport driver for a media session.
fn engage_transport_ctl(st: &mut DeckLinkPlayoutState, memory_time: f64) {
    ensure_transport_driver();
    st.ctl_pos_at_anchor = memory_time;
    st.ctl_anchor = Some(Instant::now());
    st.ctl_last_target = memory_time;
}

fn sync_grade(st: &DeckLinkPlayoutState, action: Option<&str>, extra: Option<&Value>) {
    let lut = resolve_lut_path(st.lut_path.as_deref()).unwrap_or_default();
    let video = st
        .video_path
        .as_deref()
        .map(|p| p.replace('\\', "/"))
        .unwrap_or_default();
    let mut grade_payload = json!({
        "time": st.last_known_time,
        "frame": st.last_known_frame,
        "view_mode": st.view_mode,
        "bypass": st.bypass,
        "zebra_mode": st.zebra_mode,
        "log_format": st.log_format,
        "exposure": st.exposure,
        "contrast": st.contrast,
        "pivot": st.pivot,
        "temperature": st.temperature,
        "tint": st.tint,
        "highlights": st.highlights,
        "shadows": st.shadows,
        "cdl_slope": st.cdl_slope.clone().unwrap_or_else(|| vec![1.0, 1.0, 1.0]),
        "cdl_offset": st.cdl_offset.clone().unwrap_or_else(|| vec![0.0, 0.0, 0.0]),
        "cdl_power": st.cdl_power.clone().unwrap_or_else(|| vec![1.0, 1.0, 1.0]),
        "cdl_saturation": st.cdl_saturation.unwrap_or(1.0),
        "lut_path": lut,
        "lut_mix": if st.lut_mix.is_nan() { 1.0 } else { st.lut_mix },
        "curves": st.curves.clone().unwrap_or(Value::Null),
        "video_path": video,
        "sync_offset_frames": st.sync_offset_frames,
        "loop": st.loop_playback,
        "speed": st.speed,
        "mark_in": st.mark_in.unwrap_or(-1.0),
        "mark_out": st.mark_out.unwrap_or(-1.0),
    });
    if let Some(a) = action {
        grade_payload["action"] = json!(a);
    }
    if let Some(ext) = extra {
        if let Some(obj) = ext.as_object() {
            for (k, v) in obj {
                grade_payload[k] = v.clone();
            }
        }
    }
    let _ = send_udp_packet(st.udp_port, &grade_payload);
}

fn kill_child(st: &mut DeckLinkPlayoutState) {
    if let Some(mut proc) = st.process.take() {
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

        let start = Instant::now();
        loop {
            match proc.try_wait() {
                Ok(Some(_)) => break,
                Ok(None) => {
                    if start.elapsed() > Duration::from_millis(500) {
                        let _ = proc.kill();
                        let _ = proc.wait();
                        break;
                    }
                    std::thread::sleep(Duration::from_millis(20));
                }
                Err(_) => break,
            }
        }
    }

    #[cfg(unix)]
    {
        let _ = Command::new("killall").arg("-TERM").arg("decklink_output_engine").status();
        let _ = Command::new("pkill").arg("-TERM").arg("-f").arg("decklink_output_engine").status();
    }
    #[cfg(windows)]
    {
        let _ = silent_command("taskkill")
            .args(["/F", "/IM", "decklink_output_engine.exe"])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status();
    }
}

fn kill_local(mut proc: Child) {
    drop(proc.stdin.take());
    #[cfg(not(unix))]
    {
        let _ = proc.kill();
    }
    #[cfg(unix)]
    {
        let _ = Command::new("kill").arg("-TERM").arg(proc.id().to_string()).status();
    }
    let _ = proc.wait();
}

fn stop_internal(st: &mut DeckLinkPlayoutState) {
    let _ = send_udp_packet(st.udp_port, &json!({"action": "stop"}));
    kill_child(st);
    st.is_streaming = false;
    st.is_paused = false;
    st.mode = "idle".into();
    st.video_path = None;
    st.still_path = None;
    st.split_mode = false;
    st.split_left_path = None;
    st.split_right_path = None;
    st.last_known_time = 0.0;
    st.active_device = None;
    st.active_mode = None;
    st.current_video = None;
    st.ctl_engaged = false;
    st.ctl_anchor = None;
    st.ctl_pos_at_anchor = 0.0;
    st.ctl_last_target = 0.0;
    // Reset shuttle state so a session that stopped at 2x/reverse (or mid-mark)
    // does not leak speed/bounds into the next engine spawn.
    st.speed = 1.0;
    st.mark_in = None;
    st.mark_out = None;
    st.last_known_frame = 0;
}

pub fn stop_playout() -> Result<(), String> {
    let mut st = GLOBAL_DECKLINK_STATE.lock().unwrap();
    stop_internal(&mut st);
    log::info!("[vf-decklink] Stopped engine process cleanly with blackout");
    Ok(())
}

pub fn send_grade_update(grade_json: &Value) -> Result<(), String> {
    let port = {
        let state = GLOBAL_DECKLINK_STATE.lock().unwrap();
        state.udp_port
    };
    send_udp_packet(port, grade_json)
}

pub fn send_transport(payload: &Value) -> Result<(), String> {
    let port = {
        let state = GLOBAL_DECKLINK_STATE.lock().unwrap();
        state.udp_port
    };
    send_transport_to_port(port, payload)
}

pub fn push_frame(raw_bytes: &[u8]) -> Result<(), String> {
    // Same frame (false color BGRA) → WebSocket 8765 preview so forward/reverse
    // GUI canvas stays live frame-by-frame, matching the SDI monitor output on
    // the minimal engine. Cheap clone; a newer frame always supersedes it.
    let pts_ms = (current_playback_time() * 1000.0).round() as i64;
    let width = 1920u16;
    let height = 1080u16;
    let preview_raw = raw_bytes.to_vec();
    broadcast_preview_frame(PreviewFrame {
        width,
        height,
        flip: false,
        fmt: bgra_format_byte(),
        pts_ms,
        bgra: preview_raw,
    });

    // Take the engine stdin OUT of the DeckLink lock, then write — a blocking
    // write_all to a pipe whose reader (minimal engine) is slower must never
    // hold GLOBAL_DECKLINK_STATE, or the GUI main thread wedges ("not
    // responding") on the next lock acquisition.
    let mut maybe_stdin = {
        let mut state = GLOBAL_DECKLINK_STATE.lock().unwrap();
        if !state.is_streaming {
            return Ok(());
        }
        match state.process {
            Some(ref mut proc) => proc.stdin.take(),
            None => None,
        }
    };

    if let Some(mut stdin) = maybe_stdin.take() {
        let res = (|| -> std::io::Result<()> {
            stdin.write_all(raw_bytes)?;
            let _ = stdin.flush();
            Ok(())
        })();
        let mut state = GLOBAL_DECKLINK_STATE.lock().unwrap();
        if let Some(ref mut proc) = state.process {
            proc.stdin = Some(stdin);
        }
        res.map_err(|e| format!("Failed to write frame to DeckLink stdin: {}", e))?;
    }
    Ok(())
}

pub fn get_playout_status() -> Value {
    let state = GLOBAL_DECKLINK_STATE.lock().unwrap();
    json!({
        "is_active": state.is_streaming,
        "device_index": state.active_device,
        "display_mode": state.active_mode,
        "current_video": state.current_video,
        "udp_port": state.udp_port
    })
}

fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::String(s) => !s.is_empty(),
        Value::Number(n) => n.as_f64().map(|f| f != 0.0).unwrap_or(false),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}

fn arr_f64(v: &Value, key: &str) -> Option<Vec<f64>> {
    v.get(key).and_then(|x| x.as_array()).map(|arr| {
        arr.iter().filter_map(|e| e.as_f64()).collect::<Vec<f64>>()
    })
}

fn f64_or(v: &Value, key: &str, default: f64) -> f64 {
    v.get(key)
        .and_then(|x| if x.is_null() { None } else { x.as_f64() })
        .unwrap_or(default)
}

fn bool_or(v: &Value, key: &str, default: bool) -> bool {
    v.get(key)
        .and_then(|x| if x.is_null() { None } else { x.as_bool() })
        .unwrap_or(default)
}

fn opt_string(v: &Value, key: &str) -> Option<String> {
    v.get(key)
        .and_then(|x| x.as_str())
        .map(|s| s.to_string())
}

fn norm_eq(a: &str, b: &str) -> bool {
    let na = a.replace('\\', "/").trim_end_matches('/').to_string();
    let nb = b.replace('\\', "/").trim_end_matches('/').to_string();
    na == nb
}

fn img_fit_1080(img: &image::RgbImage) -> image::RgbImage {
    let (iw, ih) = (img.width() as f64, img.height() as f64);
    let scale = f64::min(1920.0 / iw, 1080.0 / ih);
    let nw = (iw * scale).max(1.0) as u32;
    let nh = (ih * scale).max(1.0) as u32;
    let res = image::imageops::resize(img, nw, nh, image::imageops::FilterType::Triangle);
    let mut bg = image::RgbImage::from_pixel(1920, 1080, image::Rgb([0, 0, 0]));
    image::imageops::replace(&mut bg, &res, ((1920 - nw) as i64) / 2, ((1080 - nh) as i64) / 2);
    bg
}

fn open_rgb(path: &str) -> Result<image::RgbImage, String> {
    image::ImageReader::open(path)
        .map_err(|e| e.to_string())?
        .decode()
        .map_err(|e| e.to_string())
        .map(|d| d.into_rgb8())
}

fn to_engine_bytes(img: &image::RgbImage, bgra_native: bool) -> Vec<u8> {
    let mut out = Vec::with_capacity((1920 * 1080 * 4) as usize);
    if bgra_native {
        for p in img.pixels() {
            out.extend_from_slice(&[p[2], p[1], p[0], 255]);
        }
    } else {
        for y in (0..img.height()).rev() {
            for x in 0..img.width() {
                let p = img.get_pixel(x, y);
                out.extend_from_slice(&[p[0], p[1], p[2], 255]);
            }
        }
    }
    out
}

#[cfg(windows)]
fn connect_engine() -> Result<TcpStream, String> {
    let addr = "127.0.0.1:9098"
        .parse::<std::net::SocketAddr>()
        .map_err(|e| e.to_string())?;
    for _ in 0..4 {
        match TcpStream::connect_timeout(&addr, Duration::from_millis(50)) {
            Ok(s) => {
                let _ = s.set_write_timeout(Some(Duration::from_millis(500)));
                return Ok(s);
            }
            Err(_) => std::thread::sleep(Duration::from_millis(25)),
        }
    }
    Err("Failed to connect to engine TCP 9098".to_string())
}

#[cfg(unix)]
fn connect_engine() -> Result<std::os::unix::net::UnixStream, String> {
    use std::os::unix::net::UnixStream;
    let sock_path = "/tmp/loaderflow_decklink.sock";
    for _ in 0..30 {
        if Path::new(sock_path).exists() {
            match UnixStream::connect(sock_path) {
                Ok(s) => {
                    let _ = s.set_write_timeout(Some(Duration::from_secs(2)));
                    return Ok(s);
                }
                Err(_) => std::thread::sleep(Duration::from_millis(50)),
            }
        } else {
            std::thread::sleep(Duration::from_millis(50));
        }
    }
    Err(format!("Failed to connect to Unix socket {}", sock_path))
}

fn push_raw_to_engine(raw: &[u8]) -> Result<(), String> {
    let mut s = connect_engine()?;
    s.write_all(raw)
        .map_err(|e| format!("Failed to push frame: {}", e))?;
    std::thread::sleep(Duration::from_millis(20));
    Ok(())
}

fn render_and_send(
    still: Option<&PathBuf>,
    left: Option<&PathBuf>,
    right: Option<&PathBuf>,
    split_pos: f64,
    bgra_native: bool,
) -> bool {
    let build = (|| -> Result<Vec<u8>, String> {
        if let (Some(l), Some(r)) = (left, right) {
            let a = img_fit_1080(&open_rgb(&l.to_string_lossy())?);
            let b = img_fit_1080(&open_rgb(&r.to_string_lossy())?);
            let split_x = (1920.0 * (split_pos.clamp(0.0, 100.0) / 100.0)) as u32;
            let mut canvas = image::RgbImage::from_pixel(1920, 1080, image::Rgb([0, 0, 0]));
            if split_x > 0 {
                let crop = image::imageops::crop_imm(&a, 0, 0, split_x, 1080).to_image();
                image::imageops::replace(&mut canvas, &crop, 0, 0);
            }
            if split_x < 1920 {
                let crop = image::imageops::crop_imm(&b, split_x, 0, 1920 - split_x, 1080).to_image();
                image::imageops::replace(&mut canvas, &crop, split_x as i64, 0);
            }
            Ok(to_engine_bytes(&canvas, bgra_native))
        } else if let Some(p) = still {
            let im = img_fit_1080(&open_rgb(&p.to_string_lossy())?);
            Ok(to_engine_bytes(&im, bgra_native))
        } else {
            Err("no still media".into())
        }
    })();

    match build {
        Ok(raw) => match push_raw_to_engine(&raw) {
            Ok(_) => {
                // Relay the exact SDI bytes (BGRA, false color included) to the
                // WebSocket 8765 bridge so the GUI canvas preview follows
                // reverse/shuttle frame-by-frame and matches the monitor on the
                // minimal Windows engine. Same bytes → monitor + GUI identical.
                broadcast_preview_frame(PreviewFrame {
                    width: 1920,
                    height: 1080,
                    flip: false,
                    fmt: bgra_format_byte(),
                    pts_ms: (current_playback_time() * 1000.0).round() as i64,
                    bgra: raw.clone(),
                });
                log::info!("[vf-decklink] Direct socket raw still sent successfully");
                true
            }
            Err(e) => {
                log::warn!("[vf-decklink] Direct socket raw still error: {}", e);
                false
            }
        },
        Err(e) => {
            log::warn!("[vf-decklink] Still render error: {}", e);
            false
        }
    }
}

fn bgra_format_byte() -> u8 {
    // 1 = BGRA native (matches what the frontend canvas uploads as a WebGL
    // BGRA texture; byte5 in the LFPV header is not validated by the hook).
    1
}

fn build_ffmpeg_single(video_path: &str, mode: &str, start_time: f64) -> Command {
    let fps = display_mode_to_fps(mode);
    let is_image = is_image_path(video_path);
    let mut cmd = silent_command(get_ffmpeg());
    cmd.args(["-hide_banner", "-loglevel", "warning"]);
    if !is_image && start_time >= 0.0 {
        let ss = format!("{:.3}", start_time);
        cmd.args(["-ss", ss.as_str(), "-accurate_seek"]);
    }
    if !is_image {
        #[cfg(target_os = "windows")]
        {
            cmd.args(["-hwaccel", "d3d11va"]);
        }
        #[cfg(target_os = "macos")]
        {
            cmd.args(["-hwaccel", "videotoolbox"]);
        }
    }
    cmd.arg("-i").arg(video_path);
    cmd.args(["-frames:v", "1"]);
    let filters = format!(
        "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=black,fps={}",
        fps
    );
    cmd.args(["-vf", filters.as_str()]);
    #[cfg(windows)]
    cmd.args(["-f", "rawvideo", "-pix_fmt", "bgra", "-an", "tcp://127.0.0.1:9098"]);
    #[cfg(unix)]
    cmd.args(["-f", "rawvideo", "-pix_fmt", "bgra", "-an", "unix:///tmp/loaderflow_decklink.sock"]);
    cmd.stdout(Stdio::null()).stderr(Stdio::null());
    cmd
}

fn send_single_frame(seek_time: f64) {
    let (process_alive, split_mode, bgra_native, split_pos, left, right, still, video, _is_paused, mode, udp_port) = {
        let st = GLOBAL_DECKLINK_STATE.lock().unwrap();
        (
            st.process.is_some(),
            st.split_mode,
            st.bgra_native,
            st.split_pos,
            st.split_left_path.clone().map(PathBuf::from),
            st.split_right_path.clone().map(PathBuf::from),
            st.still_path.clone().map(PathBuf::from),
            st.video_path.clone().map(PathBuf::from),
            st.is_paused,
            st.active_mode.clone().unwrap_or_else(|| "1080p25".to_string()),
            st.udp_port,
        )
    };
    if !process_alive {
        return;
    }

    if let Some(v) = &video {
        if v.exists() {
            let _ = send_udp_packet(udp_port, &json!({"action": "seek", "time": seek_time}));
            return;
        }
    }

    if split_mode {
        if let (Some(l), Some(r)) = (&left, &right) {
            if l.exists() && r.exists() {
                if render_and_send(None, Some(l), Some(r), split_pos, bgra_native) {
                    return;
                }
            }
        }
    }
    if let Some(p) = &still {
        if p.exists() {
            if render_and_send(Some(p), None, None, split_pos, bgra_native) {
                return;
            }
        }
    }

    let source = match (&video, &still) {
        (Some(v), _) if v.exists() => Some(v),
        (_, Some(s)) if s.exists() => Some(s),
        _ => None,
    };
    let Some(src) = source else { return; };

    let _ = send_udp_packet(udp_port, &json!({"action": "flush_pipe"}));
    let req_start = if Some(src) == video.as_ref() {
        seek_time
    } else {
        0.0
    };
    let mut cmd = build_ffmpeg_single(&src.to_string_lossy(), &mode, req_start);
    match cmd.spawn() {
        Ok(mut child) => {
            let start = Instant::now();
            loop {
                if child.try_wait().map(|s| s.is_some()).unwrap_or(true) {
                    break;
                }
                if start.elapsed() > Duration::from_secs(5) {
                    let _ = child.kill();
                    let _ = child.wait();
                    break;
                }
                std::thread::sleep(Duration::from_millis(20));
            }
            log::info!(
                "[vf-decklink] Single frame rendered from {} at t={:.3}s",
                src.display(),
                seek_time
            );
        }
        Err(e) => log::error!("[vf-decklink] Failed to render single frame: {}", e),
    }
}

pub fn pause(payload: &Value) -> Value {
    let mut st = GLOBAL_DECKLINK_STATE.lock().unwrap();
    internal_pause(&mut st, payload)
}

fn internal_pause(st: &mut DeckLinkPlayoutState, payload: &Value) -> Value {
    let current_time = payload
        .get("time")
        .and_then(|t| t.as_f64())
        .unwrap_or(st.last_known_time);
    if !st.is_streaming || st.process.is_none() {
        return json!({"ok": false, "error": "Not streaming"});
    }
    st.last_known_time = current_time;
    st.is_paused = true;
    st.speed = 0.0;
    st.ctl_engaged = false;
    st.ctl_last_target = current_time;
    tlog(&format!("CMD pause time={:.3} vp={}", current_time, st.video_path.as_deref().unwrap_or("").replace('\\', "/")));
    let vp = st
        .video_path
        .as_deref()
        .map(|p| p.replace('\\', "/"))
        .unwrap_or_default();
    sync_grade(
        st,
        Some("pause"),
        Some(&json!({"time": current_time, "speed": 0.0, "video_path": vp})),
    );
    transport_emit(TransportEvent::TimeUpdate(current_time));
    transport_emit(TransportEvent::Paused(current_time));
    json!({"ok": true, "paused": true, "time": current_time})
}

pub fn play(payload: &Value) -> Value {
    let mut st = GLOBAL_DECKLINK_STATE.lock().unwrap();
    internal_play(&mut st, payload)
}

fn internal_play(st: &mut DeckLinkPlayoutState, payload: &Value) -> Value {
    let start_time = payload
        .get("time")
        .and_then(|t| t.as_f64())
        .unwrap_or(st.last_known_time);
    let speed = payload
        .get("speed")
        .and_then(|s| s.as_f64())
        .unwrap_or(1.0);

    if !st.is_streaming || st.process.is_none() {
        return json!({"ok": false, "error": "Not streaming"});
    }

    if let Some(vp) = payload.get("video_path").and_then(|v| v.as_str()) {
        if !vp.is_empty() {
            // JS resolveAbsPath uses forward-slashes (e.g. "D:/project/proxies/clip.mp4").
            // Convert to the native OS separator before calling exists() so Windows paths resolve.
            let vp_native = vp.replace('/', std::path::MAIN_SEPARATOR_STR);
            if Path::new(&vp_native).exists() {
                st.video_path = Some(vp.to_string());
            } else {
                tlog(&format!("WARN internal_play: video_path not found on disk: {}", vp));
            }
        }
    }

    st.loop_playback = bool_or(payload, "loop", false);
    if let Some(mi) = payload.get("mark_in") {
        st.mark_in = if mi.is_null() { None } else { mi.as_f64() };
    }
    if let Some(mo) = payload.get("mark_out") {
        st.mark_out = if mo.is_null() { None } else { mo.as_f64() };
    }
    st.speed = speed;

    if let Some(v) = payload.get("view_mode") {
        if !v.is_null() {
            st.view_mode = v.as_str().unwrap_or("lut1").to_string();
        }
    }
    if let Some(v) = payload.get("bypass") {
        if !v.is_null() {
            st.bypass = v.as_bool().unwrap_or(false);
        }
    }
    if let Some(v) = payload.get("zebra_mode") {
        if !v.is_null() {
            st.zebra_mode = v.as_str().unwrap_or("highlights").to_string();
        }
    }
    if let Some(v) = payload.get("log_format") {
        if !v.is_null() {
            st.log_format = v.as_str().unwrap_or("sony_slog3").to_string();
        }
    }
    let fld = |k: &str| -> Option<f64> {
        payload
            .get(k)
            .and_then(|x| if x.is_null() { None } else { x.as_f64() })
    };
    if let Some(v) = fld("exposure") {
        st.exposure = v;
    }
    if let Some(v) = fld("contrast") {
        st.contrast = v;
    }
    if let Some(v) = fld("pivot") {
        st.pivot = v;
    }
    if let Some(v) = fld("temperature") {
        st.temperature = v;
    }
    if let Some(v) = fld("tint") {
        st.tint = v;
    }
    if let Some(v) = fld("highlights") {
        st.highlights = v;
    }
    if let Some(v) = fld("shadows") {
        st.shadows = v;
    }
    if let Some(v) = payload.get("cdl_slope") {
        st.cdl_slope = v.as_array().map(|a| a.iter().filter_map(|e| e.as_f64()).collect());
    }
    if let Some(v) = payload.get("cdl_offset") {
        st.cdl_offset = v.as_array().map(|a| a.iter().filter_map(|e| e.as_f64()).collect());
    }
    if let Some(v) = payload.get("cdl_power") {
        st.cdl_power = v.as_array().map(|a| a.iter().filter_map(|e| e.as_f64()).collect());
    }
    if let Some(v) = payload.get("cdl_saturation") {
        if !v.is_null() {
            st.cdl_saturation = v.as_f64();
        }
    }
    if let Some(v) = payload.get("lut_path") {
        st.lut_path = resolve_lut_path(v.as_str());
    }
    if let Some(v) = fld("lut_mix") {
        st.lut_mix = v;
    }
    if let Some(v) = payload.get("curves") {
        st.curves = Some(v.clone());
    }

    if st.video_path.is_none() {
        return json!({"ok": false, "error": "No video file available for playback"});
    }

    st.last_known_time = start_time;
    st.is_paused = false;
    let loop_state = st.loop_playback;
    tlog(&format!("CMD play time={:.3} speed={} loop={} mode={}", start_time, speed, loop_state, st.mode));
    let vp = st
        .video_path
        .as_deref()
        .map(|p| p.replace('\\', "/"))
        .unwrap_or_default();

    if st.mode == "ffmpeg_native" {
        engage_transport_ctl(st, start_time);
        st.ctl_engaged = true;
        if speed.abs() > 0.0 {
            sync_grade(
                st,
                Some("play"),
                Some(&json!({"time": start_time, "speed": speed, "video_path": vp, "loop": loop_state})),
            );
        } else {
            // Speed == 0: pause the engine and hold the start frame.
            sync_grade(
                st,
                Some("pause"),
                Some(&json!({"time": start_time, "video_path": vp})),
            );
            sync_grade(
                st,
                Some("seek"),
                Some(&json!({"time": start_time, "video_path": vp})),
            );
        }
    } else {
        sync_grade(
            st,
            Some("play"),
            Some(&json!({"time": start_time, "speed": speed, "video_path": vp, "loop": loop_state})),
        );
    }
    transport_emit(TransportEvent::TimeUpdate(start_time));
    json!({"ok": true, "playing": true, "time": start_time, "speed": speed, "fps": st.fps})
}

pub fn seek(payload: &Value) -> Value {
    let mut st = GLOBAL_DECKLINK_STATE.lock().unwrap();
    let needs_single = {
        let has_video = st.video_path.is_some();
        let has_still = st.still_path.is_some();
        let active = st.is_streaming && st.process.is_some();
        !has_video && has_still && active
    };
    let res = internal_seek(&mut st, payload);
    drop(st);
    if needs_single {
        if let Some(t) = res.get("seek_time").and_then(|x| x.as_f64()) {
            send_single_frame(t);
        }
    }
    res
}

fn internal_seek(st: &mut DeckLinkPlayoutState, payload: &Value) -> Value {
    if !st.is_streaming || st.process.is_none() {
        return json!({"ok": false, "error": "Not streaming"});
    }
    if st.video_path.is_none() && st.still_path.is_none() {
        return json!({"ok": false, "error": "Not in FFmpeg native mode"});
    }

    let seek_time = payload
        .get("time")
        .and_then(|t| t.as_f64())
        .unwrap_or(0.0);
    st.last_known_time = seek_time;
    st.ctl_last_target = seek_time;
    let is_paused = st.is_paused;
    let has_video = st.video_path.is_some();
    tlog(&format!("CMD seek time={:.3} paused={} has_video={}", seek_time, is_paused, has_video));

    if has_video {
        let vp = st
            .video_path
            .as_deref()
            .map(|p| p.replace('\\', "/"))
            .unwrap_or_default();
        sync_grade(
            st,
            Some("pause"),
            Some(&json!({"time": seek_time, "video_path": vp})),
        );
        sync_grade(
            st,
            Some("seek"),
            Some(&json!({"time": seek_time, "video_path": vp})),
        );
        if !is_paused && st.mode == "ffmpeg_native" && st.speed.abs() > 0.0 {
            // Scrub during native playback at ANY speed: resume the engine from the
            // scrub target with the current shuttle speed. Gating on speed==1.0 left
            // the engine paused after a scrub during 2x/reverse (SDI freeze).
            sync_grade(
                st,
                Some("play"),
                Some(&json!({"time": seek_time, "speed": st.speed, "video_path": vp, "loop": st.loop_playback})),
            );
        }
    } else {
        sync_grade(st, None, None);
    }

    transport_emit(TransportEvent::SeekAck(seek_time));
    transport_emit(TransportEvent::TimeUpdate(seek_time));

    json!({"ok": true, "seek_time": seek_time, "is_paused": is_paused})
}

pub fn speed(payload: &Value) -> Value {
    let mut st = GLOBAL_DECKLINK_STATE.lock().unwrap();
    internal_speed(&mut st, payload)
}

fn internal_speed(st: &mut DeckLinkPlayoutState, payload: &Value) -> Value {
    if !st.is_streaming || st.process.is_none() {
        return json!({"ok": false, "error": "Not streaming"});
    }
    let s = payload
        .get("speed")
        .and_then(|x| x.as_f64())
        .unwrap_or(1.0);
    let prev = st.speed;
    st.speed = s;
    tlog(&format!("CMD speed {} -> {} paused={} mode={}", prev, s, st.is_paused, st.mode));
    let _ = send_udp_packet(st.udp_port, &json!({"action": "speed", "speed": s}));
    if st.mode == "ffmpeg_native"
        && st.video_path.is_some()
        && !st.is_paused
        && (s - prev).abs() > f64::EPSILON
    {
        let cur = st.last_known_time;
        engage_transport_ctl(st, cur);
        st.ctl_engaged = true;
        let vp = st
            .video_path
            .as_deref()
            .map(|p| p.replace('\\', "/"))
            .unwrap_or_default();
        if s.abs() > f64::EPSILON {
            // Engine self-drives at any non-zero speed (transport_driver_main only
            // steps when speed==0). The UDP action: "speed" packet above already seamlessly
            // updates the playback rate in the engine without flushing buffers or seeking.
        } else {
            // speed == 0: hold the current frame.
            sync_grade(
                st,
                Some("pause"),
                Some(&json!({"time": cur, "video_path": vp})),
            );
            sync_grade(
                st,
                Some("seek"),
                Some(&json!({"time": cur, "video_path": vp})),
            );
        }
        transport_emit(TransportEvent::TimeUpdate(cur));
    }
    json!({"ok": true, "speed": s})
}

pub fn sync(payload: &Value) -> Value {
    let st = GLOBAL_DECKLINK_STATE.lock().unwrap();
    if !st.is_streaming || st.process.is_none() {
        return json!({"ok": false});
    }
    let t = payload
        .get("time")
        .and_then(|x| x.as_f64())
        .unwrap_or(0.0);
    let off = st.sync_offset_frames;
    let _ = send_udp_packet(
        st.udp_port,
        &json!({"action": "sync", "time": t, "sync_offset_frames": off}),
    );
    json!({"ok": true})
}

pub fn send_transport_endpoint(payload: &Value) -> Value {
    let mut st = GLOBAL_DECKLINK_STATE.lock().unwrap();
    if !st.is_streaming || st.process.is_none() {
        return json!({"ok": false, "error": "Not streaming"});
    }
    match payload.get("action").and_then(|a| a.as_str()) {
        Some("play") => internal_play(&mut st, payload),
        Some("pause") => internal_pause(&mut st, payload),
        Some("seek") | Some("scrub") => internal_seek(&mut st, payload),
        Some("speed") => internal_speed(&mut st, payload),
        _ => {
            let _ = send_udp_packet(st.udp_port, payload);
            json!({"ok": true})
        }
    }
}

fn apply_grade_payload(st: &mut DeckLinkPlayoutState, body: &Value) -> (bool, bool) {
    if !st.is_streaming || st.process.is_none() {
        return (false, false);
    }

    if let Some(v) = body.get("view_mode") {
        if !v.is_null() {
            st.view_mode = v.as_str().unwrap_or("lut1").to_string();
        }
    }
    if let Some(v) = body.get("bypass") {
        if !v.is_null() {
            st.bypass = v.as_bool().unwrap_or(false);
        }
    }
    if let Some(v) = body.get("zebra_mode") {
        if !v.is_null() {
            st.zebra_mode = v.as_str().unwrap_or("highlights").to_string();
        }
    }
    if let Some(v) = body.get("log_format") {
        if !v.is_null() {
            st.log_format = v.as_str().unwrap_or("sony_slog3").to_string();
        }
    }
    if let Some(v) = body.get("loop") {
        if !v.is_null() {
            st.loop_playback = v.as_bool().unwrap_or(false);
        }
    }

    let fld = |k: &str| -> Option<f64> {
        body.get(k)
            .and_then(|x| if x.is_null() { None } else { x.as_f64() })
    };
    if let Some(v) = fld("exposure") {
        st.exposure = v;
    }
    if let Some(v) = fld("contrast") {
        st.contrast = v;
    }
    if let Some(v) = fld("pivot") {
        st.pivot = v;
    }
    if let Some(v) = fld("temperature") {
        st.temperature = v;
    }
    if let Some(v) = fld("tint") {
        st.tint = v;
    }
    if let Some(v) = fld("highlights") {
        st.highlights = v;
    }
    if let Some(v) = fld("shadows") {
        st.shadows = v;
    }
    if let Some(v) = body.get("cdl_slope") {
        st.cdl_slope = v.as_array().map(|a| a.iter().filter_map(|e| e.as_f64()).collect());
    }
    if let Some(v) = body.get("cdl_offset") {
        st.cdl_offset = v.as_array().map(|a| a.iter().filter_map(|e| e.as_f64()).collect());
    }
    if let Some(v) = body.get("cdl_power") {
        st.cdl_power = v.as_array().map(|a| a.iter().filter_map(|e| e.as_f64()).collect());
    }
    if let Some(v) = body.get("cdl_saturation") {
        st.cdl_saturation = v.as_f64();
    }

    if let Some(raw) = body.get("lut_path") {
        let raw_lp = raw.as_str().unwrap_or("").to_string();
        if !raw_lp.is_empty() {
            st.lut_path = resolve_lut_path(Some(&raw_lp));
        } else {
            let clear = body
                .get("clear_lut")
                .map(|c| truthy(c))
                .unwrap_or(false);
            if clear || st.view_mode == "lut1" {
                st.lut_path = None;
            }
        }
    }
    if let Some(v) = fld("lut_mix") {
        st.lut_mix = v;
    }
    if let Some(v) = body.get("curves") {
        st.curves = Some(v.clone());
    }

    let mut has_media_change = false;
    if let Some(v) = body.get("split_mode") {
        let new_split = v.as_bool().unwrap_or(false);
        if new_split != st.split_mode {
            st.split_mode = new_split;
            has_media_change = true;
        }
    }
    if let Some(v) = body.get("split_left_path") {
        if let Some(s) = v.as_str() {
            if !s.is_empty() {
                if let Some(new_l) = resolve_media_path(Some(s)) {
                    let cur = st.split_left_path.as_deref().unwrap_or("");
                    if !norm_eq(&new_l, cur) {
                        st.split_left_path = Some(new_l);
                        has_media_change = true;
                    }
                }
            }
        }
    }
    if let Some(v) = body.get("split_right_path") {
        if let Some(s) = v.as_str() {
            if !s.is_empty() {
                if let Some(new_r) = resolve_media_path(Some(s)) {
                    let cur = st.split_right_path.as_deref().unwrap_or("");
                    if !norm_eq(&new_r, cur) {
                        st.split_right_path = Some(new_r);
                        has_media_change = true;
                    }
                }
            }
        }
    }
    if let Some(v) = body.get("split_pos") {
        if let Some(np) = v.as_f64() {
            if (np - st.split_pos).abs() > 0.1 {
                st.split_pos = np;
                has_media_change = true;
            }
        }
    }
    if let Some(v) = body.get("still_path") {
        if let Some(s) = v.as_str() {
            if !s.is_empty() {
                if let Some(new_s) = resolve_media_path(Some(s)) {
                    let cur = st.still_path.as_deref().unwrap_or("");
                    if !norm_eq(&new_s, cur) {
                        st.still_path = Some(new_s);
                        has_media_change = true;
                    }
                }
            }
        }
    }
    if let Some(v) = body.get("video_path") {
        if let Some(s) = v.as_str() {
            if !s.is_empty() {
                if let Some(new_v) = resolve_media_path(Some(s)) {
                    let cur = st.video_path.as_deref().unwrap_or("");
                    if !norm_eq(&new_v, cur) {
                        st.video_path = Some(new_v);
                        has_media_change = true;
                    }
                }
            }
        }
    }

    if let Some(tt) = body.get("time") {
        if let Some(t) = tt.as_f64() {
            st.last_known_time = t;
            if let Some(fr) = body.get("frame").and_then(|f| f.as_i64()) {
                st.last_known_frame = fr;
            } else {
                st.last_known_frame = (st.last_known_time * st.fps).round() as i64;
            }
        }
    } else if let Some(fr) = body.get("frame").and_then(|f| f.as_i64()) {
        st.last_known_frame = fr;
        st.last_known_time = st.last_known_frame as f64 / st.fps.max(1.0);
    }

    if let Some(v) = body.get("sync_offset_frames") {
        if let Some(o) = v.as_f64() {
            st.sync_offset_frames = o.clamp(-30.0, 30.0);
        }
    }

    sync_grade(st, None, None);
    let need_single = st.is_paused && has_media_change;
    (true, need_single)
}

pub fn update_grade(payload: &Value) -> Value {
    let (applied, need_single) = {
        let mut st = GLOBAL_DECKLINK_STATE.lock().unwrap();
        apply_grade_payload(&mut st, payload)
    };
    if need_single {
        let t = {
            let st = GLOBAL_DECKLINK_STATE.lock().unwrap();
            st.last_known_time
        };
        send_single_frame(t);
    }
    json!({"ok": applied, "applied": applied, "mode": "udp_live_ipc"})
}

pub fn get_status() -> Value {
    let mut st = GLOBAL_DECKLINK_STATE.lock().unwrap();
    if st.is_streaming {
        let dead = st
            .process
            .as_mut()
            .map(|p| p.try_wait().ok().flatten().is_some())
            .unwrap_or(true);
        if dead {
            st.is_streaming = false;
            st.process = None;
            st.is_paused = true;
        }
    }
    let mode = if st.is_streaming {
        st.mode.clone()
    } else {
        "idle".to_string()
    };
    json!({
        "ok": true,
        "is_streaming": st.is_streaming,
        "device_index": st.active_device,
        "display_mode": st.active_mode,
        "video_path": st.video_path,
        "mode": mode,
        "playback_time": st.last_known_time,
        "frames_written": st.frames_written,
        "fps": st.fps,
        "is_paused": st.is_paused,
        "is_sdi_active": st.is_streaming && st.active_device.is_some() && st.active_device.unwrap() >= 0,
        "is_virtual": st.is_streaming && st.active_device.is_some() && st.active_device.unwrap() < 0,
    })
}

/// P1-14 pre-spawn probe: cek apakah proses `decklink_output_engine` sudah
/// berjalan di sistem (owner mana pun — Python sidecar, instance lain, atau
/// sisa crash). Dipakai SEBELUM spawn engine di `start_playout_full` supaya
/// Rust dan sidecar tidak sama-sama spawn engine: di mac/linux dua engine
/// sama-sama bind TCP 8765 → salah satu kalah bind → WS transport gagal.
/// Name-based kill (killall/pkill, taskkill /IM) juga saling hit antar owner,
/// jadi probe proses ini pengaman utama anti double-spawn.
///
/// - Windows: `tasklist /FI "IMAGENAME eq decklink_output_engine.exe" /NH`.
/// - Unix: `pgrep -x decklink_output_engine` (rc 0 = ada). Linux memotong comm
///   process name jadi 15 karakter ("decklink_output"), sehingga pola nama
///   penuh tidak akan pernah match di Linux — pola terpotong ikut dicoba.
///
/// Graceful: spawn gagal / rc non-zero / error → false (spawn seperti biasa).
fn engine_already_running() -> bool {
    if cfg!(windows) {
        match silent_command("tasklist")
            .args(["/FI", "IMAGENAME eq decklink_output_engine.exe", "/NH"])
            .output()
        {
            Ok(out) => String::from_utf8_lossy(&out.stdout).contains("decklink_output_engine.exe"),
            Err(_) => false,
        }
    } else {
        for name in ["decklink_output_engine", "decklink_output"] {
            match silent_command("pgrep").args(["-x", name]).output() {
                Ok(out) if out.status.code() == Some(0) => return true,
                Ok(_) => continue,
                Err(_) => return false,
            }
        }
        false
    }
}

pub fn start_playout_full(payload: &Value) -> Result<Value, String> {
    let device_index = payload
        .get("device_index")
        .and_then(|v| v.as_i64())
        .unwrap_or(0) as i32;
    let raw_mode = payload
        .get("display_mode")
        .and_then(|v| v.as_str())
        .unwrap_or("1080p25");
    let display_mode = clean_fps_mode(raw_mode);

    let video = resolve_media_path(opt_string(payload, "video_path").as_deref());
    let still = resolve_media_path(opt_string(payload, "still_path").as_deref());
    let split_mode = bool_or(payload, "split_mode", false);
    let split_left = resolve_media_path(opt_string(payload, "split_left_path").as_deref());
    let split_right = resolve_media_path(opt_string(payload, "split_right_path").as_deref());
    let split_pos = f64_or(payload, "split_pos", 50.0);
    let bgra_native = bool_or(payload, "bgra_native", true);
    let start_time = f64_or(payload, "start_time", 0.0);
    let is_paused_req = bool_or(payload, "is_paused", true);

    let is_ffmpeg_native = (video.as_ref().map(|p| Path::new(p).exists()).unwrap_or(false))
        || (still.as_ref().map(|p| Path::new(p).exists()).unwrap_or(false))
        || (split_mode
            && split_left.as_ref().map(|p| Path::new(p).exists()).unwrap_or(false)
            && split_right.as_ref().map(|p| Path::new(p).exists()).unwrap_or(false));

    let mut st = GLOBAL_DECKLINK_STATE.lock().unwrap();

    let fast_path = st.is_streaming
        && st.process.is_some()
        && st.active_device == Some(device_index)
        && st.active_mode.as_deref() == Some(display_mode.as_str());

    if fast_path {
        st.video_path = video.clone();
        st.still_path = still.clone();
        st.split_mode = split_mode;
        st.split_left_path = split_left.clone();
        st.split_right_path = split_right.clone();
        st.split_pos = split_pos;
        st.loop_playback = bool_or(payload, "loop", true);
        st.mark_in = payload.get("mark_in").and_then(|v| v.as_f64());
        st.mark_out = payload.get("mark_out").and_then(|v| v.as_f64());
        st.bgra_native = bgra_native;
        st.mode = if is_ffmpeg_native {
            "ffmpeg_native".to_string()
        } else {
            "websocket_push".to_string()
        };
        st.view_mode = opt_string(payload, "view_mode").unwrap_or_else(|| "lut1".to_string());
        st.bypass = bool_or(payload, "bypass", false);
        st.zebra_mode = opt_string(payload, "zebra_mode").unwrap_or_else(|| "highlights".to_string());
        st.log_format = opt_string(payload, "log_format").unwrap_or_else(|| "sony_slog3".to_string());
        if let Some(v) = payload.get("exposure").and_then(|x| x.as_f64()) {
            st.exposure = v;
        }
        if let Some(v) = payload.get("contrast").and_then(|x| x.as_f64()) {
            st.contrast = v;
        }
        if let Some(v) = payload.get("pivot").and_then(|x| x.as_f64()) {
            st.pivot = v;
        }
        if let Some(v) = payload.get("temperature").and_then(|x| x.as_f64()) {
            st.temperature = v;
        }
        if let Some(v) = payload.get("tint").and_then(|x| x.as_f64()) {
            st.tint = v;
        }
        if let Some(v) = payload.get("highlights").and_then(|x| x.as_f64()) {
            st.highlights = v;
        }
        if let Some(v) = payload.get("shadows").and_then(|x| x.as_f64()) {
            st.shadows = v;
        }
        if let Some(arr) = arr_f64(payload, "cdl_slope") {
            if !arr.is_empty() {
                st.cdl_slope = Some(arr);
            }
        }
        if let Some(arr) = arr_f64(payload, "cdl_offset") {
            if !arr.is_empty() {
                st.cdl_offset = Some(arr);
            }
        }
        if let Some(arr) = arr_f64(payload, "cdl_power") {
            if !arr.is_empty() {
                st.cdl_power = Some(arr);
            }
        }
        if let Some(v) = payload
            .get("cdl_saturation")
            .and_then(|x| if x.is_null() { None } else { x.as_f64() })
        {
            st.cdl_saturation = Some(v);
        }
        if let Some(lp) = opt_string(payload, "lut_path") {
            if !lp.is_empty() {
                st.lut_path = Some(lp);
            }
        }
        if let Some(v) = payload.get("lut_mix").and_then(|x| x.as_f64()) {
            st.lut_mix = v;
        }
        if let Some(v) = payload.get("curves") {
            st.curves = Some(v.clone());
        }
        if let Some(v) = payload.get("sync_offset_frames").and_then(|x| x.as_f64()) {
            st.sync_offset_frames = v.clamp(-30.0, 30.0);
        }
        st.last_known_time = start_time;
        st.is_paused = is_paused_req;

        sync_grade(&st, None, None);
        let mut pending_single: Option<f64> = None;

        if let Some(vp) = st.video_path.clone() {
            let clean_vp = vp.replace('\\', "/");
            if st.is_paused {
                let _ = send_udp_packet(
                    st.udp_port,
                    &json!({"action": "pause", "time": start_time, "video_path": clean_vp}),
                );
            } else {
                let loop_state = st.loop_playback;
                let _ = send_udp_packet(
                    st.udp_port,
                    &json!({"action": "play", "time": start_time, "video_path": clean_vp, "loop": loop_state}),
                );
            }
        } else {
            pending_single = Some(start_time);
        }

        if st.mode == "ffmpeg_native" && st.video_path.is_some() {
            engage_transport_ctl(&mut st, start_time);
            st.ctl_engaged = !st.is_paused;
        }
        transport_emit(TransportEvent::TimeUpdate(start_time));

        let mode_state = st.mode.clone();
        let is_paused_state = st.is_paused;
        let resp = json!({
            "ok": true,
            "status": "active",
            "mode": mode_state,
            "is_paused": is_paused_state,
            "device_index": device_index,
            "display_mode": display_mode,
            "video_path": video,
            "fps": display_mode_to_fps(&display_mode),
            "sdi_enabled": device_index >= 0,
        });
        if let Some(t) = pending_single {
            drop(st);
            send_single_frame(t);
        }
        return Ok(resp);
    }

    if st.is_streaming {
        stop_internal(&mut st);
        std::thread::sleep(Duration::from_millis(150));
    }

    // ── P1-14 pre-spawn probe ─────────────────────────────────────────────
    // Engine decklink_output_engine sudah jalan di sistem (owner mana pun —
    // sidecar, instance lain, atau sisa crash) DAN child milik Rust tidak
    // hidup → JANGAN spawn engine kedua (di mac/linux dua engine sama-sama
    // bind TCP 8765 → salah satu kalah bind → WS transport gagal). Engine
    // eksternal bukan milik Rust → st.process sengaja tetap None; semua
    // konsumen sudah guard `st.process.is_none()` sehingga degrade gracefully.
    let our_child_alive = st
        .process
        .as_mut()
        .map(|p| p.try_wait().ok().flatten().is_none())
        .unwrap_or(false);

    if engine_already_running() && !our_child_alive {
        tlog("[DeckLink] Engine already running externally — reusing, not double-spawning (P1-14 probe)");
        st.process = None;
        st.active_device = Some(device_index);
        st.active_mode = Some(display_mode.clone());
        st.is_streaming = true;
        st.bgra_native = bgra_native;
        st.mode = if is_ffmpeg_native {
            "ffmpeg_native".to_string()
        } else {
            "websocket_push".to_string()
        };
        st.fps = display_mode_to_fps_float(&display_mode);

        if is_ffmpeg_native {
            st.video_path = video.clone();
            st.still_path = still.clone();
            st.split_mode = split_mode;
            st.split_left_path = split_left.clone();
            st.split_right_path = split_right.clone();
            st.split_pos = split_pos;
            st.loop_playback = bool_or(payload, "loop", true);
            st.view_mode = opt_string(payload, "view_mode").unwrap_or_else(|| "lut1".to_string());
            st.bypass = bool_or(payload, "bypass", false);
            st.zebra_mode = opt_string(payload, "zebra_mode").unwrap_or_else(|| "highlights".to_string());
            st.log_format = opt_string(payload, "log_format").unwrap_or_else(|| "sony_slog3".to_string());
            st.exposure = f64_or(payload, "exposure", 0.0);
            st.contrast = f64_or(payload, "contrast", 1.0);
            st.pivot = f64_or(payload, "pivot", 0.18);
            st.temperature = f64_or(payload, "temperature", 0.0);
            st.tint = f64_or(payload, "tint", 0.0);
            st.highlights = f64_or(payload, "highlights", 0.0);
            st.shadows = f64_or(payload, "shadows", 0.0);
            st.cdl_slope = arr_f64(payload, "cdl_slope");
            st.cdl_offset = arr_f64(payload, "cdl_offset");
            st.cdl_power = arr_f64(payload, "cdl_power");
            st.cdl_saturation = payload
                .get("cdl_saturation")
                .and_then(|x| if x.is_null() { None } else { x.as_f64() });
            st.lut_path = opt_string(payload, "lut_path");
            st.lut_mix = f64_or(payload, "lut_mix", 1.0);
            st.curves = payload.get("curves").map(|c| c.clone());
            if let Some(v) = payload
                .get("sync_offset_frames")
                .and_then(|x| x.as_f64())
            {
                st.sync_offset_frames = v.clamp(-30.0, 30.0);
            }
            st.last_known_time = start_time;
            st.is_paused = is_paused_req;

            // Samakan grade + dispatch perintah initial via UDP IPC — sama seperti
            // fast_path. Harmless kalau engine eksternal tidak listen UDP.
            sync_grade(&st, None, None);
            if let Some(vp) = st.video_path.clone() {
                let clean_vp = vp.replace('\\', "/");
                if st.is_paused {
                    let _ = send_udp_packet(
                        st.udp_port,
                        &json!({"action": "pause", "time": start_time, "video_path": clean_vp}),
                    );
                } else {
                    st.play_start_offset = start_time;
                    let loop_state = st.loop_playback;
                    let _ = send_udp_packet(
                        st.udp_port,
                        &json!({"action": "play", "time": start_time, "video_path": clean_vp, "loop": loop_state}),
                    );
                }
            }
            if st.video_path.is_some() {
                engage_transport_ctl(&mut st, start_time);
                st.ctl_engaged = !st.is_paused;
            }
            transport_emit(TransportEvent::TimeUpdate(start_time));
        } else {
            st.video_path = None;
            st.bgra_native = false;
        }

        // Bentuk response mengikuti response sukses di fungsi ini; sdi_enabled
        // pakai `device_index >= 0` (bukan handshake READY — engine eksternal
        // tidak kita spawn, sama seperti fast_path).
        return Ok(json!({
            "ok": true,
            "status": "active",
            "reused": true,
            "mode": st.mode.clone(),
            "is_paused": st.is_paused,
            "device_index": device_index,
            "display_mode": display_mode,
            "video_path": video,
            "fps": display_mode_to_fps(&display_mode),
            "sdi_enabled": device_index >= 0,
        }));
    }

    drop(st);

    let engine_path = find_engine_path();
    if !engine_path.exists() {
        return Err(format!(
            "DeckLink output engine binary not found: {}",
            engine_path.display()
        ));
    }

    let mut cmd = silent_command(&engine_path);
    cmd.arg("--stream")
        .arg(device_index.to_string())
        .arg(&display_mode);
    if is_ffmpeg_native {
        cmd.args(["--noflip", "--udp-port", "9099"]);
        if let Some(vp) = &video {
            if Path::new(vp).exists() {
                cmd.arg("--video").arg(vp);
                if start_time > 0.0 {
                    cmd.arg("--time").arg(format!("{:.3}", start_time));
                }
            }
        }
    }

    let mut child = cmd
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("Failed to start DeckLink engine {:?}: {}", engine_path, e))?;

    let stdout = child.stdout.take();
    let stderr = child.stderr.take();

    let ready = Arc::new(AtomicBool::new(false));
    let sdi = Arc::new(AtomicBool::new(false));
    let errbuf = Arc::new(Mutex::new(String::new()));

    match stderr {
        Some(mut err_reader) => {
            let errbuf = errbuf.clone();
            std::thread::spawn(move || {
                let mut buf = [0u8; 4096];
                let mut pending = String::new();
                loop {
                    match err_reader.read(&mut buf) {
                        Ok(0) | Err(_) => break,
                        Ok(n) => {
                            let txt = String::from_utf8_lossy(&buf[..n]);
                            errbuf.lock().unwrap().push_str(&txt);
                            pending.push_str(&txt);
                            while let Some(pos) = pending.find('\n') {
                                let line = pending[..pos].trim_end().to_string();
                                pending.drain(..=pos);
                                if !line.is_empty() {
                                    tlog(&format!("ENG {}", line));
                                }
                            }
                        }
                    }
                }
                if !pending.trim().is_empty() {
                    tlog(&format!("ENG {}", pending.trim()));
                }
            });
        }
        None => {
            kill_local(child);
            return Err(format!("Failed to capture stderr for {:?}", engine_path));
        }
    }

    match stdout {
        Some(out_reader) => {
            let ready = ready.clone();
            let sdi = sdi.clone();
            std::thread::spawn(move || {
                let mut reader = BufReader::new(out_reader);
                let mut line = String::new();
                loop {
                    line.clear();
                    match reader.read_line(&mut line) {
                        Ok(0) | Err(_) => break,
                        Ok(_) => {
                            if line.contains("SDI Hardware Output ENABLED") {
                                sdi.store(true, Ordering::SeqCst);
                            }
                            if line.contains("READY") {
                                ready.store(true, Ordering::SeqCst);
                            }
                        }
                    }
                }
            });
        }
        None => {
            kill_local(child);
            return Err(format!("Failed to capture stdout for {:?}", engine_path));
        }
    }

    let wait_start = Instant::now();
    let mut timed_out = false;
    let mut premature: Option<std::process::ExitStatus> = None;
    loop {
        if ready.load(Ordering::SeqCst) {
            break;
        }
        if let Ok(Some(status)) = child.try_wait() {
            premature = Some(status);
            break;
        }
        if wait_start.elapsed() > Duration::from_secs(15) {
            timed_out = true;
            break;
        }
        std::thread::sleep(Duration::from_millis(20));
    }

    let sdi_confirmed = sdi.load(Ordering::SeqCst);

    if let Some(status) = premature {
        let err = errbuf.lock().unwrap().clone();
        let mut st = GLOBAL_DECKLINK_STATE.lock().unwrap();
        kill_child(&mut st);
        return Ok(json!({
            "ok": false,
            "error": format!("DeckLink engine exited prematurely: {}", status),
            "detail": err,
        }));
    }
    if timed_out {
        kill_local(child);
        let mut st = GLOBAL_DECKLINK_STATE.lock().unwrap();
        kill_child(&mut st);
        return Ok(json!({
            "ok": false,
            "error": "DeckLink engine timed out waiting for READY signal",
            "detail": "",
        }));
    }

    let mut st = GLOBAL_DECKLINK_STATE.lock().unwrap();
    st.process = Some(child);
    st.active_device = Some(device_index);
    st.active_mode = Some(display_mode.clone());
    st.is_streaming = true;
    st.bgra_native = bgra_native;
    st.mode = if is_ffmpeg_native {
        "ffmpeg_native".to_string()
    } else {
        "websocket_push".to_string()
    };
    st.fps = display_mode_to_fps_float(&display_mode);

    if is_ffmpeg_native {
        st.video_path = video.clone();
        st.still_path = still.clone();
        st.split_mode = split_mode;
        st.split_left_path = split_left.clone();
        st.split_right_path = split_right.clone();
        st.split_pos = split_pos;
        st.loop_playback = bool_or(payload, "loop", true);
        st.view_mode = opt_string(payload, "view_mode").unwrap_or_else(|| "lut1".to_string());
        st.bypass = bool_or(payload, "bypass", false);
        st.zebra_mode = opt_string(payload, "zebra_mode").unwrap_or_else(|| "highlights".to_string());
        st.log_format = opt_string(payload, "log_format").unwrap_or_else(|| "sony_slog3".to_string());
        st.exposure = f64_or(payload, "exposure", 0.0);
        st.contrast = f64_or(payload, "contrast", 1.0);
        st.pivot = f64_or(payload, "pivot", 0.18);
        st.temperature = f64_or(payload, "temperature", 0.0);
        st.tint = f64_or(payload, "tint", 0.0);
        st.highlights = f64_or(payload, "highlights", 0.0);
        st.shadows = f64_or(payload, "shadows", 0.0);
        st.cdl_slope = arr_f64(payload, "cdl_slope");
        st.cdl_offset = arr_f64(payload, "cdl_offset");
        st.cdl_power = arr_f64(payload, "cdl_power");
        st.cdl_saturation = payload
            .get("cdl_saturation")
            .and_then(|x| if x.is_null() { None } else { x.as_f64() });
        st.lut_path = opt_string(payload, "lut_path");
        st.lut_mix = f64_or(payload, "lut_mix", 1.0);
        st.curves = payload.get("curves").map(|c| c.clone());
        if let Some(v) = payload
            .get("sync_offset_frames")
            .and_then(|x| x.as_f64())
        {
            st.sync_offset_frames = v.clamp(-30.0, 30.0);
        }
        st.last_known_time = start_time;
        st.is_paused = is_paused_req;

        sync_grade(&st, None, None);

        let mut pending_single: Option<f64> = None;
        if let Some(vp) = st.video_path.clone() {
            let clean_vp = vp.replace('\\', "/");
            if st.is_paused {
                let _ = send_udp_packet(
                    st.udp_port,
                    &json!({"action": "pause", "time": start_time, "video_path": clean_vp}),
                );
            } else {
                st.play_start_offset = start_time;
                let loop_state = st.loop_playback;
                let _ = send_udp_packet(
                    st.udp_port,
                    &json!({"action": "play", "time": start_time, "video_path": clean_vp, "loop": loop_state}),
                );
            }
        } else if let Some(sp) = st.still_path.clone() {
            st.is_paused = true;
            if Path::new(&sp).exists() {
                let left = st.split_left_path.clone().map(PathBuf::from);
                let right = st.split_right_path.clone().map(PathBuf::from);
                let sp_pb = PathBuf::from(&sp);
                let bgra = st.bgra_native;
                let pos = st.split_pos;
                let ok = render_and_send(Some(&sp_pb), left.as_ref(), right.as_ref(), pos, bgra);
                if !ok {
                    pending_single = Some(start_time);
                }
            } else {
                pending_single = Some(start_time);
            }
        } else {
            pending_single = Some(start_time);
        }

        let is_paused_state = st.is_paused;
        if st.video_path.is_some() {
            engage_transport_ctl(&mut st, start_time);
            st.ctl_engaged = !is_paused_state;
        }
        transport_emit(TransportEvent::TimeUpdate(start_time));

        let resp = json!({
            "ok": true,
            "status": "active",
            "mode": "ffmpeg_native",
            "is_paused": is_paused_state,
            "device_index": device_index,
            "display_mode": display_mode,
            "video_path": video,
            "fps": display_mode_to_fps(&display_mode),
            "sdi_enabled": if device_index >= 0 { sdi_confirmed } else { false },
        });
        if let Some(t) = pending_single {
            drop(st);
            send_single_frame(t);
        }
        return Ok(resp);
    }

    st.video_path = None;
    st.bgra_native = false;
    Ok(json!({
        "ok": true,
        "status": "active",
        "mode": "websocket_push",
        "device_index": device_index,
        "display_mode": display_mode,
        "sdi_enabled": if device_index >= 0 { sdi_confirmed } else { false },
    }))
}

pub fn start_playout(
    device_index: i32,
    display_mode: &str,
    video_path: Option<&str>,
    time: f64,
    _udp_port: u16,
    is_native: bool,
) -> Result<(), String> {
    let payload = json!({
        "device_index": device_index,
        "display_mode": display_mode,
        "video_path": video_path,
        "time": time,
        "is_paused": false,
    });
    let resp = start_playout_full(&payload)?;
    if !resp.get("ok").and_then(|ok| ok.as_bool()).unwrap_or(false) {
        return Err(resp.get("error").and_then(|e| e.as_str()).unwrap_or("DeckLink start failed").to_string());
    }
    let _ = is_native;
    Ok(())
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
        let cmd = json!({
            "action": "seek",
            "time": 12.5,
            "pause": true
        });
        let bytes = serde_json::to_vec(&cmd).unwrap();
        assert!(!bytes.is_empty());
    }

    #[test]
    fn test_transport_validation_rejects_invalid_time() {
        let invalid_nan = json!({
            "action": "seek",
            "time": -1.0
        });
        let res = send_transport_to_port(9099, &invalid_nan);
        assert!(res.is_err());
    }

    #[test]
    fn test_fps_mapping() {
        assert_eq!(display_mode_to_fps("1080p25"), "25");
        assert_eq!(display_mode_to_fps("1080p2997"), "30000/1001");
        assert_eq!(display_mode_to_fps_float("1080p2997"), 30000.0 / 1001.0);
        assert_eq!(display_mode_to_fps("2160p24.fps".to_string().as_str()), "24");
}
}
