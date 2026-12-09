import os
import sys
import json
import uuid
import shutil
import zipfile
import subprocess
from typing import Optional, Any, Set
from fastapi import APIRouter, UploadFile, File, HTTPException

router = APIRouter()

# Windows: the sidecar itself is spawned with CREATE_NO_WINDOW, so it owns no
# console to hand down. Any console child (msiexec runs through `shell=True`,
# i.e. cmd.exe) would otherwise be given a brand-new visible console and flash
# a black window over the UI mid-install.
if os.name == "nt":
    _CREATE_NO_WINDOW = 0x08000000

    def _hidden_startupinfo():
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = subprocess.SW_HIDE
        return si

    _NO_WINDOW = {
        "creationflags": _CREATE_NO_WINDOW,
        "startupinfo": _hidden_startupinfo(),
    }
else:
    _NO_WINDOW = {}

def get_base_path():
    if getattr(sys, 'frozen', False):
        return sys._MEIPASS
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def get_bundled_transcoder(name):
    """Return a bundled red/braw transcoder path that is runnable on THIS host, or None.

    H7: the repo historically tracks Linux ELF builds as `red_transcoder`/`braw_transcoder`.
    Callers that blindly shutil.copy2 them onto a mac engine dir deploy a dead binary.
    Filter with _is_runnable_binary (defined below) so only a host-valid artifact is returned.
    """
    base_name = f"{name}_transcoder" + (".exe" if os.name == 'nt' else "")

    # Try standard paths
    paths_to_try = [
        os.path.join(get_base_path(), "cli", "transcoders", name, base_name),
        os.path.join(os.path.dirname(get_base_path()), "Resources", "cli", "transcoders", name, base_name),
        os.path.join(os.path.dirname(get_base_path()), "Frameworks", "cli", "transcoders", name, base_name),
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cli", "transcoders", name, base_name)
    ]
    for p in paths_to_try:
        if os.path.exists(p):
            try:
                if not _is_runnable_binary(p):
                    continue
            except Exception:
                pass
            return p
    return None

def _binary_cpu_archs(path: str) -> Optional[set]:
    """H6: return CPU arch set tagged with format for Mach-O / ELF binaries.

    Returns e.g. {"macho", "x86_64"}, {"fat", "x86_64", "arm64"},
    {"elf", "x86_64"}, {"pe"} — or None if unreadable/unknown magic.
    Format tag is required so darwin rejects ELF and linux rejects Mach-O.
    """
    try:
        with open(path, "rb") as f:
            data = f.read(64)
    except Exception:
        return None
    if len(data) < 20:
        return None

    # Mach-O (single arch)
    magic_be = data[:4]
    # 64-bit LE on-disk magic: cf fa ed fe ; 64-bit BE: fe ed fa cf
    # 32-bit variants also accepted for completeness
    macho_magics = {
        b"\xcf\xfa\xed\xfe": ("<", True),   # MH_MAGIC_64 little-endian
        b"\xfe\xed\xfa\xcf": (">", True),   # MH_MAGIC_64 big-endian
        b"\xce\xfa\xed\xfe": ("<", False),  # MH_MAGIC
        b"\xfe\xed\xfa\xce": (">", False),  # MH_CIGAM
    }
    if magic_be in macho_magics:
        endian, is64 = macho_magics[magic_be]
        import struct
        raw = struct.unpack(endian + "I", data[4:8])[0]
        if raw in (0x01000007, 7):
            return {"macho", "x86_64"}
        if raw in (0x0100000C, 12):
            return {"macho", "arm64"}
        # Unknown macho cputype — accept (don't reject unknown valid binaries)
        return {"macho", "unknown"}

    # Mach-O universal / fat
    if magic_be in (b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca"):
        endian = ">" if magic_be == b"\xca\xfe\xba\xbe" else "<"
        import struct
        nfat = struct.unpack(endian + "I", data[4:8])[0]
        archs = {"fat"}
        # Each fat_arch is 20 bytes starting at offset 8
        # Re-read full headers
        try:
            with open(path, "rb") as f:
                hdr = f.read(8 + nfat * 20)
        except Exception:
            return None
        for i in range(nfat):
            off = 8 + i * 20
            if off + 8 > len(hdr):
                break
            cputype = struct.unpack(endian + "I", hdr[off:off + 4])[0]
            if cputype == 0x01000007:
                archs.add("x86_64")
            elif cputype == 0x0100000C:
                archs.add("arm64")
            elif cputype == 7:
                archs.add("x86")
            elif cputype == 12:
                archs.add("arm")
        if len(archs) == 1:  # only "fat", no arch parsed
            archs.add("unknown")
        return archs

    # ELF
    if data[:4] == b"\x7fELF":
        # e_machine at offset 18, 2 bytes, endian from EI_DATA (offset 5)
        ei_data = data[5]
        endian = "<" if ei_data == 1 else ">"
        import struct
        e_machine = struct.unpack(endian + "H", data[18:20])[0]
        if e_machine == 0x3E:  # EM_X86_64
            return {"elf", "x86_64"}
        if e_machine == 0xB7:  # EM_AARCH64
            return {"elf", "arm64"}
        if e_machine == 0x03:  # EM_386
            return {"elf", "x86"}
        if e_machine == 0x28:  # EM_ARM
            return {"elf", "arm"}
        return {"elf", "unknown"}

    # PE (Windows) — treat as runnable on Windows hosts only (checked by caller platform)
    if data[:2] == b"MZ":
        return {"pe"}

    return None


def _host_arch() -> str:
    import platform
    m = platform.machine().lower()
    if m in ("arm64", "aarch64"):
        return "arm64"
    if m in ("x86_64", "amd64"):
        return "x86_64"
    if m in ("i386", "i686", "x86"):
        return "x86"
    return m


def _is_runnable_binary(path: str) -> bool:
    """Validate that a candidate binary exists, is executable, and matches current OS architecture.

    H6: previously only checked Mach-O/ELF magic bytes — wrong-arch binaries
    (e.g. x86_64-only evermeet ffprobe on arm64, or Linux ELF on mac) passed.
    """
    if not path or not os.path.exists(path) or os.path.isdir(path):
        return False
    if not os.access(path, os.X_OK):
        return False

    host = _host_arch()
    info = _binary_cpu_archs(path)
    if info is None:
        return False

    if sys.platform.startswith("darwin"):
        # Only Mach-O (incl. fat/universal) is runnable on macOS
        if "macho" not in info and "fat" not in info:
            return False  # ELF / PE / unknown magic
        if "unknown" in info and len(info) <= 2:  # {"macho","unknown"} or {"fat","unknown"}
            return True
        return host in info

    if sys.platform.startswith("linux"):
        # Only ELF is runnable on Linux
        if "elf" not in info:
            return False  # Mach-O / PE / etc.
        if "unknown" in info and len(info) <= 2:
            return True
        return host in info

    if sys.platform.startswith("win"):
        return "pe" in info

    return True

def get_ffmpeg_path() -> str:
    """
    Resolve the ffmpeg binary path.
    Priority:
      1. User-configured path via config.json (engines.ffmpeg)
      2. Bundled inside app (frozen or dev repo)
      3. System PATH as last resort
    Works in: dev mode, PyInstaller frozen app (Mac & Windows)
    """
    # 1. User config (engines.ffmpeg key in config.json)
    config = get_config()
    user_path = config.get("engines", {}).get("ffmpeg")
    if user_path and _is_runnable_binary(user_path):
        return user_path

    # 2. Bundled ffmpeg next to app base (works frozen + dev)
    base = get_base_path()  # sys._MEIPASS when frozen, repo root when dev
    exe = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    candidates = [
        os.path.join(base, "ffmpeg", "bin", exe),
        os.path.join(base, "ffmpeg", exe),
        # macOS .app bundle: ../Resources/ffmpeg/bin/ffmpeg
        os.path.join(os.path.dirname(base), "Resources", "ffmpeg", "bin", exe),
        os.path.join(os.path.dirname(base), "Resources", "ffmpeg", exe),
        f"/usr/local/bin/{exe}",
        f"/opt/homebrew/bin/{exe}",
        f"/usr/local/Cellar/ffmpeg/8.1.2_1/bin/{exe}",
        f"/usr/local/Cellar/ffmpeg@7/7.1.5_1/bin/{exe}",
        f"/usr/bin/{exe}",
    ]
    for c in candidates:
        if _is_runnable_binary(c):
            return c

    # 3. System PATH (last resort)
    which_p = shutil.which(exe)
    if which_p and _is_runnable_binary(which_p):
        return which_p
    return exe  # 'ffmpeg' or 'ffmpeg.exe'

def get_ffprobe_path() -> str:
    """
    Resolve the ffprobe binary path.
    Priority:
      1. User-configured path via config.json (engines.ffprobe)
      2. Bundled inside app (frozen or dev repo)
      3. System PATH as last resort
    Works in: dev mode, PyInstaller frozen app (Mac & Windows)
    """
    config = get_config()
    user_path = config.get("engines", {}).get("ffprobe")
    if user_path and _is_runnable_binary(user_path):
        return user_path

    base = get_base_path()
    exe = "ffprobe.exe" if os.name == "nt" else "ffprobe"
    candidates = [
        os.path.join(base, "ffmpeg", "bin", exe),
        os.path.join(base, "ffmpeg", exe),
        os.path.join(os.path.dirname(base), "Resources", "ffmpeg", "bin", exe),
        os.path.join(os.path.dirname(base), "Resources", "ffmpeg", exe),
        f"/usr/local/bin/{exe}",
        f"/opt/homebrew/bin/{exe}",
        f"/usr/local/Cellar/ffmpeg/8.1.2_1/bin/{exe}",
        f"/usr/local/Cellar/ffmpeg@7/7.1.5_1/bin/{exe}",
        f"/usr/bin/{exe}",
    ]
    for c in candidates:
        if _is_runnable_binary(c):
            return c

    which_p = shutil.which(exe)
    if which_p and _is_runnable_binary(which_p):
        return which_p
    return exe

def resolve_project_file_path(path: Optional[str], dest_dir: Optional[str] = None) -> Optional[str]:
    r"""
    Universal Volume-Agnostic & Cross-Drive Media Path Resolver.
    Resolves any media file (master RAW, proxy video, still image, audio)
    even when projects are moved between macOS (/Volumes/...) and Linux/Windows (/run/media/..., D:\...).
    """
    if not path or not isinstance(path, str):
        return None
    clean_p = path.strip()
    if not clean_p:
        return None

    # 1. Direct path check
    if os.path.exists(clean_p):
        return os.path.abspath(clean_p)

    # 2. Re-anchor relative to dest_dir
    if dest_dir:
        dest_clean = os.path.abspath(dest_dir)
        norm_p = clean_p.replace("\\", "/")

        # 2a. Direct relative join
        cand_direct = os.path.join(dest_clean, norm_p.lstrip("/"))
        if os.path.exists(cand_direct):
            return os.path.abspath(cand_direct)

        # 2b. Canonical folder markers
        known_markers = [
            "/proxies/",
            "/stills/",
            "/ingested_raw/",
            "/ingested_audio/",
            "/reports/",
            "/session_looks/",
            "/transcoded/"
        ]
        for marker in known_markers:
            if marker in norm_p:
                rel_part = norm_p.split(marker)[-1]
                folder_name = marker.strip("/")
                cand_marker = os.path.join(dest_clean, folder_name, rel_part.lstrip("/"))
                if os.path.exists(cand_marker):
                    return os.path.abspath(cand_marker)

        # 2c. Subfolder recursive search by filename
        fname = os.path.basename(norm_p)
        for sub in ("proxies", "stills", "ingested_raw", "ingested_audio", "reports"):
            sub_dir = os.path.join(dest_clean, sub)
            if os.path.exists(sub_dir):
                for root, _, files in os.walk(sub_dir):
                    if fname in files:
                        return os.path.abspath(os.path.join(root, fname))

    # 3. Fallback for stills using resolve_still if available
    try:
        if clean_p.lower().endswith(('.jpg', '.jpeg', '.png', '.webp')):
            from cli.exporters import resolve_still
            res = resolve_still(clean_p, project_dir=dest_dir)
            if res and os.path.exists(res):
                return os.path.abspath(res)
    except Exception:
        pass

    return None

def get_app_dir():
    if sys.platform.startswith("win"):
        base = os.environ.get("APPDATA", os.path.expanduser("~"))
        d = os.path.join(base, "LoaderFlow")
    elif sys.platform.startswith("darwin"):
        d = os.path.join(os.path.expanduser("~"), "Library", "Application Support", "LoaderFlow")
    else:
        d = os.path.join(os.path.expanduser("~"), ".loaderflow")
    os.makedirs(d, exist_ok=True)
    return d

def get_config_path():
    return os.path.join(get_app_dir(), "config.json")

def get_config():
    p = get_config_path()
    if os.path.exists(p):
        try:
            with open(p, "r") as f:
                return json.load(f)
        except Exception:
            pass
    return {"engines": {}}

def save_config(config):
    p = get_config_path()
    with open(p, "w") as f:
        json.dump(config, f, indent=4)

def get_engine_path(engine_name):
    def _ok(p: Optional[str]) -> bool:
        # H7: engine path must exist AND be runnable on this host (format+arch),
        # not merely present — otherwise list_engines reports installed for ELF-on-mac etc.
        if not p or not os.path.exists(p):
            return False
        try:
            return _is_runnable_binary(p)
        except Exception:
            return True  # fall back to exists-only if checker unavailable

    # 1. Config Check (from UI Upload)
    config = get_config()
    if config.get("engines", {}).get(engine_name):
        p = config["engines"][engine_name]
        if _ok(p):
            return p

    # 2. System/User Folder Check
    app_dir = get_app_dir()

    if sys.platform.startswith("darwin"):
        mac_system_dir = "/Library/Application Support/LoaderFlow/SDKs"
        mac_user_dir = os.path.join(app_dir, "engines")

        if engine_name == "arri":
            paths = [
                "/Applications/ARRI Reference Tool.app/Contents/MacOS/art-cmd",
                "/Applications/ARRI/ARRI Reference Tool/ARRI Reference Tool.app/Contents/MacOS/art-cmd",
                "/Applications/ARRI/ARRI Reference Tool/art-cmd",
                "/Applications/art-cmd",
                "/usr/local/bin/art-cmd",
                "/opt/homebrew/bin/art-cmd",
                os.path.expanduser("~/Applications/ARRI Reference Tool.app/Contents/MacOS/art-cmd"),
                os.path.join(mac_system_dir, "arri", "art-cmd"),
                os.path.join(mac_user_dir, "arri", "art-cmd"),
                os.path.join(mac_user_dir, "arri", "bin", "art-cmd"),
                os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "ARRI", "art-cmd_1.0.0_macos_universal", "bin", "art-cmd")),
                os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "ARRI", "art-cmd_1.0.0_macos_universal", "bin", "art-cmd"))
            ]
        elif engine_name == "red":
            paths = [
                os.path.join(mac_system_dir, "red", "red_transcoder"),
                os.path.join(mac_user_dir, "red", "red_transcoder"),
                os.path.join(mac_user_dir, "red", "bin", "red_transcoder")
            ]
        elif engine_name == "braw":
            paths = [
                os.path.join(mac_system_dir, "braw", "braw_transcoder"),
                os.path.join(mac_user_dir, "braw", "braw_transcoder"),
                os.path.join(mac_user_dir, "braw", "bin", "braw_transcoder")
            ]
        else:
            paths = []

        for p in paths:
            if _ok(p):
                return p
    elif sys.platform.startswith("win"):
        # Windows fallback
        user_dir = os.path.join(app_dir, "engines", engine_name)
        target = "art-cmd.exe" if engine_name == "arri" else f"{engine_name}_transcoder.exe"
        candidates = [
            os.path.join(user_dir, target),
            os.path.join(user_dir, "bin", target),
        ]
        for candidate in candidates:
            if _ok(candidate):
                return candidate
    else:
        # Linux paths
        user_dir = os.path.join(app_dir, "engines", engine_name)
        target = "art-cmd" if engine_name == "arri" else f"{engine_name}_transcoder"
        linux_paths = [
            os.path.join(user_dir, target),
            os.path.join(user_dir, "bin", target),
            f"/usr/bin/{target}",
            f"/usr/local/bin/{target}",
            os.path.expanduser(f"~/.local/bin/{target}"),
            f"/opt/arri/{target}",
            f"/opt/ARRI/{target}",
            f"/opt/arri/bin/{target}",
            f"/opt/ARRI/bin/{target}",
            os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "ARRI", "art-cmd_linux", "bin", target)),
            os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "ARRI", "art-cmd_linux", "bin", target)),
            os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "ARRI", "art-cmd_1.0.0_rhel8_gcc85_x64", "bin", target)),
            os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "ARRI", "art-cmd_1.0.0_rhel8_gcc85_x64", "bin", target)),
        ]
        for p in linux_paths:
            if _ok(p):
                return p

    # 3. Local App Bundle Check (Fallback)
    base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "cli", "transcoders"))
    if engine_name == "arri":
        if sys.platform.startswith("darwin"):
            p = os.path.join(base_dir, "..", "..", "ARRI", "art-cmd_1.0.0_macos_universal", "bin", "art-cmd")
        elif sys.platform.startswith("win"):
            p = os.path.join(base_dir, "..", "..", "ARRI", "art-cmd_windows", "bin", "art-cmd.exe")
        else:
            p = os.path.join(base_dir, "..", "..", "ARRI", "art-cmd_linux", "bin", "art-cmd")
        if _ok(p):
            return p
    elif engine_name == "red":
        # RED and BRAW are no longer bundled by default, must be installed via UI.
        pass
    elif engine_name == "braw":
        pass

    return None

@router.get("/api/engines")
def list_engines():
    status = {
        "arri": {"installed": False, "path": None},
        "red": {"installed": False, "path": None},
        "braw": {"installed": False, "path": None},
    }
    
    for e in status.keys():
        path = get_engine_path(e)
        if path:
            status[e]["installed"] = True
            status[e]["path"] = path
            
    return status

@router.post("/api/engines/autodetect")
def autodetect_engine(engine_name: str):
    # Synchronous on purpose: FastAPI runs `def` handlers in its threadpool, so
    # the directory walk below no longer blocks the event loop while other
    # requests (status polling, Settings refresh) wait behind it.
    app_dir = get_app_dir()
    engine_dir = os.path.join(app_dir, "engines", engine_name)
    os.makedirs(engine_dir, exist_ok=True)
    
    config = get_config()
    if "engines" not in config: config["engines"] = {}

    if engine_name == "braw":
        mac_paths = [
            "/Applications/Blackmagic RAW/Blackmagic RAW SDK/Mac/Libraries/BlackmagicRawAPI.framework",
            "/Applications/Blackmagic RAW/Blackmagic RAW Player.app/Contents/Frameworks/BlackmagicRawAPI.framework",
            "/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Frameworks/BlackmagicRawAPI.framework",
            "/Library/Frameworks/BlackmagicRawAPI.framework"
        ]
        found_mac_path = next((p for p in mac_paths if os.path.exists(p)), None)
        
        if sys.platform.startswith("darwin") and found_mac_path:
            sdk_dir = os.path.join(engine_dir, "sdk")
            os.makedirs(sdk_dir, exist_ok=True)
            dest_framework = os.path.join(sdk_dir, "BlackmagicRawAPI.framework")
            if os.path.exists(dest_framework): shutil.rmtree(dest_framework)
            shutil.copytree(found_mac_path, dest_framework)
            
            target_bin = os.path.join(engine_dir, "braw_transcoder" + (".exe" if os.name == 'nt' else ""))
            bundled_braw = get_bundled_transcoder("braw")
            if bundled_braw:
                shutil.copy2(bundled_braw, target_bin)
                os.chmod(target_bin, 0o755)
                if sys.platform.startswith("darwin"):
                    subprocess.run(["install_name_tool", "-add_rpath", "@loader_path/sdk/BlackmagicRawAPI.framework/Versions/A", target_bin], capture_output=True)
                config["engines"]["braw"] = target_bin
                save_config(config)
                return {"status": "success", "engine": "braw", "path": target_bin}

        win_paths = [
            r"C:\Program Files (x86)\Blackmagic Design\Blackmagic RAW\Blackmagic RAW SDK\Win\Libraries\BlackmagicRawAPI.dll",
            r"C:\Program Files (x86)\Blackmagic Design\Blackmagic RAW\Blackmagic RAW Player\BlackmagicRawAPI\BlackmagicRawAPI.dll",
            r"C:\Program Files (x86)\Blackmagic Design\Blackmagic RAW\Blackmagic RAW Speed Test\BlackmagicRawAPI\BlackmagicRawAPI.dll",
            r"C:\Program Files\Blackmagic Design\DaVinci Resolve\BlackmagicRawAPI.dll",
            r"C:\Program Files\Blackmagic Design\Blackmagic RAW\Blackmagic RAW Player\BlackmagicRawAPI.dll",
            r"C:\Program Files\Blackmagic Design\Blackmagic RAW\BlackmagicRawAPI.dll",
            r"C:\Program Files\Blackmagic Design\Blackmagic RAW SDK\Windows\Libraries\BlackmagicRawAPI.dll",
            r"C:\Program Files\Blackmagic Design\Blackmagic RAW SDK\Win\Libraries\BlackmagicRawAPI.dll"
        ]
        found_win_path = next((p for p in win_paths if os.path.exists(p)), None)
        
        if sys.platform.startswith("win") and found_win_path:
            target_bin = os.path.join(engine_dir, "braw_transcoder.exe")
            bundled_braw = get_bundled_transcoder("braw")
            if bundled_braw:
                shutil.copy2(bundled_braw, target_bin)
                # Copy DLL and companion libraries next to it
                src_dir = os.path.dirname(found_win_path)
                for fname in os.listdir(src_dir):
                    if fname.lower().endswith(".dll"):
                        shutil.copy2(os.path.join(src_dir, fname), os.path.join(engine_dir, fname))
                config["engines"]["braw"] = target_bin
                save_config(config)
                return {"status": "success", "engine": "braw", "path": target_bin}

        linux_paths = [
            "/usr/lib64/blackmagic/BlackmagicRAWSDK/Linux/Libraries/libBlackmagicRawAPI.so",
            "/usr/lib64/blackmagic/BlackmagicRAWPlayer/BlackmagicRawAPI/libBlackmagicRawAPI.so",
            "/usr/lib/blackmagic/BlackmagicRAWSDK/Linux/Libraries/libBlackmagicRawAPI.so",
            "/opt/blackmagic/BlackmagicRAWSDK/Linux/Libraries/libBlackmagicRawAPI.so",
            "/usr/lib64/blackmagic/BlackmagicRAWSpeedTest/BlackmagicRawAPI/libBlackmagicRawAPI.so",
            "/usr/lib64/libBlackmagicRawAPI.so",
            "/usr/lib/libBlackmagicRawAPI.so",
            "/usr/local/lib/libBlackmagicRawAPI.so"
        ]
        found_linux_path = next((p for p in linux_paths if os.path.exists(p)), None)
        
        if sys.platform.startswith("linux") and found_linux_path:
            target_bin = os.path.join(engine_dir, "braw_transcoder")
            bundled_braw = get_bundled_transcoder("braw")
            if bundled_braw:
                shutil.copy2(bundled_braw, target_bin)
                os.chmod(target_bin, 0o755)
                # Copy the main .so and all its companion libraries (.so*) from its directory
                src_dir = os.path.dirname(found_linux_path)
                for fname in os.listdir(src_dir):
                    if ".so" in fname:
                        shutil.copy2(os.path.join(src_dir, fname), os.path.join(engine_dir, fname))
                config["engines"]["braw"] = target_bin
                save_config(config)
                return {"status": "success", "engine": "braw", "path": target_bin}
            else:
                # Direct pointer to library
                config["engines"]["braw"] = found_linux_path
                save_config(config)
                return {"status": "success", "engine": "braw", "path": found_linux_path}

    elif engine_name == "red":
        mac_paths = [
            "/usr/local/lib/libREDR3D.dylib",
            "/usr/local/lib/REDR3D.dylib",
            "/Applications/REDCINE-X PRO/REDCINE-X PRO.app/Contents/Frameworks/libREDR3D.dylib",
            "/Applications/REDCINE-X PRO/REDCINE-X PRO.app/Contents/Frameworks/REDR3D.dylib",
            "/Library/Frameworks/REDR3D.framework/Versions/A/REDR3D"
        ]
        found_mac_path = next((p for p in mac_paths if os.path.exists(p)), None)
        
        if sys.platform.startswith("darwin") and found_mac_path:
            target_bin = os.path.join(engine_dir, "red_transcoder")
            bundled_red = get_bundled_transcoder("red")
            if bundled_red:
                shutil.copy2(bundled_red, target_bin)
                os.chmod(target_bin, 0o755)
                
                # Also copy bundled dylibs so SDK can be found next to the binary
                bundled_red_dir = os.path.dirname(bundled_red)
                for fname in os.listdir(bundled_red_dir):
                    if fname.endswith(".dylib") and not fname.startswith("._"):
                        shutil.copy2(os.path.join(bundled_red_dir, fname), os.path.join(engine_dir, fname))
                
                config["engines"]["red"] = target_bin
                save_config(config)
                return {"status": "success", "engine": "red", "path": target_bin}

        win_paths = [
            r"C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\Libraries\REDR3D-x64.dll",
            r"C:\Program Files\REDCINE-X Professional\REDR3D-x64.dll",
            r"C:\Program Files\REDCINE-X Professional\REDR3D.dll",
            r"C:\Program Files\RED R3D SDK\Redistributable\win\REDR3D-x64.dll",
            r"C:\Program Files\RED R3D SDK\REDR3D.dll",
            r"C:\Program Files\RED\REDR3D-x64.dll",
            r"C:\Program Files\RED\REDR3D.dll",
            r"C:\Program Files\RED\REDCINE-X Professional\REDR3D-x64.dll",
            r"C:\Program Files\RED\REDCINE-X Professional\REDR3D.dll"
        ]
        found_win_path = next((p for p in win_paths if os.path.exists(p)), None)
        
        if sys.platform.startswith("win") and found_win_path:
            target_bin = os.path.join(engine_dir, "red_transcoder.exe")
            bundled_red = get_bundled_transcoder("red")
            if bundled_red:
                shutil.copy2(bundled_red, target_bin)
                src_dir = os.path.dirname(found_win_path)
                for fname in os.listdir(src_dir):
                    if fname.lower().endswith(".dll") and ("red" in fname.lower() or "rcx" in fname.lower()):
                        shutil.copy2(os.path.join(src_dir, fname), os.path.join(engine_dir, fname))
                config["engines"]["red"] = target_bin
                save_config(config)
                return {"status": "success", "engine": "red", "path": target_bin}

        linux_paths = [
            "/usr/lib64/libRedR3D.so",
            "/usr/lib64/libRCXCore.so",
            "/usr/lib/libRedR3D.so",
            "/usr/lib/libRCXCore.so",
            "/usr/local/lib/libRedR3D.so",
            "/opt/red/libRedR3D.so",
            "/opt/red/libRCXCore.so",
            os.path.expanduser("~/.local/lib/libRedR3D.so"),
            os.path.join(app_dir, "engines", "red", "libRedR3D.so")
        ]
        found_linux_path = next((p for p in linux_paths if os.path.exists(p)), None)
        if sys.platform.startswith("linux") and found_linux_path:
            target_bin = os.path.join(engine_dir, "red_transcoder")
            bundled_red = get_bundled_transcoder("red")
            if bundled_red:
                shutil.copy2(bundled_red, target_bin)
                os.chmod(target_bin, 0o755)
                src_dir = os.path.dirname(found_linux_path)
                for fname in os.listdir(src_dir):
                    if ".so" in fname:
                        shutil.copy2(os.path.join(src_dir, fname), os.path.join(engine_dir, fname))
                config["engines"]["red"] = target_bin
                save_config(config)
                return {"status": "success", "engine": "red", "path": target_bin}
            else:
                config["engines"]["red"] = found_linux_path
                save_config(config)
                return {"status": "success", "engine": "red", "path": found_linux_path}

    elif engine_name == "arri":
        if sys.platform.startswith("darwin"):
            arri_paths = [
                "/Applications/ARRI Reference Tool.app/Contents/MacOS/art-cmd",
                "/Applications/ARRI/ARRI Reference Tool/ARRI Reference Tool.app/Contents/MacOS/art-cmd",
                "/Applications/ARRI/ARRI Reference Tool/art-cmd",
                "/Applications/art-cmd",
                "/usr/local/bin/art-cmd",
                "/opt/homebrew/bin/art-cmd",
                os.path.expanduser("~/Applications/ARRI Reference Tool.app/Contents/MacOS/art-cmd"),
                os.path.expanduser("~/Library/Application Support/LoaderFlow/engines/arri/art-cmd"),
                os.path.expanduser("~/Library/Application Support/LoaderFlow/engines/arri/bin/art-cmd"),
                "/Library/Application Support/LoaderFlow/SDKs/arri/art-cmd",
                os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "ARRI", "art-cmd_1.0.0_macos_universal", "bin", "art-cmd")),
                os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "ARRI", "art-cmd_1.0.0_macos_universal", "bin", "art-cmd")),
            ]
        elif sys.platform.startswith("win"):
            arri_paths = [
                os.path.join(app_dir, "engines", "arri", "art-cmd.exe"),
                os.path.join(app_dir, "engines", "arri", "bin", "art-cmd.exe"),
                os.path.expandvars(r"%LocalAppData%\LoaderFlow\engines\arri\art-cmd.exe"),
                os.path.expandvars(r"%LocalAppData%\LoaderFlow\engines\arri\bin\art-cmd.exe"),
                os.path.expandvars(r"%ProgramFiles%\ARRI\ARRI Reference Tool\art-cmd.exe"),
                os.path.expandvars(r"%ProgramFiles%\ARRI\ARRI Reference Tool\bin\art-cmd.exe"),
                os.path.expandvars(r"%ProgramFiles(x86)%\ARRI\ARRI Reference Tool\art-cmd.exe"),
                os.path.expandvars(r"%ProgramFiles(x86)%\ARRI\ARRI Reference Tool\bin\art-cmd.exe"),
                os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "ARRI", "art-cmd_windows", "bin", "art-cmd.exe")),
                os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "ARRI", "art-cmd_windows", "bin", "art-cmd.exe")),
            ]
        else:
            arri_paths = [
                "/usr/bin/art-cmd",
                "/usr/local/bin/art-cmd",
                os.path.expanduser("~/.local/bin/art-cmd"),
                "/opt/arri/art-cmd",
                "/opt/ARRI/art-cmd",
                "/opt/arri/bin/art-cmd",
                "/opt/ARRI/bin/art-cmd",
                os.path.join(app_dir, "engines", "arri", "art-cmd"),
                os.path.join(app_dir, "engines", "arri", "bin", "art-cmd"),
                os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "ARRI", "art-cmd_linux", "bin", "art-cmd")),
                os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "ARRI", "art-cmd_linux", "bin", "art-cmd")),
            ]
        for p in arri_paths:
            if os.path.exists(p):
                config = get_config()
                if "engines" not in config: config["engines"] = {}
                config["engines"]["arri"] = p
                save_config(config)
                return {"status": "success", "engine": "arri", "path": p}
            
    raise HTTPException(status_code=404, detail=f"SDK {engine_name} not found on system. Please install it or locate it manually.")

def _process_extracted_engine(engine_name: str, engine_dir: str):
    # Find required files
    target_bin = None
    if engine_name == "arri":
        target = "art-cmd.exe" if sys.platform.startswith("win") else "art-cmd"
        for root, dirs, files in os.walk(engine_dir):
            if target in files:
                target_bin = os.path.join(root, target)
                break
                
    elif engine_name == "red":
        found_lib_dir = None
        target_ext = ".dll" if sys.platform.startswith("win") else (".dylib" if sys.platform.startswith("darwin") else ".so")
        for root, dirs, files in os.walk(engine_dir):
            for f in files:
                f_lower = f.lower()
                if (f_lower.startswith("libredr3d") or f_lower.startswith("redr3d") or f_lower.startswith("librcxcore") or f_lower.startswith("rcxcore")) and (target_ext in f_lower or f_lower.endswith(target_ext)):
                    found_lib_dir = root
                    break
            if found_lib_dir:
                break
        
        if found_lib_dir:
            # Copy our bundled red_transcoder to the engine dir — but ONLY if it is a
            # runnable binary for THIS platform. The repo historically shipped a macOS
            # Mach-O build as `cli/transcoders/red/red_transcoder`; copying that onto a
            # Linux engine dir made every RED raw decode fail with `Exec format error`
            # (see FIXPLAN §L2). Skip + warn instead of silently deploying a dead binary.
            bundled_red = get_bundled_transcoder("red")
            if bundled_red and not _is_runnable_binary(bundled_red):
                print(f"WARNING: bundled RED transcoder {bundled_red} is not a runnable binary on this platform; skipping copy. RED raw decode will be unavailable.", file=sys.stderr)
                bundled_red = None
            target_bin = os.path.join(engine_dir, "red_transcoder" + (".exe" if sys.platform.startswith("win") else ""))
            if bundled_red:
                shutil.copy2(bundled_red, target_bin)
                if not sys.platform.startswith("win"):
                    os.chmod(target_bin, 0o755)
                
            # Copy dylibs/dlls/so from the uploaded SDK zip's lib dir to engine_dir
            for fname in os.listdir(found_lib_dir):
                f_lower = fname.lower()
                if (f_lower.endswith(".dylib") or f_lower.endswith(".dll") or ".so" in f_lower) and not fname.startswith("._"):
                    shutil.copy2(os.path.join(found_lib_dir, fname), os.path.join(engine_dir, fname))
            if not bundled_red:
                # If transcoder not present, use the library as engine path directly
                target_bin = os.path.join(engine_dir, os.listdir(found_lib_dir)[0])

    elif engine_name == "braw":
        # On Windows, Blackmagic RAW SDK archive often contains an MSI installer (e.g. "Install Blackmagic RAW 5.1.msi")
        if sys.platform.startswith("win"):
            for root, dirs, files in os.walk(engine_dir):
                for f in files:
                    if f.lower().endswith(".msi"):
                        msi_file = os.path.join(root, f)
                        temp_unpack = os.path.join(engine_dir, "_unpacked_msi")
                        os.makedirs(temp_unpack, exist_ok=True)
                        try:
                            cmd = f'msiexec /a "{msi_file}" /qn TARGETDIR="{temp_unpack}"'
                            # 300s: a cold administrative unpack on a spinning/
                            # contended disk can outgrow 30s, and TimeoutExpired
                            # would abort an otherwise-valid install.
                            subprocess.run(cmd, shell=True, capture_output=True, timeout=300, **_NO_WINDOW)
                        except Exception as e:
                            print(f"[EngineManager] MSI unpack failed: {e}", file=sys.stderr)
                        break

        target_lib = "BlackmagicRawAPI.dll" if sys.platform.startswith("win") else ("BlackmagicRawAPI.framework" if sys.platform.startswith("darwin") else "libBlackmagicRawAPI.so")
        found_lib = None
        for root, dirs, files in os.walk(engine_dir):
            if sys.platform.startswith("darwin"):
                if target_lib in dirs:
                    found_lib = os.path.join(root, target_lib)
                    break
            else:
                for f in files:
                    if f == target_lib or f.startswith("libBlackmagicRawAPI.so") or f.lower() == "blackmagicrawapi.dll":
                        found_lib = os.path.join(root, f)
                        break
                if found_lib:
                    break
                    
        if found_lib:
            target_bin = os.path.join(engine_dir, "braw_transcoder" + (".exe" if os.name == 'nt' else ""))
            bundled_braw = get_bundled_transcoder("braw")
            # H7: same guard as RED — never copy a foreign-OS/arch binary into engine dir
            if bundled_braw and not _is_runnable_binary(bundled_braw):
                print(f"WARNING: bundled BRAW transcoder {bundled_braw} is not a runnable binary on this platform; skipping copy. BRAW raw decode will be unavailable.", file=sys.stderr)
                bundled_braw = None

            if bundled_braw:
                shutil.copy2(bundled_braw, target_bin)
                if not sys.platform.startswith("win"):
                    os.chmod(target_bin, 0o755)
                
                if sys.platform.startswith("darwin"):
                    sdk_dir = os.path.join(engine_dir, "sdk")
                    os.makedirs(sdk_dir, exist_ok=True)
                    dest_framework = os.path.join(sdk_dir, "BlackmagicRawAPI.framework")
                    if os.path.exists(dest_framework): shutil.rmtree(dest_framework)
                    shutil.copytree(found_lib, dest_framework)
                    subprocess.run(["install_name_tool", "-add_rpath", "@loader_path/sdk/BlackmagicRawAPI.framework/Versions/A", target_bin], capture_output=True)
                elif sys.platform.startswith("win"):
                    src_dir = os.path.dirname(found_lib)
                    for fname in os.listdir(src_dir):
                        if fname.lower().endswith(".dll"):
                            shutil.copy2(os.path.join(src_dir, fname), os.path.join(engine_dir, fname))
                    # Clean up temp unpacked MSI tree
                    temp_unpack = os.path.join(engine_dir, "_unpacked_msi")
                    if os.path.exists(temp_unpack):
                        shutil.rmtree(temp_unpack, ignore_errors=True)
                elif sys.platform.startswith("linux"):
                    src_dir = os.path.dirname(found_lib)
                    for fname in os.listdir(src_dir):
                        if ".so" in fname:
                            shutil.copy2(os.path.join(src_dir, fname), os.path.join(engine_dir, fname))
            else:
                target_bin = found_lib

    if not target_bin:
        shutil.rmtree(engine_dir)
        raise HTTPException(status_code=400, detail=f"Required SDK files for {engine_name} not found in archive. Please verify the archive contains the official camera SDK binaries/libraries.")
        
    # Set executable
    if not sys.platform.startswith("win") and os.path.isfile(target_bin):
        os.chmod(target_bin, 0o755)
        
    # Update config
    config = get_config()
    if "engines" not in config:
        config["engines"] = {}
    config["engines"][engine_name] = target_bin
    save_config(config)
    
    return {"status": "success", "engine": engine_name, "path": target_bin}

@router.post("/api/engines/pick_and_install")
def pick_and_install_engine(engine_name: str, file_path: Optional[str] = None):
    if engine_name not in ["arri", "red", "braw"]:
        raise HTTPException(status_code=400, detail="Unknown engine")
        
    if file_path:
        import urllib.parse
        file_path = urllib.parse.unquote(file_path).strip('"\'')
        file_path = os.path.normpath(file_path)

    if file_path and os.path.exists(file_path):
        zip_path = file_path
    else:
        from cli.utils import native_choose_file
        zip_path = native_choose_file(
            prompt=f"Select {engine_name.upper()} SDK Archive, App, or Executable",
            allowed_extensions=["zip", "tar.gz", "tgz", "tar", "app", "exe", "dll", "dylib", "so", "bin", "gz", "7z"]
        )
    
    if not zip_path or zip_path == "CANCELLED":
        return {"status": "cancelled", "message": "No file selected"}
        
    app_dir = get_app_dir()
    engine_dir = os.path.join(app_dir, "engines", engine_name)
    
    # 1. If user selected a direct executable (e.g. art-cmd binary)
    if os.path.isfile(zip_path):
        base_fn = os.path.basename(zip_path).lower()
        # H7: any dropped engine executable must be runnable on this host
        # (covers art-cmd, red_transcoder, braw_transcoder drops).
        if engine_name in ("arri", "red", "braw") or base_fn in ("art-cmd", "art-cmd.exe"):
            try:
                if not _is_runnable_binary(zip_path):
                    raise HTTPException(
                        status_code=400,
                        detail=f"{os.path.basename(zip_path)} is not runnable on this platform "
                               f"(wrong OS format or CPU architecture)."
                    )
            except HTTPException:
                raise
            except Exception:
                pass
        if engine_name == "arri" and base_fn in ("art-cmd", "art-cmd.exe"):
            if not sys.platform.startswith("win"):
                os.chmod(zip_path, 0o755)
            config = get_config()
            if "engines" not in config: config["engines"] = {}
            config["engines"]["arri"] = zip_path
            save_config(config)
            return {"status": "success", "engine": "arri", "path": zip_path}
    
    # 2. If user selected an .app directly (e.g. ARRI Reference Tool.app) or a folder
    if zip_path.endswith(".app") or os.path.isdir(zip_path):
        target = "art-cmd" if engine_name == "arri" else f"{engine_name}_transcoder"
        found_target = None
        for root, dirs, files in os.walk(zip_path):
            if target in files or f"{target}.exe" in files:
                found_target = os.path.join(root, target if target in files else f"{target}.exe")
                break
        if found_target:
            if not sys.platform.startswith("win"):
                os.chmod(found_target, 0o755)
            config = get_config()
            if "engines" not in config: config["engines"] = {}
            config["engines"][engine_name] = found_target
            save_config(config)
            return {"status": "success", "engine": engine_name, "path": found_target}
            
    # 3. Extract into a STAGING directory and only replace the live install once
    #    the archive has been fully validated. Wiping `engine_dir` up front meant
    #    any failed install destroyed a previously working SDK and left config
    #    pointing at a path that no longer existed.
    staging_dir = engine_dir + ".staging"
    if os.path.exists(staging_dir):
        shutil.rmtree(staging_dir, ignore_errors=True)
    os.makedirs(staging_dir, exist_ok=True)
    
    # Extract
    try:
        if zip_path.lower().endswith((".tar.gz", ".tgz", ".tar")):
            try:
                import tarfile
                with tarfile.open(zip_path, "r:*") as tar_ref:
                    tar_ref.extractall(staging_dir)
            except Exception:
                if not sys.platform.startswith("win"):
                    cmd = ["tar", "-xzf" if zip_path.lower().endswith((".tar.gz", ".tgz")) else "-xf", zip_path, "-C", staging_dir]
                    subprocess.run(cmd, check=True, **_NO_WINDOW)
                else:
                    raise
        elif zip_path.lower().endswith(".zip"):
            try:
                with zipfile.ZipFile(zip_path, 'r') as zip_ref:
                    zip_ref.extractall(staging_dir)
            except Exception:
                if not sys.platform.startswith("win"):
                    subprocess.run(["unzip", "-q", "-o", zip_path, "-d", staging_dir], check=True, **_NO_WINDOW)
                else:
                    raise
        else:
            # Fallback for other archive types (7z, gz, etc.)
            try:
                with zipfile.ZipFile(zip_path, 'r') as zip_ref:
                    zip_ref.extractall(staging_dir)
            except Exception:
                import tarfile
                with tarfile.open(zip_path, "r:*") as tar_ref:
                    tar_ref.extractall(staging_dir)
        
        # On Linux/macOS: fix symlinks that might have been extracted as text files
        if not sys.platform.startswith("win"):
            for root_dir, _, files in os.walk(staging_dir):
                for name in files:
                    link_src = os.path.join(root_dir, name)
                    if not os.path.islink(link_src) and os.path.getsize(link_src) < 200:
                        try:
                            with open(link_src, "r", encoding="utf-8") as f:
                                content = f.read().strip()
                            if "\n" not in content and "\0" not in content and len(content) > 0:
                                target_path = os.path.join(root_dir, content)
                                if os.path.exists(target_path):
                                    os.remove(link_src)
                                    os.symlink(content, link_src)
                        except Exception:
                            pass
        return _promote_engine_install(engine_name, engine_dir, staging_dir)
    except HTTPException:
        # _process_extracted_engine already rmtree'd the staging dir; the live
        # install is untouched, so surface its 400 verbatim.
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise
    except Exception as e:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise HTTPException(status_code=500, detail=str(e))

def _promote_engine_install(engine_name: str, engine_dir: str, staging_dir: str) -> dict:
    """Swap a validated staged install into place and rebase its config path.

    `_process_extracted_engine` records absolute paths under `staging_dir`, so
    the recorded path has to be rewritten onto the final `engine_dir` after the
    swap -- otherwise config would keep pointing at a directory we just removed.
    """
    result = _process_extracted_engine(engine_name, staging_dir)

    if os.path.exists(engine_dir):
        shutil.rmtree(engine_dir, ignore_errors=True)
    os.replace(staging_dir, engine_dir)

    config = get_config()
    staged = (config.get("engines") or {}).get(engine_name)
    base = os.path.abspath(staging_dir)
    if staged and os.path.abspath(staged).startswith(base):
        rebased = os.path.join(engine_dir, os.path.relpath(staged, staging_dir))
        if os.path.exists(rebased):
            config.setdefault("engines", {})[engine_name] = rebased
            save_config(config)
            result["path"] = rebased

    return result

@router.post("/api/engines/install")
async def install_engine(engine_name: str, file: UploadFile = File(...)):
    if engine_name not in ["arri", "red", "braw"]:
        raise HTTPException(status_code=400, detail="Unknown engine")
        
    app_dir = get_app_dir()
    engine_dir = os.path.join(app_dir, "engines", engine_name)
    
    # Wipe old installation
    if os.path.exists(engine_dir):
        shutil.rmtree(engine_dir)
    os.makedirs(engine_dir, exist_ok=True)
    
    original_ext = ".zip"
    if file.filename:
        if file.filename.lower().endswith(".tar.gz"):
            original_ext = ".tar.gz"
        elif file.filename.lower().endswith(".tgz"):
            original_ext = ".tgz"
        elif file.filename.lower().endswith(".tar"):
            original_ext = ".tar"
        else:
            _, original_ext = os.path.splitext(file.filename)

    zip_path = os.path.join(engine_dir, f"upload{original_ext}")
    with open(zip_path, "wb") as f:
        shutil.copyfileobj(file.file, f)
        
    # Extract
    try:
        if sys.platform.startswith("win"):
            if zip_path.lower().endswith((".tar.gz", ".tgz", ".tar")):
                import tarfile
                with tarfile.open(zip_path, "r:*") as tar_ref:
                    tar_ref.extractall(engine_dir)
            else:
                with zipfile.ZipFile(zip_path, 'r') as zip_ref:
                    zip_ref.extractall(engine_dir)
        else:
            if zip_path.lower().endswith((".tar.gz", ".tgz")):
                subprocess.run(["tar", "-xzf", zip_path, "-C", engine_dir], check=True)
            elif zip_path.lower().endswith(".tar"):
                subprocess.run(["tar", "-xf", zip_path, "-C", engine_dir], check=True)
            else:
                subprocess.run(["unzip", "-q", "-o", zip_path, "-d", engine_dir], check=True)
            
            # Fix symlinks that might have been extracted as text files
            for root_dir, _, files in os.walk(engine_dir):
                for file in files:
                    file_path = os.path.join(root_dir, file)
                    if not os.path.islink(file_path) and os.path.getsize(file_path) < 200:
                        try:
                            with open(file_path, "r", encoding="utf-8") as f:
                                content = f.read().strip()
                            if "\n" not in content and "\0" not in content and len(content) > 0:
                                target_path = os.path.join(root_dir, content)
                                if os.path.exists(target_path):
                                    os.remove(file_path)
                                    os.symlink(content, file_path)
                        except Exception:
                            pass
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to extract zip: {str(e)}")
    finally:
        if os.path.exists(zip_path):
            os.remove(zip_path)
            
            
    return _process_extracted_engine(engine_name, engine_dir)
