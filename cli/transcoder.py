import os
import sys
import subprocess

def get_font_file():
    """Detects OS and returns a path to a common TTF font file for FFmpeg drawtext."""
    if sys.platform.startswith("win"):
        paths = [
            "C:/Windows/Fonts/arial.ttf",
            "C:/Windows/Fonts/consolas.ttf",
            "C:/Windows/Fonts/tahoma.ttf"
        ]
    elif sys.platform.startswith("darwin"):
        paths = [
            "/System/Library/Fonts/Supplemental/Arial.ttf",
            "/Library/Fonts/Arial.ttf",
            "/System/Library/Fonts/Helvetica.dfont"
        ]
    else:
        paths = [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/TTF/DejaVuSans.ttf",
            "/usr/share/fonts/liberation/LiberationSans-Regular.ttf"
        ]
    for p in paths:
        if os.path.exists(p):
            return p
    return None

def escape_ffmpeg_path(path):
    """Escapes paths for use in FFmpeg filter graphs (escapes colons and backslashes)."""
    # Replace single backslashes with forward slashes
    p = path.replace("\\", "/")
    # Escape colons (especially for Windows drive letters C:)
    p = p.replace(":", "\\:")
    return p

def transcode_video(input_path, output_path, quality="proxy", thermal_safe=True, lut_path=None, clip_info=None):
    """Transcodes input video using FFmpeg. Handles proxy vs final quality codecs based on OS."""
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    
    cmd = [
        "ffmpeg",
        "-y"
    ]
    
    if thermal_safe:
        # Limit CPU threads to half available, minimum 2
        thread_count = max(2, (os.cpu_count() or 4) // 2)
        cmd.extend([
            "-hwaccel", "none",  # Explicitly disable HWAccel to avoid VideoToolbox/OpenCL hangs on old AMD GPUs
            "-threads", str(thread_count)
        ])
        
    cmd.extend([
        "-i", input_path
    ])
    
    vf_filters = []
    if lut_path and os.path.exists(lut_path):
        escaped_lut = escape_ffmpeg_path(lut_path)
        vf_filters.append(f"lut3d='{escaped_lut}'")
        
    if clip_info:
        font_path = get_font_file()
        font_prefix = f"fontfile='{escape_ffmpeg_path(font_path)}':" if font_path else ""
        
        clip_name = str(clip_info.get("name", "")).replace("'", "").replace(":", "")
        scene = str(clip_info.get("scene", "")).replace("'", "").replace(":", "") or "-"
        take = str(clip_info.get("take", "")).replace("'", "").replace(":", "") or "-"
        rating = str(clip_info.get("rating", "")).upper() or "NO RATING"
        start_tc = clip_info.get("start_tc", "00:00:00:00")
        fps = clip_info.get("fps", "25")
        
        rating_colors = {
            "OK": "green",
            "ALT": "yellow",
            "NG": "red"
        }
        r_color = rating_colors.get(rating, "white")
        
        start_tc_escaped = start_tc.replace(':', '\\:')
        fontsize = "36"
        
        drawtext_filters = [
            f"drawtext={font_prefix}text='{clip_name}':x=20:y=20:fontsize={fontsize}:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=4",
            f"drawtext={font_prefix}timecode='{start_tc_escaped}':rate={fps}:x=w-tw-20:y=20:fontsize={fontsize}:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=4",
            f"drawtext={font_prefix}text='SCENE\\: {scene} | TAKE\\: {take}':x=20:y=h-th-20:fontsize={fontsize}:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=4",
            f"drawtext={font_prefix}text='RATING\\: {rating}':x=w-tw-20:y=h-th-20:fontsize={fontsize}:fontcolor={r_color}:box=1:boxcolor=black@0.6:boxborderw=4"
        ]
        vf_filters.extend(drawtext_filters)
        
    if vf_filters:
        cmd.extend(["-vf", ",".join(vf_filters)])
        
    if sys.platform.startswith("win"):
        # Windows: DNxHR
        profile = "dnxhr_sq" if quality == "proxy" else "dnxhr_hqx"
        cmd.extend([
            "-c:v", "dnxhd",
            "-profile:v", profile,
            "-pix_fmt", "yuv422p",
            "-c:a", "pcm_s16le",
            output_path
        ])
    else:
        # Mac/Linux: ProRes
        profile = "0" if quality == "proxy" else "3" # ProRes Proxy (0) vs ProRes 422 HQ (3)
        cmd.extend([
            "-c:v", "prores_ks",
            "-profile:v", profile,
            "-pix_fmt", "yuv422p10le",
            "-c:a", "pcm_s16le",
            output_path
        ])
    
    try:
        # Lower process priority for Thermal Safe mode
        preexec_fn = None
        creationflags = 0
        
        if thermal_safe:
            if sys.platform.startswith("win"):
                creationflags = 0x00004000  # BELOW_NORMAL_PRIORITY_CLASS
            else:
                preexec_fn = lambda: os.nice(15)
                
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, preexec_fn=preexec_fn, creationflags=creationflags)
        return True
    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        print(f"Error transcoding {input_path}: {e}", file=sys.stderr)
        return False

def grab_still_from_proxy(proxy_path, still_path, duration_seconds, start_tc, fps, clip_name, scene, take, rating, notes=None, lut_path=None, output_suffix=None):
    """Extracts a still frame from the middle of the ProRes/DNxHR proxy and burns in metadata overlays. Applies optional LUT."""
    if output_suffix:
        base, ext = os.path.splitext(still_path)
        still_path = f"{base}_{output_suffix}{ext}"

    os.makedirs(os.path.dirname(still_path), exist_ok=True)
    
    # Calculate middle time in seconds
    middle_time = duration_seconds / 2.0
    
    # Calculate middle timecode
    # Import functions from ingest
    from cli.ingest import calculate_end_tc
    middle_tc = calculate_end_tc(start_tc, middle_time, fps)
    
    # Build text filters
    font_path = get_font_file()
    font_prefix = f"fontfile='{escape_ffmpeg_path(font_path)}':" if font_path else ""
    
    # Clean inputs to prevent CLI parser errors
    clip_name = clip_name.replace("'", "").replace(":", "")
    scene = str(scene).replace("'", "").replace(":", "") or "-"
    take = str(take).replace("'", "").replace(":", "") or "-"
    rating = str(rating).upper() or "NO RATING"
    
    # Rating color
    rating_colors = {
        "OK": "green",
        "ALT": "yellow",
        "NG": "red"
    }
    r_color = rating_colors.get(rating, "white")
    
    # Build LUT filter
    lut_filter = None
    if lut_path and os.path.exists(lut_path):
        escaped_lut = escape_ffmpeg_path(lut_path)
        lut_filter = f"lut3d='{escaped_lut}'"
    
    # Build drawtext filters
    middle_tc_escaped = middle_tc.replace(':', '\\:')
    drawtext_filters = [
        # Top-Left: Clip Name
        f"drawtext={font_prefix}text='{clip_name}':x=20:y=20:fontsize=18:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=4",
        # Top-Right: Timecode
        f"drawtext={font_prefix}text='{middle_tc_escaped}':x=w-tw-20:y=20:fontsize=18:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=4",
        # Bottom-Left: Scene/Take
        f"drawtext={font_prefix}text='SCENE\\: {scene} | TAKE\\: {take}':x=20:y=h-th-20:fontsize=18:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=4",
        # Bottom-Right: Rating
        f"drawtext={font_prefix}text='RATING\\: {rating}':x=w-tw-20:y=h-th-20:fontsize=18:fontcolor={r_color}:box=1:boxcolor=black@0.6:boxborderw=4"
    ]
    
    base_cmd = [
        "ffmpeg",
        "-y",
        "-ss", f"{middle_time:.3f}",
        "-i", proxy_path,
        "-vframes", "1",
    ]
    quality_args = ["-q:v", "2"]
    
    # --- Attempt 1: Full filter chain (LUT + drawtext overlays) ---
    all_filters = []
    if lut_filter:
        all_filters.append(lut_filter)
    all_filters.extend(drawtext_filters)
    
    cmd = base_cmd + ["-vf", ",".join(all_filters)] + quality_args + [still_path]
    try:
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        return still_path
    except (subprocess.CalledProcessError, FileNotFoundError):
        pass
    
    # --- Attempt 2: LUT only (drawtext may not be available in this FFmpeg build) ---
    if lut_filter:
        cmd_lut_only = base_cmd + ["-vf", lut_filter] + quality_args + [still_path]
        try:
            subprocess.run(cmd_lut_only, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=True)
            print(f"Note: Applied LUT without text overlay (drawtext filter unavailable).", file=sys.stderr)
            return still_path
        except subprocess.CalledProcessError as e:
            print(f"ERROR in Attempt 2: {e.stdout}", file=sys.stderr)
        except FileNotFoundError as e:
            print(f"ERROR in Attempt 2: {e}", file=sys.stderr)
    
    # --- Attempt 3: Drawtext only (no LUT, in case lut3d fails) ---
    cmd_text_only = base_cmd + ["-vf", ",".join(drawtext_filters)] + quality_args + [still_path]
    try:
        subprocess.run(cmd_text_only, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        print(f"Note: Grabbed still with text overlay but without LUT.", file=sys.stderr)
        return still_path
    except (subprocess.CalledProcessError, FileNotFoundError):
        pass
    
    # --- Attempt 4: Plain grab (no filters at all) ---
    cmd_plain = base_cmd + quality_args + [still_path]
    try:
        subprocess.run(cmd_plain, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        print(f"Warning: Grabbed plain still without LUT or text overlay.", file=sys.stderr)
        return still_path
    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        print(f"Error: All still grab attempts failed: {e}", file=sys.stderr)
        return None

