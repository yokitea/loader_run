import os
import subprocess
import json
import uuid

import sys
import shutil

# Typical default paths for art-cmd
if sys.platform.startswith("win"):
    ART_CMD_PATHS = [
        r"C:\Program Files\ARRI\ARRI Reference Tool\art-cmd.exe",
        os.path.join(os.path.dirname(__file__), "..", "..", "ARRI", "art-cmd_windows", "bin", "art-cmd.exe")
    ]
else:
    ART_CMD_PATHS = [
        os.path.join(os.path.dirname(__file__), "..", "..", "ARRI", "art-cmd_1.0.0_macos_universal", "bin", "art-cmd"),
        "/Applications/ARRI Reference Tool.app/Contents/MacOS/art-cmd",
        "/Applications/ARRI/ARRI Reference Tool/ARRI Reference Tool.app/Contents/MacOS/art-cmd",
        "/Applications/ARRI/ARRI Reference Tool/art-cmd"
    ]

def get_art_cmd_path():
    try:
        from api.config_manager import get_engine_path
        path = get_engine_path("arri")
        if path:
            return path
    except ImportError:
        pass
    
    for p in ART_CMD_PATHS:
        if os.path.exists(p):
            return p
    # Try looking in PATH
    return shutil.which("art-cmd")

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
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=3)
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
    
    res = subprocess.run(cmd, capture_output=True, text=True)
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
    Extracts a single frame from ARRI RAW and saves it as a JPG.
    """
    art_cmd = get_art_cmd_path()
    if not art_cmd:
        return False
        
    out_dir = f"/tmp/arri_still_{uuid.uuid4().hex}"
    os.makedirs(out_dir, exist_ok=True)
    out_exr = os.path.join(out_dir, "frame.exr")
    
    cmd = [
        art_cmd, "process",
        "--input", file_path,
        "--output", out_exr,
        "--start", str(int(frame_number)),
        "--duration", "1"
    ]
    
    try:
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            print(f"art-cmd failed to extract still: {res.stderr}")
            return False
            
        if not os.path.exists(out_exr):
            return False
            
        # Convert EXR to JPG using ffmpeg
        from api.config_manager import get_engine_path
        ffmpeg_path = get_engine_path("ffmpeg") or "ffmpeg"
        
        ffmpeg_cmd = [
            ffmpeg_path, "-y",
            "-i", out_exr,
            "-update", "1",
            output_jpg
        ]
        res_ff = subprocess.run(ffmpeg_cmd, capture_output=True, text=True)
        if res_ff.returncode == 0 and os.path.exists(output_jpg):
            return True
            
    except Exception as e:
        print(f"Error extracting ARRI still: {e}")
    finally:
        if os.path.exists(out_dir):
            shutil.rmtree(out_dir)
        
    return False

def transcode_arri(input_path, output_proxy_path, quality="proxy", auto_cst=False, lut_path=None, progress_callback=None):
    """
    Uses ARRI art-cmd to decode ARRIRAW to ProRes 422 LT.
    art-cmd will automatically apply the embedded look (LogC3/4 to Rec709) and desqueeze/deflip.
    Returns the path to the intermediate proxy file.
    """
    art_cmd = get_art_cmd_path()
    if not art_cmd:
        raise FileNotFoundError("ARRI art-cmd not found. Please ensure ARRI Reference Tool is installed.")

    # art-cmd output argument is a basepath. For MXF it creates a folder with that basepath and puts the file inside.
    output_dir = os.path.dirname(output_proxy_path)
    os.makedirs(output_dir, exist_ok=True)
    base_name = f"arri_tmp_{uuid.uuid4().hex}"
    intermediate_base = os.path.join(output_dir, base_name)
    
    # The actual file generated will be inside the intermediate_base directory, using the original filename
    orig_name = os.path.splitext(os.path.basename(input_path))[0]
    intermediate_file = os.path.join(intermediate_base, orig_name + ".mxf")

    # Default proxy settings
    codec = "prores422lt"
    if quality == "high":
        codec = "prores422hq"

    cmd = [
        art_cmd, "process",
        "--input", input_path,
        "--output", intermediate_base,
        "--video-codec", codec,
        "--letterbox-size", "1920x1080",
        "--desqueeze",
        "--deflip"
    ]
    
    # Check if a custom ARRI look file (.aml, .alf4, .alf4c) was provided directly
    if lut_path and str(lut_path).lower().endswith(('.aml', '.alf4', '.alf4c')) and os.path.exists(lut_path):
        cmd.extend(["--arri-look-file", str(lut_path)])
    elif not lut_path or auto_cst:
        # Default or Auto-CST: Apply camera's embedded look (Rec709 / Look LUT)
        cmd.append("--embedded-look")

    print(f"[ARRI Wrapper] Running art-cmd: {' '.join(cmd)}")
    
    process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    
    # Simple progress update based on checking if process is still running
    # art-cmd stderr output can be parsed for progress, but it's simpler for now to just wait
    # since art-cmd is reasonably fast on M-series macs.
    import time
    while True:
        ret = process.poll()
        if ret is not None:
            break
        if progress_callback:
            # We don't have accurate percentage without complex stderr parsing of art-cmd
            # So we just ping the callback to keep the UI from timing out, maybe fake 10%
            # Or we can just let it be, but art-cmd might take a minute.
            pass
        time.sleep(1.0)
        
    stdout, stderr = process.communicate()

    if process.returncode != 0:
        raise RuntimeError(f"art-cmd failed with code {process.returncode}:\n{stderr}")

    if not os.path.exists(intermediate_file):
        raise FileNotFoundError(f"art-cmd succeeded but output file not found at {intermediate_file}")

    # Move the file out of the folder and delete the folder to make cleanup easier
    final_intermediate = intermediate_base + "_final.mxf"
    import shutil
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
        "--duration", "1",
        "--letterbox-size", "1024x576"
    ]
    
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    
    # Locate the generated MXF file
    orig_name = os.path.splitext(os.path.basename(input_path))[0]
    generated_mxf = os.path.join(temp_mxf, orig_name + ".mxf")
    
    if not os.path.exists(generated_mxf):
        raise FileNotFoundError("Failed to generate temporary MXF for ARRI thumbnail")
        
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
    subprocess.run(ff_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    
    # Cleanup
    shutil.rmtree(temp_mxf_dir)

