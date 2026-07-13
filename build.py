import os
import sys
import subprocess
import urllib.request
import zipfile
import shutil

def download_ffmpeg():
    is_mac = sys.platform.startswith("darwin")
    if is_mac:
        url = "https://evermeet.cx/ffmpeg/getrelease/zip"
    else:
        url = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"
        
    zip_path = "ffmpeg.zip"
    extract_path = "ffmpeg_temp"
    final_path = "ffmpeg"
    
    ffmpeg_exe = "ffmpeg" if is_mac else "ffmpeg.exe"
    if os.path.exists(final_path) and os.path.exists(os.path.join(final_path, "bin", ffmpeg_exe)):
        print("FFmpeg already downloaded.")
        return
        
    print("Downloading FFmpeg... (This might take a few minutes depending on your internet connection)")
    # For mac we might need a custom user agent to avoid 403
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    with urllib.request.urlopen(req) as response, open(zip_path, 'wb') as out_file:
        shutil.copyfileobj(response, out_file)
    
    print("Extracting FFmpeg...")
    with zipfile.ZipFile(zip_path, 'r') as zip_ref:
        zip_ref.extractall(extract_path)
        
    print("Organizing FFmpeg...")
    if os.path.exists(final_path):
        shutil.rmtree(final_path)
        
    if is_mac:
        os.makedirs(os.path.join(final_path, "bin"), exist_ok=True)
        # evermeet zip has `ffmpeg` right in the root
        shutil.move(os.path.join(extract_path, "ffmpeg"), os.path.join(final_path, "bin", "ffmpeg"))
        # Make it executable
        os.chmod(os.path.join(final_path, "bin", "ffmpeg"), 0o755)
    else:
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
    subprocess.run("npm install && npm run build", cwd=os.path.join(root_dir, "frontend"), shell=True, check=True)
    
    print("\n3. Installing Dependencies & PyInstaller...")
    subprocess.run([sys.executable, "-m", "pip", "install", "-r", "requirements.txt"], cwd=root_dir, check=True)
    subprocess.run([sys.executable, "-m", "pip", "install", "pyinstaller"], check=True)
    
    print("\n4. Packaging with PyInstaller...")
    # Create the pyinstaller command
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--onefile",
        "--console",
        "--name", "LoaderFlow",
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
        "start_app.py"
    ]
    subprocess.run(cmd, check=True)
    print("\n=== Build Complete! ===")
    print("Check the 'dist' folder for LoaderFlow.exe")

if __name__ == "__main__":
    main()
