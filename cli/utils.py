import os
import sys
import subprocess

def add_ffmpeg_to_path():
    """Adds standard WinGet install locations of FFmpeg or PyInstaller MEIPASS to PATH if not already present."""
    
    # Check MEIPASS first (Portable Mode)
    if getattr(sys, 'frozen', False):
        meipass_ffmpeg = os.path.join(sys._MEIPASS, "ffmpeg", "bin")
        if os.path.exists(meipass_ffmpeg):
            os.environ["PATH"] = meipass_ffmpeg + os.pathsep + os.environ["PATH"]
    else:
        # Development mode: check project directory
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        dev_ffmpeg = os.path.join(base_dir, "ffmpeg", "bin")
        if os.path.exists(dev_ffmpeg):
            os.environ["PATH"] = dev_ffmpeg + os.pathsep + os.environ["PATH"]
            
    # Check if ffmpeg is already callable
    try:
        subprocess.run(["ffmpeg", "-version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # Also check ffprobe
        subprocess.run(["ffprobe", "-version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return
    except FileNotFoundError:
        pass

    # Look for WinGet Gyan.FFmpeg or other winget ffmpeg packages
    winget_packages_dir = r"C:\Users\anjay\AppData\Local\Microsoft\WinGet\Packages"
    if os.path.exists(winget_packages_dir):
        for root, dirs, files in os.walk(winget_packages_dir):
            if "ffmpeg.exe" in files:
                bin_dir = root
                os.environ["PATH"] = bin_dir + os.pathsep + os.environ["PATH"]
                break

def generate_proxy_filename(clip, rename=False, suffix="_Proxy"):
    """Generates the proxy filename based on metadata if rename is True."""
    base_name, _ = os.path.splitext(clip["name"])
    if not rename:
        return f"{base_name}{suffix}"
    
    parts = []
    if clip.get("card"): parts.append(f"Card_{clip['card']}")
    if clip.get("scene"): parts.append(f"Scene_{clip['scene']}")
    if clip.get("shot"): parts.append(f"Shot_{clip['shot']}")
    if clip.get("take"): parts.append(f"Take_{clip['take']}")
    
    if not parts:
        return f"{base_name}{suffix}"
    
    return "_".join(parts)

def clean_ffmpeg_lut(lut_path, dest_dir):
    if not lut_path or not os.path.exists(lut_path):
        return None
    try:
        import uuid
        import tempfile
        clean_path = os.path.join(tempfile.gettempdir(), f"temp_lut_{uuid.uuid4().hex[:8]}.cube")
        with open(lut_path, 'r', encoding='utf-8', errors='ignore') as f_in:
            with open(clean_path, 'w', encoding='utf-8') as f_out:
                for line in f_in:
                    # FFmpeg lut3d chokes on these headers exported by DaVinci Resolve
                    if line.startswith("LUT_3D_INPUT_RANGE") or line.startswith("TITLE") or line.startswith("LUT_1D"):
                        f_out.write(f"# {line}")
                    else:
                        f_out.write(line)
        return clean_path
    except Exception as e:
        print(f"Warning: Failed to clean LUT {lut_path}: {e}")
        return lut_path


def setup_uuid_for_clips(clips):
    import uuid
    for clip in clips:
        if not clip.get('id'):
            clip['id'] = str(uuid.uuid4())
