mod commands;
// Only the minimal Windows engine build needs the Tauri-side transport WS
// server; on mac/linux the C++ DeckLink engine owns port 8765 and speaks the
// same protocol (see the header of decklink_ws.rs). Gate the whole module to
// Windows so it is not compiled — and flagged as dead code — elsewhere.
#[cfg(all(feature = "decklink", windows))]
mod decklink_ws;
pub mod jobs;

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
    #[allow(unused_mut, unused_variables)]
    let mut buf = vec![0u8; total_bytes];
    #[allow(unused_mut, unused_variables)]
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

use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Mutex, OnceLock};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};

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

/// Loopback endpoint of the FastAPI sidecar. Must stay in sync with the
/// frontend (`http://127.0.0.1:8000/...` in App.jsx / tauriBridge.js).
const BACKEND_PORT: u16 = 8000;
/// Handshake route: only a real LoaderFlow backend answers this one.
const BACKEND_HANDSHAKE_PATH: &str = "/api/system/edition";
/// How long startup is allowed to wait for the sidecar handshake.
const BACKEND_READY_TIMEOUT: Duration = Duration::from_secs(25);
/// Initial backoff between supervisor restarts; doubles on each failed attempt.
const BACKEND_RESTART_BACKOFF_MIN: Duration = Duration::from_secs(1);
/// Upper bound for the restart backoff so a persistently broken sidecar does
/// not hot-loop.
const BACKEND_RESTART_BACKOFF_MAX: Duration = Duration::from_secs(30);
/// Consecutive failed handshake probes while the sidecar is considered healthy
/// before it is treated as hung and recycled (~30 s of silence at 1 s probes).
const BACKEND_HUNG_PROBES: u32 = 30;

/// Observable sidecar state, surfaced to the frontend through `get_backend_status`.
#[derive(Debug, Clone, serde::Serialize)]
pub struct BackendStatus {
    /// The handshake succeeded, so the API is answering.
    pub running: bool,
    /// True when this process spawned the backend (and therefore owns its lifecycle).
    pub managed: bool,
    pub pid: Option<u32>,
    pub python: Option<String>,
    pub root: Option<String>,
    /// Set when the backend could not be started, so the UI can surface it instead
    /// of silently losing every HTTP-backed feature.
    pub last_error: Option<String>,
}

impl Default for BackendStatus {
    fn default() -> Self {
        Self { running: false, managed: false, pid: None, python: None, root: None, last_error: None }
    }
}

static PYTHON_CHILD: OnceLock<Arc<Mutex<Option<Child>>>> = OnceLock::new();
static BACKEND_STATUS: OnceLock<Arc<Mutex<BackendStatus>>> = OnceLock::new();
/// Set by stop_python_backend() so the supervisor thread stands down instead
/// of recycling the sidecar while the app tears down.
static SUPERVISOR_SHUTDOWN: AtomicBool = AtomicBool::new(false);

fn backend_child_holder() -> &'static Arc<Mutex<Option<Child>>> {
    PYTHON_CHILD.get_or_init(|| Arc::new(Mutex::new(None)))
}

fn backend_status_holder() -> &'static Arc<Mutex<BackendStatus>> {
    BACKEND_STATUS.get_or_init(|| Arc::new(Mutex::new(BackendStatus::default())))
}

fn set_backend_status(mutate: impl FnOnce(&mut BackendStatus)) {
    if let Ok(mut status) = backend_status_holder().lock() {
        mutate(&mut status);
    }
}

fn backend_addr() -> SocketAddr {
    SocketAddr::from(([127, 0, 0, 1], BACKEND_PORT))
}

/// Minimal HTTP/1.0 GET probe. Deliberately dependency-free: pulling in an HTTP
/// client crate just to verify the local sidecar is not worth the build cost.
fn http_probe(addr: SocketAddr, path: &str, timeout: Duration) -> Option<String> {
    let mut stream = TcpStream::connect_timeout(&addr, timeout).ok()?;
    let _ = stream.set_read_timeout(Some(timeout));
    let _ = stream.set_write_timeout(Some(timeout));
    let request = format!(
        "GET {} HTTP/1.0\r\nHost: {}\r\nConnection: close\r\n\r\n",
        path, addr
    );
    stream.write_all(request.as_bytes()).ok()?;
    let mut buf = [0u8; 160];
    let read = stream.read(&mut buf).ok()?;
    if read == 0 {
        return None;
    }
    let status_line = String::from_utf8_lossy(&buf[..read])
        .lines()
        .next()?
        .trim()
        .to_string();
    if status_line.starts_with("HTTP/") { Some(status_line) } else { None }
}

/// True only when *our* backend answers the handshake on the port.
fn backend_is_ours() -> bool {
    matches!(
        http_probe(backend_addr(), BACKEND_HANDSHAKE_PATH, Duration::from_millis(500)),
        Some(line) if line.contains(" 200")
    )
}

fn port_is_taken() -> bool {
    TcpStream::connect_timeout(&backend_addr(), Duration::from_millis(300)).is_ok()
}

/// Locate the project root (the directory holding `api/main.py`).
/// Order: LOADERFLOW_ROOT env -> executable dir (bundled app, incl. macOS Resources)
/// -> nearest ancestor holding api/main.py. Never falls back to a hardcoded dev path.
pub fn resolve_project_root() -> PathBuf {
    if let Ok(explicit) = std::env::var("LOADERFLOW_ROOT") {
        let candidate = PathBuf::from(explicit);
        if candidate.join("api").join("main.py").is_file() {
            return candidate;
        }
        eprintln!("[LoaderFlow Backend] LOADERFLOW_ROOT set but api/main.py not found there: {:?}", candidate);
    }

    // Walk from the executable directory downward through parents so a debug
    // binary dropped in <repo>/target/debug still resolves the repo root.
    let mut start_dirs: Vec<PathBuf> = Vec::new();
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            start_dirs.push(dir.to_path_buf());
            // macOS bundle: <App>.app/Contents/MacOS/<bin> -> Contents/Resources
            if let Some(contents) = dir.parent() {
                start_dirs.push(contents.join("Resources"));
                start_dirs.push(contents.join("Resources").join("app"));
            }
            // Linux system install (DEB/RPM): the binary lives in /usr/bin
            // while resources land in /usr/lib/LoaderFlow, so walking up from
            // the exe directory never reaches them.
            #[cfg(not(any(target_os = "windows", target_os = "macos")))]
            {
                start_dirs.push(dir.join("..").join("lib").join("LoaderFlow"));
            }
        }
    }
    #[cfg(not(any(target_os = "windows", target_os = "macos")))]
    {
        start_dirs.push(PathBuf::from("/usr/lib/LoaderFlow"));
    }
    if let Ok(cwd) = std::env::current_dir() {
        start_dirs.push(cwd.clone());
    }

    let mut checked: Vec<PathBuf> = Vec::new();
    for start in &start_dirs {
        let mut candidate = Some(start.clone());
        while let Some(dir) = candidate {
            if !checked.contains(&dir) {
                checked.push(dir.clone());
                if dir.join("api").join("main.py").is_file() {
                    return dir;
                }
            }
            candidate = dir.parent().map(PathBuf::from);
        }
    }

    std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."))
}

/// Resolve the interpreter running the FastAPI sidecar.
/// Order: LOADERFLOW_PYTHON env -> bundled sidecar runtime -> workspace venv -> PATH.
fn resolve_python(root_dir: &Path) -> String {
    if let Ok(explicit) = std::env::var("LOADERFLOW_PYTHON") {
        if !explicit.is_empty() {
            return explicit;
        }
    }

    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            let bundled: Vec<PathBuf> = if cfg!(target_os = "windows") {
                vec![dir.join("python-runtime").join("python.exe")]
            } else {
                vec![
                    dir.join("python-runtime").join("bin").join("python3"),
                    dir.join("python3-runtime"),
                    dir.join("..").join("Resources").join("python-runtime").join("bin").join("python3"),
                    // Linux system install (DEB/RPM): resources live at
                    // ../lib/LoaderFlow relative to /usr/bin, not beside it.
                    dir.join("..").join("lib").join("LoaderFlow").join("python-runtime").join("bin").join("python3"),
                    root_dir.join("python-runtime").join("bin").join("python3"),
                ]
            };
            for candidate in bundled {
                if candidate.is_file() {
                    return candidate.to_string_lossy().to_string();
                }
            }
        }
    }

    #[cfg(target_os = "windows")]
    let venvs = [
        ".venv/Scripts/python.exe",
        ".venv_win/Scripts/python.exe",
        ".venv/python.exe",
    ];

    #[cfg(target_os = "macos")]
    let venvs = [
        ".venv_mac/bin/python3",
        ".venv/bin/python3",
    ];

    #[cfg(not(any(target_os = "windows", target_os = "macos")))]
    let venvs = [
        ".venv_linux/bin/python3",
        ".venv/bin/python3",
    ];

    for venv in &venvs {
        let candidate = root_dir.join(venv);
        if candidate.is_file() {
            return candidate.to_string_lossy().to_string();
        }
    }

    if let Some(home) = dirs::home_dir() {
        let home_venvs = [
            home.join(".local").join("share").join("loaderflow").join("venv_linux").join("bin").join("python3"),
            home.join(".loaderflow_venv").join("bin").join("python3"),
        ];
        for candidate in &home_venvs {
            if candidate.is_file() {
                return candidate.to_string_lossy().to_string();
            }
        }
    }

    if cfg!(target_os = "windows") { "python".to_string() } else { "python3".to_string() }
}

/// Spawn the FastAPI sidecar (uvicorn on the loopback port). Shared by the
/// initial launch and the supervisor's restart path so both use the exact same
/// interpreter, environment, and process-group setup.
fn spawn_sidecar(root_dir: &Path, python: &str, edition: &str, pro_build: bool) -> std::io::Result<Child> {
    let mut command = Command::new(python);
    command
        .args([
            "-m", "uvicorn", "api.main:app",
            "--host", "127.0.0.1",
            "--port", &BACKEND_PORT.to_string(),
            "--no-access-log",
        ])
        .current_dir(root_dir)
        .env("PYTHONUNBUFFERED", "1")
        .env("LOADERFLOW_EDITION", edition)
        .env("LOADERFLOW_PRO_BUILD", if pro_build { "1" } else { "0" })
        .stdin(Stdio::null());

    // P1-13 (Windows DLL resolution): the bundled ffmpeg DLLs land in the
    // install root (tauri.windows.conf.json maps "bin/*.dll" -> "./"), but the
    // child processes we end up launching — decklink_output_engine.exe
    // (native/decklink/) and ffmpeg.exe (ffmpeg/bin/) — search their own exe
    // dir, the cwd, and PATH for their DLL imports. Previously this only
    // worked because the inherited cwd happened to be root_dir; any launch
    // with a different cwd broke the engine/ffmpeg DLL loads. Prepending
    // root_dir to PATH makes the resolution explicit and propagates to every
    // descendant through normal environment inheritance.
    #[cfg(windows)]
    {
        let existing = std::env::var("PATH").unwrap_or_default();
        if let Ok(joined) = std::env::join_paths(
            std::iter::once(root_dir.to_path_buf()).chain(std::env::split_paths(&existing)),
        ) {
            command.env("PATH", joined);
        }
    }

    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        // Own process group: lets stop_python_backend() signal uvicorn AND the
        // ffmpeg/transcode children it spawns instead of orphaning them.
        command.process_group(0);
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x08000000); // CREATE_NO_WINDOW: prevent CMD terminal popup
    }

    command.spawn()
}

fn ensure_python_backend() {
    let child_holder = backend_child_holder();

    // 1. Someone already answers our handshake -> reuse it, never spawn a second copy.
    if backend_is_ours() {
        println!("[LoaderFlow Backend] Existing LoaderFlow backend detected on 127.0.0.1:{}.", BACKEND_PORT);
        set_backend_status(|s| { s.running = true; s.managed = false; s.last_error = None; });
        return;
    }

    // 2. Port occupied by something that is NOT our backend: refuse loudly instead
    //    of silently talking to a foreign process or spawning a duplicate.
    if port_is_taken() {
        let message = format!(
            "Port {} is already in use by another process; the LoaderFlow backend was not started.",
            BACKEND_PORT
        );
        eprintln!("[LoaderFlow Backend] {}", message);
        set_backend_status(|s| { s.running = false; s.managed = false; s.last_error = Some(message); });
        return;
    }

    #[cfg(windows)]
    {
        let _ = silent_command("taskkill")
            .args(["/F", "/IM", "decklink_output_engine.exe"])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status();
    }
    #[cfg(unix)]
    {
        let _ = Command::new("killall").arg("-TERM").arg("decklink_output_engine").status();
        let _ = Command::new("pkill").arg("-TERM").arg("-f").arg("decklink_output_engine").status();
    }

    let root_dir = resolve_project_root();
    let python = resolve_python(&root_dir);
    // Build capability, not a runtime preference: a base binary cannot be
    // talked into Pro by setting an environment variable.
    let pro_build = cfg!(feature = "pro");
    let edition = if pro_build { "PRO" } else { "CORE" };

    if !root_dir.join("api").join("main.py").is_file() {
        let message = format!(
            "Cannot locate api/main.py from {:?}. Set LOADERFLOW_ROOT to the install directory.",
            root_dir
        );
        eprintln!("[LoaderFlow Backend] {}", message);
        set_backend_status(|s| {
            s.running = false;
            s.last_error = Some(message);
            s.root = Some(root_dir.to_string_lossy().to_string());
            s.python = Some(python.clone());
        });
        return;
    }

    println!(
        "[LoaderFlow Backend] Launching FastAPI sidecar: {} -m uvicorn (Edition: {}, root: {:?})",
        python, edition, root_dir
    );

    match spawn_sidecar(&root_dir, &python, edition, pro_build) {
        Ok(child) => {
            let pid = child.id();
            println!("[LoaderFlow Backend] FastAPI sidecar spawned (PID: {})", pid);
            if let Ok(mut lock) = child_holder.lock() {
                *lock = Some(child);
            }
            set_backend_status(|s| {
                s.pid = Some(pid);
                s.managed = true;
                s.python = Some(python.clone());
                s.root = Some(root_dir.to_string_lossy().to_string());
                s.last_error = None;
            });

            // 3. Supervisor on a background thread so the window never blocks on
            //    a 25 s backend startup / timeout: it performs the handshake
            //    (retrying, not one-shot), then keeps the sidecar alive by
            //    recycling it with exponential backoff when it crashes or hangs.
            //    The UI polls get_backend_status() instead of racing an unready
            //    sidecar.
            std::thread::spawn(move || {
                supervise_sidecar(child_holder.clone(), root_dir, python, edition.to_string(), pro_build);
            });
        }
        Err(e) => {
            let message = format!("Failed to spawn '{}': {}", python, e);
            eprintln!("[LoaderFlow Backend] {}", message);
            set_backend_status(|s| {
                s.running = false;
                s.last_error = Some(message);
                s.python = Some(python.clone());
                s.root = Some(root_dir.to_string_lossy().to_string());
            });
        }
    }
}

/// Reap-and-check helper: true once the current child has exited (and its exit
/// status is consumed), false while it runs or when the holder is empty.
fn child_exited(holder: &Arc<Mutex<Option<Child>>>) -> bool {
    if let Ok(mut lock) = holder.lock() {
        if let Some(child) = lock.as_mut() {
            // Ok(None) => still running. Ok(Some) => exited and reaped here.
            // Err => already reaped by an earlier call (we own this Child, so
            // ECHILD means it is gone). Both non-None cases mean "exited", so
            // the result stays true across repeated probes.
            return match child.try_wait() {
                Ok(None) => false,
                _ => true,
            };
        }
    }
    false
}

/// Terminate the current child (process group on unix, task tree on Windows),
/// reap it, and clear the holder. Used before a supervisor restart so a hung
/// sidecar cannot hold the port against its replacement.
fn terminate_child(holder: &Arc<Mutex<Option<Child>>>) {
    if let Ok(mut lock) = holder.lock() {
        if let Some(mut child) = lock.take() {
            let pid = child.id();
            #[cfg(unix)]
            {
                let _ = Command::new("kill").arg("-TERM").arg(format!("-{}", pid)).status();
            }
            #[cfg(windows)]
            {
                let _ = silent_command("taskkill")
                    .args(["/F", "/T", "/PID", &pid.to_string()])
                    .stdout(Stdio::null())
                    .stderr(Stdio::null())
                    .status();
            }
            let deadline = Instant::now() + Duration::from_secs(3);
            loop {
                match child.try_wait() {
                    Ok(Some(_)) => break,
                    Ok(None) if Instant::now() < deadline => std::thread::sleep(Duration::from_millis(50)),
                    _ => break,
                }
            }
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

/// Supervisor loop for the managed sidecar (P1-3).
///
/// Replaces the old one-shot handshake thread: a backend that crashed after the
/// handshake used to leave every HTTP-backed feature dead until the app was
/// restarted, and a cold start slower than the 25 s window was never retried.
/// Now:
///   - the handshake is retried throughout a grace window instead of one-shot;
///   - a child that exits (or stays unresponsive) is recycled with exponential
///     backoff (1 s, doubling, capped at 30 s);
///   - get_backend_status() always reflects the real state (running, pid,
///     last_error), so the UI never shows a permanently stale "down".
/// Returns when stop_python_backend() sets SUPERVISOR_SHUTDOWN.
fn supervise_sidecar(
    holder: Arc<Mutex<Option<Child>>>,
    root_dir: PathBuf,
    python: String,
    edition: String,
    pro_build: bool,
) {
    let mut backoff = BACKEND_RESTART_BACKOFF_MIN;
    let mut restarts: u32 = 0;

    loop {
        if SUPERVISOR_SHUTDOWN.load(Ordering::SeqCst) {
            return;
        }

        // 1. Wait for this generation to answer the handshake. The probe runs
        //    every 250 ms; bail early when the child dies so we recycle faster.
        let mut healthy = false;
        let deadline = Instant::now() + BACKEND_READY_TIMEOUT;
        while Instant::now() < deadline {
            if SUPERVISOR_SHUTDOWN.load(Ordering::SeqCst) {
                return;
            }
            if backend_is_ours() {
                healthy = true;
                break;
            }
            if child_exited(&holder) {
                break;
            }
            std::thread::sleep(Duration::from_millis(250));
        }

        // 2. Still alive but silent: keep retrying (a cold start can outlast the
        //    initial window). Bounded so a truly hung process gets recycled.
        if !healthy && !child_exited(&holder) {
            let grace_deadline = Instant::now() + BACKEND_READY_TIMEOUT;
            while Instant::now() < grace_deadline {
                if SUPERVISOR_SHUTDOWN.load(Ordering::SeqCst) {
                    return;
                }
                if backend_is_ours() {
                    healthy = true;
                    break;
                }
                if child_exited(&holder) {
                    break;
                }
                std::thread::sleep(Duration::from_millis(500));
            }
        }

        set_backend_status(|s| {
            s.running = healthy;
            s.last_error = if healthy {
                None
            } else {
                Some(format!(
                    "LoaderFlow backend did not answer {} within {:?}; the supervisor keeps retrying.",
                    BACKEND_HANDSHAKE_PATH,
                    BACKEND_READY_TIMEOUT * 2
                ))
            };
        });

        if healthy {
            backoff = BACKEND_RESTART_BACKOFF_MIN;
            restarts = 0;
        }

        // 3. Monitor the healthy generation: restart when it exits, and recycle
        //    it when it stops answering (hung but alive) for BACKEND_HUNG_PROBES
        //    consecutive probes.
        if healthy {
            let mut misses: u32 = 0;
            loop {
                if SUPERVISOR_SHUTDOWN.load(Ordering::SeqCst) {
                    return;
                }
                std::thread::sleep(Duration::from_secs(1));
                if SUPERVISOR_SHUTDOWN.load(Ordering::SeqCst) {
                    return;
                }
                if child_exited(&holder) {
                    break;
                }
                if backend_is_ours() {
                    misses = 0;
                    set_backend_status(|s| {
                        s.running = true;
                        s.last_error = None;
                    });
                } else {
                    misses += 1;
                    if misses == 3 {
                        set_backend_status(|s| {
                            s.running = false;
                            s.last_error = Some("Backend stopped answering the handshake.".to_string())
                        });
                    }
                    if misses >= BACKEND_HUNG_PROBES {
                        eprintln!(
                            "[LoaderFlow Backend] Sidecar unresponsive for {} probes; recycling it.",
                            misses
                        );
                        break;
                    }
                }
            }
        }

        if SUPERVISOR_SHUTDOWN.load(Ordering::SeqCst) {
            return;
        }

        // 4. Recycle: exponential backoff, then respawn with the same config.
        restarts += 1;
        eprintln!(
            "[LoaderFlow Backend] Sidecar down; restart #{} in {:?}.",
            restarts, backoff
        );
        set_backend_status(|s| {
            s.running = false;
            s.last_error = Some(format!(
                "LoaderFlow backend crashed or hung; restarting (attempt #{}).",
                restarts
            ));
        });

        let mut remaining = backoff;
        while remaining > Duration::ZERO {
            if SUPERVISOR_SHUTDOWN.load(Ordering::SeqCst) {
                return;
            }
            let step = remaining.min(Duration::from_millis(200));
            std::thread::sleep(step);
            remaining -= step;
        }
        backoff = (backoff * 2).min(BACKEND_RESTART_BACKOFF_MAX);

        // 5. Clear any leftover child (hung case) and respawn.
        terminate_child(&holder);
        match spawn_sidecar(&root_dir, &python, &edition, pro_build) {
            Ok(mut child) => {
                if SUPERVISOR_SHUTDOWN.load(Ordering::SeqCst) {
                    // App is tearing down: do not leave the fresh child behind.
                    let _ = child.kill();
                    let _ = child.wait();
                    return;
                }
                let pid = child.id();
                println!("[LoaderFlow Backend] Sidecar respawned (PID: {}).", pid);
                if let Ok(mut lock) = holder.lock() {
                    *lock = Some(child);
                }
                set_backend_status(|s| {
                    s.pid = Some(pid);
                    s.managed = true;
                    s.last_error = None;
                });
            }
            Err(e) => {
                set_backend_status(|s| {
                    s.last_error = Some(format!("Could not respawn the backend: {}", e));
                });
            }
        }
    }
}

/// Terminate the whole sidecar process tree (uvicorn + the ffmpeg/transcode
/// children it spawned), not just the direct child.
fn stop_python_backend() {
    // Tell the supervisor to stand down first, so it does not recycle the
    // sidecar while we tear it down.
    SUPERVISOR_SHUTDOWN.store(true, Ordering::SeqCst);
    if let Some(child_holder) = PYTHON_CHILD.get() {
        if let Ok(mut lock) = child_holder.lock() {
            if let Some(mut child) = lock.take() {
                let pid = child.id();
                println!("[LoaderFlow Backend] Terminating backend process group (PID: {})...", pid);

                #[cfg(unix)]
                {
                    // Negative PID targets the process group created by process_group(0).
                    let _ = Command::new("kill").arg("-TERM").arg(format!("-{}", pid)).status();
                    let _ = Command::new("killall").arg("-TERM").arg("decklink_output_engine").status();
                    let _ = Command::new("pkill").arg("-TERM").arg("-f").arg("decklink_output_engine").status();
                }
                #[cfg(not(unix))]
                {
                    // Tree-kill the python process and any children (uvicorn, ffmpeg, decklink_output_engine)
                    let _ = silent_command("taskkill")
                        .args(["/F", "/T", "/PID", &pid.to_string()])
                        .stdout(Stdio::null())
                        .stderr(Stdio::null())
                        .status();
                    let _ = silent_command("taskkill")
                        .args(["/F", "/IM", "decklink_output_engine.exe"])
                        .stdout(Stdio::null())
                        .stderr(Stdio::null())
                        .status();
                    let _ = child.kill();
                }

                // Give uvicorn a moment to exit cleanly, then make sure it is gone.
                let deadline = Instant::now() + Duration::from_secs(3);
                while Instant::now() < deadline {
                    match child.try_wait() {
                        Ok(Some(_)) => break,
                        Ok(None) => std::thread::sleep(Duration::from_millis(50)),
                        Err(_) => break,
                    }
                }
                let _ = child.kill();
                let _ = child.wait();

                #[cfg(windows)]
                {
                    let _ = silent_command("taskkill")
                        .args(["/F", "/IM", "decklink_output_engine.exe"])
                        .stdout(Stdio::null())
                        .stderr(Stdio::null())
                        .status();
                }
            }
        }
    }
    set_backend_status(|s| { s.running = false; s.managed = false; s.pid = None; });
}

/// Sidecar diagnostics for the frontend, so a failed backend is reported in the UI
/// instead of silently breaking every HTTP-backed feature.
#[tauri::command]
fn get_backend_status() -> BackendStatus {
    backend_status_holder()
        .lock()
        .map(|status| status.clone())
                .unwrap_or_default()
}

/// Default HTTP method when the caller omits `method` from the proxy request.
fn default_method() -> String {
    "GET".to_string()
}

/// Single native bridge for EVERY FastAPI call made from the webview.
///
/// Instead of letting the built app issue `fetch('http://127.0.0.1:8000/...')`
/// directly from the WKWebView (which needs the Tauri `network` host permission
/// and is blocked by default in a shipped app), the frontend calls
/// `tauriInvoke('invoke_backend', { path, method, body, headers })` and the
/// native process performs the loopback HTTP request itself.
///
/// `path` must be an absolute FastAPI route (leading "/"), e.g. "/api/status/1".
#[derive(serde::Deserialize)]
pub struct BackendRequest {
    #[allow(dead_code)]
    pub path: String,
    #[serde(default = "default_method")]
    pub method: String,
    #[serde(default)]
    pub body: Option<String>,
    #[serde(default)]
    pub headers: Option<std::collections::HashMap<String, String>>,
    /// Per-request timeout in seconds. SDK installs extract a 30-60 MB archive
    /// (plus an MSI administrative unpack for BRAW), which legitimately takes
    /// longer than the default budget.
    #[serde(default)]
    pub timeout_secs: Option<u64>,
}

/// Default loopback timeout for proxied FastAPI calls. A timed-out POST is
/// never retried (the sidecar may already have executed it), so a short budget
/// turned a successful SDK install into a visible error in the UI.
const BACKEND_PROXY_DEFAULT_TIMEOUT: Duration = Duration::from_secs(60);
/// Hard ceiling for a caller-supplied `timeout_secs`.
const BACKEND_PROXY_MAX_TIMEOUT: Duration = Duration::from_secs(600);

/// An async command keeps the round-trip off the main thread (Tauri runs
/// synchronous commands there, so a blocking variant used to freeze the whole
/// webview for its entire duration -- every button that triggered it looked
/// dead until it returned; tauri-apps/tauri#4996).
///
/// The HTTP call itself must stay async, too: `reqwest::blocking` builds a
/// nested tokio runtime, and dropping it on Tauri's async worker thread
/// panics with "Cannot drop a runtime in a context where blocking is not
/// allowed" on every single proxied request.
#[tauri::command]
async fn invoke_backend(req: BackendRequest) -> Result<serde_json::Value, String> {
    let timeout = req
        .timeout_secs
        .map(Duration::from_secs)
        .unwrap_or(BACKEND_PROXY_DEFAULT_TIMEOUT)
        .min(BACKEND_PROXY_MAX_TIMEOUT)
        .max(Duration::from_secs(1));
    let url = format!("http://127.0.0.1:{}{}", BACKEND_PORT, req.path);
    let method = reqwest::Method::from_bytes(req.method.trim().to_uppercase().as_bytes())
        .map_err(|e| format!("invalid http method: {}", e))?;
    let client = reqwest::Client::builder()
        .timeout(timeout)
        .build()
        .map_err(|e| format!("backend proxy client build failed: {}", e))?;
    let mut builder = client.request(method, &url);
    if let Some(headers) = &req.headers {
        for (key, value) in headers {
            builder = builder.header(key, value);
        }
    }
    if let Some(body) = &req.body {
        if !body.is_empty() {
            builder = builder
                .header("Content-Type", "application/json")
                .body(body.clone());
        }
    }
    let response = builder
        .send()
        .await
        .map_err(|e| format!("backend proxy request failed: {}", e))?;
    let status = response.status().as_u16();
    let text = response.text().await.unwrap_or_default();
    let parsed: serde_json::Value = serde_json::from_str(&text)
        .unwrap_or_else(|_| serde_json::Value::String(text));
    Ok(serde_json::json!({ "status": status, "body": parsed }))
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    #[cfg(target_os = "linux")]
    {
        std::env::set_var("WEBKIT_FORCE_COMPOSITING_MODE", "1");
        std::env::set_var("WEBKIT_GST_DMABUF_SINK_DISABLED", "1");
        std::env::set_var("__NV_DISABLE_EXPLICIT_SYNC", "1");
        std::env::set_var(
            "GST_PLUGIN_FEATURE_RANK",
            "vah264dec:NONE,vah265dec:NONE,vaav1dec:NONE,vavp8dec:NONE,vavp9dec:NONE,vampeg2dec:NONE,vulkanh264dec:NONE,vulkanh265dec:NONE,vadeinterlace:NONE,vacompositor:NONE",
        );
        std::env::set_var("GST_VAAPI_ALL_DRIVERS", "0");
    }

    let app = tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_process::init())
        .setup(|_app| {
            ensure_python_backend();
            // The Tauri-side transport WS bridge only backs the minimal Windows
            // engine build. On mac/linux the C++ DeckLink engine already owns
            // port 8765 and speaks the same transport protocol (see the header of
            // decklink_ws.rs), so spawning the Tauri server there would fight the
            // engine for the port. Gate it to Windows.
            #[cfg(all(feature = "decklink", windows))]
            decklink_ws::spawn_decklink_ws();

            #[cfg(target_os = "macos")]
            {
                use tauri::Manager;
                if let Some(window) = _app.get_webview_window("main") {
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
            commands::metadata::color_cdl_save,
            commands::metadata::load_session_looks,
            // Native Filesystem commands
            commands::filesystem::list_directory,
            commands::filesystem::scan_root,
            commands::filesystem::pick_file_dialog,
            commands::filesystem::pick_folder_dialog,
            // vf-color commands
            commands::color::list_luts,
            commands::color::get_lut_status,
            commands::color::open_lut_folder,
            commands::color::restore_factory_presets,
            commands::color::apply_cdl_preview,
            commands::color::parse_lut_info,
            // vf-decklink SDI hardware commands
            commands::decklink::decklink_list_devices,
            commands::decklink::decklink_start,
            commands::decklink::decklink_stop,
            commands::decklink::decklink_play,
            commands::decklink::decklink_pause,
            commands::decklink::decklink_seek,
            commands::decklink::decklink_speed,
            commands::decklink::decklink_sync,
            commands::decklink::decklink_update_grade,
            commands::decklink::decklink_send_transport,
            commands::decklink::decklink_push_frame,
            commands::decklink::decklink_get_status,
            commands::decklink::open_native_quick_cdl,
            // vf-io fast hashing & MHL commands
            commands::io::hash_file_checksum,
            commands::io::generate_mhl,
                        // Native Metal Viewport commands
            update_viewport_rect_command,
            get_active_telemetry_frame_command,
                        // Backend lifecycle diagnostics
            get_backend_status,
            // Native HTTP proxy: routes all webview -> sidecar calls through Rust
            invoke_backend,
            // Fully native ports of FastAPI endpoints (A.2 slice 1)
            commands::backend::color_get_formats,
            commands::videos::fs_list_videos,
            // Native Job Lifecycle & Offload commands (Phase 5)
            commands::jobs::job_get_status,
            commands::jobs::job_cancel,
            commands::jobs::start_offload_job,
        ])
        .on_window_event(|window, event| {
            // Only the MAIN window may tear the app down. Closing the scopes /
            // gallery / external-monitor webviews must NOT kill the DeckLink
            // engine or the FastAPI sidecar (K1 fix).
            if window.label() != "main" {
                return;
            }
            if let tauri::WindowEvent::CloseRequested { .. } | tauri::WindowEvent::Destroyed = event {
                // Ensure DeckLink SDI hardware blanks out on window close
                #[cfg(feature = "decklink")]
                let _ = vf_decklink::stop_playout();
                #[cfg(all(windows, feature = "decklink"))]
                {
                    let _ = silent_command("taskkill")
                        .args(["/F", "/IM", "decklink_output_engine.exe"])
                        .stdout(Stdio::null())
                        .stderr(Stdio::null())
                        .status();
                }
                jobs::JobManager::global().kill_all_active();
                stop_python_backend();
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building tauri application");

    app.run(|_app_handle, event| {
        if let tauri::RunEvent::ExitRequested { .. } | tauri::RunEvent::Exit = event {
            #[cfg(feature = "decklink")]
            let _ = vf_decklink::stop_playout();
            #[cfg(all(windows, feature = "decklink"))]
            {
                let _ = silent_command("taskkill")
                    .args(["/F", "/IM", "decklink_output_engine.exe"])
                    .stdout(Stdio::null())
                    .stderr(Stdio::null())
                    .status();
            }
            jobs::JobManager::global().kill_all_active();
            stop_python_backend();
        }
    });
}
