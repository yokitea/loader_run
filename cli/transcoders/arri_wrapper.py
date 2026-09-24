import os
import subprocess
import json
import uuid

import sys
import shutil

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

# Typical default paths for art-cmd
if sys.platform.startswith("win"):
    ART_CMD_PATHS = [
        r"C:\Program Files\ARRI\ARRI Reference Tool\art-cmd.exe",
        os.path.join(os.path.dirname(__file__), "..", "..", "ARRI", "art-cmd_windows", "bin", "art-cmd.exe")
    ]
elif sys.platform.startswith("darwin"):
    ART_CMD_PATHS = [
        os.path.join(os.path.dirname(__file__), "..", "..", "ARRI", "art-cmd_1.0.0_macos_universal", "bin", "art-cmd"),
        "/Applications/ARRI Reference Tool.app/Contents/MacOS/art-cmd",
        "/Applications/ARRI/ARRI Reference Tool/ARRI Reference Tool.app/Contents/MacOS/art-cmd",
        "/Applications/ARRI/ARRI Reference Tool/art-cmd"
    ]
else:
    # Linux: ARRI Reference Tool CMD for RHEL/CentOS. The extracted tree must stay intact
    # (bin/ + lib/) because art-cmd carries RPATH $ORIGIN/../lib.
    ART_CMD_PATHS = [
        os.path.join(os.path.dirname(__file__), "..", "..", "ARRI", "art-cmd_1.0.0_rhel8_gcc85_x64", "bin", "art-cmd"),
        os.path.join(os.path.dirname(__file__), "..", "..", "ARRI", "art-cmd_linux", "bin", "art-cmd"),
        "/usr/local/bin/art-cmd",
        "/opt/arri/bin/art-cmd",
        "/opt/ARRI/bin/art-cmd"
    ]

def _art_cmd_binary_error(bin_path):
    """Return an error string if bin_path is not a runnable art-cmd for this platform, else None.

    Mirrors red_wrapper._validate_platform_binary / braw_wrapper._braw_binary_error so a
    foreign-platform artifact (e.g. the macOS art-cmd) is rejected up front on Linux
    instead of failing every transcode with `Exec format error`.
    H7: prefer full format+arch check (_is_runnable_binary) over magic-only.
    """
    if bin_path is None or not os.path.exists(bin_path):
        return f"art-cmd not found at {bin_path}"
    if not os.access(bin_path, os.X_OK):
        return f"art-cmd at {bin_path} is not executable"
    try:
        from api.config_manager import _is_runnable_binary
        if not _is_runnable_binary(str(bin_path)):
            return (f"art-cmd at {bin_path} is not runnable on {sys.platform} "
                    f"(wrong OS format or CPU architecture).")
        return None
    except Exception:
        pass
    try:
        with open(bin_path, "rb") as f:
            magic = f.read(4)
    except OSError as e:
        return f"art-cmd at {bin_path} unreadable: {e}"
    if sys.platform.startswith("win"):
        return None  # any PE is accepted and attempted on Windows
    if sys.platform == "darwin":
        ok = magic in (
            b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe",
            b"\xfe\xed\xfa\xcf", b"\xcf\xfa\xed\xfe",
            b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca",
        )
        return None if ok else f"art-cmd at {bin_path} is not a macOS Mach-O binary ({magic!r})"
    if magic == b"\x7fELF":
        return None
    if magic in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe"):
        hint = "a macOS (Mach-O) binary"
    elif magic[:2] == b"MZ":
        hint = "a Windows PE binary"
    else:
        hint = "a foreign-platform artifact"
    return (f"art-cmd at {bin_path} is {hint} — it cannot run on {sys.platform}. "
            "ARRI raw decode is unavailable here; playback falls back to the existing proxy. "
            "Deploy the Linux (RHEL/CentOS) ARRI Reference Tool CMD build to "
            "~/.loaderflow/engines/arri/ to enable raw decoding.")

def get_art_cmd_path():
    try:
        from api.config_manager import get_engine_path
        path = get_engine_path("arri")
        if path and not _art_cmd_binary_error(path):
            return path
    except ImportError:
        pass
    
    for p in ART_CMD_PATHS:
        if os.path.exists(p) and not _art_cmd_binary_error(p):
            return p
    # Try looking in PATH
    p = shutil.which("art-cmd")
    if p and not _art_cmd_binary_error(p):
        return p
    return None

def is_arri_file(file_path, manufacturer=None):
    ext = os.path.splitext(file_path)[1].lower()
    if ext in ['.ari', '.arx']:
        return True
    
    if ext == '.mxf':
        if manufacturer and manufacturer.upper() == "ARRI":
            return True
        if "ARRI" in os.path.basename(file_path).upper() or "ALEXA" in os.path.basename(file_path).upper():
            return True
            
        # Fallback: check internal metadata tags if filename is ambiguous (e.g. Alexa 35 DW0001C029...mxf)
        try:
            import subprocess
            from cli.ingest import get_ffprobe_path
            ffprobe_bin = get_ffprobe_path()
            # Quick probe for ARRI tags
            cmd = [ffprobe_bin, "-v", "error", "-show_entries", "format_tags=company_name,com.apple.proapps.manufacturer", "-of", "default=nw=1:nk=1", file_path]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=3, **_NO_WINDOW)
            if "ARRI" in result.stdout.upper():
                return True
        except Exception:
            pass
            
    return False

def get_arri_info(file_path):
    """
    Uses art-cmd export to extract metadata.
    Returns a dictionary with width, height, framerate, duration_frames, start_tc
    """
    art_cmd = get_art_cmd_path()
    if not art_cmd:
        raise FileNotFoundError("ARRI art-cmd not found.")
        
    out_dir = f"/tmp/arri_meta_{uuid.uuid4().hex}"
    
    cmd = [
        art_cmd, "export",
        "--input", file_path,
        "--output", out_dir,
        "--skip-audio", "--skip-look"
    ]
    
    res = subprocess.run(cmd, capture_output=True, text=True, **_NO_WINDOW)
    if res.returncode != 0:
        raise RuntimeError(f"art-cmd export failed: {res.stderr}")
        
    meta_file = os.path.join(out_dir, "metadata.json")
    if not os.path.exists(meta_file):
        raise FileNotFoundError("metadata.json not found in art-cmd output.")
        
    with open(meta_file, "r") as f:
        data = json.load(f)
        
    info = {
        "width": 1920, "height": 1080, "framerate": 24,
        "duration_frames": 0, "start_tc": "00:00:00:00"
    }
    
    for ms in data.get("clipBasedMetadataSets", []):
        if ms.get("metadataSetName") == "Sensor State":
            rect = ms.get("metadataSetPayload", {}).get("acquisitionRect", {})
            info["width"] = rect.get("width", 1920)
            info["height"] = rect.get("height", 1080)
        elif ms.get("metadataSetName") == "Clip Info":
            payload = ms.get("metadataSetPayload", {})
            info["duration_frames"] = payload.get("clipDuration", 0)
    
    # Try to extract timecode and framerate from frameBasedMetadataSets
    for ms in data.get("frameBasedMetadataSets", []):
        if "timecode" in ms:
            info["start_tc"] = ms["timecode"]
            break
            
    # Clean up
    def cleanup_art_dir(d):
        try:
            shutil.rmtree(d)
        except:
            pass
        
    cleanup_art_dir(out_dir)
        
    return info

def extract_arri_still(file_path, frame_number, output_jpg):
    """
    Extracts a single frame from ARRI RAW as a scaled 1920x1080 JPG for the Gallery Log view.
    Intentionally does NOT pass --embedded-look so the output is the true flat LogC4/LogC3
    footage (no color conversion). This is correct: Log view should show ungraded footage.
    The proxy pipeline uses --embedded-look separately to produce Rec709 baseline for playback.
    """
    art_cmd = get_art_cmd_path()
    if not art_cmd:
        return False

    out_dir = f"/tmp/arri_still_{uuid.uuid4().hex}"
    os.makedirs(out_dir, exist_ok=True)

    # art-cmd output is a basepath; it creates a folder and puts a .mxf inside
    out_mxf_base = os.path.join(out_dir, "frame")
    orig_name = os.path.splitext(os.path.basename(file_path))[0]
    out_mxf_expected = os.path.join(out_dir, "frame", orig_name + ".mxf")

    render_platform = "metal" if sys.platform == "darwin" else "auto"

    cmd = [
        art_cmd, "process",
        "--input", file_path,
        "--output", out_mxf_base,
        "--video-codec", "prores422lt",
        "--render-platform", render_platform,
        "--start", str(int(frame_number)),
        "--duration", "1",
        "--deflip"
        # NOTE: No --letterbox-size, --desqueeze here.
        # FFmpeg scale_map handles the resize+pad to 1920x1080 (same as proxy pipeline).
    ]

    try:
        res = subprocess.run(cmd, capture_output=True, text=True, **_NO_WINDOW)
        if res.returncode != 0:
            print(f"art-cmd failed to extract still: {res.stderr[-500:]}")
            return False

        # Locate the generated MXF (may be in a subfolder)
        mxf_file = None
        if os.path.exists(out_mxf_expected):
            mxf_file = out_mxf_expected
        else:
            for root, _, files in os.walk(out_dir):
                for f in files:
                    if f.lower().endswith(".mxf"):
                        mxf_file = os.path.join(root, f)
                        break
                if mxf_file:
                    break

        if not mxf_file or not os.path.exists(mxf_file):
            print(f"art-cmd succeeded but no MXF found in {out_dir}")
            return False

        # Convert ProRes MXF to JPG using FFmpeg with same scale/pad as proxy pipeline
        from cli.ingest import get_ffmpeg_path
        ffmpeg_path = get_ffmpeg_path()

        # Same scale+pad logic as transcoder.py scale_map["1080p"]
        scale_filter = (
            "scale=w=1920:h=1080:force_original_aspect_ratio=decrease:force_divisible_by=2,"
            "pad=1920:1080:(ow-iw)/2:(oh-ih)/2:black"
        )

        ffmpeg_cmd = [
            ffmpeg_path, "-y",
            "-i", mxf_file,
            "-vframes", "1",
            "-vf", scale_filter,
            "-q:v", "2",
            output_jpg
        ]
        res_ff = subprocess.run(ffmpeg_cmd, capture_output=True, text=True, **_NO_WINDOW)
        if res_ff.returncode == 0 and os.path.exists(output_jpg):
            return True
        print(f"FFmpeg still conversion failed: {res_ff.stderr[-300:]}")

    except Exception as e:
        print(f"Error extracting ARRI still: {e}")
    finally:
        if os.path.exists(out_dir):
            shutil.rmtree(out_dir)

    return False

def transcode_arri(input_path, output_proxy_path, quality="proxy", auto_cst=False, lut_path=None, progress_callback=None):
    """
    Uses ARRI art-cmd to decode ARRIRAW to a native-resolution ProRes MXF intermediate.
    Applies the embedded ARRI look (LogC3/4 → Rec709 base conversion) via --embedded-look so that
    the intermediate is in Rec709 color space. FFmpeg (in transcoder.py) then scales/pads and
    applies any external artistic 3D LUT on top of the Rec709 baseline.
    Returns the path to the intermediate MXF file in /tmp.
    """
    art_cmd = get_art_cmd_path()
    if not art_cmd:
        raise FileNotFoundError("ARRI art-cmd not found. Please ensure ARRI Reference Tool is installed.")

    # art-cmd output argument is a basepath. For MXF it creates a folder with that basepath and puts the file inside.
    intermediate_base = f"/tmp/arri_tmp_{uuid.uuid4().hex}"
    
    # The actual file generated will be inside the intermediate_base directory, using the original filename
    orig_name = os.path.splitext(os.path.basename(input_path))[0]
    intermediate_file = os.path.join(intermediate_base, orig_name + ".mxf")

    # Default proxy settings
    codec = "prores422lt"
    if quality == "high":
        codec = "prores422hq"

    render_platform = "metal" if sys.platform == "darwin" else "auto"

    if progress_callback:
        progress_callback(10)

    is_flat_log = (not auto_cst and not lut_path)

    if is_flat_log:
        # User requested pure flat camera LOG (None / As Source)
        # Try LogC4 target colorspace first, fallback to LogC3 if older camera
        cmd = [
            art_cmd, "process",
            "--input", input_path,
            "--output", intermediate_base,
            "--video-codec", codec,
            "--render-platform", render_platform,
            "--target-colorspace", "AWG4/D65/LogC4",
            "--deflip"
        ]
        print(f"[ARRI Wrapper] Running art-cmd (Flat LogC4, Metal GPU: {render_platform}): {' '.join(cmd)}")
        res = subprocess.run(cmd, capture_output=True, text=True, **_NO_WINDOW)
        if res.returncode != 0 or not os.path.exists(intermediate_file):
            # Try LogC3 for ALEXA Mini LF / older cameras
            if os.path.exists(intermediate_base):
                try:
                    shutil.rmtree(intermediate_base)
                except:
                    pass
            cmd_c3 = [
                art_cmd, "process",
                "--input", input_path,
                "--output", intermediate_base,
                "--video-codec", codec,
                "--render-platform", render_platform,
                "--target-colorspace", "AWG3/D65/LogC3",
                "--deflip"
            ]
            print(f"[ARRI Wrapper] Running fallback art-cmd (Flat LogC3, Metal GPU: {render_platform}): {' '.join(cmd_c3)}")
            res = subprocess.run(cmd_c3, capture_output=True, text=True, **_NO_WINDOW)
            if res.returncode != 0 and not os.path.exists(intermediate_file):
                raise RuntimeError(f"art-cmd flat decode failed with code {res.returncode}:\n{res.stderr}")
    else:
        # Graded / Rec709 development requested
        cmd = [
            art_cmd, "process",
            "--input", input_path,
            "--output", intermediate_base,
            "--video-codec", codec,
            "--render-platform", render_platform,
            "--embedded-look",
            "--deflip"
        ]
        
        # Check if a custom ARRI look file (.aml, .alf4, .alf4c) was provided directly
        if lut_path and str(lut_path).lower().endswith(('.aml', '.alf4', '.alf4c')) and os.path.exists(lut_path):
            cmd.extend(["--arri-look-file", str(lut_path)])

        print(f"[ARRI Wrapper] Running art-cmd (Embedded Look, Metal GPU: {render_platform}): {' '.join(cmd)}")
        
        res = subprocess.run(cmd, capture_output=True, text=True, **_NO_WINDOW)

        # If --embedded-look fails because clip has no embedded look in metadata, fallback to standard Rec709 target colorspace
        needs_fallback = False
        if res.returncode != 0 or "no valid embedded look" in (res.stderr or "").lower() or "no valid embedded look" in (res.stdout or "").lower():
            needs_fallback = True
        elif not os.path.exists(intermediate_file):
            found = False
            if os.path.exists(intermediate_base):
                found_files = [os.path.join(intermediate_base, f) for f in os.listdir(intermediate_base) if f.lower().endswith(('.mxf', '.mov', '.mp4'))]
                if found_files:
                    found = True
            if not found:
                needs_fallback = True

        if needs_fallback:
            print(f"[ARRI Wrapper] No embedded look found in metadata. Retrying with standard Rec.709/BT.1886 baseline...")
            if os.path.exists(intermediate_base):
                try:
                    shutil.rmtree(intermediate_base)
                except:
                    pass
            
            fallback_cmd = [
                art_cmd, "process",
                "--input", input_path,
                "--output", intermediate_base,
                "--video-codec", codec,
                "--render-platform", render_platform,
                "--target-colorspace", "Rec.709/D65/BT.1886",
                "--deflip"
            ]
            if lut_path and str(lut_path).lower().endswith(('.aml', '.alf4', '.alf4c')) and os.path.exists(lut_path):
                fallback_cmd.extend(["--arri-look-file", str(lut_path)])
                
            print(f"[ARRI Wrapper] Running fallback art-cmd (Rec.709 baseline, Metal GPU: {render_platform}): {' '.join(fallback_cmd)}")
            res_fb = subprocess.run(fallback_cmd, capture_output=True, text=True, **_NO_WINDOW)
            if res_fb.returncode != 0 and not os.path.exists(intermediate_file):
                raise RuntimeError(f"art-cmd failed with code {res_fb.returncode}:\n{res_fb.stderr}")

    if progress_callback:
        progress_callback(48)

    if not os.path.exists(intermediate_file):
        if os.path.exists(intermediate_base):
            found_files = [os.path.join(intermediate_base, f) for f in os.listdir(intermediate_base) if f.lower().endswith(('.mxf', '.mov', '.mp4'))]
            if found_files:
                intermediate_file = found_files[0]
        if not os.path.exists(intermediate_file):
            raise FileNotFoundError(f"art-cmd succeeded but output file not found in {intermediate_base}")

    # Move the file out of the folder and delete the folder to make cleanup easier
    final_intermediate = intermediate_base + "_final.mxf"
    shutil.move(intermediate_file, final_intermediate)
    try:
        shutil.rmtree(intermediate_base)
    except:
        pass

    return final_intermediate

def extract_single_frame(input_path, output_jpg_path, frame_index):
    """
    Extracts a single frame from an ARRIRAW clip using art-cmd and converts it to JPEG.
    """
    art_cmd = get_art_cmd_path()
    if not art_cmd:
        raise FileNotFoundError("ARRI art-cmd not found.")

    output_dir = os.path.dirname(output_jpg_path)
    os.makedirs(output_dir, exist_ok=True)
    
    # 1. Extract 1 frame to a temporary MXF using art-cmd
    temp_mxf_dir = f"/tmp/arri_still_{uuid.uuid4().hex}"
    os.makedirs(temp_mxf_dir, exist_ok=True)
    temp_mxf = os.path.join(temp_mxf_dir, "still")
    
    cmd = [
        art_cmd, "process",
        "--input", input_path,
        "--output", temp_mxf,
        "--video-codec", "prores422lt",
        "--start", str(frame_index),
        "--duration", "1"
        # No --letterbox-size: caller (ingest thumbnail pipeline) applies its own scaling
    ]
    
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, **_NO_WINDOW)
    
    # Locate the generated MXF file
    orig_name = os.path.splitext(os.path.basename(input_path))[0]
    generated_mxf = os.path.join(temp_mxf, orig_name + ".mxf")
    
    if not os.path.exists(generated_mxf):
        for root, _, files in os.walk(temp_mxf_dir):
            for f in files:
                if f.lower().endswith(".mxf"):
                    generated_mxf = os.path.join(root, f)
                    break
            if os.path.exists(generated_mxf):
                break
        
    if not os.path.exists(generated_mxf):
        raise FileNotFoundError(f"Failed to generate temporary MXF for ARRI thumbnail in {temp_mxf_dir}")
        
    # 2. Convert to JPG using ffmpeg — use bundled ffmpeg path
    from cli.ingest import get_ffmpeg_path
    ffmpeg_bin = get_ffmpeg_path()
    ff_cmd = [
        ffmpeg_bin,
        "-y",
        "-i", generated_mxf,
        "-vframes", "1",
        output_jpg_path
    ]
    subprocess.run(ff_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, **_NO_WINDOW)
    
    # Cleanup
    shutil.rmtree(temp_mxf_dir)

