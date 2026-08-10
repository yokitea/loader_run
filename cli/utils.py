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
    except (FileNotFoundError, OSError):
        pass

    # Look for WinGet Gyan.FFmpeg or other winget ffmpeg packages
    winget_packages_dir = r"C:\Users\anjay\AppData\Local\Microsoft\WinGet\Packages"
    if os.path.exists(winget_packages_dir):
        for root, dirs, files in os.walk(winget_packages_dir):
            if "ffmpeg.exe" in files:
                bin_dir = root
                os.environ["PATH"] = bin_dir + os.pathsep + os.environ["PATH"]
                break

def generate_proxy_filename(clip, rename=False, suffix="_Proxy", template="{prefix}_{basename}_SC{scene}_SH{shot}"):
    """Generates the proxy filename based on metadata if rename is True.
    
    Supported tags:
      {basename} - original filename without extension
      {card}     - card name (e.g. TSTH_DRONE)
      {scene}    - scene number
      {shot}     - shot number
      {take}     - take number
      {camera}   - camera name
      {title}    - project title (must be injected into clip dict as _project_title)
      {episode}  - episode number, for series (must be injected as _episode)
      {prefix}   - project prefix/code (must be injected as _project_prefix)
    """
    import re
    
    base_name, _ = os.path.splitext(clip.get("name", ""))
    if not rename:
        return f"{base_name}{suffix}"
    
    if not template:
        template = "{prefix}_{basename}_SC{scene}_SH{shot}"
        
    result = template
    # Replace core clip tags
    result = result.replace("{basename}", base_name)
    result = result.replace("{scene}", str(clip.get("scene") or ""))
    result = result.replace("{shot}", str(clip.get("shot") or ""))
    result = result.replace("{take}", str(clip.get("take") or ""))
    result = result.replace("{card}", str(clip.get("card") or ""))
    result = result.replace("{camera}", str(clip.get("camera") or ""))
    # Replace project-level tags (injected by backend before calling this func)
    result = result.replace("{title}", str(clip.get("_project_title") or ""))
    result = result.replace("{episode}", str(clip.get("_episode") or ""))
    result = result.replace("{prefix}", str(clip.get("_project_prefix") or ""))
    
    # Cleanup empty scene/shot/take labels that leave dangling text
    if not clip.get("scene"): result = re.sub(r'SC(?=_|$)', '', result)
    if not clip.get("shot"):  result = re.sub(r'SH(?=_|$)', '', result)
    if not clip.get("take"):  result = re.sub(r'TK(?=_|$)', '', result)
    # Cleanup empty episode label
    if not clip.get("_episode"): result = re.sub(r'E(?=_|$)', '', result)
    
    # General cleanup for multiple or dangling underscores
    result = re.sub(r'_+', '_', result)
    result = result.strip('_')
    
    if not result:
        return f"{base_name}{suffix}"
    
    return f"{result}{suffix}"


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
