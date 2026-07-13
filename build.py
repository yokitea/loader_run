import os
import sys
import subprocess
import urllib.request
import zipfile
import shutil

def download_ffmpeg():
    # URL for a static FFmpeg build for Windows (BtbN)
    url = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"
    zip_path = "ffmpeg.zip"
    extract_path = "ffmpeg_temp"
    final_path = "ffmpeg"
    
    if os.path.exists(final_path) and os.path.exists(os.path.join(final_path, "bin", "ffmpeg.exe")):
        print("FFmpeg already downloaded.")
        return
        
    print("Downloading FFmpeg... (This might take a few minutes depending on your internet connection)")
    urllib.request.urlretrieve(url, zip_path)
    
    print("Extracting FFmpeg...")
    with zipfile.ZipFile(zip_path, 'r') as zip_ref:
        zip_ref.extractall(extract_path)
        
    print("Organizing FFmpeg...")
    # Find the extracted folder (e.g. ffmpeg-master-latest-win64-gpl)
    extracted_folder = os.path.join(extract_path, os.listdir(extract_path)[0])
    
    if os.path.exists(final_path):
        shutil.rmtree(final_path)
        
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
    subprocess.run("npm run build", cwd=os.path.join(root_dir, "frontend"), shell=True)
    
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
