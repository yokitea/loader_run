"""Low-level binary/path resolution for the LoaderFlow CLI + engine layer.

Self-contained (stdlib only, zero ``api`` imports) so the cli/transcoder layer can
resolve ffmpeg/ffprobe/vendor-engine/LUT paths without pulling in FastAPI or the api
package. This breaks the cli -> api coupling: cli modules previously imported
api.config_manager for binary paths, and cli.transcoder imported api.main just to
auto-detect an ARRI LUT.

api.config_manager and api.media_services re-export these names, so existing
``from api.config_manager import get_ffmpeg_path`` / ``from api.media_services import
find_auto_cst_lut`` call sites keep working unchanged.
"""

import os
import sys
import json
import shutil
from typing import Optional


def get_base_path():
    if getattr(sys, "frozen", False):
        return sys._MEIPASS
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _app_dir():
    if sys.platform.startswith("win"):
        base = os.environ.get("APPDATA", os.path.expanduser("~"))
        d = os.path.join(base, "LoaderFlow")
    elif sys.platform.startswith("darwin"):
        d = os.path.join(os.path.expanduser("~"), "Library", "Application Support", "LoaderFlow")
    else:
        d = os.path.join(os.path.expanduser("~"), ".loaderflow")
    os.makedirs(d, exist_ok=True)
    return d


def _load_config():
    """Read config.json — same file api.config_manager.get_config reads, but local so
    the cli layer never imports api.config_manager."""
    p = os.path.join(_app_dir(), "config.json")
    if os.path.exists(p):
        try:
            with open(p, "r") as f:
                return json.load(f)
        except Exception:
            pass
    return {"engines": {}}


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
    config = _load_config()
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
    config = _load_config()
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
    config = _load_config()
    if config.get("engines", {}).get(engine_name):
        p = config["engines"][engine_name]
        if _ok(p):
            return p

    # 2. System/User Folder Check
    app_dir = _app_dir()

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


def find_auto_cst_lut(camera_brand: str, log_profile: str = "") -> Optional[str]:
    if sys.platform == "darwin":
        base_dir = os.path.expanduser("~/Movies/LoaderFlow_LUTs")
    else:
        base_dir = os.path.expanduser("~/Videos/LoaderFlow_LUTs")
    if not camera_brand:
        return None
    
    brand = str(camera_brand).upper()
    log = str(log_profile or "").upper()
    
    target_dir = None
    if "ARRI" in brand: target_dir = os.path.join(base_dir, "ARRI")
    elif "BLACKMAGIC" in brand or "BRAW" in brand: target_dir = os.path.join(base_dir, "BLACKMAGIC")
    elif "RED" in brand or "R3D" in brand: target_dir = os.path.join(base_dir, "RED")
    elif "SONY" in brand: target_dir = os.path.join(base_dir, "SONY")
    elif "CANON" in brand: target_dir = os.path.join(base_dir, "CANON")
    elif "PANASONIC" in brand: target_dir = os.path.join(base_dir, "PANASONIC")
    elif "DJI" in brand: target_dir = os.path.join(base_dir, "DJI")
    elif "FUJI" in brand: target_dir = os.path.join(base_dir, "FUJIFILM")
    elif "GOPRO" in brand: target_dir = os.path.join(base_dir, "GOPRO")
    elif "NIKON" in brand: target_dir = os.path.join(base_dir, "NIKON")
    
    if not target_dir or not os.path.exists(target_dir):
        return None
        
    # Support standard FFmpeg lut3d extensions
    allowed_exts = (".cube", ".dat", ".3dl")
    luts = [f for f in os.listdir(target_dir) if f.lower().endswith(allowed_exts)]
    
    # 1. Match with log profile if available
    for lut in luts:
        lut_lower = lut.lower()
        if "SONY" in brand and "SLOG3" in log:
            if "slog3" in lut_lower and ("sgamut3cine" in lut_lower or "sgamut3.cine" in lut_lower or "sgamut3" in lut_lower):
                return os.path.join(target_dir, lut)
        elif "ARRI" in brand:
            if "logc" in lut_lower or "arrilogc" in lut_lower or "alexa" in lut_lower or "rec709" in lut_lower:
                return os.path.join(target_dir, lut)
        elif "BLACKMAGIC" in brand or "BRAW" in brand:
            if "film" in lut_lower or "video" in lut_lower or "gen5" in lut_lower or "gen4" in lut_lower:
                return os.path.join(target_dir, lut)
        elif "RED" in brand or "R3D" in brand:
            if "log3g10" in lut_lower or "redlog" in lut_lower or "r3d" in lut_lower:
                return os.path.join(target_dir, lut)
        elif "CANON" in brand:
            if "clog" in lut_lower or "canon" in lut_lower:
                return os.path.join(target_dir, lut)
        elif "PANASONIC" in brand:
            if "vlog" in lut_lower or "panasonic" in lut_lower:
                return os.path.join(target_dir, lut)
        elif "DJI" in brand:
            if "dlog" in lut_lower or "d-log" in lut_lower:
                return os.path.join(target_dir, lut)
        elif "FUJI" in brand:
            if "flog" in lut_lower or "f-log" in lut_lower:
                return os.path.join(target_dir, lut)
        elif "NIKON" in brand:
            if "nlog" in lut_lower or "n-log" in lut_lower:
                return os.path.join(target_dir, lut)
        elif "GOPRO" in brand:
            if "gopro" in lut_lower or "flat" in lut_lower or "protune" in lut_lower:
                return os.path.join(target_dir, lut)
                
    # 2. Fallback to first valid LUT in the brand folder
    if luts:
        return os.path.join(target_dir, luts[0])
        
    return None
