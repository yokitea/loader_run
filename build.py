import os
import sys
import subprocess
import urllib.request
import zipfile
import shutil

def download_ffmpeg():
    is_mac = sys.platform.startswith("darwin")
    if is_mac:
        import platform
        import gzip
        arch = platform.machine().lower()
        if 'arm' in arch or 'aarch64' in arch:
            url = "https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1/ffmpeg-darwin-arm64.gz"
        else:
            url = "https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1/ffmpeg-darwin-x64.gz"
    else:
        url = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"
        
    zip_path = "ffmpeg.gz" if is_mac else "ffmpeg.zip"
    extract_path = "ffmpeg_temp"
    final_path = "ffmpeg"
    
    ffmpeg_exe = "ffmpeg" if is_mac else "ffmpeg.exe"
    if os.path.exists(final_path) and os.path.exists(os.path.join(final_path, "bin", ffmpeg_exe)):
        print("FFmpeg already downloaded.")
        return
        
    print("Downloading FFmpeg... (This might take a few minutes depending on your internet connection)")
    # For mac we might need a custom user agent to avoid 403
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    
    import ssl
    try:
        context = ssl.create_default_context()
        with urllib.request.urlopen(req, timeout=60, context=context) as response, open(zip_path, 'wb') as out_file:
            shutil.copyfileobj(response, out_file)
    except Exception as e:
        if "CERTIFICATE_VERIFY_FAILED" in str(e):
            print("SSL verification failed. Retrying with unverified SSL context...")
            context = ssl._create_unverified_context()
            with urllib.request.urlopen(req, timeout=60, context=context) as response, open(zip_path, 'wb') as out_file:
                shutil.copyfileobj(response, out_file)
        else:
            raise
    
    print("Extracting FFmpeg...")
    if is_mac:
        os.makedirs(os.path.join(final_path, "bin"), exist_ok=True)
        dest_ffmpeg = os.path.join(final_path, "bin", "ffmpeg")
        with gzip.open(zip_path, 'rb') as f_in, open(dest_ffmpeg, 'wb') as f_out:
            shutil.copyfileobj(f_in, f_out)
        # Make it executable
        os.chmod(dest_ffmpeg, 0o755)
        # Cleanup
        os.remove(zip_path)
    else:
        with zipfile.ZipFile(zip_path, 'r') as zip_ref:
            zip_ref.extractall(extract_path)
            
        print("Organizing FFmpeg...")
        if os.path.exists(final_path):
            shutil.rmtree(final_path)
            
        extracted_folder = os.path.join(extract_path, os.listdir(extract_path)[0])
        shutil.move(extracted_folder, final_path)
        
        # Cleanup
        os.remove(zip_path)
        shutil.rmtree(extract_path)
        
    print("FFmpeg ready.")

def main():
    root_dir = os.path.dirname(os.path.abspath(__file__))
    
    print("=== LoaderFlow Build Script ===")
    print("1. Downloading FFmpeg...")
    download_ffmpeg()
    
    print("\n2. Building Frontend (Vite)...")
    if shutil.which("npm"):
        subprocess.run("npm install && npm run build", cwd=os.path.join(root_dir, "frontend"), shell=True, check=True)
    else:
        if os.path.exists(os.path.join(root_dir, "frontend", "dist")):
            print("Warning: 'npm' not found. Using existing 'frontend/dist' build.")
        else:
            raise RuntimeError("Error: 'npm' not found and 'frontend/dist' does not exist. Cannot build frontend.")
    
    print("\n3. Installing Dependencies & PyInstaller...")
    subprocess.run([sys.executable, "-m", "pip", "install", "-r", "requirements.txt"], cwd=root_dir, check=True)
    subprocess.run([sys.executable, "-m", "pip", "install", "pyinstaller"], check=True)
    
    print("\n4. Packaging with PyInstaller...")
    # Create the pyinstaller command
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--onedir" if sys.platform.startswith("darwin") else "--onefile",
        "--windowed" if sys.platform.startswith("darwin") else "--console",
        "--name", "LoaderFlow", "--icon", "Icon/loaderflow_final.icns" if sys.platform.startswith("darwin") else "ICON_LOADERFLOW_FINAL.png",
        "--add-data", f"frontend/dist{os.pathsep}frontend/dist",
        "--add-data", f"resolve{os.pathsep}resolve",
        "--add-data", f"cli{os.pathsep}cli",
        "--add-data", f"api{os.pathsep}api",
        "--add-data", f"ffmpeg{os.pathsep}ffmpeg",
        "--hidden-import", "resolve.resolve_import",
        "--hidden-import", "resolve.resolve_transcode",
        "--hidden-import", "api.main",
        "--hidden-import", "uvicorn.logging",
        "--hidden-import", "uvicorn.loops",
        "--hidden-import", "uvicorn.loops.auto",
        "--hidden-import", "uvicorn.protocols",
        "--hidden-import", "uvicorn.protocols.http",
        "--hidden-import", "uvicorn.protocols.http.auto",
        "--hidden-import", "uvicorn.protocols.websockets",
        "--hidden-import", "uvicorn.protocols.websockets.auto",
        "--hidden-import", "uvicorn.lifespan",
        "--hidden-import", "uvicorn.lifespan.on",
        "--hidden-import", "uvicorn.lifespan.off",
        "--hidden-import", "multipart",
        "--hidden-import", "pydantic",
        "--hidden-import", "fastapi",
        "--hidden-import", "starlette",
        "--hidden-import", "xhtml2pdf",
        "start_app.py"
    ]
    subprocess.run(cmd, check=True)
    
    # Custom macOS Info.plist injection for the native "About" menu
    if sys.platform.startswith("darwin"):
        plist_path = os.path.join(root_dir, "dist", "LoaderFlow.app", "Contents", "Info.plist")
        if os.path.exists(plist_path):
            import plistlib
            with open(plist_path, "rb") as fp:
                pl = plistlib.load(fp)
            pl["CFBundleShortVersionString"] = "Release BETA 1"
            pl["CFBundleVersion"] = "1.0.0"
            pl["NSHumanReadableCopyright"] = "Copyright © 2026 LoaderFlow. All rights reserved."
            with open(plist_path, "wb") as fp:
                plistlib.dump(pl, fp)
    
    print("\n5. Packaging Wiping Utility & Fix Scripts...")
    scripts_to_copy = [
        "LoaderFlow_Wipe_Traces.command", 
        "LoaderFlow_Fix_Mac_Block.command",
        "LoaderFlow_User_Guide.md"
    ]
    for script in scripts_to_copy:
        if os.path.exists(script):
            dist_script = os.path.join("dist", script)
            shutil.copy2(script, dist_script)
            print(f"Copied {script} to dist folder.")
    
    print("\n=== Build Complete! ===")
    print("Check the 'dist' folder for LoaderFlow.exe (or .app)")

if __name__ == "__main__":
    main()
