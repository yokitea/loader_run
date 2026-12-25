import os
import sys

class IngestCancelledException(Exception):
    pass

import hashlib
import json
import subprocess
import math
import uuid
from api.config_manager import get_ffmpeg_path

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
    if not tc: return 0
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

# --- Camera & ffprobe Metadata Extraction ---

def _detect_sony_xml_metadata(file_path: str):
    """Check for Sony sidecar XML file (e.g. C0008M01.XML, C0008.XML) and extract modelName and gamma."""
    if not file_path:
        return None, None
    try:
        import xml.etree.ElementTree as ET
        dir_name = os.path.dirname(file_path)
        base_no_ext = os.path.splitext(os.path.basename(file_path))[0]
        
        candidates = [
            os.path.join(dir_name, f"{base_no_ext}M01.XML"),
            os.path.join(dir_name, f"{base_no_ext}M01.xml"),
            os.path.join(dir_name, f"{base_no_ext}.XML"),
            os.path.join(dir_name, f"{base_no_ext}.xml"),
        ]
        
        for cand in candidates:
            if os.path.exists(cand):
                tree = ET.parse(cand)
                root = tree.getroot()
                model_name = ""
                gamma_val = ""
                
                for elem in root.iter():
                    tag_lower = elem.tag.lower()
                    if "device" in tag_lower:
                        m_name = elem.attrib.get("modelName") or elem.attrib.get("model_name") or ""
                        if m_name:
                            model_name = m_name
                    if "item" in tag_lower:
                        name_attr = elem.attrib.get("name", "").lower()
                        if "capturegammaequation" in name_attr or "gamma" in name_attr:
                            gamma_val = elem.attrib.get("value", "").lower()
                            
                # Map modelName to human-friendly Sony names
                friendly_model = model_name
                up_m = model_name.upper()
                if "FX30" in up_m: friendly_model = "Sony FX30"
                elif "FX3" in up_m: friendly_model = "Sony FX3"
                elif "FX6" in up_m: friendly_model = "Sony FX6"
                elif "FX9" in up_m or "PXW-FX9" in up_m: friendly_model = "Sony FX9"
                elif "ILCE-7SM3" in up_m or "A7S3" in up_m or "A7SM3" in up_m: friendly_model = "Sony A7S III"
                elif "ILCE-7M4" in up_m or "A7M4" in up_m or "A74" in up_m: friendly_model = "Sony A7 IV"
                elif "ILCE-7M3" in up_m or "A7M3" in up_m or "A73" in up_m: friendly_model = "Sony A7 III"
                elif "ILCE-1" in up_m or "A1" in up_m: friendly_model = "Sony A1"
                elif "MPC-3610" in up_m: friendly_model = "Sony VENICE"
                elif "MPC-2610" in up_m: friendly_model = "Sony BURANO"
                elif model_name: friendly_model = f"Sony {model_name}"
                
                # Map Sony gamma equation
                # user9 = S-Log3, user7 = S-Log2, user8 = Cine4
                profile = "SLOG3"
                if "user7" in gamma_val or "slog2" in gamma_val:
                    profile = "SLOG2"
                elif "user9" in gamma_val or "slog3" in gamma_val or "s-log3" in gamma_val:
                    profile = "SLOG3"
                
                return friendly_model, profile
    except Exception:
        pass
    return None, None

def detect_camera_details(file_path: str, ffprobe_data=None):
    """Detects camera brand, log profile, and camera model based on path, XML sidecar, and ffprobe tags."""
    brand = "UNKNOWN"
    log_profile = "UNKNOWN"
    camera_model = ""
    file_path_upper = file_path.upper()

    # ─── Priority 0: Sony Sidecar XML Check ─────────────────────────────────
    xml_model, xml_profile = _detect_sony_xml_metadata(file_path)
    if xml_model:
        return "SONY", (xml_profile or "SLOG3"), xml_model

    # ─── Priority 1: Read from container metadata tags ───────────────────────
    if ffprobe_data:
        format_tags = ffprobe_data.get("format", {}).get("tags", {})
        streams = ffprobe_data.get("streams", [])
        all_tags_str = " ".join([str(k) + ":" + str(v) for k, v in format_tags.items()]).upper()

        # Check Sony XAVC Major / Compatible Brands & rtmd stream
        maj_brand = str(format_tags.get("major_brand", "")).upper()
        comp_brands = str(format_tags.get("compatible_brands", "")).upper()
        has_xavc = "XAVC" in maj_brand or "XAVC" in comp_brands
        has_rtmd = any(s.get("codec_tag_string", "").lower() == "rtmd" for s in streams)

        if has_xavc or has_rtmd:
            detected_m = "Sony FX3 / Cinema Line" if ("FX3" in file_path_upper or "FX" in file_path_upper) else "Sony Cinema / Alpha"
            if "FX30" in file_path_upper: detected_m = "Sony FX30"
            elif "FX3" in file_path_upper: detected_m = "Sony FX3"
            elif "FX6" in file_path_upper: detected_m = "Sony FX6"
            elif "FX9" in file_path_upper: detected_m = "Sony FX9"
            elif "A7S" in file_path_upper: detected_m = "Sony A7S"
            return "SONY", "SLOG3", detected_m

        # MXF / ARRI internal tags
        company_name = format_tags.get("company_name", "").upper()
        product_name = format_tags.get("product_name", "").upper()
        if company_name == "ARRI" or "ALEXA" in product_name:
            c_model = "ARRI Alexa 35" if ("35" in product_name or "35" in all_tags_str) else "ARRI Alexa"
            return "ARRI", "LOGC4" if "35" in product_name else "LOGC", c_model

        # Apple ProApps manufacturer tag (set by cameras that write MOV/ProRes)
        proapps_mfg = format_tags.get("com.apple.proapps.manufacturer", "").upper()
        if proapps_mfg:
            if "BLACKMAGIC" in proapps_mfg: return "BLACKMAGIC", "BMDFILM", "Blackmagic Design"
            if "SONY"       in proapps_mfg: return "SONY", "SLOG3", "Sony Cinema Line"
            if "ARRI"       in proapps_mfg: return "ARRI", "LOGC", "ARRI Alexa"
            if "CANON"      in proapps_mfg: return "CANON", "CLOG2", "Canon Cinema EOS"
            if "PANASONIC"  in proapps_mfg: return "PANASONIC", "VLOG", "Panasonic Lumix / VariCam"
            if "NIKON"      in proapps_mfg: return "NIKON", "NLOG", "Nikon Z"
            if "FUJIFILM"   in proapps_mfg or "FUJI" in proapps_mfg: return "FUJIFILM", "FLOG2", "Fujifilm"

        # QuickTime camera make/model tags (standard for MP4/MOV from most cameras & drones)
        qt_make  = format_tags.get("com.apple.quicktime.make",  "").upper()
        qt_model = format_tags.get("com.apple.quicktime.model", "").upper()
        make_combined = (qt_make + " " + qt_model).strip()

        if make_combined:
            if "DJI"        in make_combined: return "DJI", "DLOG", qt_model or "DJI"
            if "GOPRO"      in make_combined: return "GOPRO", "PROTUNE", qt_model or "GoPro"
            if "SONY"       in make_combined: return "SONY", "SLOG3", qt_model or "Sony"
            if "PANASONIC"  in make_combined: return "PANASONIC", "VLOG", qt_model or "Panasonic"
            if "NIKON"      in make_combined: return "NIKON", "NLOG", qt_model or "Nikon"
            if "CANON"      in make_combined: return "CANON", "CLOG2", qt_model or "Canon"
            if "FUJIFILM"   in make_combined or "FUJI" in make_combined: return "FUJIFILM", "FLOG2", qt_model or "Fujifilm"
            if "BLACKMAGIC" in make_combined: return "BLACKMAGIC", "BMDFILM", qt_model or "Blackmagic Design"
            if "ARRI"       in make_combined: return "ARRI", "LOGC", qt_model or "ARRI"
            if "RED"        in make_combined: return "RED", "LOG3G10", qt_model or "RED"

        # Check all tags comprehensively for camera brand & model keywords
        if "ARRI" in all_tags_str or "ALEXA" in all_tags_str or "AMIRA" in all_tags_str:
            return "ARRI", ("LOGC4" if "35" in all_tags_str or "LOGC4" in all_tags_str else "LOGC"), "ARRI Alexa"
        if "SONY" in all_tags_str or "XAVC" in all_tags_str or "ILCE" in all_tags_str or "ILME" in all_tags_str or "VENICE" in all_tags_str or "BURANO" in all_tags_str or "FX3" in all_tags_str or "FX6" in all_tags_str or "FX9" in all_tags_str:
            s_model = "Sony FX3" if "FX3" in all_tags_str else ("Sony FX6" if "FX6" in all_tags_str else ("Sony FX9" if "FX9" in all_tags_str else "Sony"))
            return "SONY", "SLOG3", s_model
        if "RED" in all_tags_str or "KOMODO" in all_tags_str or "V-RAPTOR" in all_tags_str or "HELIUM" in all_tags_str:
            return "RED", "LOG3G10", "RED Digital Cinema"
        if "CANON" in all_tags_str or "EOS C" in all_tags_str or "C70" in all_tags_str or "C300" in all_tags_str or "C500" in all_tags_str:
            return "CANON", "CLOG2", "Canon Cinema EOS"
        if "PANASONIC" in all_tags_str or "LUMIX" in all_tags_str or "VARICAM" in all_tags_str:
            return "PANASONIC", "VLOG", "Panasonic Lumix"
        if "BLACKMAGIC" in all_tags_str or "URSA" in all_tags_str or "POCKET CINEMA" in all_tags_str or "BMPCC" in all_tags_str:
            return "BLACKMAGIC", "BMDFILM", "Blackmagic Design"
        if "DJI" in all_tags_str or "RONIN 4D" in all_tags_str or "MAVIC" in all_tags_str or "OSMO" in all_tags_str:
            return "DJI", "DLOG", "DJI"

        # Codec-level detection from video stream
        for stream in streams:
            if stream.get("codec_type") == "video":
                codec = stream.get("codec_name", "").lower()
                if codec == "arriraw":  return "ARRI", "LOGC4", "ARRI Alexa"
                if codec == "braw":     return "BLACKMAGIC", "BMDFILM", "Blackmagic Design"

    # ─── Priority 2: Extension / path pattern ────────────────────────────────
    if ".BRAW" in file_path_upper: return "BLACKMAGIC", "BMDFILM", "Blackmagic Design"
    if ".R3D"  in file_path_upper: return "RED", "LOG3G10", "RED Digital Cinema"
    if ".ARI"  in file_path_upper or ".ARX" in file_path_upper: return "ARRI", "LOGC", "ARRI Alexa"
    if ".CRM"  in file_path_upper: return "CANON", "CLOG2", "Canon Cinema EOS"
    if "ARRI"  in file_path_upper or "ALEXA" in file_path_upper: return "ARRI", "LOGC", "ARRI Alexa"

    # Panasonic DCIM path (SD card structure)
    if "DCIM" in file_path_upper and "PANASONIC" in file_path_upper: return "PANASONIC", "VLOG", "Panasonic Lumix"

    # DJI drone filename patterns (DJI_0001.MP4, MAVIC, PHANTOM, MINI, etc.)
    import re
    base_name = os.path.basename(file_path_upper)
    if re.match(r"^DJI_\d+\.(MP4|MOV)$", base_name) or \
       any(k in file_path_upper for k in ["MAVIC", "PHANTOM", "MINI", "FPV", "AIR2", "AVATA"]):
        return "DJI", "DLOG", "DJI Drone"

    # GoPro (GX010001.MP4, GOPR0001.MP4)
    if re.match(r"^(GX|GH|GP|GOPR)\d+\.(MP4|MOV)$", base_name) or "GOPRO" in file_path_upper:
        return "GOPRO", "PROTUNE", "GoPro HERO"

    # Sony robust detection via filename pattern + path keywords
    is_sony_name = re.match(r"^C\d{4,}\.(MP4|MXF)$", base_name) or \
                   re.match(r"^[A-Z]\d{3}C\d{3}_.*\.(MP4|MXF)$", base_name)
    if is_sony_name or any(k in file_path_upper for k in [
        "PRIVATE/M4ROOT/CLIP", "XDROOT/CLIP", "M4ROOT", "XDROOT", "SONY", "FX3", "FX6", "FX9", "FX30", "A7S", "ILME", "ILCE"
    ]):
        s_model = "Sony FX3" if "FX3" in file_path_upper else ("Sony FX6" if "FX6" in file_path_upper else ("Sony FX9" if "FX9" in file_path_upper else "Sony FX3 / Cinema Line"))
        return "SONY", "SLOG3", s_model

    return brand, log_profile, camera_model

def detect_camera_info(file_path, ffprobe_data=None):
    """Detects camera brand and likely log profile based on path and metadata tags (backward compatible)."""
    brand, log_profile, _ = detect_camera_details(file_path, ffprobe_data)
    return brand, log_profile

def get_ffprobe_path():
    try:
        from api.config_manager import get_ffprobe_path as _cfg_get_ffprobe, _is_runnable_binary
        p = _cfg_get_ffprobe()
        if p and _is_runnable_binary(p):
            return p
    except Exception:
        pass

    from pathlib import Path
    import sys, os, shutil

    base_dir = Path(__file__).parent.parent
    exe_suffix = ".exe" if sys.platform.startswith("win") else ""
    exe = f"ffprobe{exe_suffix}"
    # H6: only accept PATH hits that pass arch/OS validation — repo-root
    # bin/ffprobe is Linux ELF and must not be chosen on mac.
    which_p = shutil.which(exe)
    if which_p and os.path.exists(which_p):
        try:
            from api.config_manager import _is_runnable_binary as _chk
            if _chk(which_p):
                return which_p
        except Exception:
            pass
    return "ffprobe"

def extract_metadata(file_path, ingest_type="camera"):
    """Uses ffprobe / vendor SDKs to extract media metadata: duration, framerate, resolution, timecode, camera brand."""
    # Check ARRI RAW / MXF
    from cli.transcoders.arri_wrapper import is_arri_file
    if is_arri_file(file_path):
        try:
            from cli.transcoders.arri_wrapper import get_arri_info
            a_info = get_arri_info(file_path)
            dur_frames = a_info.get("duration_frames", 0)
            fps = a_info.get("framerate", 24)
            dur = dur_frames / max(fps, 1) if dur_frames else 0.0
            start_tc = a_info.get("start_tc", "00:00:00:00")
            end_tc = calculate_end_tc(start_tc, dur, fps)
            return {
                "duration_seconds": dur,
                "duration_frames": dur_frames,
                "resolution": f"{a_info.get('width', 1920)}x{a_info.get('height', 1080)}",
                "fps": fps,
                "fps_str": f"{fps}/1",
                "start_tc": start_tc,
                "end_tc": end_tc,
                "camera_brand": "ARRI",
                "log_profile": "LOGC4"
            }
        except Exception as e:
            print(f"Warning: ARRI metadata fallback: {e}", file=sys.stderr)

    # Check BRAW
    if file_path.lower().endswith(".braw"):
        try:
            from cli.transcoders.braw_wrapper import get_braw_info
            b_info = get_braw_info(file_path)
            fps = b_info.get("framerate", 24)
            start_tc = b_info.get("start_tc", "00:00:00:00")
            dur = b_info.get("duration_seconds", 0.0)
            end_tc = calculate_end_tc(start_tc, dur, fps)
            return {
                "duration_seconds": dur,
                "resolution": f"{b_info.get('width', 1920)}x{b_info.get('height', 1080)}",
                "fps": fps,
                "fps_str": f"{fps}/1",
                "start_tc": start_tc,
                "end_tc": end_tc,
                "camera_brand": "BLACKMAGIC",
                "log_profile": "BMDFILM"
            }
        except Exception as e:
            print(f"Warning: BRAW metadata fallback: {e}", file=sys.stderr)

    # Check RED R3D
    if file_path.lower().endswith(".r3d"):
        try:
            from cli.transcoders.red_wrapper import get_r3d_info
            r_info = get_r3d_info(file_path)
            fps = float(r_info.get("framerate", 24))
            dur = float(r_info.get("duration_seconds", 0.0))
            start_tc = r_info.get("start_tc", "00:00:00:00")
            end_tc = calculate_end_tc(start_tc, dur, fps)
            return {
                "duration_seconds": dur,
                "resolution": f"{r_info.get('width', 1920)}x{r_info.get('height', 1080)}",
                "fps": fps,
                "fps_str": f"{fps}/1",
                "start_tc": start_tc,
                "end_tc": end_tc,
                "camera_brand": "RED",
                "log_profile": "LOG3G10"
            }
        except Exception as e:
            print(f"Warning: RED metadata fallback: {e}", file=sys.stderr)

    cmd = [
        get_ffprobe_path(),
        "-v", "error",
        "-show_format",
        "-show_streams",
        "-of", "json",
        file_path
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=True, **_NO_WINDOW)
        data = json.loads(result.stdout)
    except (subprocess.CalledProcessError, FileNotFoundError, json.JSONDecodeError) as e:
        print(f"Warning: Failed to run ffprobe on {file_path}. Details: {e}", file=sys.stderr)
        return None

    # Find the target stream (video or audio)
    target_stream = None
    codec_type = "video" if ingest_type == "camera" else "audio"
    
    for stream in data.get("streams", []):
        if stream.get("codec_type") == codec_type:
            if codec_type == "video" and not stream.get("width"):
                continue # Skip data-only or weird video streams
            target_stream = stream
            break

    if not target_stream:
        return None

    # Get duration
    duration = float(data.get("format", {}).get("duration", 0))
    if duration == 0:
        duration = float(target_stream.get("duration", 0))

    if ingest_type == "camera":
        # Get resolution and fps for video
        width = target_stream.get("width")
        height = target_stream.get("height")
        resolution = f"{width}x{height}" if width and height else "Unknown"
        r_frame_rate = target_stream.get("r_frame_rate", "24/1")
        fps = parse_fps(r_frame_rate)
    else:
        # Defaults for audio
        resolution = "Audio"
        r_frame_rate = target_stream.get("r_frame_rate", "24/1")
        if r_frame_rate == "0/0" or not r_frame_rate:
            r_frame_rate = "24/1"
        fps = parse_fps(r_frame_rate)

    # Extract timecode
    start_tc = None
    # 1. Check format tags
    format_tags = data.get("format", {}).get("tags", {})
    start_tc = format_tags.get("timecode")
    
    # 2. Check stream tags
    if not start_tc:
        stream_tags = target_stream.get("tags", {})
        start_tc = stream_tags.get("timecode")
        
    # 3. Check other stream tags (e.g. data stream for timecode)
    if not start_tc:
        for stream in data.get("streams", []):
            tags = stream.get("tags", {})
            if "timecode" in tags:
                start_tc = tags["timecode"]
                break

    # Generate pseudo-timecode from file modification time if missing
    if not start_tc:
        try:
            import datetime
            mtime = os.path.getmtime(file_path)
            dt = datetime.datetime.fromtimestamp(mtime)
            # pseudo timecode starts at HH:MM:SS:00 based on the time the clip was shot/saved
            start_tc = dt.strftime("%H:%M:%S:00")
        except Exception:
            start_tc = "00:00:00:00"

    # Detect Camera Info
    camera_brand, log_profile, camera_model = detect_camera_details(file_path, data)

    end_tc = calculate_end_tc(start_tc, duration, fps)

    return {
        "duration_seconds": duration,
        "resolution": resolution,
        "fps": fps,
        "fps_str": r_frame_rate,
        "start_tc": start_tc,
        "end_tc": end_tc,
        "camera_brand": camera_brand,
        "camera_model": camera_model,
        "log_profile": log_profile
    }

def _single_copy_and_verify(src, dest, expected_hash, hash_type="xxhash", progress_callback=None, base_dest=None, filename="", file_idx=0, total_files=0):
    """Helper to copy a single file cleanly with flush/fsync and verify against expected_hash."""
    try:
        if os.path.exists(dest):
            try:
                os.remove(dest)
            except Exception:
                pass
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        total_size = os.path.getsize(src)
        bytes_copied = 0
        with open(src, "rb") as fs, open(dest, "wb") as fd:
            while True:
                buf = fs.read(8 * 1024 * 1024)
                if not buf:
                    break
                fd.write(buf)
                bytes_copied += len(buf)
                if progress_callback and total_size > 0:
                    cb_percent = (bytes_copied / total_size) * 100
                    cancel = progress_callback(base_dest or dest, filename, file_idx, total_files, "copying", cb_percent)
                    if cancel is False:
                        raise IngestCancelledException("Ingest Cancelled")
            try:
                fd.flush()
                os.fsync(fd.fileno())
            except Exception:
                pass
        
        # Verify pass
        if hash_type == "xxhash":
            import xxhash
            h = xxhash.xxh64()
        else:
            import hashlib
            h = hashlib.md5()
            
        bytes_verified = 0
        with open(dest, "rb") as fd:
            while True:
                buf = fd.read(8 * 1024 * 1024)
                if not buf:
                    break
                h.update(buf)
                bytes_verified += len(buf)
                if progress_callback and total_size > 0:
                    cb_percent = (bytes_verified / total_size) * 100
                    cancel = progress_callback(base_dest or dest, filename, file_idx, total_files, "verifying", cb_percent)
                    if cancel is False:
                        raise IngestCancelledException("Ingest Cancelled")
                        
        return h.hexdigest() == expected_hash
    except IngestCancelledException:
        raise
    except Exception as e:
        print(f"Warning: Single copy-verify recovery failed for {dest}: {e}", file=sys.stderr)
        return False

# --- Copy & Verification ---

def copy_file_with_checksum(src_path, dest_paths, dest_dirs, progress_callback=None, filename="", file_idx=0, total_files=0, quick_mode=False, force_overwrite=False):
    """Copies a file from src to multiple dests simultaneously and verifies it using xxHash (or MD5 fallback). If quick_mode is True, skips hashing and verification."""
    try:
        import xxhash
        src_hash_obj = xxhash.xxh64()
        dest_hash_objs = {dp: xxhash.xxh64() for dp in dest_paths}
        hash_name = "xxhash"
    except ImportError:
        import hashlib
        src_hash_obj = hashlib.md5()
        dest_hash_objs = {dp: hashlib.md5() for dp in dest_paths}
        hash_name = "md5"

    for dp in dest_paths:
        try:
            os.makedirs(os.path.dirname(dp), exist_ok=True)
        except Exception as e:
            print(f"Warning: Failed to create directory for {dp}: {e}", file=sys.stderr)

    total_size = os.path.getsize(src_path)
    BUFFER_SIZE = 8 * 1024 * 1024  # 8MB sweet spot for Mac Intel / UNIX syscalls

    # PASS 1: Copy and hash source (reading once, writing to all)
    bytes_copied = 0
    dest_files = []
    active_dests = []
    skipped_dests = []
    
    with open(src_path, "rb") as fsrc:
        for dp, base_dest in zip(dest_paths, dest_dirs):
            try:
                # RESUME LOGIC: Check if file already exists with same size
                if not force_overwrite and os.path.exists(dp) and os.path.getsize(dp) == total_size:
                    skipped_dests.append((dp, base_dest))
                    print(f"Skipping write for {filename} to {dp} (already exists and size matches)", file=sys.stderr)
                    continue
                dest_files.append(open(dp, "wb"))
                active_dests.append((dp, base_dest))
            except Exception as e:
                print(f"Warning: Failed to open {dp} for writing: {e}", file=sys.stderr)

        if not dest_files and not skipped_dests:
            raise ValueError(f"Failed to open any destination files for {filename}")

        try:
            if not dest_files and quick_mode:
                # If all files are skipped and we are in quick mode, we don't need to read the source file at all!
                if progress_callback:
                    for _, base_dest in skipped_dests:
                        cancel = progress_callback(base_dest, filename, file_idx, total_files, "copying", 100.0)
                        if cancel is False:
                            raise IngestCancelledException("Ingest Cancelled")
            else:
                while True:
                    buf = fsrc.read(BUFFER_SIZE)
                    if not buf:
                        break
                    
                    if not quick_mode:
                        src_hash_obj.update(buf)
                
                    # Write to all successfully opened destinations
                    dead_dests = []
                    for i, fdest in enumerate(dest_files):
                        try:
                            fdest.write(buf)
                        except Exception as e:
                            print(f"Warning: Failed writing to {active_dests[i][0]}: {e}", file=sys.stderr)
                            dead_dests.append(i)
                    
                    # Close and remove dead destinations to avoid partial writes
                    if dead_dests:
                        for i in reversed(dead_dests):
                            dest_files[i].close()
                            dest_files.pop(i)
                            active_dests.pop(i)
                        if not dest_files and not skipped_dests:
                            raise ValueError(f"All destinations failed while writing {filename}")

                    bytes_copied += len(buf)
                    if progress_callback and total_size > 0:
                        cb_percent = (bytes_copied / total_size) * 100
                        for _, base_dest in active_dests + skipped_dests:
                            cancel = progress_callback(base_dest, filename, file_idx, total_files, "copying", cb_percent)
                            if cancel is False:
                                raise IngestCancelledException("Ingest Cancelled")
        except IngestCancelledException:
            # Clean up partial files before re-raising
            for fdest in dest_files:
                try:
                    fdest.close()
                except:
                    pass
            for dp, _ in active_dests:
                try:
                    if os.path.exists(dp):
                        os.remove(dp)
                except Exception as e:
                    pass
            raise
        finally:
            for fdest in dest_files:
                try:
                    fdest.flush()
                    os.fsync(fdest.fileno())
                except:
                    pass
                try:
                    fdest.close()
                except:
                    pass

    if quick_mode:
        src_hash = "EMERGENCY_NO_HASH"
        hash_name = "none"
        if progress_callback:
            for _, base_dest in active_dests + skipped_dests:
                progress_callback(base_dest, filename, file_idx, total_files, "verified_log", src_hash)
        return src_hash, hash_name

    src_hash = src_hash_obj.hexdigest()

    # Pass 2: Verify all destinations
    successful_dests = []
    for dp, base_dest in active_dests + skipped_dests:
        bytes_verified = 0
        dest_hash_obj = dest_hash_objs[dp] if dp in dest_hash_objs else None
        if not dest_hash_obj:
            if hash_name == "xxhash":
                import xxhash
                dest_hash_obj = xxhash.xxh64()
            else:
                import hashlib
                dest_hash_obj = hashlib.md5()
            
        verification_failed = False
        try:
            with open(dp, "rb") as fdest:
                while True:
                    buf = fdest.read(BUFFER_SIZE)
                    if not buf:
                        break
                    dest_hash_obj.update(buf)
                    bytes_verified += len(buf)
                    if progress_callback and total_size > 0:
                        cb_percent = (bytes_verified / total_size) * 100
                        cancel = progress_callback(base_dest, filename, file_idx, total_files, "verifying", cb_percent)
                        if cancel is False:
                            raise IngestCancelledException("Ingest Cancelled")
                        
            dest_hash = dest_hash_obj.hexdigest()
            if src_hash != dest_hash:
                print(f"Warning: Checksum mismatch for {filename} on drive {dp}! (Src: {src_hash}, Dest: {dest_hash})", file=sys.stderr)
                verification_failed = True
                
                # Check if this destination was skipped or encountered write buffer delay
                is_skipped = any(dp == s_dp for s_dp, _ in skipped_dests)
                retry_reason = "Existing file mismatch" if is_skipped else "Write buffer mismatch"
                print(f"Notice: Attempting automatic re-copy recovery for {filename} on {dp} ({retry_reason})...", file=sys.stderr)
                
                if _single_copy_and_verify(src_path, dp, src_hash, hash_name, progress_callback, base_dest, filename, file_idx, total_files):
                    print(f"Success: Auto-recovery verified cleanly for {filename} on {dp}!", file=sys.stderr)
                    verification_failed = False
                else:
                    try:
                        if os.path.exists(dp):
                            os.remove(dp)
                    except Exception:
                        pass
        except IngestCancelledException:
            raise
        except Exception as e:
            print(f"Warning: Failed during verification of {dp}: {e}", file=sys.stderr)
            verification_failed = True
            
        if not verification_failed:
            successful_dests.append(dp)
            if progress_callback:
                progress_callback(base_dest, filename, file_idx, total_files, "verified_log", src_hash)

    if not successful_dests:
        raise ValueError(f"Checksum verification failed for all destinations for {filename}")

    return src_hash, hash_name

def mirror_file_with_checksum(primary_src_path, dest_paths, dest_dirs, progress_callback=None, filename="", file_idx=0, total_files=0, expected_hash="", hash_name="xxhash", quick_mode=False, force_overwrite=False):
    """
    Duplicates an already-verified file from Primary Master SSD to Backup Drive(s) with 8MB buffer and fsync.
    Eliminates load on the camera card reader and prevents shared USB controller bus contention.
    """
    total_size = os.path.getsize(primary_src_path)
    BUFFER_SIZE = 8 * 1024 * 1024
    
    for dp in dest_paths:
        try:
            os.makedirs(os.path.dirname(dp), exist_ok=True)
        except Exception:
            pass

    dest_files = []
    active_dests = []
    skipped_dests = []
    
    with open(primary_src_path, "rb") as fsrc:
        for dp, base_dest in zip(dest_paths, dest_dirs):
            try:
                if not force_overwrite and os.path.exists(dp) and os.path.getsize(dp) == total_size:
                    skipped_dests.append((dp, base_dest))
                    continue
                dest_files.append(open(dp, "wb"))
                active_dests.append((dp, base_dest))
            except Exception as e:
                print(f"Warning: Failed opening backup {dp} for writing: {e}", file=sys.stderr)
                
        if not dest_files and not skipped_dests:
            raise ValueError(f"Failed opening any backup destinations for {filename}")
            
        try:
            bytes_copied = 0
            while True:
                buf = fsrc.read(BUFFER_SIZE)
                if not buf:
                    break
                for fdest in dest_files:
                    fdest.write(buf)
                bytes_copied += len(buf)
                if progress_callback and total_size > 0:
                    cb_percent = (bytes_copied / total_size) * 100
                    for _, base_dest in active_dests + skipped_dests:
                        cancel = progress_callback(base_dest, filename, file_idx, total_files, "copying", cb_percent)
                        if cancel is False:
                            raise IngestCancelledException("Ingest Cancelled")
        except IngestCancelledException:
            for fdest in dest_files:
                try: fdest.close()
                except: pass
            for dp, _ in active_dests:
                try:
                    if os.path.exists(dp): os.remove(dp)
                except: pass
            raise
        finally:
            for fdest in dest_files:
                try:
                    fdest.flush()
                    os.fsync(fdest.fileno())
                except: pass
                try: fdest.close()
                except: pass
                    
    # Verification pass on backups
    if quick_mode:
        if progress_callback:
            for _, base_dest in active_dests + skipped_dests:
                progress_callback(base_dest, filename, file_idx, total_files, "verified_log", expected_hash or "EMERGENCY_NO_HASH")
        return expected_hash, hash_name
        
    for dp, base_dest in active_dests + skipped_dests:
        if hash_name == "xxhash":
            import xxhash
            h = xxhash.xxh64()
        else:
            import hashlib
            h = hashlib.md5()
            
        bytes_verified = 0
        with open(dp, "rb") as fdest:
            while True:
                buf = fdest.read(BUFFER_SIZE)
                if not buf:
                    break
                h.update(buf)
                bytes_verified += len(buf)
                if progress_callback and total_size > 0:
                    cb_percent = (bytes_verified / total_size) * 100
                    cancel = progress_callback(base_dest, filename, file_idx, total_files, "verifying", cb_percent)
                    if cancel is False:
                        raise IngestCancelledException("Ingest Cancelled")
        if expected_hash and h.hexdigest() != expected_hash:
            raise ValueError(f"Backup verification mismatch for {filename} on {dp} (Expected: {expected_hash}, Got: {h.hexdigest()})")
        if progress_callback:
            progress_callback(base_dest, filename, file_idx, total_files, "verified_log", h.hexdigest())
            
    return expected_hash, hash_name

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

    from cli.transcoder import get_font_file, escape_ffmpeg_path
    font_path = get_font_file()
    if not font_path:
        font_path = "Arial.ttf" # Fallback hope it's in path
        
    font_path_esc = escape_ffmpeg_path(font_path)
    
    filters = []
    
    if lut_path and os.path.exists(lut_path):
        lut_path_esc = lut_path.replace('\\', '/').replace(':', '\\\\:')
        from cli.utils import is_1d_lut
        lut_filter_name = "lut1d" if is_1d_lut(lut_path) else "lut3d"
        filters.append(f"{lut_filter_name}='{lut_path_esc}'")
        
    # Bottom Bar Background
    filters.append("drawbox=y=ih-80:color=black@0.7:width=iw:height=80:t=fill")
    
    # Text: Clip Name
    filters.append(f"drawtext=fontfile='{font_path_esc}':text='Clip\\: {clip_name}':x=20:y=ih-55:fontsize=24:fontcolor=white")
    
    # Text: Timecode
    filters.append(f"drawtext=fontfile='{font_path_esc}':text='TC\\: {middle_tc}':x=iw/2-80:y=ih-55:fontsize=24:fontcolor=white")
    
    # Text: Scene/Take removed to prevent metadata stamping on proxy/stills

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
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, **_NO_WINDOW)
        return still_path
    except Exception as e:
        print(f"Warning: Failed to grab still from proxy {proxy_path}: {e}", file=sys.stderr)
        return False

def extract_still(video_path, still_path, time_pos=2.0):
    """Extract a single full-resolution still frame from a generic video file.

    Used by the Color engine (refresh_still) for formats that have no dedicated RAW
    transcoder wrapper. Seeks to ``time_pos`` seconds and grabs one frame at native
    resolution; if that seek yields nothing (e.g. time_pos past the end), falls back
    to the first frame. Returns True on success, False otherwise.
    """
    dest_dir = os.path.dirname(still_path)
    if dest_dir:
        os.makedirs(dest_dir, exist_ok=True)
    ffmpeg = get_ffmpeg_path()
    if not ffmpeg:
        return False

    def _grab(seconds):
        cmd = [
            ffmpeg, "-hide_banner", "-loglevel", "error",
            "-ss", f"{max(0.0, float(seconds))}",
            "-i", video_path,
            "-frames:v", "1",
            "-q:v", "2",
            "-y", still_path,
        ]
        try:
            subprocess.run(cmd, check=True, capture_output=True, timeout=120)
        except Exception:
            return False
        return os.path.exists(still_path) and os.path.getsize(still_path) > 0

    if _grab(time_pos):
        return True
    return _grab(0.0)


def extract_quick_thumbnail(video_path, still_path, duration_seconds, camera_brand=None):
    """Uses ffmpeg or custom RAW transcoders to extract a quick thumbnail."""
    os.makedirs(os.path.dirname(still_path), exist_ok=True)
    
    # Calculate middle frame index or time; ensure non-zero seek
    if duration_seconds and duration_seconds > 2.0:
        middle_time = duration_seconds / 2.0
    elif duration_seconds and duration_seconds > 0.0:
        middle_time = duration_seconds * 0.1
    else:
        middle_time = 0.0  # will try fallback seeks
    
    lower_path = video_path.lower()
    
    try:
        from cli.transcoders.arri_wrapper import is_arri_file, get_arri_info, extract_single_frame as extract_arri_frame
        is_arri = is_arri_file(video_path)
    except Exception:
        is_arri = False
        
    try:
        if lower_path.endswith('.r3d'):
            from cli.transcoders.red_wrapper import get_r3d_info, extract_single_frame
            info = get_r3d_info(video_path)
            mid_frame = int(info['frame_count'] / 2)
            extract_single_frame(video_path, still_path, mid_frame)
            if os.path.exists(still_path) and os.path.getsize(still_path) > 0:
                return True
            print(f"[ingest] RED still extraction produced no file: {still_path}")
            return False
            
        elif lower_path.endswith('.braw'):
            from cli.transcoders.braw_wrapper import get_braw_info, extract_single_frame
            info = get_braw_info(video_path)
            mid_frame = int(info['frame_count'] / 2)
            extract_single_frame(video_path, still_path, mid_frame, auto_cst=False)
            if os.path.exists(still_path) and os.path.getsize(still_path) > 0:
                return True
            print(f"[ingest] BRAW still extraction produced no file: {still_path}")
            return False
            
        elif is_arri:
            info = get_arri_info(video_path)
            mid_frame = int(info['duration_frames'] / 2) if 'duration_frames' in info else 0
            extract_arri_frame(video_path, still_path, mid_frame)
            return True
            
        else:
            # Standard video formats using native FFmpeg
            base, _ = os.path.splitext(still_path)
            still_path = f"{base}.jpg"
            
            vf_filter = "scale=640:-1"
            
            # Try multiple seek times as fallback
            seek_times = [middle_time]
            if middle_time != 0.0:
                seek_times.append(0.0)  # try start if middle fails
            seek_times += [1.0, 2.0]   # absolute fallbacks
            
            for seek_t in seek_times:
                cmd = [
                    get_ffmpeg_path(),
                    "-y",
                    "-ss", f"{seek_t:.3f}",
                    "-i", video_path,
                    "-vframes", "1",
                    "-vf", vf_filter,
                    still_path
                ]
                result = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **_NO_WINDOW)
                if result.returncode == 0 and os.path.exists(still_path) and os.path.getsize(still_path) > 0:
                    return True
                # Log ffmpeg error for debugging
                err = result.stderr.decode('utf-8', errors='replace')[-300:] if result.stderr else ""
                print(f"Warning: ffmpeg thumbnail attempt at {seek_t:.1f}s failed for {video_path}: {err}", file=sys.stderr)
            
            print(f"Warning: All thumbnail attempts failed for {video_path}", file=sys.stderr)
            return False
            
    except Exception as e:
        print(f"Warning: Failed to extract thumbnail for {video_path}: {e}", file=sys.stderr)
        return False

def generate_mhl(card_dir, hash_name, clips, card_name=None):
    """
    Generate an ASC-standard MHL (Media Hash List) XML manifest and card_manifest.json
    directly inside the root of the specific card folder.
    """
    import datetime
    import socket
    mhl_date = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ")
    
    xml_lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<hashlist version="1.1">',
        '  <creatorinfo>',
        f'    <hostname>{socket.gethostname()}</hostname>',
        '    <tool>LoaderFlow MHL Generator</tool>',
        '  </creatorinfo>'
    ]
    
    for clip in clips:
        if not os.path.exists(clip['ingested_path']):
            continue
        rel_path = os.path.relpath(clip['ingested_path'], card_dir)
        xml_lines.extend([
            '  <hash>',
            f'    <file>{rel_path}</file>',
            f'    <{hash_name}>{clip["checksum"]}</{hash_name}>',
            f'    <size>{os.path.getsize(clip["ingested_path"])}</size>',
            f'    <lastmodificationdate>{mhl_date}</lastmodificationdate>',
            '  </hash>'
        ])
    
    xml_lines.append('</hashlist>')
    
    prefix = f"{card_name}_" if card_name else ""
    mhl_filename = f"{prefix}LoaderFlow_{mhl_date.replace(':', '')}.mhl"
    mhl_path = os.path.join(card_dir, mhl_filename)
    
    try:
        with open(mhl_path, "w", encoding="utf-8") as f:
            f.write("\n".join(xml_lines))
    except Exception as e:
        print(f"Warning: Failed to write MHL file at {mhl_path}: {e}", file=sys.stderr)

    # Also write a lightweight card_manifest.json inside the card directory
    manifest_path = os.path.join(card_dir, "card_manifest.json")
    try:
        manifest_data = {
            "card": card_name or os.path.basename(card_dir),
            "created_at": mhl_date,
            "hash_algorithm": hash_name,
            "clips": clips
        }
        with open(manifest_path, "w", encoding="utf-8") as mf:
            json.dump(manifest_data, mf, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"Warning: Failed to write card_manifest.json at {manifest_path}: {e}", file=sys.stderr)


def scan_and_ingest(src_dir, dest_dirs, progress_callback=None, stills_dir=None, ingest_type="camera", card_name=None, quick_mode=False, backup_dirs=None, force_overwrite=False, copy_card_structure=False, cancel_callback=None):
    """
    Recursively scans src_dir for video/audio clips, copies them to dest_dirs preserving folder structure relative to src_dir,
    and returns a list of clip metadata dictionaries.
    If quick_mode or copy_card_structure and backup_dir are provided, it performs a 1:1 exact copy of the SD card to backup_dir.
    """
    supported_extensions = (
        ".mov", ".mxf", ".mp4", ".r3d", ".braw", ".avi", ".mkv", ".m4v"
    ) if ingest_type == "camera" else (
        ".wav", ".mp3", ".aif", ".aiff", ".m4a", ".aac", ".flac", ".ogg", ".wma", ".mov", ".mp4", ".mxf"
    )
    ingested_clips = []

    # Safe default hash_name to prevent UnboundLocalError
    hash_name = "xxhash"
    try:
        import xxhash
    except ImportError:
        hash_name = "md5"

    if not os.path.exists(src_dir):
        raise FileNotFoundError(f"Source path '{src_dir}' does not exist.")
        
    is_single_file = os.path.isfile(src_dir)
    # Check if user selected an .RDC folder directly
    is_rdc_direct = src_dir.lower().endswith('.rdc') if not is_single_file else False
    original_src_dir = src_dir

    for dest_dir in dest_dirs:
        os.makedirs(dest_dir, exist_ok=True)

    # Walk directory to find video files
    all_files = []
    video_files_set = set()
    
    if is_single_file:
        all_files.append(original_src_dir)
        # When user explicitly selects a single file, always include it
        video_files_set.add(original_src_dir)
        src_dir = os.path.dirname(original_src_dir) # Adjust src_dir for relative path calculations below
    else:
        for root, dirs, files in os.walk(src_dir):
            if copy_card_structure and backup_dirs:
                if is_rdc_direct:
                    rel_root = os.path.join(os.path.basename(original_src_dir), os.path.relpath(root, original_src_dir))
                else:
                    rel_root = os.path.relpath(root, original_src_dir)
                for b_dir in backup_dirs:
                    os.makedirs(os.path.join(b_dir, rel_root), exist_ok=True)
            for file in files:
                if file.startswith('.'):
                    continue
                full_path = os.path.join(root, file)
                all_files.append(full_path)
                if file.lower().endswith(supported_extensions):
                    video_files_set.add(full_path)

    if not all_files:
        return []

    # Sort files alphabetically to ensure chronological camera sequence (C0001, C0002...)
    all_files.sort()
    
    # Extract just video files for common_dir adjustment (only applies to dest_dirs)
    video_files = [f for f in all_files if f in video_files_set]

    # Auto-adjust src_dir to the deepest common directory containing the video files for dest_dirs.
    common_dir = os.path.commonpath([os.path.dirname(f) for f in video_files]) if video_files else None
    if common_dir and os.path.exists(common_dir) and not is_rdc_direct:
        if not any('.rdc' in f.lower() for f in video_files):
            src_dir = common_dir

    print(f"Found {len(all_files)} total files ({len(video_files)} video files) to ingest. Base source directory: {src_dir}")
    
    # Ingest each file
    # Check Hardware Bus Topology & Contention
    try:
        from cli.hardware_guard import analyze_ingest_topology
        topology = analyze_ingest_topology(original_src_dir, list(dest_dirs) + list(backup_dirs or []))
        is_cascading = (topology.get("strategy") == "CASCADING_SEQUENTIAL") and bool(backup_dirs) and bool(dest_dirs)
        if is_cascading:
            print(f"[Hardware Guard] {topology.get('recommendation')}", file=sys.stderr)
    except Exception as e:
        is_cascading = False

    for idx, src_file in enumerate(all_files):
        # Check for user-requested cancellation at the start of each file
        if cancel_callback and cancel_callback():
            print("Ingest cancelled by user (cancel_callback).", file=sys.stderr)
            break

        is_video = src_file in video_files_set
        
        primary_dest_files = []
        primary_dest_dirs = []
        backup_dest_files = []
        backup_dest_dirs = []

        if is_video:
            if is_rdc_direct:
                rel_path = os.path.join(os.path.basename(original_src_dir), os.path.relpath(src_file, original_src_dir))
            else:
                rel_path = os.path.relpath(src_file, src_dir)
            primary_dest_files.extend([os.path.join(dest_dir, rel_path) for dest_dir in dest_dirs])
            primary_dest_dirs.extend(dest_dirs)
            
        if copy_card_structure and backup_dirs:
            # Backup keeps the exact relative path from original_src_dir to preserve DCIM/ etc.
            if is_single_file:
                backup_rel = os.path.basename(original_src_dir)
            elif is_rdc_direct:
                backup_rel = os.path.join(os.path.basename(original_src_dir), os.path.relpath(src_file, original_src_dir))
            else:
                backup_rel = os.path.relpath(src_file, original_src_dir)
            for b_dir in backup_dirs:
                backup_dest_files.append(os.path.join(b_dir, backup_rel))
                backup_dest_dirs.append(b_dir)  # Map progress to each backup's own bar
            
        if not primary_dest_files and not backup_dest_files:
            continue

        filename = os.path.basename(src_file)

        # Copy & get checksum (Smart Cascading vs Parallel)
        try:
            if is_cascading and primary_dest_files and backup_dest_files:
                # Phase 1: Card -> Primary Master SSD (Fastest card release)
                if progress_callback:
                    for d in primary_dest_dirs:
                        progress_callback(d, filename, idx + 1, len(all_files), "copying", 0)
                checksum, hash_name = copy_file_with_checksum(
                    src_file, primary_dest_files, primary_dest_dirs, progress_callback, filename, idx + 1, len(all_files),
                    quick_mode=quick_mode, force_overwrite=force_overwrite
                )
                # Phase 2: Primary Master SSD -> Backup Drive(s) (Zero card bus contention)
                if progress_callback:
                    for d in backup_dest_dirs:
                        progress_callback(d, filename, idx + 1, len(all_files), "copying", 0)
                mirror_file_with_checksum(
                    primary_dest_files[0], backup_dest_files, backup_dest_dirs, progress_callback, filename, idx + 1, len(all_files),
                    expected_hash=checksum, hash_name=hash_name, quick_mode=quick_mode, force_overwrite=force_overwrite
                )
                current_dest_files = primary_dest_files + backup_dest_files
            else:
                current_dest_files = primary_dest_files + backup_dest_files
                current_dest_dirs = primary_dest_dirs + backup_dest_dirs
                if progress_callback:
                    for d in current_dest_dirs:
                        progress_callback(d, filename, idx + 1, len(all_files), "copying", 0)
                checksum, hash_name = copy_file_with_checksum(
                    src_file, current_dest_files, current_dest_dirs, progress_callback, filename, idx + 1, len(all_files),
                    quick_mode=quick_mode, force_overwrite=force_overwrite
                )
        except IngestCancelledException:
            print(f"Ingest cancelled by user during {filename}", file=sys.stderr)
            break

        if not is_video:
            continue

        if progress_callback:
            for d in dest_dirs:
                progress_callback(d, filename, idx + 1, len(all_files), "analyzing", 100.0)

        # Extract metadata (only need to extract from the first destination)
        dest_video_path = current_dest_files[0]
        meta = extract_metadata(dest_video_path, ingest_type)
        if not meta or meta.get("duration_seconds", 0) == 0.0:
            if not meta:
                meta = {
                    "duration_seconds": 0.0,
                    "resolution": "Unknown",
                    "fps": 24.0,
                    "fps_str": "24/1",
                    "start_tc": "00:00:00:00",
                    "end_tc": "00:00:00:00"
                }
                
            # Fallbacks for RAW formats if ffprobe fails or is missing
            if ingest_type == "camera":
                lower_name = filename.lower()
                if lower_name.endswith('.r3d'):
                    try:
                        from cli.transcoders.red_wrapper import get_r3d_info
                        r_info = get_r3d_info(dest_video_path)
                        meta["resolution"] = f"{r_info['width']}x{r_info['height']}"
                        meta["fps"] = float(r_info['framerate'])
                        if r_info.get('frame_count', 0) > 0 and meta["fps"] > 0:
                            meta["duration_seconds"] = r_info['frame_count'] / meta["fps"]
                            meta["end_tc"] = calculate_end_tc(meta["start_tc"], meta["duration_seconds"], meta["fps"])
                    except:
                        pass
                else:
                    try:
                        from cli.transcoders.arri_wrapper import is_arri_file, get_arri_info
                        if is_arri_file(dest_video_path):
                            a_info = get_arri_info(dest_video_path)
                            meta["resolution"] = f"{a_info['width']}x{a_info['height']}"
                            meta["fps"] = float(a_info['framerate'])
                            meta["start_tc"] = a_info['start_tc']
                            if a_info['duration_frames'] > 0 and meta["fps"] > 0:
                                meta["duration_seconds"] = a_info['duration_frames'] / meta["fps"]
                                meta["end_tc"] = calculate_end_tc(meta["start_tc"], meta["duration_seconds"], meta["fps"])
                    except Exception as e:
                        print(f"ARRI Metadata extraction failed: {e}", file=sys.stderr)
                
                # Ensure camera_brand and log_profile are set even if ffprobe failed
                if "camera_brand" not in meta or not meta["camera_brand"] or meta["camera_brand"] == "UNKNOWN":
                    brand, profile, model = detect_camera_details(dest_video_path)
                    meta["camera_brand"] = brand
                    meta["log_profile"] = profile
                    if model:
                        meta["camera_model"] = model                
                if lower_name.endswith('.braw'):
                    try:
                        from cli.transcoders.braw_wrapper import get_braw_info
                        b_info = get_braw_info(dest_video_path)
                        meta["resolution"] = f"{b_info['width']}x{b_info['height']}"
                        meta["fps"] = float(b_info['framerate'])
                        meta["start_tc"] = b_info['start_tc']
                        if b_info['frame_count'] > 0 and meta["fps"] > 0:
                            meta["duration_seconds"] = b_info['frame_count'] / meta["fps"]
                            meta["end_tc"] = calculate_end_tc(meta["start_tc"], meta["duration_seconds"], meta["fps"])
                    except Exception as e:
                        print(f"BRAW Metadata extraction failed: {e}", file=sys.stderr)
        # Extract quick preview thumbnail: prefer dest file, fallback to source if not yet available
        still_path = ""
        if ingest_type == "camera":
            base_name, _ = os.path.splitext(filename)
            if stills_dir:
                actual_stills_dir = stills_dir
            else:
                p = dest_dirs[0]
                for marker in ("ingested_raw", "ingested_audio"):
                    if marker in p:
                        p = p.split(marker)[0].rstrip("/\\")
                        break
                actual_stills_dir = os.path.join(p, "stills")
            if card_name and not (card_name in actual_stills_dir.replace("\\", "/").split("/")):
                actual_stills_dir = os.path.join(actual_stills_dir, card_name)
            # ── _INBOX: Scene belum dikonfirmasi saat ingest → parkir di _inbox ──
            # _inbox adalah sinyal visual bahwa metadata clip belum lengkap.
            # Folder ini akan dihapus otomatis saat semua clip sudah punya scene
            # dan transcode/preview_still sudah dijalankan.
            actual_stills_dir = os.path.join(actual_stills_dir, "_inbox")
            os.makedirs(actual_stills_dir, exist_ok=True)
            still_path = os.path.join(actual_stills_dir, f"{base_name}_RawThumb.jpg")
            # Prefer source file for thumbnail in quick_mode (faster, avoids waiting for copy to finish)
            thumb_src = src_file if quick_mode else dest_video_path
            if not os.path.exists(thumb_src):
                thumb_src = dest_video_path
            if not os.path.exists(thumb_src):
                thumb_src = src_file
            extract_quick_thumbnail(thumb_src, still_path, meta["duration_seconds"], meta.get("camera_brand"))
            if os.path.exists(still_path) and os.path.exists(dest_video_path):
                from cli.utils import set_finder_file_icon
                set_finder_file_icon(dest_video_path, still_path)

        # Create clip data
        clip_data = {
            "id": str(uuid.uuid4()),
            "name": filename,
            "original_path": src_file,
            "ingested_path": dest_video_path, # Frontend relies on primary ingested path
            "proxy_path": "",
            "still_path": still_path if os.path.exists(still_path) else "",
            # ingest_still_path is the permanent original RAW thumbnail — NEVER overwritten by transcode
            "ingest_still_path": still_path if os.path.exists(still_path) else "",
            "checksum": checksum,
            "duration_seconds": meta["duration_seconds"],
            "resolution": meta["resolution"],
            "fps": meta["fps"],
            "fps_str": meta["fps_str"],
            "start_tc": meta["start_tc"],
            "end_tc": meta["end_tc"],
            "camera_brand": meta.get("camera_brand", ""),
            "camera_model": meta.get("camera_model", ""),
            "log_profile": meta.get("log_profile", ""),
            "card": card_name if card_name else "",
            "scene": "",
            "shot": "",
            "take": "",
            "rating": "",
            "notes": ""
        }
        ingested_clips.append(clip_data)

    if not quick_mode and ingested_clips:
        # Generate Card-Specific MHL report and card_manifest.json directly inside each card directory
        for dest_dir in dest_dirs:
            local_clips = []
            for clip in ingested_clips:
                local_clip = clip.copy()
                local_clip['ingested_path'] = os.path.join(dest_dir, clip['name'])
                local_clips.append(local_clip)
            effective_card = card_name or os.path.basename(dest_dir)
            generate_mhl(dest_dir, hash_name, local_clips, card_name=effective_card)

    return ingested_clips
