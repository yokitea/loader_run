import os
import sys
import json
import subprocess
from pathlib import Path

if os.name == "nt":
    _CREATE_NO_WINDOW = 0x08000000

    def _hidden_startupinfo():
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = subprocess.SW_HIDE
        return si

    _NO_WINDOW = {
        "creationflags": _CREATE_NO_WINDOW,
        "startupinfo": _hidden_startupinfo(),
    }
else:
    _CREATE_NO_WINDOW = 0
    _NO_WINDOW = {}

class RedTranscoderUnavailable(Exception):
    """Raised when a runnable RED SDK transcoder cannot be resolved on this platform."""


# Memoized platform check: RED transcoders for the wrong OS (e.g. a Mach-O binary on
# Linux) cannot ever start, so validating once per process avoids pointless retry spam
# from callers that loop (see FIXPLAN §L2). A macOS or Windows build of red_transcoder
# MUST NOT be treated as usable on Linux.
_TRANSCODER_STATUS = {"resolved": False, "path": None, "error": None}


def _validate_platform_binary(bin_path: Path):
    """Return an error string if `bin_path` is not a runnable binary for this platform, else None.

    H7: prefer full format+arch validation (_is_runnable_binary); magic-only as fallback
    so an x86_64 ELF / arm64 Mach-O cannot slip through on the wrong CPU.
    """
    if bin_path is None or not bin_path.exists():
        return f"RED transcoder not found at {bin_path}. Build it from cli/transcoders/red/red_transcoder.cpp with the RED R3D SDK for this platform."
    if not os.access(str(bin_path), os.X_OK):
        return f"RED transcoder at {bin_path} is not executable"
    try:
        from api.config_manager import _is_runnable_binary
        if not _is_runnable_binary(str(bin_path)):
            return (f"RED transcoder at {bin_path} is not runnable on {sys.platform} "
                    f"(wrong OS format or CPU architecture). Rebuild red_transcoder for "
                    f"this platform from cli/transcoders/red/red_transcoder.cpp.")
        return None
    except Exception:
        pass
    try:
        with open(bin_path, "rb") as f:
            magic = f.read(4)
    except OSError as e:
        return f"RED transcoder at {bin_path} unreadable: {e}"
    if sys.platform.startswith("win"):
        return None  # any PE is accepted and attempted on Windows
    if sys.platform == "darwin":
        ok = magic in (
            b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe",
            b"\xfe\xed\xfa\xcf", b"\xcf\xfa\xed\xfe",
            b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca",
        )
        return None if ok else f"RED transcoder at {bin_path} is not a macOS Mach-O binary ({magic!r})"
    # Linux / POSIX: only ELF can run
    if magic == b"\x7fELF":
        return None
    if magic in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe"):
        hint = "a macOS (Mach-O) binary"
    elif magic[:2] == b"MZ":
        hint = "a Windows PE binary"
    else:
        hint = "a foreign-platform artifact"
    return (f"RED transcoder at {bin_path} is {hint} — it cannot run on {sys.platform}. "
            "RED raw decode is unavailable here; playback falls back to the existing proxy. "
            "Rebuild red_transcoder for Linux from cli/transcoders/red/red_transcoder.cpp "
            "with the RED R3D Linux SDK to enable raw decoding.")

def get_ffmpeg_path() -> str:
    """Resolve bundled ffmpeg binary path. Delegates to config_manager for full cross-platform support."""
    try:
        from api.config_manager import get_ffmpeg_path as _get
        return _get()
    except Exception:
        pass
    # Ultra-fallback if config_manager is not importable (shouldn't happen)
    from pathlib import Path as _Path
    repo_root = _Path(__file__).parent.parent.parent
    for c in [repo_root / "ffmpeg" / "bin" / "ffmpeg", repo_root / "ffmpeg" / "ffmpeg"]:
        if c.exists():
            return str(c)
    return "ffmpeg"

def is_red_file(path: str) -> bool:
    """Returns True if the given path is a RED R3D file."""
    return path.lower().endswith(".r3d")

def get_red_transcoder_path():
    if _TRANSCODER_STATUS["resolved"]:
        if _TRANSCODER_STATUS["error"]:
            raise RedTranscoderUnavailable(_TRANSCODER_STATUS["error"])
        return Path(_TRANSCODER_STATUS["path"])

    resolved_path = None
    try:
        from api.config_manager import get_engine_path
        engine_path = get_engine_path("red")
        if engine_path:
            resolved_path = Path(engine_path)
    except ImportError:
        pass

    if resolved_path is None:
        bin_name = "red_transcoder.exe" if sys.platform.startswith("win") else "red_transcoder"
        resolved_path = Path(__file__).parent / "red" / bin_name

    err = _validate_platform_binary(resolved_path)
    _TRANSCODER_STATUS["resolved"] = True
    if err is not None:
        _TRANSCODER_STATUS["error"] = err
        raise RedTranscoderUnavailable(err)
    _TRANSCODER_STATUS["path"] = str(resolved_path)
    return resolved_path

def _find_r3d_lib_path(transcoder_path: Path) -> Path:
    """Find the RED SDK library path, checking binary directory first."""
    engine_dir = transcoder_path.parent
    
    is_win = sys.platform.startswith("win")
    is_mac = sys.platform == "darwin"
    
    # Platform-specific DLL names to look for
    if is_win:
        target_names = ["REDR3D-x64.dll", "REDR3D-a64.dll", "REDR3D.dll"]
    elif is_mac:
        target_names = ["REDR3D.dylib", "libREDR3D.dylib"]
    else:
        target_names = ["REDR3D-x64.so", "libREDR3D.so"]

    # Check the binary's own directory first (bundled app)
    for fname in target_names:
        if (engine_dir / fname).exists():
            return engine_dir

    # Walk all subdirectories looking for the DLL
    for root, dirs, files in os.walk(engine_dir):
        for fname in target_names:
            if fname in files:
                return Path(root)

    # Fallback: check Redistributable subdir inside R3DSDK
    platform_subdir = "win" if is_win else ("mac" if is_mac else "linux")
    for root, dirs, files in os.walk(engine_dir):
        if os.path.basename(root) == platform_subdir:
            for fname in target_names:
                if fname in files:
                    return Path(root)

    # Last resort fallback (H7: linux was missing — pointed only at mac Redistributable)
    if is_win:
        platform_subdir_fb = "win"
    elif is_mac:
        platform_subdir_fb = "mac"
    else:
        platform_subdir_fb = "linux"
    return Path(__file__).parent.parent.parent / "RED" / "R3DSDK" / "R3DSDKv9_2_1" / "Redistributable" / platform_subdir_fb

def get_r3d_info(r3d_path: str):
    """
    Get metadata from an R3D file using red_transcoder.
    Returns a dictionary with width, height, framerate, and frame_count.
    """
    transcoder_path = get_red_transcoder_path()
    
    if not transcoder_path.exists():
        raise FileNotFoundError(f"RED Transcoder not found at {transcoder_path}. Please build it first.")
    
    lib_path = _find_r3d_lib_path(transcoder_path)
        
    # Execute the transcoder in info mode
    result = subprocess.run(
        [str(transcoder_path), "--info", "--libpath", str(lib_path), r3d_path],
        capture_output=True,
        text=True,
        check=True,
        **_NO_WINDOW
    )
    
    # Parse JSON output
    try:
        info = json.loads(result.stdout)
        return info
    except json.JSONDecodeError as e:
        raise ValueError(f"Failed to parse red_transcoder output: {result.stdout}\nError: {e}")

def transcode_r3d_to_prores(r3d_path: str, output_path: str, resolution="half"):
    """
    Transcode an R3D file to ProRes using red_transcoder piped into ffmpeg.
    resolution options: full, half, quarter, eighth
    """
    transcoder_path = get_red_transcoder_path()
    
    # Get metadata first to know the dimensions
    info = get_r3d_info(r3d_path)
    
    # Calculate decoded dimensions based on resolution
    width = info["width"]
    height = info["height"]
    fps = info["framerate"]
    
    if resolution == "full":
        dec_w, dec_h = width, height
    elif resolution == "half":
        dec_w, dec_h = width // 2, height // 2
    elif resolution == "quarter":
        dec_w, dec_h = width // 4, height // 4
    elif resolution == "eighth":
        dec_w, dec_h = width // 8, height // 8
    else:
        raise ValueError("Invalid resolution. Use full, half, quarter, or eighth.")
        
    print(f"Decoding R3D at {resolution} resolution: {dec_w}x{dec_h} @ {fps}fps")
    lib_path = _find_r3d_lib_path(transcoder_path)
    
    # Subprocess for decoding (outputs raw frames to stdout)
    decode_cmd = [
        str(transcoder_path), 
        "--decode", r3d_path, 
        "--res", resolution,
        "--libpath", str(lib_path)
    ]
    
    decoder = subprocess.Popen(
        decode_cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        **_NO_WINDOW
    )
    
    # Subprocess for ffmpeg encoding (reads raw frames from stdin)
    is_mac = sys.platform.startswith("darwin")
    if is_mac:
        ffmpeg_cmd = [
            get_ffmpeg_path(),
            "-y",
            "-f", "rawvideo",
            "-pix_fmt", "rgb48le",
            "-s", f"{dec_w}x{dec_h}",
            "-r", str(fps),
            "-i", "pipe:0",
            "-c:v", "prores_videotoolbox",
            "-allow_sw", "1",
            "-profile:v", "3",
            "-pix_fmt", "p210le",
            output_path
        ]
    else:
        ffmpeg_cmd = [
            get_ffmpeg_path(),
            "-y",
            "-f", "rawvideo",
            "-pix_fmt", "rgb48le",
            "-s", f"{dec_w}x{dec_h}",
            "-r", str(fps),
            "-i", "pipe:0",
            "-c:v", "prores_ks",
            "-profile:v", "3",
            "-pix_fmt", "yuv422p10le",
            output_path
        ]
    
    encoder = subprocess.Popen(
        ffmpeg_cmd,
        stdin=decoder.stdout,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        **_NO_WINDOW
    )
    
    # Allow decoder to receive a SIGPIPE if encoder exits
    if decoder.stdout:
        decoder.stdout.close()
        
    # Read ffmpeg output in real-time (can be used for progress parsing later)
    for line in encoder.stderr:
        print(line, end="")
        
    encoder.wait()
    decoder.wait()
    
    if encoder.returncode != 0:
        raise RuntimeError(f"FFmpeg encoding failed with code {encoder.returncode}")
        
    if decoder.returncode != 0:
        # Check stderr of decoder
        err = decoder.stderr.read().decode("utf-8") if decoder.stderr else "Unknown error"
        raise RuntimeError(f"RED transcoder decoding failed with code {decoder.returncode}: {err}")
        
    print(f"Successfully transcoded {r3d_path} to {output_path}")

def extract_single_frame(r3d_path: str, output_jpg_path: str, frame_index: int, use_cst: bool = False):
    """
    Extracts a single frame from an R3D file and saves it as a 1920x1080 JPEG.

    Args:
        r3d_path:        Absolute path to the source .r3d file.
        output_jpg_path: Destination JPEG path.
        frame_index:     Zero-based frame number to extract. The red_transcoder
                         ``--frame N`` flag is used so only that one frame is
                         decoded — much faster than streaming the whole clip.
        use_cst:         If False (default), the decoder outputs
                         RWG/Log3G10 — the ungraded log signal used for the
                         Gallery *Log* reference view.
                         If True, the decoder applies IPP2 "Full Graded"
                         (Rec709/BT.1886) — the clean technical baseline used
                         as the source for the Gallery *LUT2* still so that
                         LUT2 is applied to the same Rec709 domain as LUT1,
                         not stacked on top of the already-LUT1-baked proxy.
    """
    transcoder_path = get_red_transcoder_path()
    info = get_r3d_info(r3d_path)

    # Use eighth resolution for fast single-frame extraction
    width  = info["width"]  // 8
    height = info["height"] // 8
    fps    = info["framerate"]

    lib_path = _find_r3d_lib_path(transcoder_path)

    # --frame N: decode only the target frame (binary stops after one fwrite)
    decode_cmd = [
        str(transcoder_path),
        "--decode", r3d_path,
        "--res",    "eighth",
        "--libpath", str(lib_path),
        "--frame",  str(frame_index),
    ]
    if use_cst:
        # IPP2 Full Graded → Rec709/BT.1886 (clean baseline for LUT2)
        decode_cmd.append("--cst")

    env = os.environ.copy()
    env["DYLD_LIBRARY_PATH"] = str(lib_path) + ":" + env.get("DYLD_LIBRARY_PATH", "")

    decoder = subprocess.Popen(
        decode_cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        **_NO_WINDOW
    )

    # Scale + letterbox to 1920×1080 (matches proxy pipeline sizing)
    scale_filter = (
        "scale=w=1920:h=1080:force_original_aspect_ratio=decrease:force_divisible_by=2,"
        "pad=1920:1080:(ow-iw)/2:(oh-ih)/2:black"
    )

    ffmpeg_cmd = [
        get_ffmpeg_path(), "-y",
        "-f",        "rawvideo",
        "-pix_fmt",  "rgb48le",
        "-s",        f"{width}x{height}",
        "-r",        str(fps),
        "-i",        "pipe:0",
        "-vframes",  "1",
        "-vf",       scale_filter,
        "-q:v",      "2",
        output_jpg_path,
    ]

    encoder = subprocess.Popen(
        ffmpeg_cmd,
        stdin=decoder.stdout,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        **_NO_WINDOW
    )

    if decoder.stdout:
        decoder.stdout.close()

    _, stderr_data = encoder.communicate()
    decoder.wait()

    if encoder.returncode != 0:
        err = stderr_data.decode("utf-8", errors="ignore") if stderr_data else "Unknown FFmpeg error"
        raise RuntimeError(f"FFmpeg single frame extraction failed: {err}")

    if decoder.returncode != 0 and decoder.returncode not in (-13, 141):
        err = decoder.stderr.read().decode("utf-8", errors="ignore") if decoder.stderr else "Unknown RED SDK error"
        print(f"Warning: RED decoder returned {decoder.returncode}: {err}")


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python red_wrapper.py <input.r3d> <output.mov> [resolution]")
        sys.exit(1)
        
    in_path = sys.argv[1]
    out_path = sys.argv[2]
    res = sys.argv[3] if len(sys.argv) > 3 else "half"
    
    transcode_r3d_to_prores(in_path, out_path, resolution=res)
