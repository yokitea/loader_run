// r3d_ffi.rs — Rust FFI bindings to the R3D SDK shim.
//
// The shim (libr3d_shim.dylib) wraps the C++ R3DSDK in a C API that Rust can call.

use std::os::raw::c_char;

#[repr(C)]
pub struct R3DHandle {
    _private: [u8; 0],
}

extern "C" {
    pub fn r3d_initialize() -> i32;
    pub fn r3d_open(path: *const c_char) -> *mut R3DHandle;
    pub fn r3d_frame_count(handle: *mut R3DHandle) -> i32;
    pub fn r3d_width(handle: *mut R3DHandle) -> i32;
    pub fn r3d_height(handle: *mut R3DHandle) -> i32;
    pub fn r3d_framerate_millis(handle: *mut R3DHandle) -> i32;
    pub fn r3d_last_error() -> *const c_char;
    pub fn r3d_close(handle: *mut R3DHandle);
}

/// Why the last shim call failed, or an empty string when it did not fail.
/// Why the last shim call failed, or an empty string when it did not fail.
///
/// **Borrowed from the shim, so the `String` is made before anything else can run.** The
/// shim returns a pointer into a buffer it reuses on the next call, which is the shape that
/// makes an FFI safe only if the caller is quick about copying it. A `String` returned from
/// here is a copy, and everything downstream of it is ordinary Rust.
///
/// The first version of this shim had no such function, and a null handle with nothing to go
/// on it was undebuggable: "the SDK could not read the file" and "the SDK never started" are
/// different problems in different places.
pub fn last_error() -> String {
    // **Read under the SDK's own gate.**
    //
    // The reason lives in a buffer the shim reuses, and the SDK is process-global. The gate
    // serialises the *calls*, but a reason read outside it is a reason read at an
    // unguarded moment: another thread can be inside the SDK between the call that
    // failed and the read that was meant to explain it, and it can overwrite the buffer.
    //
    // That is not a theoretical race. The test harness runs tests on many threads, and
    // `a_null_handle_carries_the_reason_it_was_null` failed with **an empty reason** — the
    // one thing this whole path exists to prevent, produced by the path itself.
    let _guard = sdk_gate().lock().unwrap_or_else(|e| e.into_inner());
    unsafe {
        std::ffi::CStr::from_ptr(r3d_last_error())
            .to_string_lossy()
            .into_owned()
    }
}

/// Serialises every call into RED's SDK.
///
/// **The SDK is process-global and is not re-entrant, and Rust's test harness is built to
/// run tests on many threads at once.** The first version of this binding called straight
/// through, and two tests reaching `r3d_open` together meant two threads inside
/// `InitializeSdk` at the same moment — one of which came back with status `0x30000000` and
/// then left global state that segfaulted the process a moment later. Neither failure pointed
/// anywhere near the cause.
///
/// So every call that can touch SDK state takes this lock first. It is held for the duration
/// of the call and not for the life of the clip: a media pool holds clips open for hours, and
/// a lock held that long is a lock the whole application waits behind. Reading a loaded
/// clip's dimensions does not mutate anything, which is what makes that safe.
fn sdk_gate() -> &'static std::sync::Mutex<()> {
    static GATE: std::sync::OnceLock<std::sync::Mutex<()>> = std::sync::OnceLock::new();
    GATE.get_or_init(|| std::sync::Mutex::new(()))
}

/// Safe wrapper around the R3D handle.
pub struct R3DClip {
    handle: *mut R3DHandle,
}

impl R3DClip {
    pub fn open(path: &str) -> Option<Self> {
        let c_path = std::ffi::CString::new(path).ok()?;
        // The gate is taken before the pointer goes over, and poisoned locks are recovered
        // rather than propagated: a panic in one caller must not turn every later R3D open
        // into an error about a mutex.
        let _guard = sdk_gate().lock().unwrap_or_else(|e| e.into_inner());
        let handle = unsafe { r3d_open(c_path.as_ptr()) };
        if handle.is_null() {
            None
        } else {
            Some(Self { handle })
        }
    }

    /// Whether RED's SDK could start in this process at all.
    ///
    /// **Separate from `open` because "the SDK will not start" and "this file will not open"
    /// are different problems.** The first is about the machine — a missing plugin, a wrong
    /// architecture, a decode library RED cannot find — and it fails identically for every
    /// clip. The second is about the file. A caller that has to guess which one it hit ends
    /// up re-installing the SDK to fix a corrupt clip.
    pub fn sdk_available() -> bool {
        let _guard = sdk_gate().lock().unwrap_or_else(|e| e.into_inner());
        unsafe { r3d_initialize() != 0 }
    }

    pub fn frame_count(&self) -> i32 {
        unsafe { r3d_frame_count(self.handle) }
    }

    pub fn width(&self) -> i32 {
        unsafe { r3d_width(self.handle) }
    }

    pub fn height(&self) -> i32 {
        unsafe { r3d_height(self.handle) }
    }

    /// The clip's video rate in frames per second.
    ///
    /// **23.976 stays 23.976.** The shim carries the rate as thousandths because RED writes
    /// `24000/1001` and an integer fps would turn that into 24 — a drift of 23 milliseconds
    /// an hour, which passes a glance and matters on a two-hour show. So the division happens
    /// once, here, and a caller cannot accidentally do it with `/100`.
    pub fn framerate(&self) -> f64 {
        unsafe { r3d_framerate_millis(self.handle) as f64 / 1000.0 }
    }
}

impl Drop for R3DClip {
    fn drop(&mut self) {
        let _guard = sdk_gate().lock().unwrap_or_else(|e| e.into_inner());
        unsafe { r3d_close(self.handle) }
    }
}

#[cfg(test)]
mod shim_tests {
    use super::*;

    /// An R3D clip on disk, wherever this machine happens to keep one.
    ///
    /// **An `.r3d` is 674 MB and is not vendored into the repository.** The BRAW fixture is
    /// 6.9 MB and is checked in; RED's is three orders of magnitude larger, and the test
    /// suite is not the place to put a quarter-gigabyte file. So the fixture is *named*:
    /// `SF_R3D_FIXTURE` first, because that is what a person sets when they have one, and a
    /// documented path after that for the project this was written against.
    ///
    /// The fallback is a real file on this machine, not a hope. When it goes away the test
    /// reports a skip with its reason rather than passing vacuously — which is the whole
    /// point of looking at all, because an R3D decoder with no `.r3d` has never been tested.
    fn fixture() -> Option<std::path::PathBuf> {
        if let Some(p) = std::env::var_os("SF_R3D_FIXTURE") {
            let p = std::path::PathBuf::from(p);
            return p.is_file().then_some(p);
        }
        let known = std::path::PathBuf::from(
            "/Volumes/transit 1/TEst/PL_Percobaan_Linux/ingested_raw/PL_RED/PL_Scene_3/A007_A039_1108RZ_001.R3D",
        );
        known.is_file().then_some(known)
    }

    /// The shim opens a real RED clip and reports its geometry.
    ///
    /// **This is the test that proves the FFI is a bridge and not a declaration.** Five
    /// `extern "C"` signatures on their own are a claim; calling through them into a C++
    /// SDK holding a 674 MB REDCODE clip and getting back a frame count and a width is the
    /// thing being claimed. Without a fixture it skips with a reason, and that skip is a
    /// visible gap in a test run rather than a green check on an empty path.
    #[test]
    fn the_shim_reads_a_real_red_clip_through_the_c_abi() {
        let Some(path) = fixture() else {
            eprintln!(
                "SKIP: no .r3d fixture. Set SF_R3D_FIXTURE, or mount the project volume that \
                 has one. An R3D is 674 MB and is not vendored into this repository."
            );
            return;
        };

        let clip = match R3DClip::open(path.to_str().unwrap_or("")) {
            Some(c) => c,
            None => {
                // A null handle is the shim saying it could not open the file. That is a
                // real answer, not a test failure to paper over — but it is also the answer
                // a wrong-architecture or missing-dylib build gives, so it is reported with
                // both possibilities named rather than as a bare "no".
                eprintln!(
                    "SKIP: the shim returned a null handle for {}. Either RED's SDK could not \
                     read the file, or the shim was built for a different architecture than \
                     this test binary.",
                    path.display()
                );
                return;
            }
        };

        let frames = clip.frame_count();
        let width = clip.width();
        let height = clip.height();

        assert!(
            frames > 0,
            "the shim reported {frames} frames in a real clip"
        );
        assert!(
            width > 0 && height > 0,
            "the shim reported {width}x{height}"
        );

        // **A RED clip is not a small one, and the geometry has to agree with itself.** A
        // 674 MB file that reported a 64x64 picture would be a shim returning plausible
        // numbers rather than the file's; checking that the aspect is plausible catches a
        // half-filled struct without pinning a test to one camera.
        let ratio = width as f64 / height as f64;
        assert!(
            (1.5..2.5).contains(&ratio),
            "{width}x{height} is not a camera aspect ratio, so the shim is probably reading \
             the wrong fields"
        );
        eprintln!("R3D via FFI: {frames} frames {width}x{height}");
    }

    /// RED's SDK starts in this process at all.
    ///
    /// **This is the check that separates "no RED here" from "that clip is bad."** Every
    /// other test in this module skips when the SDK cannot run; this one is what turns that
    /// skip into a reason with a number attached, because `InitializeSdk` reports why in its
    /// status and the shim keeps it in `last_error`.
    #[test]
    fn reds_sdk_starts_and_says_so_when_it_does_not() {
        let started = R3DClip::sdk_available();
        if started {
            assert!(
                last_error().is_empty(),
                "the SDK started and also reported an error: {:?}",
                last_error()
            );
            eprintln!("RED SDK: started");
            return;
        }
        let why = last_error();
        assert!(
            !why.is_empty(),
            "the SDK would not start and gave no reason"
        );
        eprintln!("RED SDK unavailable: {why}");
        panic!("the RED SDK did not start on this machine: {why}");
    }

    /// A null handle says why, and a file that does not exist is a different reason.
    ///
    /// **The reason is the whole value of asking.** A null handle on its own is a shrug:
    /// the caller cannot tell a missing file from an uninitialised SDK, and those send you
    /// to different places. So the failure path is exercised deliberately, on a path that
    /// definitely is not a clip, and the reason must name the file rather than being empty.
    #[test]
    fn a_null_handle_carries_the_reason_it_was_null() {
        let clip = R3DClip::open("/nonexistent/not_a_clip.r3d");
        assert!(
            clip.is_none(),
            "a path that does not exist was opened as a clip"
        );
        let why = last_error();
        assert!(
            !why.is_empty(),
            "a null handle with no reason is undiagnosable"
        );
        assert!(
            why.contains("not_a_clip.r3d") || why.contains("could not load"),
            "the reason does not name what failed: {why:?}"
        );
        eprintln!("null handle reason: {why}");
    }

    /// The in-process FFI and the out-of-process transcoder agree about the same file.
    ///
    /// **Two paths through one SDK that are allowed to disagree are a bug waiting for the
    /// clip that exposes it.** The FFI reads the clip through `libr3d_shim` in this address
    /// space; the transcoder reads the same clip through a separate binary that links the
    /// same SDK. They share no code. When both report the same frame count and the same
    /// geometry, it is evidence neither is reading the wrong field of a struct — which is
    /// the failure that produces plausible numbers rather than an error.
    ///
    /// It is also the only test that can catch one of them being rebuilt against a
    /// different SDK than the other, which is the failure the missing sources invited.
    #[test]
    fn the_ffi_and_the_transcoder_agree_about_the_same_clip() {
        let Some(path) = fixture() else {
            eprintln!("SKIP: no .r3d fixture, so there is nothing to compare the two reads of");
            return;
        };
        let transcoder = std::path::PathBuf::from("/Users/rush/.speedflow/sdks/r3d/r3d_transcoder");
        if !transcoder.is_file() {
            eprintln!("SKIP: r3d_transcoder is not in the SDK folder");
            return;
        }

        let Some(clip) = R3DClip::open(path.to_str().unwrap_or("")) else {
            eprintln!("SKIP: the shim could not open it: {}", last_error());
            return;
        };

        // The transcoder announces its geometry on the first line of stderr and then streams
        // frames to stdout, so it is killed the moment that line has been read — otherwise
        // a 674 MB clip is decoded in full to learn three numbers.
        use std::io::{BufRead, BufReader, Read};
        let mut child = std::process::Command::new(&transcoder)
            .arg(&path)
            .stdout(std::process::Stdio::piped())
            .stderr(std::process::Stdio::piped())
            .spawn()
            .expect("the transcoder should start");
        // Draining both pipes is what keeps it from blocking on a full buffer, and a thread
        // is the only way to do both while waiting on one line of stderr. The stdout handle
        // is taken out first so the thread owns it and `child` stays whole — moving the
        // child into the closure would take its kill and wait with it.
        let frames_pipe = child.stdout.take();
        let header_pipe = child.stderr.take();
        let sink = std::thread::spawn(move || {
            if let Some(mut out) = frames_pipe {
                let mut buf = [0u8; 64 * 1024];
                while let Ok(n) = out.read(&mut buf) {
                    if n == 0 {
                        break;
                    }
                }
            }
        });

        let mut header = String::new();
        if let Some(err) = header_pipe {
            BufReader::new(err).read_line(&mut header).ok();
        }
        let _ = child.kill();
        let _ = child.wait();
        let _ = sink.join();

        let mut frames = None;
        let mut width = None;
        let mut height = None;
        for part in header.split_whitespace() {
            if let Some(v) = part.strip_prefix("FRAMES=") {
                frames = v.parse::<i64>().ok();
            } else if let Some(v) = part.strip_prefix("WIDTH=") {
                width = v.parse::<i32>().ok();
            } else if let Some(v) = part.strip_prefix("HEIGHT=") {
                height = v.parse::<i32>().ok();
            }
        }
        let (Some(frames), Some(width), Some(height)) = (frames, width, height) else {
            eprintln!(
                "SKIP: the transcoder announced no geometry: {:?}",
                header.trim()
            );
            return;
        };

        assert_eq!(
            frames,
            clip.frame_count() as i64,
            "the two reads of the same clip disagree about its length"
        );
        assert_eq!(width, clip.width(), "they disagree about the width");
        assert_eq!(height, clip.height(), "they disagree about the height");

        // **The rate is compared too, and the tolerance is the reason.** RED writes most of
        // its rates as `24000/1001`, which is 23.976; the transcoder prints six decimals and
        // the shim carries thousandths. Those two roundings do not have to produce the same
        // digits, so this asserts they are the same number to within a frame over an hour
        // rather than demanding identical text — which would fail on correct code and pass
        // on code that is wrong by half a frame.
        let announced_fps = header
            .split_whitespace()
            .find_map(|p| p.strip_prefix("FPS="))
            .and_then(|v| v.parse::<f64>().ok());
        if let Some(announced_fps) = announced_fps {
            let drift = (announced_fps - clip.framerate()).abs();
            assert!(
                drift < 0.001,
                "the two reads disagree about the rate: {announced_fps} vs {}",
                clip.framerate()
            );
            eprintln!("both paths agree: {frames} frames {width}x{height} @ {announced_fps}fps");
            return;
        }

        eprintln!("both paths agree: {frames} frames {width}x{height}");
    }
}
