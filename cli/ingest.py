import os
import sys
import hashlib
import json
import subprocess
import math

# --- Timecode Helpers ---

def parse_fps(fps_str):
    """Parses fractional framerate strings (e.g., '24000/1001' or '24/1') to a float."""
    if "/" in fps_str:
        num, den = fps_str.split("/")
        return float(num) / float(den)
    return float(fps_str)

def get_tc_fps(fps):
    """Returns the base integer frame rate for timecode calculations."""
    return int(round(fps))

def tc_to_frames(tc, fps_base):
    """Converts a HH:MM:SS:FF timecode string to absolute frames."""
    parts = tc.split(":")
    if len(parts) != 4:
        return 0
    hh, mm, ss, ff = map(int, parts)
    return ((hh * 3600 + mm * 60 + ss) * fps_base) + ff

def frames_to_tc(frames, fps_base):
    """Converts absolute frames to HH:MM:SS:FF timecode string."""
    frames = int(frames)
    ff = frames % fps_base
    ss = (frames // fps_base) % 60
    mm = (frames // (fps_base * 60)) % 60
    hh = frames // (fps_base * 3600)
    return f"{hh:02d}:{mm:02d}:{ss:02d}:{ff:02d}"

def calculate_end_tc(start_tc, duration_seconds, fps):
    """Calculates the end timecode based on start timecode, duration, and FPS."""
    fps_base = get_tc_fps(fps)
    start_frames = tc_to_frames(start_tc, fps_base)
    total_frames = int(round(duration_seconds * fps))
    end_frames = start_frames + total_frames
    return frames_to_tc(end_frames, fps_base)

# --- ffprobe Metadata Extraction ---

def extract_metadata(file_path):
    """Uses ffprobe to extract video metadata: duration, framerate, resolution, timecode."""
    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_format",
        "-show_streams",
        "-of", "json",
        file_path
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        data = json.loads(result.stdout)
    except (subprocess.CalledProcessError, FileNotFoundError, json.JSONDecodeError) as e:
        print(f"Warning: Failed to run ffprobe on {file_path}. Details: {e}", file=sys.stderr)
        return None

    # Find the video stream
    video_stream = None
    for stream in data.get("streams", []):
        if stream.get("codec_type") == "video":
            video_stream = stream
            break

    if not video_stream:
        return None

    # Get duration
    duration = float(data.get("format", {}).get("duration", 0))
    if duration == 0:
        duration = float(video_stream.get("duration", 0))

    # Get resolution
    width = video_stream.get("width")
    height = video_stream.get("height")
    resolution = f"{width}x{height}" if width and height else "Unknown"

    # Get framerate
    r_frame_rate = video_stream.get("r_frame_rate", "24/1")
    fps = parse_fps(r_frame_rate)

    # Extract timecode
    start_tc = None
    # 1. Check format tags
    format_tags = data.get("format", {}).get("tags", {})
    start_tc = format_tags.get("timecode")
    
    # 2. Check video stream tags
    if not start_tc:
        stream_tags = video_stream.get("tags", {})
        start_tc = stream_tags.get("timecode")
        
    # 3. Check other stream tags (e.g. data stream for timecode)
    if not start_tc:
        for stream in data.get("streams", []):
            tags = stream.get("tags", {})
            if "timecode" in tags:
                start_tc = tags["timecode"]
                break

    # Default to 00:00:00:00 if not found
    if not start_tc:
        start_tc = "00:00:00:00"

    end_tc = calculate_end_tc(start_tc, duration, fps)

    return {
        "duration_seconds": duration,
        "resolution": resolution,
        "fps": fps,
        "fps_str": r_frame_rate,
        "start_tc": start_tc,
        "end_tc": end_tc
    }

# --- Copy & Verification ---

def copy_file_with_checksum(src_path, dest_path):
    """Copies a file from src to dest while computing the MD5 checksum."""
    md5_hash = hashlib.md5()
    total_size = os.path.getsize(src_path)
    bytes_copied = 0

    os.makedirs(os.path.dirname(dest_path), exist_ok=True)

    with open(src_path, "rb") as fsrc:
        with open(dest_path, "wb") as fdest:
            while True:
                # Read in 1MB chunks
                buf = fsrc.read(1024 * 1024)
                if not buf:
                    break
                fdest.write(buf)
                md5_hash.update(buf)
                bytes_copied += len(buf)
                
    checksum = md5_hash.hexdigest()
    return checksum

def grab_still_from_proxy(proxy_path, still_path, duration_seconds, start_tc, fps, clip_name, scene, take, rating, notes, lut_path=None, output_suffix=None):
    """
    Extracts a still from the middle of the proxy, applies optional LUT, and overlays metadata.
    """
    if not os.path.exists(proxy_path):
        return False
        
    os.makedirs(os.path.dirname(still_path), exist_ok=True)
    
    if output_suffix:
        base, ext = os.path.splitext(still_path)
        still_path = f"{base}_{output_suffix}{ext}"
        
    middle_time = duration_seconds / 2.0
    tc_seconds = round(middle_time * fps)
    
    # Calculate timecode at middle
    start_tc_sec = sum(x * int(t) for x, t in zip([3600, 60, 1, 0], start_tc.split(':'))) if start_tc else 0
    current_tc = start_tc_sec + middle_time
    h = int(current_tc // 3600)
    m = int((current_tc % 3600) // 60)
    s = int(current_tc % 60)
    f = int((current_tc - int(current_tc)) * fps)
    middle_tc = f"{h:02d}:{m:02d}:{s:02d}:{f:02d}"

    font_path = "C\\\\:/Windows/Fonts/Arial.ttf" if sys.platform.startswith("win") else "/System/Library/Fonts/Helvetica.ttc"
    
    filters = []
    
    if lut_path and os.path.exists(lut_path):
        lut_path_esc = lut_path.replace('\\', '/').replace(':', '\\\\:')
        filters.append(f"lut3d='{lut_path_esc}'")
        
    # Bottom Bar Background
    filters.append("drawbox=y=ih-80:color=black@0.7:width=iw:height=80:t=fill")
    
    # Text: Clip Name
    filters.append(f"drawtext=fontfile='{font_path}':text='Clip\\: {clip_name}':x=20:y=ih-55:fontsize=24:fontcolor=white")
    
    # Text: Timecode
    filters.append(f"drawtext=fontfile='{font_path}':text='TC\\: {middle_tc}':x=iw/2-80:y=ih-55:fontsize=24:fontcolor=white")
    
    # Text: Scene/Take
    st_text = f"Scene\\: {scene} | Take\\: {take}" if scene or take else ""
    if st_text:
        filters.append(f"drawtext=fontfile='{font_path}':text='{st_text}':x=iw-400:y=ih-55:fontsize=24:fontcolor=white")

    filter_complex = ",".join(filters)

    cmd = [
        "ffmpeg",
        "-y",
        "-ss", f"{middle_time:.3f}",
        "-i", proxy_path,
        "-vframes", "1",
        "-vf", filter_complex,
        "-q:v", "2",
        still_path
    ]
    
    try:
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        return still_path
    except Exception as e:
        print(f"Warning: Failed to grab still from proxy {proxy_path}: {e}", file=sys.stderr)
        return False

def extract_quick_thumbnail(video_path, still_path, duration_seconds):
    """Uses ffmpeg to extract a quick, low-res thumbnail from the middle of the source video for previewing."""
    os.makedirs(os.path.dirname(still_path), exist_ok=True)
    middle_time = duration_seconds / 2.0
    
    cmd = [
        "ffmpeg",
        "-y",
        "-ss", f"{middle_time:.3f}",
        "-i", video_path,
        "-vframes", "1",
        "-vf", "scale=640:-1", # Scale down for faster processing and smaller size
        "-q:v", "5",
        still_path
    ]
    try:
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        return True
    except Exception as e:
        print(f"Warning: Failed to extract thumbnail for {video_path}: {e}", file=sys.stderr)
        return False

def scan_and_ingest(src_dir, dest_dir, progress_callback=None):
    """Scans the src_dir for camera video files, copies them to dest_dir with verification, and extracts metadata."""
    supported_extensions = (".mov", ".mxf", ".mp4", ".r3d")
    ingested_clips = []

    if not os.path.exists(src_dir):
        raise FileNotFoundError(f"Source directory '{src_dir}' does not exist.")

    os.makedirs(dest_dir, exist_ok=True)

    # Walk directory to find video files
    video_files = []
    for root, _, files in os.walk(src_dir):
        for file in files:
            if file.lower().endswith(supported_extensions):
                video_files.append(os.path.join(root, file))

    if not video_files:
        return []

    print(f"Found {len(video_files)} video files to ingest.")
    
    # Ingest each file
    for idx, src_file in enumerate(video_files):
        filename = os.path.basename(src_file)
        dest_file = os.path.join(dest_dir, filename)

        if progress_callback:
            progress_callback(filename, idx + 1, len(video_files), "copying")

        # Copy & get checksum
        checksum = copy_file_with_checksum(src_file, dest_file)

        if progress_callback:
            progress_callback(filename, idx + 1, len(video_files), "analyzing")

        # Extract metadata
        meta = extract_metadata(dest_file)
        if not meta:
            meta = {
                "duration_seconds": 0.0,
                "resolution": "Unknown",
                "fps": 24.0,
                "fps_str": "24/1",
                "start_tc": "00:00:00:00",
                "end_tc": "00:00:00:00"
            }

        # Extract quick preview thumbnail
        base_name, _ = os.path.splitext(filename)
        stills_dir = os.path.join(dest_dir, "stills")
        still_path = os.path.join(stills_dir, f"{base_name}_Still.jpg")
        extract_quick_thumbnail(dest_file, still_path, meta["duration_seconds"])

        clip_data = {
            "id": f"clip_{idx + 1:03d}",
            "name": filename,
            "original_path": src_file,
            "ingested_path": dest_file,
            "proxy_path": "",  # To be filled during transcode
            "still_path": still_path if os.path.exists(still_path) else "",
            "checksum": checksum,
            "duration_seconds": meta["duration_seconds"],
            "resolution": meta["resolution"],
            "fps": meta["fps"],
            "fps_str": meta["fps_str"],
            "start_tc": meta["start_tc"],
            "end_tc": meta["end_tc"],
            "card": "",
            "scene": "",
            "shot": "",
            "take": "",
            "rating": "",
            "notes": ""
        }
        ingested_clips.append(clip_data)

        # Write checksum file alongside the copy
        checksum_file = dest_file + ".md5"
        with open(checksum_file, "w") as f_chk:
            f_chk.write(f"{checksum}  {filename}\n")

    # Generate ingestion manifest MD5 report in the destination directory
    manifest_path = os.path.join(dest_dir, "ingest_manifest.md5")
    with open(manifest_path, "w") as f_man:
        for clip in ingested_clips:
            f_man.write(f"{clip['checksum']}  {clip['name']}\n")

    return ingested_clips
