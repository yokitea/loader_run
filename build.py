import os
import sys
import subprocess
import urllib.request
import zipfile
import shutil

if sys.platform.startswith("win"):
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if hasattr(sys.stderr, "reconfigure"):
        try:
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

def download_ffmpeg():
    is_mac = sys.platform.startswith("darwin")
    is_linux = sys.platform.startswith("linux")
    if is_mac:
        import platform
        import gzip
        arch = platform.machine().lower()
        if 'arm' in arch or 'aarch64' in arch:
            url = "https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1/ffmpeg-darwin-arm64.gz"
        else:
            url = "https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1/ffmpeg-darwin-x64.gz"
    elif is_linux:
        import platform
        import gzip
        arch = platform.machine().lower()
        if 'arm' in arch or 'aarch64' in arch:
            url = "https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1/ffmpeg-linux-arm64.gz"
        else:
            url = "https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1/ffmpeg-linux-x64.gz"
    else:
        url = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"
        
    zip_path = "ffmpeg.gz" if (is_mac or is_linux) else "ffmpeg.zip"
    extract_path = "ffmpeg_temp"
    final_path = "ffmpeg"
    
    ffmpeg_exe = "ffmpeg" if (is_mac or is_linux) else "ffmpeg.exe"
    
    # Check if existing ffmpeg directory contains a valid binary for current OS
    # H6: validate BOTH ffmpeg and ffprobe (arch + runnable), not just ffmpeg.
    if os.path.exists(final_path):
        target_binary = os.path.join(final_path, "bin", ffmpeg_exe)
        ffprobe_exe = "ffprobe" if (is_mac or is_linux) else "ffprobe.exe"
        target_ffprobe = os.path.join(final_path, "bin", ffprobe_exe)
        is_valid = False
        if os.path.exists(target_binary):
            try:
                subprocess.run([target_binary, "-version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
                is_valid = True
            except Exception:
                is_valid = False
        if is_valid and (is_mac or is_linux):
            # H6: evermeet (old) shipped x86_64-only ffprobe on mac — re-download if arch wrong
            try:
                subprocess.run([target_ffprobe, "-version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            except Exception:
                is_valid = False

        if is_valid:
            print(f"FFmpeg binary for {sys.platform} is already valid.")
            return
        else:
            print(f"Existing FFmpeg is invalid for {sys.platform} (cross-platform build artifact detected). Cleaning and redownloading...")
            shutil.rmtree(final_path, ignore_errors=True)
        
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
    if is_mac or is_linux:
        os.makedirs(os.path.join(final_path, "bin"), exist_ok=True)
        dest_ffmpeg = os.path.join(final_path, "bin", "ffmpeg")
        with gzip.open(zip_path, 'rb') as f_in, open(dest_ffmpeg, 'wb') as f_out:
            shutil.copyfileobj(f_in, f_out)
        # Make it executable
        os.chmod(dest_ffmpeg, 0o755)
        # Cleanup
        os.remove(zip_path)
        
        # Download ffprobe for Mac/Linux
        # H6: evermeet.cx only ships x86_64 macOS builds — use eugeneware
        # arch-aware assets (same source as ffmpeg) so arm64 hosts get arm64.
        print(f"Downloading FFprobe for {'Mac' if is_mac else 'Linux'}...")
        if is_mac:
            import platform
            arch = platform.machine().lower()
            if 'arm' in arch or 'aarch64' in arch:
                ffprobe_url = "https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1/ffprobe-darwin-arm64.gz"
            else:
                ffprobe_url = "https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1/ffprobe-darwin-x64.gz"
            ffprobe_zip = "ffprobe.gz"
        else:
            import platform
            arch = platform.machine().lower()
            if 'arm' in arch or 'aarch64' in arch:
                ffprobe_url = "https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1/ffprobe-linux-arm64.gz"
            else:
                ffprobe_url = "https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1/ffprobe-linux-x64.gz"
            ffprobe_zip = "ffprobe.gz"

        req_ff = urllib.request.Request(ffprobe_url, headers={'User-Agent': 'Mozilla/5.0'})
        try:
            with urllib.request.urlopen(req_ff, timeout=60, context=context) as response, open(ffprobe_zip, 'wb') as out_file:
                shutil.copyfileobj(response, out_file)

            dest_ffprobe = os.path.join(final_path, "bin", "ffprobe")
            with gzip.open(ffprobe_zip, 'rb') as f_in, open(dest_ffprobe, 'wb') as f_out:
                shutil.copyfileobj(f_in, f_out)

            os.chmod(dest_ffprobe, 0o755)
            os.remove(ffprobe_zip)
            # H6: post-download sanity — fail loudly if wrong-arch / non-runnable
            try:
                subprocess.run([dest_ffprobe, "-version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            except Exception as ve:
                print(f"Warning: downloaded ffprobe not runnable on this host: {ve}")
        except Exception as e:
            print(f"Warning: Failed to download/extract ffprobe: {e}")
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

def build_appimage():
    if not sys.platform.startswith("linux"):
        return
    print("\n--- Building AppImage ---")
    tool_url = "https://github.com/AppImage/AppImageKit/releases/download/continuous/appimagetool-x86_64.AppImage"
    tool_path = "/tmp/appimagetool.AppImage"
    
    if not os.path.exists(tool_path):
        print("Downloading appimagetool...")
        try:
            import urllib.request
            req = urllib.request.Request(tool_url, headers={'User-Agent': 'Mozilla/5.0'})
            import ssl
            context = ssl._create_unverified_context()
            with urllib.request.urlopen(req, timeout=60, context=context) as response, open(tool_path, 'wb') as out_file:
                shutil.copyfileobj(response, out_file)
            os.chmod(tool_path, 0o755)
        except Exception as e:
            print(f"Failed to download appimagetool: {e}")
            return
            
    appdir = "/tmp/LoaderFlow.AppDir"
    if os.path.exists(appdir):
        shutil.rmtree(appdir)
        
    os.makedirs(f"{appdir}/usr/bin", exist_ok=True)
    
    if not os.path.exists("dist/LoaderFlow"):
        print("Error: PyInstaller output 'dist/LoaderFlow' not found.")
        return
        
    shutil.copy("dist/LoaderFlow", f"{appdir}/usr/bin/LoaderFlow")
    
    apprun_content = """#!/bin/bash
HERE="$(dirname "$(readlink -f "${0}")")"
export PATH="${HERE}/usr/bin:${PATH}"
exec "${HERE}/usr/bin/LoaderFlow" "$@"
"""
    with open(f"{appdir}/AppRun", "w") as f:
        f.write(apprun_content)
    os.chmod(f"{appdir}/AppRun", 0o755)
    
    desktop_content = """[Desktop Entry]
Name=LoaderFlow
Exec=LoaderFlow
Icon=loaderflow
Type=Application
Categories=Utility;
"""
    with open(f"{appdir}/LoaderFlow.desktop", "w") as f:
        f.write(desktop_content)
        
    if os.path.exists("Icon/loaderflow_256.png"):
        shutil.copy("Icon/loaderflow_256.png", f"{appdir}/loaderflow.png")
    elif os.path.exists("Icon/ICON_LOADERFLOW_FINAL.png"):
        shutil.copy("Icon/ICON_LOADERFLOW_FINAL.png", f"{appdir}/loaderflow.png")
    
    print("Running appimagetool...")
    env = os.environ.copy()
    env["ARCH"] = "x86_64"
    env["APPIMAGE_EXTRACT_AND_RUN"] = "1"
    try:
        subprocess.run([tool_path, appdir, "/tmp/LoaderFlow-Linux-x86_64.AppImage"], env=env, check=True)
        shutil.copy("/tmp/LoaderFlow-Linux-x86_64.AppImage", "dist/LoaderFlow-Linux-x86_64.AppImage")
        print("AppImage created successfully in dist/")
        shutil.rmtree(appdir)
        os.remove("dist/LoaderFlow")
        os.remove("/tmp/LoaderFlow-Linux-x86_64.AppImage")
    except Exception as e:
        print(f"Failed to build AppImage: {e}")

def main():
    root_dir = os.path.dirname(os.path.abspath(__file__))
    
    print("=== LoaderFlow Build Script ===")
    
    print("0. Preparing RED SDK Redistributables...")
    red_os = "mac" if sys.platform.startswith("darwin") else "linux" if sys.platform.startswith("linux") else "win"
    red_src = os.path.join(root_dir, "RED", "R3DSDK", "R3DSDKv9_2_1", "Redistributable", red_os)
    red_dest = os.path.join(root_dir, "cli", "transcoders", "red")
    
    if os.path.exists(red_src):
        os.makedirs(red_dest, exist_ok=True)
        # Clean out cross-platform leftovers (e.g. .dll when on Mac, or .dylib when on Windows)
        for existing in os.listdir(red_dest):
            if existing.endswith((".dylib", ".so", ".dll")):
                try:
                    os.remove(os.path.join(red_dest, existing))
                except Exception:
                    pass
        for f in os.listdir(red_src):
            if not f.startswith("._") and (f.endswith(".dylib") or f.endswith(".so") or f.endswith(".dll")):
                shutil.copy2(os.path.join(red_src, f), os.path.join(red_dest, f))
        print(f"Copied {red_os} RED SDK redistributables.")
    else:
        print(f"Warning: RED SDK redistributables for {red_os} not found.")

    print("\n1. Downloading FFmpeg...")
    download_ffmpeg()
    
    print("\n2. Building Frontend (Vite)...")
    if "--skip-frontend" in sys.argv:
        print("Skipping frontend build as requested.")
    elif shutil.which("npm"):
        # Deteksi otomatis sistem operasi (Windows vs Linux/Mac)
        import platform
        try:
            if platform.system() == "Windows":
                # Perintah khusus Windows: Tanpa bypass symlink (karena Windows pakai NTFS bawaan) & pakai format path Windows
                subprocess.run("npm install && npm run build", cwd=os.path.join(root_dir, "frontend"), shell=True, check=True)
            else:
                # Perintah khusus Linux (Docker Rocky yang kemarin kita akali)
                subprocess.run("PUPPETEER_SKIP_DOWNLOAD=1 npm install --no-bin-links && ./node_modules/vite/bin/vite.js build", cwd=os.path.join(root_dir, "frontend"), shell=True, check=True)
        except subprocess.CalledProcessError as e:
            print(f"Warning: Frontend build failed ({e}).")
            if os.path.exists(os.path.join(root_dir, "frontend", "dist")):
                print("Using existing 'frontend/dist' build.")
            else:
                raise RuntimeError("Error: Frontend build failed and 'frontend/dist' does not exist.")
    else:
        if os.path.exists(os.path.join(root_dir, "frontend", "dist")):
            print("Warning: 'npm' not found. Using existing 'frontend/dist' build.")
        else:
            raise RuntimeError("Error: 'npm' not found and 'frontend/dist' does not exist. Cannot build frontend.")
    
    print("\n3. Installing Dependencies & PyInstaller...")
    subprocess.run([sys.executable, "-m", "pip", "install", "-r", "requirements.txt"], cwd=root_dir, check=True)
    subprocess.run([sys.executable, "-m", "pip", "install", "pyinstaller"], check=True)
    
    print("\n3.5 Running Comprehensive E2E Full Pipeline Audit Suite...")
    try:
        from test_full_pipeline_audit import (
            test_ingest_pipeline,
            test_websocket_payload,
            test_metadata_and_timecode,
            test_transcode_and_stills,
            test_7_exporters,
            test_frontend_scope_integrity
        )
        test_ingest_pipeline()
        test_websocket_payload()
        test_metadata_and_timecode()
        test_transcode_and_stills()
        test_7_exporters()
        test_frontend_scope_integrity()
        print("\n🎉 ALL 6 E2E AUDIT MODULES PASSED 100%!")
    except Exception as te:
        raise RuntimeError(f"E2E Full Pipeline Audit failed: {te}. Aborting build.")
    
    print("\n4. Packaging with PyInstaller...")
    
    entitlements_path = os.path.abspath("entitlements.plist")
    if sys.platform.startswith("darwin"):
        entitlements_content = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>com.apple.security.cs.allow-jit</key>
    <true/>
    <key>com.apple.security.cs.allow-unsigned-executable-memory</key>
    <true/>
    <key>com.apple.security.cs.disable-library-validation</key>
    <true/>
    <key>com.apple.security.cs.disable-executable-page-protection</key>
    <true/>
    <key>com.apple.security.files.user-selected.read-write</key>
    <true/>
    <key>com.apple.security.files.downloads.read-write</key>
    <true/>
    <key>com.apple.security.device.usb</key>
    <true/>
    <key>com.apple.security.device.camera</key>
    <true/>
    <key>com.apple.security.device.microphone</key>
    <true/>
    <key>com.apple.security.device.audio-input</key>
    <true/>
    <key>com.apple.security.automation.apple-events</key>
    <true/>
</dict>
</plist>"""
        with open(entitlements_path, "w") as f:
            f.write(entitlements_content)

    # Detect Edition: Studio vs Field / Pro
    # One product: LoaderFlow Studio. The old Pro/field build is retired, so the
    # edition is not a choice any more (see start_app.py::detect_edition_at_launch).
    is_studio = True
    app_name = "LoaderFlow Studio" if is_studio else "LoaderFlow"
    bundle_name = "LoaderFlow Studio.app" if is_studio else "LoaderFlow.app"
    bundle_id = "com.cbus.loaderflow.studio" if is_studio else "com.cbus.loaderflow.v11"
    version_title = "LoaderFlow Studio" if is_studio else "LoaderFlow Pro"
    version_short = "1.1.0-Studio-RC1" if is_studio else "1.1.0-RC1"
    version_full = "1.1.0 (Flagship Studio Edition RC1)" if is_studio else "1.1.0 (Hardware-Aware RC1)"

    # Ensure Windows DeckLink engine binary is built for Studio
    if is_studio and sys.platform == "win32":
        decklink_exe = os.path.join("native", "decklink", "decklink_output_engine.exe")
        compile_bat = os.path.join("native", "decklink", "compile_win.bat")
        if not os.path.exists(decklink_exe) and os.path.exists(compile_bat):
            print("\n--- Compiling Windows DeckLink Native Engine ---")
            try:
                subprocess.run(["cmd.exe", "/c", "compile_win.bat"], cwd=os.path.join("native", "decklink"), check=True)
            except Exception as e:
                print(f"Warning: Failed to compile Windows DeckLink engine: {e}")

    # Create the pyinstaller command
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--distpath", "/tmp/loaderflow_dist" if sys.platform.startswith("darwin") else "dist",
        "--workpath", "/tmp/loaderflow_work" if sys.platform.startswith("darwin") else "build",
        "--onedir" if sys.platform.startswith("darwin") else "--onefile",
        "--windowed",
        "--name", app_name, "--icon", ("Icon/loaderflow_studio.icns" if is_studio else "Icon/loaderflow_pro.icns") if sys.platform.startswith("darwin") else "Icon/loaderflow_final_orange.ico",
        "--add-data", f"frontend/dist{os.pathsep}frontend/dist",
        "--add-data", f"resolve{os.pathsep}resolve",
        "--add-data", f"cli{os.pathsep}cli",
        "--add-data", f"api{os.pathsep}api",
        "--add-data", f"ffmpeg{os.pathsep}ffmpeg",
        # Bundle edition-specific splash screen
        "--add-data", (f"Splash_Screen_Studio.png{os.pathsep}." if is_studio else f"Splash_Screen_Pro.jpg{os.pathsep}."),
        "--add-data", f"LICENSES.txt{os.pathsep}.",
        "--add-data", f"presets/LoaderFlow_LUTs{os.pathsep}presets/LoaderFlow_LUTs",
    ]
    if is_studio:
        if sys.platform.startswith("darwin"):
            mac_engine = os.path.join("native", "decklink", "decklink_output_engine")
            if os.path.exists(mac_engine):
                # Strictly bundle ONLY the macOS Mach-O binary; NEVER bundle Windows DLLs/exes or Linux sources!
                cmd.extend(["--add-binary", f"{mac_engine}{os.pathsep}native/decklink"])
                cmd.extend(["--add-data", f"{mac_engine}{os.pathsep}native/decklink"])
        elif sys.platform == "win32":
            win_native = os.path.join("native", "decklink")
            if os.path.exists(win_native):
                for win_f in os.listdir(win_native):
                    if win_f.endswith((".dll", ".exe")):
                        full_p = os.path.join(win_native, win_f)
                        cmd.extend(["--add-binary", f"{full_p}{os.pathsep}native/decklink"])
        else:
            linux_engine = os.path.join("native", "decklink", "decklink_output_engine")
            if os.path.exists(linux_engine):
                cmd.extend(["--add-binary", f"{linux_engine}{os.pathsep}native/decklink"])
                cmd.extend(["--add-data", f"{linux_engine}{os.pathsep}native/decklink"])
    cmd.extend([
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
        "--hidden-import", "fpdf",
        "--hidden-import", "api.sync_engine",
        "--hidden-import", "numpy",
        "--hidden-import", "numpy.core",
        "--hidden-import", "numpy.fft",
        "--hidden-import", "rsa",
        "--hidden-import", "rsa.key",
        "--hidden-import", "rsa.pkcs1",
        "--hidden-import", "rsa.common",
    ])
    
    if sys.platform.startswith("darwin"):
        cmd.extend(["--codesign-identity", "-", "--osx-entitlements-file", entitlements_path])
        
    if sys.platform.startswith("linux"):
        cmd.extend([
            "--hidden-import", "gi",
            "--hidden-import", "gi.repository.Gtk",
            "--hidden-import", "gi.repository.Gdk",
            "--hidden-import", "gi.repository.Gio",
            "--hidden-import", "gi.repository.GLib",
            "--hidden-import", "gi.repository.WebKit2"
        ])
        
    cmd.append("start_app.py")
    
    # Pre-build cleanup: remove old app bundle to avoid ExFAT ._* ghost file issues
    if sys.platform.startswith("darwin"):
        for old_path in ["dist/LoaderFlow.app", "dist/LoaderFlow"]:
            full_path = os.path.join(root_dir, old_path)
            if os.path.exists(full_path):
                subprocess.run(["dot_clean", full_path], capture_output=True)
                shutil.rmtree(full_path, ignore_errors=True)

    # Temporarily hide Homebrew OpenSSL to force PyInstaller to use the macOS 10.9 compatible Python framework versions
    if sys.platform.startswith("darwin"):
        pass
        # hide_cmds = [
        #     "mv /usr/local/lib/libcrypto.3.dylib /usr/local/lib/libcrypto.3.dylib.bak 2>/dev/null || true",
        #     "mv /usr/local/lib/libssl.3.dylib /usr/local/lib/libssl.3.dylib.bak 2>/dev/null || true",
        #     "mv /usr/local/Cellar/openssl@3 /usr/local/Cellar/openssl@3.bak 2>/dev/null || true",
        #     "mv /opt/homebrew/opt/openssl@3 /opt/homebrew/opt/openssl@3.bak 2>/dev/null || true",
        #     "mv /opt/homebrew/Cellar/openssl@3 /opt/homebrew/Cellar/openssl@3.bak 2>/dev/null || true"
        # ]
        # for hc in hide_cmds:
        #     subprocess.run(hc, shell=True)

    try:
        subprocess.run(cmd, check=True)
    finally:
        # Restore Homebrew OpenSSL
        if sys.platform.startswith("darwin"):
            restore_cmds = [
                "mv /usr/local/lib/libcrypto.3.dylib.bak /usr/local/lib/libcrypto.3.dylib 2>/dev/null || true",
                "mv /usr/local/lib/libssl.3.dylib.bak /usr/local/lib/libssl.3.dylib 2>/dev/null || true",
                "mv /usr/local/Cellar/openssl@3.bak /usr/local/Cellar/openssl@3 2>/dev/null || true",
                "mv /opt/homebrew/opt/openssl@3.bak /opt/homebrew/opt/openssl@3 2>/dev/null || true",
                "mv /opt/homebrew/Cellar/openssl@3.bak /opt/homebrew/Cellar/openssl@3 2>/dev/null || true"
            ]
            for rc in restore_cmds:
                subprocess.run(rc, shell=True)

    
    # Custom macOS Info.plist injection for the native "About" menu
    if sys.platform.startswith("darwin"):
        dist_path_base = "/tmp/loaderflow_dist" if sys.platform.startswith("darwin") else "dist"
        app_bundle_path = os.path.join(dist_path_base, bundle_name)
        
        plist_path = os.path.join(app_bundle_path, "Contents", "Info.plist")
        if not os.path.exists(plist_path):
            plist_path = os.path.join(root_dir, "dist", bundle_name, "Contents", "Info.plist")
            
        if os.path.exists(plist_path):
            import plistlib
            with open(plist_path, "rb") as fp:
                pl = plistlib.load(fp)
            pl["CFBundleName"] = version_title
            pl["CFBundleDisplayName"] = version_title
            pl["CFBundleIdentifier"] = bundle_id
            pl["CFBundleShortVersionString"] = version_full
            pl["CFBundleVersion"] = version_short
            pl["NSHumanReadableCopyright"] = "Copyright © 2026 yokitea — CBUS Multimedia. Designed for DITs & Data Wranglers."
            pl["CFBundleGetInfoString"] = f"{version_title} Flagship Production Edition" if is_studio else f"{version_title} Hardware-Aware Edition"
            # macOS Privacy Prompts for File Access, Camera, Microphone & Device Ingest
            pl["NSDocumentsFolderUsageDescription"] = "LoaderFlow needs access to your Documents folder to load LUTs and project files."
            pl["NSDesktopFolderUsageDescription"] = "LoaderFlow needs access to your Desktop to save files and logs."
            pl["NSDownloadsFolderUsageDescription"] = "LoaderFlow needs access to your Downloads folder."
            pl["NSRemovableVolumesUsageDescription"] = "LoaderFlow needs access to external drives and camera cards for ingest and backup."
            pl["NSNetworkVolumesUsageDescription"] = "LoaderFlow needs access to network drives for ingest and backup."
            pl["NSCameraUsageDescription"] = "LoaderFlow needs camera and video capture device access for the Live Camera Feed, Live Grade Inspector (QuickCDL), and DeckLink SDI/HDMI ingest."
            pl["NSMicrophoneUsageDescription"] = "LoaderFlow needs microphone and audio input access for multi-channel audio monitoring, sync, and playback."
            pl["NSAppleEventsUsageDescription"] = "LoaderFlow requires Apple Events permissions to automate NLE workflows and DaVinci Resolve conforming."
            pl["NSSystemAdministrationUsageDescription"] = "LoaderFlow requires administrative privileges to optimize high-speed disk I/O and verify checksum integrity."
            with open(plist_path, "wb") as fp:
                plistlib.dump(pl, fp)
        
        # Inject RED SDK redistributable dylibs (exclude macOS ._* metadata files)
        red_src = os.path.join(root_dir, "RED", "R3DSDK", "R3DSDKv9_2_1", "Redistributable", "mac")
        red_dest = os.path.join(app_bundle_path, "Contents", "Resources", "cli", "transcoders", "red")
        if os.path.exists(red_src) and os.path.exists(red_dest):
            print("Injecting RED SDK dylibs into app bundle...")
            for f in os.listdir(red_src):
                if f.endswith(".dylib") and not f.startswith("._"):
                    src_file = os.path.join(red_src, f)
                    dst_file = os.path.join(red_dest, f)
                    try:
                        if os.path.exists(dst_file):
                            os.remove(dst_file)
                        shutil.copyfile(src_file, dst_file)
                        os.chmod(dst_file, 0o755)
                    except Exception as e:
                        print(f"Notice: dylib copy {f}: {e}")
            print("RED SDK dylibs injected.")
            
        # Copy LICENSES.txt to App Bundle Resources for offline legal compliance
        lic_src = os.path.join(root_dir, "LICENSES.txt")
        res_dest = os.path.join(app_bundle_path, "Contents", "Resources")
        if os.path.exists(lic_src) and os.path.exists(res_dest):
            try:
                shutil.copyfile(lic_src, os.path.join(res_dest, "LICENSES.txt"))
                print("LICENSES.txt copied to app bundle Resources.")
            except Exception as e:
                print(f"Notice: LICENSES.txt copy: {e}")

        # ── Strict Bundle Sanitization: Remove ALL Windows & Linux files ──────────
        print("\n--- Sanitizing macOS App Bundle (Purging Windows & Linux Artifacts) ---")
        pruned_count = 0
        forbidden_extensions = (
            ".exe", ".dll", ".bat", ".cmd", ".lib", ".obj", ".pdb", ".sys",
            ".msi", ".vbs", ".ps1", ".patch", ".bak", ".o", ".a"
        )
        forbidden_dir_names = {
            "ffmpeg_win", "include_win", "include_linux", "win", "windows", "linux"
        }
        
        # If LoaderFlow Pro (non-Studio), native engine must not be present at all
        if not is_studio:
            for native_cand in [
                os.path.join(app_bundle_path, "Contents", "Resources", "native"),
                os.path.join(app_bundle_path, "Contents", "MacOS", "native"),
            ]:
                if os.path.exists(native_cand):
                    shutil.rmtree(native_cand, ignore_errors=True)
                    print(f"  [Pro Isolation] Pruned native directory: {native_cand}")
                    pruned_count += 1

        for root, dirs, files in os.walk(app_bundle_path, topdown=True):
            # Prune forbidden directories
            for d in list(dirs):
                if d.lower() in forbidden_dir_names:
                    full_d = os.path.join(root, d)
                    shutil.rmtree(full_d, ignore_errors=True)
                    dirs.remove(d)
                    print(f"  Pruned forbidden directory: {os.path.relpath(full_d, app_bundle_path)}")
                    pruned_count += 1
            
            # Prune forbidden files
            for f in files:
                full_f = os.path.join(root, f)
                lower_f = f.lower()
                
                # Check forbidden extensions
                if lower_f.endswith(forbidden_extensions):
                    try:
                        os.remove(full_f)
                        print(f"  Pruned forbidden file ({os.path.splitext(f)[1]}): {os.path.relpath(full_f, app_bundle_path)}")
                        pruned_count += 1
                    except Exception as e:
                        print(f"  Warning removing {full_f}: {e}")
                    continue
                
                # Clean AppleDouble and DS_Store files
                if f.startswith("._") or f == ".DS_Store":
                    try:
                        os.remove(full_f)
                        pruned_count += 1
                    except Exception:
                        pass
                    continue
                
                # In transcoders / native: remove Makefiles and C++ source files from release bundle
                if "/cli/transcoders" in full_f or "/native/decklink" in full_f:
                    if f in ("Makefile", "decklink_output_engine_win.cpp") or lower_f.endswith((".cpp", ".c", ".h", ".hpp")):
                        try:
                            os.remove(full_f)
                            print(f"  Pruned source artifact: {os.path.relpath(full_f, app_bundle_path)}")
                            pruned_count += 1
                        except Exception as e:
                            print(f"  Warning removing {full_f}: {e}")
                        continue
                
                # H7: prune any Linux ELF from the mac app bundle — including
                # extensionless engine binaries under cli/transcoders (red_transcoder,
                # braw_transcoder) that the old .so-only check missed.
                try:
                    with open(full_f, "rb") as fb:
                        magic = fb.read(4)
                    if magic == b"\x7fELF":
                        os.remove(full_f)
                        print(f"  Pruned Linux ELF binary: {os.path.relpath(full_f, app_bundle_path)}")
                        pruned_count += 1
                except Exception:
                    pass
                        
        # Ensure dot_clean removes any exFAT AppleDouble attributes
        subprocess.run(["dot_clean", "-m", app_bundle_path], capture_output=True)
        print(f"Sanitization complete: {pruned_count} foreign/intermediate items pruned.\n")

        print("Resigning app bundle with ad-hoc signature to preserve TCC permissions...")
        subprocess.run(["codesign", "--force", "--deep", "--entitlements", "entitlements.plist", "--sign", "-", app_bundle_path], check=True)
        print("App bundle resigned successfully.")
        
        if os.path.exists("entitlements.plist"):
            os.remove("entitlements.plist")
    
    print("\n5. Packaging Wiping Utility & Fix Scripts...")
    os.makedirs("dist", exist_ok=True)
    scripts_to_copy = [
        "LoaderFlow_Uninstaller.command", 
        "LoaderFlow_Fix_Mac_Block.command",
        "LoaderFlow_User_Guide.md",
        "LICENSES.txt"
    ]
    for script in scripts_to_copy:
        if os.path.exists(script):
            dist_script = os.path.join("dist", script)
            try:
                if os.path.exists(dist_script):
                    os.remove(dist_script)
                shutil.copyfile(script, dist_script)
                if script.endswith(".command"):
                    os.chmod(dist_script, 0o755)
                print(f"Copied {script} to dist folder.")
            except Exception as e:
                print(f"Notice: Copy {script} to dist: {e}")
    
    print("\n=== Build Complete! ===")
    print("Check the 'dist' folder for LoaderFlow.exe (or .app)")

    if sys.platform.startswith("darwin"):
        dist_path_base = "/tmp/loaderflow_dist"
        app_bundle_path = os.path.join(dist_path_base, bundle_name)
        if not os.path.exists(app_bundle_path):
            app_bundle_path = os.path.join(root_dir, "dist", bundle_name)
            
        if os.path.exists(app_bundle_path):
            print(f"\n6. Building macOS DMG Drag-and-Drop Installer for {app_name}...")
            dmg_staging = "/tmp/loaderflow_dmg_staging"
            if os.path.exists(dmg_staging):
                shutil.rmtree(dmg_staging)
            os.makedirs(dmg_staging, exist_ok=True)
            
            # Copy App into staging
            dest_app = os.path.join(dmg_staging, bundle_name)
            subprocess.run(["cp", "-R", app_bundle_path, dest_app], check=True)
            
            # Create /Applications symlink for drag and drop
            apps_symlink = os.path.join(dmg_staging, "Applications")
            if os.path.lexists(apps_symlink):
                os.remove(apps_symlink)
            os.symlink("/Applications", apps_symlink)
            
            # Copy helper scripts
            for script in ["LoaderFlow_Fix_Mac_Block.command", "LoaderFlow_Uninstaller.command", "LoaderFlow_User_Guide.md"]:
                src_s = os.path.join(root_dir, script)
                if os.path.exists(src_s):
                    dst_s = os.path.join(dmg_staging, script)
                    try:
                        shutil.copyfile(src_s, dst_s)
                        if script.endswith(".command"):
                            os.chmod(dst_s, 0o755)
                    except Exception as e:
                        print(f"Notice: Copy helper {script}: {e}")
                    
            dmg_filename = "LoaderFlow_Studio_Installer_macOS.dmg" if is_studio else "LoaderFlow_Installer_macOS.dmg"
            output_dmg = os.path.join(root_dir, "dist", dmg_filename)
            if os.path.exists(output_dmg):
                os.remove(output_dmg)
                
            cmd_dmg = [
                "hdiutil", "create",
                "-volname", f"{app_name} Installer",
                "-srcfolder", dmg_staging,
                "-ov",
                "-format", "UDZO",
                output_dmg
            ]
            try:
                subprocess.run(cmd_dmg, check=True)
                print(f"✅ macOS DMG Installer created: {output_dmg}")
            except Exception as e:
                print(f"Notice: hdiutil DMG creation: {e}")
                
            shutil.rmtree(dmg_staging, ignore_errors=True)

    if not sys.platform.startswith("darwin"):
        print("\n6. Building Windows Installer (Inno Setup)...")
        # Check for ISCC.exe in typical installation paths
        iscc_paths = [
            r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
            r"C:\Program Files\Inno Setup 6\ISCC.exe",
            os.path.expanduser(r"~\AppData\Local\Programs\Inno Setup 6\ISCC.exe")
        ]
        iscc_path = next((p for p in iscc_paths if os.path.exists(p)), None)
        
        if iscc_path:
            iss_file = "LoaderFlow_Studio.iss" if is_studio else "LoaderFlow.iss"
            setup_out = "LoaderFlow_Studio_Setup_Windows.exe" if is_studio else "LoaderFlow_Setup_Windows.exe"
            if os.path.exists(iss_file):
                print(f"Running Inno Setup compiler with {iss_file}...")
                subprocess.run([iscc_path, iss_file], cwd=root_dir, check=True)
                print(f"Check the 'dist' folder for {setup_out}")
            else:
                print(f"Warning: {iss_file} not found.")
        else:
            print("Warning: Inno Setup compiler (ISCC.exe) not found. Skipping installer build.")

    if sys.platform.startswith("linux"):
        build_appimage()

if __name__ == "__main__":
    main()
