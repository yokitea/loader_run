#!/usr/bin/env python3
import os
import sys
import shutil
import subprocess
from PIL import Image

def build_appimage_studio():
    root_dir = os.path.dirname(os.path.abspath(__file__))
    dist_dir = os.path.join(root_dir, "dist")
    exe_path = os.path.join(dist_dir, "LoaderFlow Studio")
    
    if not os.path.exists(exe_path):
        print(f"Error: Executable not found at {exe_path}")
        return False

    appdir = "/tmp/LoaderFlow-Studio.AppDir"
    if os.path.exists(appdir):
        shutil.rmtree(appdir)
    os.makedirs(f"{appdir}/usr/bin", exist_ok=True)
    os.makedirs(f"{appdir}/usr/share/applications", exist_ok=True)
    
    print(f"Copying executable {exe_path} to AppDir...")
    shutil.copy2(exe_path, f"{appdir}/usr/bin/LoaderFlow Studio")
    os.chmod(f"{appdir}/usr/bin/LoaderFlow Studio", 0o755)

    # 1. Icons generation (Official high-res LF logo)
    logo_src = os.path.join(root_dir, "Icon", "ICON_LOADERFLOW_CROP.png")
    if not os.path.exists(logo_src):
        logo_src = os.path.join(root_dir, "Icon", "ICON_LOADERFLOW_FINAL.png")
    if not os.path.exists(logo_src):
        logo_src = os.path.join(root_dir, "Icon", "ICON_LOADERFLOW.png")
    if not os.path.exists(logo_src):
        logo_src = os.path.join(root_dir, "frontend", "public", "logo.png")
        
    print(f"Using LF logo source: {logo_src}")
    img = Image.open(logo_src).convert("RGBA")
    
    # Root icon and .DirIcon
    img.save(f"{appdir}/LoaderFlow-Studio.png", format="PNG")
    img.save(f"{appdir}/loaderflow-studio.png", format="PNG")
    img.save(f"{appdir}/loaderflow.png", format="PNG")
    img.save(f"{appdir}/.DirIcon", format="PNG")
    
    # Pixmaps for X11 / GTK / Desktop environment fallback
    os.makedirs(f"{appdir}/usr/share/pixmaps", exist_ok=True)
    img.save(f"{appdir}/usr/share/pixmaps/LoaderFlow-Studio.png", format="PNG")
    img.save(f"{appdir}/usr/share/pixmaps/loaderflow-studio.png", format="PNG")
    img.save(f"{appdir}/usr/share/pixmaps/loaderflow.png", format="PNG")
    
    # Multi-resolution hicolor icons
    sizes = [16, 24, 32, 48, 64, 128, 256, 512, 1024]
    for s in sizes:
        icon_dir = f"{appdir}/usr/share/icons/hicolor/{s}x{s}/apps"
        os.makedirs(icon_dir, exist_ok=True)
        resized = img.resize((s, s), Image.LANCZOS)
        resized.save(f"{icon_dir}/LoaderFlow-Studio.png", format="PNG")
        resized.save(f"{icon_dir}/loaderflow-studio.png", format="PNG")
        resized.save(f"{icon_dir}/loaderflow.png", format="PNG")

    # 2. Desktop file with StartupNotify=true for OS cursor bouncing animation
    desktop_content = """[Desktop Entry]
Name=LoaderFlow Studio
GenericName=DIT & Media Management Studio
Comment=Professional Camera Ingest, Checksum Verification, Proxy Transcoding & Live Color Grading Suite
Exec="LoaderFlow Studio" %F
Icon=LoaderFlow-Studio
Terminal=false
Type=Application
Categories=AudioVideo;Video;AudioVideoEditing;Utility;
StartupNotify=true
StartupWMClass=LoaderFlow Studio
MimeType=application/x-loaderflow;
"""
    with open(f"{appdir}/LoaderFlow-Studio.desktop", "w", encoding="utf-8") as f:
        f.write(desktop_content)
    with open(f"{appdir}/usr/share/applications/LoaderFlow-Studio.desktop", "w", encoding="utf-8") as f:
        f.write(desktop_content)
    os.chmod(f"{appdir}/LoaderFlow-Studio.desktop", 0o755)

    # 3. AppRun script
    apprun_content = """#!/bin/bash
HERE="$(dirname "$(readlink -f "${0}")")"
export PATH="${HERE}/usr/bin:${PATH}"
export LD_LIBRARY_PATH="${HERE}/usr/lib:${HERE}/usr/lib64:${LD_LIBRARY_PATH}"
export LOADERFLOW_EDITION="STUDIO"
export DESKTOPINTEGRATION=1
exec "${HERE}/usr/bin/LoaderFlow Studio" "$@"
"""
    with open(f"{appdir}/AppRun", "w", encoding="utf-8") as f:
        f.write(apprun_content)
    os.chmod(f"{appdir}/AppRun", 0o755)

    # 4. Run appimagetool
    tool_path = "/tmp/appimagetool.AppImage"
    if not os.path.exists(tool_path):
        print(f"Downloading appimagetool to {tool_path}...")
        url = "https://github.com/AppImage/AppImageKit/releases/download/continuous/appimagetool-x86_64.AppImage"
        subprocess.run(["curl", "-L", "-o", tool_path, url], check=True)
        os.chmod(tool_path, 0o755)
        
    output_appimage = os.path.join(dist_dir, "LoaderFlow_Studio-x86_64.AppImage")
    if os.path.exists(output_appimage):
        os.remove(output_appimage)

    env = os.environ.copy()
    env["ARCH"] = "x86_64"
    env["APPIMAGE_EXTRACT_AND_RUN"] = "1"
    
    print(f"Running appimagetool to create {output_appimage}...")
    cmd = [tool_path, appdir, output_appimage]
    res = subprocess.run(cmd, env=env)
    
    if res.returncode == 0 and os.path.exists(output_appimage):
        os.chmod(output_appimage, 0o755)
        sz_mb = os.path.getsize(output_appimage) / (1024 * 1024)
        print(f"\n🎉 SUCCESS! AppImage created at: {output_appimage} ({sz_mb:.1f} MB)")
        shutil.rmtree(appdir, ignore_errors=True)
        return True
    else:
        print("Error: appimagetool failed.")
        return False

if __name__ == "__main__":
    success = build_appimage_studio()
    sys.exit(0 if success else 1)
