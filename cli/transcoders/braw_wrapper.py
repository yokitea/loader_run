import os
import sys
import subprocess
from pathlib import Path
def get_ffmpeg_path() -> str:
    """Resolve bundled ffmpeg binary path. Delegates to config_manager for full cross-platform support."""
    try:
        from api.config_manager import get_ffmpeg_path as _get
        return _get()
    except Exception:
        pass
    from pathlib import Path as _Path
    repo_root = _Path(__file__).parent.parent.parent
    for c in [repo_root / "ffmpeg" / "bin" / "ffmpeg", repo_root / "ffmpeg" / "ffmpeg"]:
        if c.exists():
            return str(c)
    return "ffmpeg.exe" if __import__('os').name == 'nt' else "ffmpeg"

def get_braw_transcoder_path():
    try:
        from api.config_manager import get_engine_path
        path = get_engine_path("braw")
        if path:
            return path
    except ImportError:
        pass
        
    base_dir = os.path.dirname(os.path.abspath(__file__))
    transcoder_path = os.path.join(base_dir, "braw", "braw_transcoder")
    
    if os.name == 'nt':
        transcoder_path += ".exe"
        
    if os.path.exists(transcoder_path):
        return transcoder_path
    return None

def is_braw_file(file_path):
    ext = os.path.splitext(file_path)[1].lower()
    return ext == '.braw'

def get_braw_info(braw_path):
    transcoder_path = get_braw_transcoder_path()
    if not transcoder_path:
        raise FileNotFoundError("braw_transcoder executable not found.")
        
    cmd = [transcoder_path, "--info", braw_path]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"braw_transcoder failed: {result.stderr}")
        
    output = result.stdout.strip()
    
    # Due to some objc warnings on macOS, we should grab the last non-empty line
    lines = [line.strip() for line in output.split('\n') if line.strip()]
    if not lines:
        raise RuntimeError("braw_transcoder returned empty output.")
        
    info_line = lines[-1]
    parts = info_line.split(',')
    
    if len(parts) < 5:
        raise ValueError(f"Unexpected braw_transcoder output: {info_line}")
        
    width = int(parts[0])
    height = int(parts[1])
    fps = float(parts[2])
    frame_count = int(parts[3])
    start_tc = parts[4]
    
    return {
        "width": width,
        "height": height,
        "framerate": fps,
        "frame_count": frame_count,
        "start_tc": start_tc
    }

def get_braw_decode_command(input_path, auto_cst=False):
    transcoder_path = get_braw_transcoder_path()
    if not transcoder_path:
        raise FileNotFoundError("braw_transcoder executable not found.")
    
    cmd = [transcoder_path, input_path]
    if auto_cst:
        cmd.insert(1, "--cst")
    return cmd

def transcode_braw(input_path, output_proxy_path, clip_info, auto_cst=False):
    """
    Decodes BRAW using braw_transcoder and pipes raw RGBA frames to FFMPEG.
    """
    braw_cmd = get_braw_decode_command(input_path, auto_cst)
    
    width = clip_info.get('width')
    height = clip_info.get('height')
    framerate = clip_info.get('framerate', 24)
    
    if not width or not height:
        info = get_braw_info(input_path)
        width = info['width']
        height = info['height']
        framerate = info['framerate']
        
    is_mac = sys.platform.startswith("darwin")
    ffmpeg_bin = get_ffmpeg_path()
    if is_mac:
        ffmpeg_cmd = [
            ffmpeg_bin, "-y",
            "-f", "rawvideo",
            "-pixel_format", "rgba",
            "-video_size", f"{width}x{height}",
            "-framerate", str(framerate),
            "-i", "pipe:0",
            "-c:v", "prores_videotoolbox",
            "-allow_sw", "1",
            "-profile:v", "0",
            "-pix_fmt", "p210le",
            "-color_primaries", "bt709",
            "-color_trc", "bt709",
            "-colorspace", "bt709",
            output_proxy_path
        ]
    else:
        ffmpeg_cmd = [
            ffmpeg_bin, "-y",
            "-f", "rawvideo",
            "-pixel_format", "rgba",
            "-video_size", f"{width}x{height}",
            "-framerate", str(framerate),
            "-i", "pipe:0",
            "-c:v", "prores_ks",
            "-profile:v", "0",
            "-pix_fmt", "yuv422p10le",
            "-vendor", "apl0",
            "-color_primaries", "bt709",
            "-color_trc", "bt709",
            "-colorspace", "bt709",
            output_proxy_path
        ]
    
    try:
        braw_proc = subprocess.Popen(braw_cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        ffmpeg_proc = subprocess.Popen(ffmpeg_cmd, stdin=braw_proc.stdout, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        
        # Allow braw_proc to receive a SIGPIPE if ffmpeg exits
        braw_proc.stdout.close()
        
        stdout_data, stderr_data = ffmpeg_proc.communicate()
        braw_proc.wait()
        
        if ffmpeg_proc.returncode != 0:
            raise RuntimeError(f"FFmpeg failed during BRAW transcode: {stderr_data.decode('utf-8', errors='ignore')}")
            
    except Exception as e:
        raise RuntimeError(f"BRAW transcode pipeline failed: {e}")

def extract_single_frame(input_path, output_jpg_path, frame_index, auto_cst=False):
    """
    Extracts a single frame from a BRAW file and saves it as a JPEG using ffmpeg.
    """
    transcoder_path = get_braw_transcoder_path()
    info = get_braw_info(input_path)
    
    width = info['width']
    height = info['height']
    framerate = info['framerate']
    
    braw_cmd = [transcoder_path]
    if auto_cst:
        braw_cmd.append("--cst")
    braw_cmd.extend(["--frame", str(int(frame_index)), input_path])
    
    scale_filter = "scale=w=1920:h=-2:force_original_aspect_ratio=decrease"
    
    ffmpeg_cmd = [
        get_ffmpeg_path(), "-y",
        "-f", "rawvideo",
        "-pixel_format", "rgba",
        "-video_size", f"{width}x{height}",
        "-framerate", str(framerate),
        "-i", "pipe:0",
        "-vframes", "1",
        "-vf", scale_filter,
        "-q:v", "2",
        output_jpg_path
    ]
    
    braw_proc = subprocess.Popen(braw_cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    ffmpeg_proc = subprocess.Popen(
        ffmpeg_cmd,
        stdin=braw_proc.stdout,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE
    )
    
    if braw_proc.stdout:
        braw_proc.stdout.close()
        
    _, stderr_data = ffmpeg_proc.communicate()
    braw_proc.wait()
    
    if ffmpeg_proc.returncode != 0:
        err = stderr_data.decode("utf-8", errors="ignore") if stderr_data else "Unknown FFmpeg error"
        raise RuntimeError(f"FFmpeg single frame extraction failed: {err}")
        
    if braw_proc.returncode != 0 and braw_proc.returncode not in (-13, 141):
        print(f"Warning: BRAW decoder returned {braw_proc.returncode}")
