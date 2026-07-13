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

def generate_proxy_filename(clip, rename=False):
    """Generates the proxy filename based on metadata if rename is True."""
    base_name, _ = os.path.splitext(clip["name"])
    if not rename:
        return f"{base_name}_Proxy"
    
    parts = []
    if clip.get("card"): parts.append(f"Card_{clip['card']}")
    if clip.get("scene"): parts.append(f"Scene_{clip['scene']}")
    if clip.get("shot"): parts.append(f"Shot_{clip['shot']}")
    if clip.get("take"): parts.append(f"Take_{clip['take']}")
    
    if not parts:
        return f"{base_name}_Proxy"
    
    return "_".join(parts)
