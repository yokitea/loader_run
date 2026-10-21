import os
import sys
import re
import shutil

if sys.platform.startswith("linux"):
    os.environ["WEBKIT_DISABLE_COMPOSITING_MODE"] = "1"

import json
import asyncio
from fastapi import FastAPI, HTTPException, BackgroundTasks, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from typing import Optional, List, Dict
import threading
import time
import logging
import uuid
import atexit

LOG_DIR = os.path.expanduser("~/.loaderflow")
os.makedirs(LOG_DIR, exist_ok=True)
LOG_FILE = os.path.join(LOG_DIR, "loaderflow_debug.log")

# Ensure UTF-8 output streams on Windows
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

# Suppress black console windows (conhost.exe) on Windows for all child subprocesses (ffmpeg, ffprobe, decklink, SDK tools, etc.)
if os.name == "nt":
    import subprocess
    _orig_popen_init = subprocess.Popen.__init__

    def _silent_popen_init(self, *args, **kwargs):
        # Allow GUI applications like Windows Explorer to launch their UI normally
        cmd_head = ""
        if args and len(args) > 0 and args[0]:
            cmd_arg = args[0]
            if isinstance(cmd_arg, (list, tuple)) and len(cmd_arg) > 0:
                cmd_head = str(cmd_arg[0]).lower()
            elif isinstance(cmd_arg, str):
                cmd_head = cmd_arg.split()[0].lower() if cmd_arg.strip() else ""
        elif "args" in kwargs and kwargs["args"]:
            cmd_arg = kwargs["args"]
            if isinstance(cmd_arg, (list, tuple)) and len(cmd_arg) > 0:
                cmd_head = str(cmd_arg[0]).lower()
            elif isinstance(cmd_arg, str):
                cmd_head = cmd_arg.split()[0].lower() if cmd_arg.strip() else ""

        full_cmd_str = ""
        if args and len(args) > 0 and args[0]:
            cmd_arg = args[0]
            if isinstance(cmd_arg, (list, tuple)):
                full_cmd_str = " ".join(str(x) for x in cmd_arg).lower()
            elif isinstance(cmd_arg, str):
                full_cmd_str = cmd_arg.lower()
        elif "args" in kwargs and kwargs["args"]:
            cmd_arg = kwargs["args"]
            if isinstance(cmd_arg, (list, tuple)):
                full_cmd_str = " ".join(str(x) for x in cmd_arg).lower()
            elif isinstance(cmd_arg, str):
                full_cmd_str = cmd_arg.lower()

        is_gui_app = any(cmd_head.endswith(x) for x in ("explorer.exe", "explorer")) or \
                     "openfiledialog" in full_cmd_str or \
                     "folderbrowserdialog" in full_cmd_str or \
                     "osascript" in cmd_head or \
                     "zenity" in cmd_head or \
                     "kdialog" in cmd_head

        if not is_gui_app:
            if "creationflags" not in kwargs:
                kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
            else:
                kwargs["creationflags"] |= 0x08000000

            if "startupinfo" not in kwargs or kwargs["startupinfo"] is None:
                si = subprocess.STARTUPINFO()
                si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                si.wShowWindow = subprocess.SW_HIDE
                kwargs["startupinfo"] = si
            else:
                kwargs["startupinfo"].dwFlags |= subprocess.STARTF_USESHOWWINDOW
                kwargs["startupinfo"].wShowWindow = subprocess.SW_HIDE

        _orig_popen_init(self, *args, **kwargs)

    subprocess.Popen.__init__ = _silent_popen_init

_orig_stdout = sys.__stdout__ or sys.stdout
_orig_stderr = sys.__stderr__ or sys.stderr

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.FileHandler(LOG_FILE, encoding='utf-8'),
        logging.StreamHandler(_orig_stdout)
    ]
)
logger = logging.getLogger("loaderflow")

class LoggerWriter:
    def __init__(self, level, fallback_stream=None):
        self.level = level
        self.fallback_stream = fallback_stream
        self._in_write = False

    def write(self, message):
        if not message.strip():
            return
        if self._in_write:
            if self.fallback_stream:
                try:
                    self.fallback_stream.write(message)
                except Exception:
                    pass
            return
        self._in_write = True
        try:
            self.level(message.strip())
        except Exception:
            pass
        finally:
            self._in_write = False

    def flush(self):
        if self.fallback_stream:
            try:
                self.fallback_stream.flush()
            except Exception:
                pass

    def isatty(self):
        return self.fallback_stream is not None and hasattr(self.fallback_stream, 'isatty') and self.fallback_stream.isatty()

    def fileno(self):
        if self.fallback_stream and hasattr(self.fallback_stream, 'fileno'):
            return self.fallback_stream.fileno()
        raise OSError("No fileno")

    def __getattr__(self, name):
        # Delegate other attributes to fallback_stream if available
        if self.fallback_stream and hasattr(self.fallback_stream, name):
            return getattr(self.fallback_stream, name)
        raise AttributeError(f"'LoggerWriter' object has no attribute '{name}'")

sys.stdout = LoggerWriter(logging.info, _orig_stdout)
sys.stderr = LoggerWriter(logging.error, _orig_stderr)

job_progress = {}
job_cancel_events = {}

global_io_state = {
    "state": "idle",       # "idle" | "writing" | "flushing"
    "active_op": "",       # "Ingest" | "Transcode" | "Organize"
    "description": "",
    "progress": 0,
    "last_updated": time.time()
}

def update_global_io(state: str, active_op: str = "", description: str = "", progress: float = 0):
    global_io_state["state"] = state
    global_io_state["active_op"] = active_op
    global_io_state["description"] = description
    global_io_state["progress"] = progress
    global_io_state["last_updated"] = time.time()

def safe_hardware_sync():
    """Forces operating system kernel to flush all dirty buffers to physical storage media (USB/SATA)."""
    try:
        if hasattr(os, 'sync'):
            os.sync()
    except Exception as e:
        print(f"Notice: Hardware sync: {e}")

def get_base_path():
    if getattr(sys, 'frozen', False):
        return sys._MEIPASS
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Add project root to path
sys.path.append(get_base_path())

from cli.utils import add_ffmpeg_to_path, generate_proxy_filename, clean_ffmpeg_lut
from cli.ingest import scan_and_ingest
from cli.transcoder import transcode_video, grab_still_from_proxy
from cli.exporters import (
    export_json, export_edl, export_html_report, export_html_editor_report,
    export_fcpxml, export_pdf_report, export_ale, export_pdf_daily_report,
    export_pdf_editor_report, export_premiere_xml, export_otio,
    extract_speedflow_3frame_stills, export_speedflow_manifest
)
import shutil
import atexit
import subprocess

# ─── Studio Edition: Color Engine ───
try:
    from cli.color_engine.stop_exposure import (
        analyze_still_image, detect_log_format,
        get_supported_formats, ZONE_PALETTE
    )
    from cli.color_engine.cdl_engine import (
        CDLParams, export_cdl_file, export_cube_file, export_braw_sidecar_file,
        load_session_looks, save_session_look, save_session_looks_batch, get_clip_look
    )
    _COLOR_ENGINE_AVAILABLE = True
except ImportError as _ce_err:
    logger.warning(f"[ColorEngine] Module not available: {_ce_err}")
    _COLOR_ENGINE_AVAILABLE = False

# ─── Runtime Edition Detection ───────────────────────────────────────────────
def _detect_edition() -> str:
    """Detect whether running as Studio or Pro.
    start_app.py sets LOADERFLOW_EDITION env var before uvicorn starts,
    so this is the authoritative source. Fallbacks exist for edge cases.
    """
    # 1) Env var set by start_app.py at launch (primary source of truth)
    env_ed = os.environ.get('LOADERFLOW_EDITION', '').upper().strip()
    if env_ed in ('STUDIO', 'PRO'):
        return env_ed

    # 2) Frozen PyInstaller: check executable name
    if getattr(sys, 'frozen', False):
        exe = os.path.basename(sys.executable) or ''
        if 'Studio' in exe or 'studio' in exe:
            return 'STUDIO'
        # Check _MEIPASS for decklink (Studio-only), NOT just 'native/'
        meipass = getattr(sys, '_MEIPASS', '')
        if meipass and os.path.isdir(os.path.join(meipass, 'native', 'decklink')):
            return 'STUDIO'
        return 'PRO'

    # 3) macOS app bundle CFBundleName
    try:
        import plistlib, pathlib
        bundle = pathlib.Path(sys.executable).parents[3]  # <App>.app
        plist_path = bundle / 'Contents' / 'Info.plist'
        if plist_path.exists():
            info = plistlib.loads(plist_path.read_bytes())
            if 'Studio' in info.get('CFBundleName', ''):
                return 'STUDIO'
    except Exception:
        pass

    # 4) Dev mode sentinel file or decklink native engine
    try:
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if os.path.exists(os.path.join(base_dir, 'EDITION_PRO')):
            return 'PRO'
        if os.path.exists(os.path.join(base_dir, 'EDITION_STUDIO')):
            return 'STUDIO'
        if os.path.isdir(os.path.join(base_dir, 'native', 'decklink')):
            return 'STUDIO'
    except Exception:
        pass

    return 'PRO'

APP_EDITION = _detect_edition()
APP_VERSION = "1.1.0-Studio-Alpha" if APP_EDITION == "STUDIO" else "1.1.0"
_IS_STUDIO = APP_EDITION == "STUDIO"

app = FastAPI(title=f"LoaderFlow {APP_EDITION.title()} API")

@app.get("/api/system/edition")
def get_system_edition():
    return {
        "edition": APP_EDITION,
        "version": APP_VERSION,
        "tagline": "Flagship Production & DIT Suite" if _IS_STUDIO else "Professional DIT & Ingest Suite",
        "is_studio": _IS_STUDIO
    }


# ────────────────────────────────────────────────────────────
# COLOR ENGINE ENDPOINTS (Studio Edition)
# ────────────────────────────────────────────────────────────

class AnalyzeStillRequest(BaseModel):
    still_path: str
    log_format: str                  # e.g. "arri_logc4"
    sample_step: Optional[int] = 4  # 4 = analyze every 4th pixel

class CDLSaveRequest(BaseModel):
    dest_dir: str
    clip_id: str
    clip_name: Optional[str] = ""
    slope: Optional[List[float]] = [1.0, 1.0, 1.0]
    offset: Optional[List[float]] = [0.0, 0.0, 0.0]
    power: Optional[List[float]] = [1.0, 1.0, 1.0]
    saturation: Optional[float] = 1.0
    exposure: Optional[float] = 0.0
    contrast: Optional[float] = 1.0
    pivot: Optional[float] = 0.18
    temperature: Optional[float] = 0.0
    tint: Optional[float] = 0.0
    highlights: Optional[float] = 0.0
    shadows: Optional[float] = 0.0
    log_format: Optional[str] = ""
    notes: Optional[str] = ""
    custom_lut_name: Optional[str] = None
    custom_lut_path: Optional[str] = None
    custom_lut_mix: Optional[float] = 1.0
    curves: Optional[dict] = None

class CDLExportRequest(BaseModel):
    dest_dir: str
    clip_id: str
    clip_name: Optional[str] = ""
    slope: Optional[List[float]] = [1.0, 1.0, 1.0]
    offset: Optional[List[float]] = [0.0, 0.0, 0.0]
    power: Optional[List[float]] = [1.0, 1.0, 1.0]
    saturation: Optional[float] = 1.0
    exposure: Optional[float] = 0.0
    contrast: Optional[float] = 1.0
    pivot: Optional[float] = 0.18
    temperature: Optional[float] = 0.0
    tint: Optional[float] = 0.0
    highlights: Optional[float] = 0.0
    shadows: Optional[float] = 0.0
    log_format: Optional[str] = ""
    lut_size: Optional[int] = 33   # 17, 33, or 65
    custom_lut_name: Optional[str] = None
    custom_lut_path: Optional[str] = None
    custom_lut_mix: Optional[float] = 1.0
    curves: Optional[dict] = None
    custom_export_name: Optional[str] = None
    notes: Optional[str] = ""

class CDLBatchApplyRequest(BaseModel):
    dest_dir: str
    target_type: str  # "clip_ids" | "scene" | "card" | "all"
    clip_ids: Optional[List[str]] = []
    scene: Optional[str] = None
    card: Optional[str] = None
    episode: Optional[str] = None  # series scene scope: Episode_5 vs Episode_6
    slope: Optional[List[float]] = [1.0, 1.0, 1.0]
    offset: Optional[List[float]] = [0.0, 0.0, 0.0]
    power: Optional[List[float]] = [1.0, 1.0, 1.0]
    saturation: Optional[float] = 1.0
    exposure: Optional[float] = 0.0
    contrast: Optional[float] = 1.0
    pivot: Optional[float] = 0.18
    temperature: Optional[float] = 0.0
    tint: Optional[float] = 0.0
    highlights: Optional[float] = 0.0
    shadows: Optional[float] = 0.0
    log_format: Optional[str] = ""
    notes: Optional[str] = ""
    custom_lut_name: Optional[str] = None
    custom_lut_path: Optional[str] = None
    custom_lut_mix: Optional[float] = 1.0

@app.get("/api/color/formats")
def color_get_formats():
    """Return list of supported log formats for the dropdown."""
    if not _COLOR_ENGINE_AVAILABLE:
        raise HTTPException(status_code=503, detail="Color Engine module not available")
    return {"formats": get_supported_formats()}

class DetectFormatRequest(BaseModel):
    file_path: Optional[str] = None
    clip_name: Optional[str] = None
    dest_dir: Optional[str] = None
    clip_id: Optional[str] = None

@app.post("/api/color/detect_format")
def color_detect_format(body: DetectFormatRequest):
    """Detect the camera brand, model, and matching log format for a given footage file."""
    path = body.file_path or ""
    # If path doesn't exist, try resolving via dest_dir
    if (not path or not os.path.exists(path)) and body.dest_dir:
        cand = os.path.join(body.dest_dir, path.lstrip("/\\")) if path else ""
        if cand and os.path.exists(cand):
            path = cand
        elif body.clip_name:
            for r, _, files in os.walk(os.path.join(body.dest_dir, "ingested_raw")):
                if body.clip_name in files:
                    path = os.path.join(r, body.clip_name)
                    break
    
    from cli.ingest import detect_camera_details, get_ffprobe_path
    
    # Try with ffprobe data if path exists
    ff_data = None
    if path and os.path.exists(path):
        try:
            ffprobe = get_ffprobe_path()
            r = subprocess.run([ffprobe, "-v", "error", "-show_format", "-show_streams", "-of", "json", path], capture_output=True, text=True, timeout=5)
            if r.stdout:
                ff_data = json.loads(r.stdout)
        except Exception:
            pass
            
    brand, profile, model = detect_camera_details(path or body.clip_name or "", ff_data)
    
    # Map profile & brand to log_format ID
    log_format = ""
    if brand == "SONY" or profile in ["SLOG3", "SLOG2"]:
        log_format = "sony_slog3"
    elif brand == "ARRI" or profile in ["LOGC", "LOGC4"]:
        log_format = "arri_logc4" if (profile == "LOGC4" or "35" in str(model)) else "arri_logc3"
    elif brand == "RED" or profile == "LOG3G10":
        log_format = "red_log3g10"
    elif brand == "BLACKMAGIC" or profile == "BMDFILM":
        log_format = "bmd_gen5"
    elif brand == "CANON" or "CLOG" in profile:
        log_format = "canon_clog3" if "3" in profile else "canon_clog2"
    elif brand == "PANASONIC" or profile == "VLOG":
        log_format = "panasonic_vlog"
    elif brand == "DJI" or "DLOG" in profile:
        log_format = "dji_dlog_m" if "M" in profile else "dji_dlog"
    elif brand == "FUJIFILM" or "FLOG" in profile:
        log_format = "fuji_flog"
        
    # If dest_dir and clip_id/clip_name are provided, backfill metadata.json
    if body.dest_dir and os.path.exists(body.dest_dir) and (body.clip_id or body.clip_name) and brand and brand != "UNKNOWN":
        try:
            with metadata_lock:
                meta = load_metadata_safe(body.dest_dir, "metadata.json")
                patched = False
                for c in meta.get("clips", []):
                    if (body.clip_id and c.get("id") == body.clip_id) or (body.clip_name and c.get("name") == body.clip_name):
                        if not c.get("camera_brand") or c.get("camera_brand") in ["", "UNKNOWN", "GENERIC"]:
                            c["camera_brand"] = brand
                            c["log_profile"] = profile
                            if model and not c.get("camera_model"):
                                c["camera_model"] = model
                            patched = True
                        break
                if patched:
                    save_metadata_atomic(body.dest_dir, meta, "metadata.json")
        except Exception as e:
            logger.warning(f"Could not update metadata during detect_format: {e}")
            
    return {
        "ok": True,
        "log_format": log_format,
        "camera_brand": brand,
        "camera_model": model,
        "log_profile": profile
    }

@app.post("/api/color/analyze_still")
async def color_analyze_still(body: AnalyzeStillRequest):
    """
    Analyze a still image for EV exposure distribution.
    Returns zone_breakdown (15-zone palette %) + avg/peak/shadow EV + warnings.
    """
    if not _COLOR_ENGINE_AVAILABLE:
        raise HTTPException(status_code=503, detail="Color Engine module not available")
    try:
        result = analyze_still_image(
            image_path=body.still_path,
            log_format=body.log_format,
            sample_step=max(1, body.sample_step or 4)
        )
        return {"ok": True, "analysis": result}
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ImportError as e:
        raise HTTPException(status_code=503, detail=f"Pillow not installed: {e}")
    except Exception as e:
        logger.error(f"[ColorEngine] analyze_still error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

class RefreshStillRequest(BaseModel):
    dest_dir: str
    clip_id: str
    video_path: str
    still_path: str

@app.post("/api/color/refresh_still")
async def color_refresh_still(body: RefreshStillRequest):
    """Re-extract high-res 1920px Full HD still frame from master RAW file."""
    if not os.path.exists(body.video_path):
        raise HTTPException(status_code=404, detail="Master video file not found")
    
    ext = os.path.splitext(body.video_path)[1].lower()
    out_jpg = body.still_path
    os.makedirs(os.path.dirname(out_jpg) if os.path.dirname(out_jpg) else ".", exist_ok=True)
    
    try:
        if ext == '.braw':
            from cli.transcoders.braw_wrapper import extract_single_frame as extract_braw_frame, get_braw_info
            info = get_braw_info(body.video_path)
            mid_frame = info.get('frame_count', 100) // 2
            extract_braw_frame(body.video_path, out_jpg, mid_frame, auto_cst=True)
        elif ext == '.r3d':
            from cli.transcoders.red_wrapper import extract_single_frame as extract_r3d_frame, get_r3d_info
            info = get_r3d_info(body.video_path)
            mid_frame = info.get('frame_count', 100) // 2
            extract_r3d_frame(body.video_path, out_jpg, mid_frame, use_cst=True)
        elif ext in ('.ari', '.arx'):
            from cli.transcoders.arri_wrapper import extract_single_frame as extract_arri_frame
            extract_arri_frame(body.video_path, out_jpg, 0)
        else:
            from cli.ingest import extract_still
            extract_still(body.video_path, out_jpg, time_pos=2.0)
            
        return {"ok": True, "still_path": out_jpg}
    except Exception as e:
        logger.error(f"[ColorEngine] refresh_still failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


class SetThumbnailFrameRequest(BaseModel):
    dest_dir: str
    clip_id: str
    time_pos: Optional[float] = None
    time: Optional[float] = None
    timecode: Optional[str] = None
    image_base64: Optional[str] = None

def resolve_dest_path(p: str, dest_dir: str) -> str:
    r"""
    Volume-Agnostic Path Resolver:
    Ensures that any file path (stills, proxies, raw) is re-anchored to the currently active dest_dir,
    even if the project was created on Linux (/run/media/...), Windows (D:\...), or a different Mac volume (/Volumes/...).
    """
    if not p or not dest_dir:
        return p or ""
    clean_p = str(p).replace("\\", "/")
    clean_dest = str(dest_dir).replace("\\", "/").rstrip("/")

    # If the path is already inside dest_dir, normalize and keep it
    if clean_p.startswith(clean_dest + "/"):
        return os.path.normpath(clean_p)

    # Check common canonical project subdirectories:
    for sub in ["stills", "proxies", "ingested_raw", "ingested_audio", "reports", "cdl_exports"]:
        idx = clean_p.find(f"/{sub}/")
        if idx != -1:
            rel_part = clean_p[idx + 1:]
            return os.path.normpath(os.path.join(clean_dest, rel_part))

    # If not absolute or points to a foreign/non-existent root, test relative to dest_dir
    if not os.path.isabs(clean_p) or not os.path.exists(clean_p):
        rel = clean_p.lstrip("/")
        candidate = os.path.join(clean_dest, rel)
        if os.path.exists(candidate):
            return candidate

    return os.path.normpath(clean_p)

@app.post("/api/clip/set_thumbnail_frame")
async def clip_set_thumbnail_frame(body: SetThumbnailFrameRequest):
    """
    Overwrites the thumbnail still frame for a clip with the exact frame at target_time
    either extracted via FFmpeg (preferred for pristine resolution & accurate frame)
    or using the supplied base64 image (from WebGL canvas fallback).
    """
    dest_dir = body.dest_dir
    meta = load_metadata_safe(dest_dir, "metadata.json")
    clips = meta.get("clips", [])
    
    target_time = body.time_pos if body.time_pos is not None else (body.time if body.time is not None else 0.0)
    
    target_clip = None
    target_stem = os.path.splitext(body.clip_id)[0]
    for c in clips:
        cid = c.get("id") or ""
        cname = c.get("name") or ""
        cstem = os.path.splitext(cname)[0]
        if cid == body.clip_id or cname == body.clip_id or cstem == target_stem or c.get("ingested_path") == body.clip_id:
            target_clip = c
            break
            
    if not target_clip:
        raise HTTPException(status_code=404, detail="Clip not found in project")
        
    # Determine target still paths to overwrite (LUT 1 / proxy thumbnail / still_path ONLY).
    # CRITICAL: NEVER overwrite ingest_still_path, log_still, or still_paths["log"]!
    target_still_paths = set()
    for sf in ["still_path", "proxy_still_path", "preview_still_path", "lut1_still"]:
        p = target_clip.get(sf)
        if p:
            abs_p = resolve_dest_path(p, dest_dir)
            target_still_paths.add(abs_p)
            
    if isinstance(target_clip.get("still_paths"), dict):
        p = target_clip["still_paths"].get("lut1")
        if p:
            abs_p = resolve_dest_path(p, dest_dir)
            target_still_paths.add(abs_p)
            
    if isinstance(target_clip.get("preview_still_paths"), dict):
        p = target_clip["preview_still_paths"].get("lut1")
        if p:
            abs_p = resolve_dest_path(p, dest_dir)
            target_still_paths.add(abs_p)
            
    # Strictly protect RAW/Log stills from ever being overwritten
    protected_paths = set()
    for prot_key in ["ingest_still_path", "log_still"]:
        prot_val = target_clip.get(prot_key)
        if prot_val:
            protected_paths.add(resolve_dest_path(prot_val, dest_dir))
    if isinstance(target_clip.get("still_paths"), dict) and target_clip["still_paths"].get("log"):
        protected_paths.add(resolve_dest_path(target_clip["still_paths"]["log"], dest_dir))

    target_still_paths = {
        p for p in target_still_paths
        if p not in protected_paths
        and not any(x in os.path.basename(p) for x in ["_RawThumb.", "_Log.", "_Still_Log."])
    }
        
    # Also add default canonical still path if none exists
    if not target_still_paths:
        card = target_clip.get("card") or "Card_01"
        cname = os.path.splitext(target_clip.get("name", "clip"))[0]
        default_still = os.path.join(dest_dir, "stills", card, f"{cname}_Proxy_Thumb.jpg")
        target_still_paths.add(default_still)
        target_clip["still_path"] = default_still
        target_clip["proxy_still_path"] = default_still
        
    # Save image data
    image_written = False
    video_src = target_clip.get("proxy_path") or target_clip.get("proxy_path_symlink") or target_clip.get("ingested_path") or target_clip.get("path")
    abs_v = resolve_dest_path(video_src, dest_dir) if video_src else None
    
    if abs_v and os.path.exists(abs_v):
        try:
            from cli.ingest import get_ffmpeg_path
            from api.decklink_manager import _sanitize_lut_for_ffmpeg
            
            # Check for CDL / LUT on clip to burn into thumbnail
            cdl_data = target_clip.get("cdl_data") or target_clip.get("cdl") or {}
            custom_lut_path = cdl_data.get("custom_lut_path")
            custom_lut_name = cdl_data.get("custom_lut_name")
            
            filters = ["scale=1920:-1"]
            
            lut_to_apply = None
            if custom_lut_path and os.path.exists(custom_lut_path):
                lut_to_apply = custom_lut_path
            elif custom_lut_name:
                lut_cand = resolve_lut_file_path(custom_lut_name)
                if lut_cand and os.path.exists(lut_cand):
                    lut_to_apply = lut_cand
                    
            if lut_to_apply:
                clean_lut = _sanitize_lut_for_ffmpeg(lut_to_apply)
                if clean_lut and os.path.exists(clean_lut):
                    clean_lut_esc = clean_lut.replace('\\', '/').replace(':', '\\:')
                    filters.append(f"lut3d='{clean_lut_esc}'")
                    
            vf_str = ",".join(filters)
            ffmpeg_bin = get_ffmpeg_path()
            
            for sp in target_still_paths:
                os.makedirs(os.path.dirname(sp), exist_ok=True)
                cmd = [
                    ffmpeg_bin,
                    "-y",
                    "-ss", f"{target_time:.3f}",
                    "-i", abs_v,
                    "-vframes", "1",
                    "-vf", vf_str,
                    "-q:v", "2",
                    sp
                ]
                res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if res.returncode == 0 and os.path.exists(sp) and os.path.getsize(sp) > 0:
                    image_written = True
        except Exception as e:
            logger.warning(f"[Thumbnail] FFmpeg extraction failed: {e}")

    # Fallback to base64 only if video extraction was not possible (e.g. still-only media, or FFmpeg failed)
    if not image_written and body.image_base64:
        try:
            import base64
            b64_str = body.image_base64
            if "," in b64_str:
                b64_str = b64_str.split(",", 1)[1]
            img_bytes = base64.b64decode(b64_str)
            for sp in target_still_paths:
                os.makedirs(os.path.dirname(sp), exist_ok=True)
                with open(sp, "wb") as f:
                    f.write(img_bytes)
            image_written = True
        except Exception as e:
            logger.warning(f"[Thumbnail] Failed writing base64 image: {e}")

    # Update metadata
    target_clip["thumbnail_time"] = target_time
    import datetime
    target_clip["thumbnail_updated_at"] = datetime.datetime.now().isoformat()
    
    # Ensure still_paths dictionary has lut1 entry
    if not isinstance(target_clip.get("still_paths"), dict):
        target_clip["still_paths"] = {}
    primary_still = list(target_still_paths)[0] if target_still_paths else target_clip.get("still_path")
    if primary_still:
        target_clip["still_paths"]["lut1"] = primary_still
        target_clip["still_path"] = primary_still
        target_clip["proxy_still_path"] = primary_still
        
    save_metadata_atomic(dest_dir, meta, "metadata.json")
    
    # Auto-regenerate reports and gallery if reports directory exists
    reports_dir = os.path.join(dest_dir, "reports")
    html_reports_dir = os.path.join(reports_dir, "HTML")
    if os.path.exists(reports_dir):
        try:
            from cli.exporters import export_gallery_report
            os.makedirs(html_reports_dir, exist_ok=True)
            export_gallery_report(clips, os.path.join(html_reports_dir, "gallery_report.html"), meta.get("project_metadata"))
            export_gallery_report(clips, os.path.join(reports_dir, "gallery_report.html"), meta.get("project_metadata"))
        except Exception as e:
            logger.debug(f"[Thumbnail] gallery regeneration notice: {e}")
    
    return {
        "ok": True,
        "clip_id": body.clip_id,
        "time_pos": target_time,
        "thumbnail_path": primary_still,
        "thumbnail_updated_at": target_clip["thumbnail_updated_at"],
        "updated_paths": list(target_still_paths)
    }


class UpdateMarksRequest(BaseModel):
    dest_dir: str
    clip_id: str
    mark_in: Optional[float] = None
    mark_out: Optional[float] = None
    mark_in_tc: Optional[str] = None
    mark_out_tc: Optional[str] = None

@app.post("/api/clip/update_marks")
async def clip_update_marks(body: UpdateMarksRequest):
    """
    Persists mark_in and mark_out points (and their timecodes) to metadata.json.
    """
    dest_dir = body.dest_dir
    meta = load_metadata_safe(dest_dir, "metadata.json")
    clips = meta.get("clips", [])
    
    target_clip = None
    bid = str(body.clip_id).strip()
    for c in clips:
        cid = str(c.get("id") or "").strip()
        cname = str(c.get("name") or "").strip()
        cing = str(c.get("ingested_path") or "").strip()
        corig = str(c.get("original_path") or "").strip()
        if (cid and cid == bid) or (cname and cname == bid) or (cing and cing == bid) or (corig and corig == bid):
            target_clip = c
            break
        # Match without extension or by filename
        if (cname and os.path.splitext(cname)[0] == bid) or (os.path.basename(cing) == bid) or (os.path.basename(corig) == bid):
            target_clip = c
            break
            
    if not target_clip:
        raise HTTPException(status_code=404, detail="Clip not found in project")
        
    target_clip["mark_in"] = body.mark_in
    target_clip["mark_out"] = body.mark_out
    target_clip["mark_in_tc"] = body.mark_in_tc
    target_clip["mark_out_tc"] = body.mark_out_tc
    
    save_metadata_atomic(dest_dir, meta, "metadata.json")
    
    return {
        "ok": True,
        "clip_id": body.clip_id,
        "mark_in": body.mark_in,
        "mark_out": body.mark_out,
        "mark_in_tc": body.mark_in_tc,
        "mark_out_tc": body.mark_out_tc
    }


@app.get("/api/color/looks")
async def color_get_looks(dest_dir: str):
    """Load all saved CDL looks from session_looks.json for a project."""
    if not _COLOR_ENGINE_AVAILABLE:
        raise HTTPException(status_code=503, detail="Color Engine module not available")
    looks = load_session_looks(dest_dir)
    return {"ok": True, "looks": looks}

@app.post("/api/color/cdl/save")
async def color_cdl_save(body: CDLSaveRequest):
    """Save or update CDL params for a clip to session_looks.json."""
    if not _COLOR_ENGINE_AVAILABLE:
        raise HTTPException(status_code=503, detail="Color Engine module not available")
    try:
        cdl = CDLParams(
            slope       = tuple(body.slope or [1.0, 1.0, 1.0]),
            offset      = tuple(body.offset or [0.0, 0.0, 0.0]),
            power       = tuple(body.power or [1.0, 1.0, 1.0]),
            saturation  = body.saturation if body.saturation is not None else 1.0,
            exposure    = body.exposure if body.exposure is not None else 0.0,
            contrast    = body.contrast if body.contrast is not None else 1.0,
            pivot       = body.pivot if body.pivot is not None else 0.18,
            temperature = body.temperature if body.temperature is not None else 0.0,
            tint        = body.tint if body.tint is not None else 0.0,
            highlights  = body.highlights if body.highlights is not None else 0.0,
            shadows     = body.shadows if body.shadows is not None else 0.0,
            clip_name   = body.clip_name or body.clip_id,
            log_format  = body.log_format or "",
            notes       = body.notes or "",
            custom_lut_name = body.custom_lut_name,
            custom_lut_path = body.custom_lut_path,
            custom_lut_mix  = body.custom_lut_mix if body.custom_lut_mix is not None else 1.0,
        )
        ok = save_session_look(body.dest_dir, body.clip_id, cdl)
        if not ok:
            raise HTTPException(status_code=500, detail="Failed to save session look")

        # Also sync metadata.json
        try:
            meta = load_metadata_safe(body.dest_dir, "metadata.json")
            target_stem = os.path.splitext(body.clip_id)[0]
            target_name = body.clip_name or body.clip_id
            for c in meta.get("clips", []):
                cid = c.get("id") or c.get("name") or ""
                cname = c.get("name") or ""
                cstem = os.path.splitext(cname)[0]
                if cid in (body.clip_id, target_name) or cname in (body.clip_id, target_name) or cstem in (body.clip_id, target_stem):
                    if cdl.is_neutral():
                        c.pop("cdl_data", None)
                        c.pop("cdl_look", None)
                    else:
                        c["cdl_data"] = cdl.to_dict()
            save_metadata_atomic(body.dest_dir, meta, "metadata.json")
        except Exception as err:
            logger.debug(f"[ColorEngine] metadata sync notice: {err}")

        updated_looks = load_session_looks(body.dest_dir)
        return {"ok": True, "clip_id": body.clip_id, "is_neutral": cdl.is_neutral(), "looks": updated_looks}
    except Exception as e:
        logger.error(f"[ColorEngine] cdl_save error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/color/batch_apply")
async def color_batch_apply(body: CDLBatchApplyRequest):
    """
    Apply a CDL look + 3D LUT to multiple clips in a project:
    - target_type="scene": all takes in that scene
    - target_type="card": all clips on that card
    - target_type="clip_ids": specific list of clip IDs / filenames
    - target_type="all": entire project
    """
    if not _COLOR_ENGINE_AVAILABLE:
        raise HTTPException(status_code=503, detail="Color Engine module not available")
    try:
        dest_dir = body.dest_dir
        meta = load_metadata_safe(dest_dir, "metadata.json")
        clips = meta.get("clips", [])
        
        target_clips = []
        target_clip_names = []

        def _episode_matches(clip) -> bool:
            """A scene number is not unique across a series; scope it to the episode."""
            wanted = str(body.episode or "").strip()
            if not wanted:
                return True
            current = str(clip.get("episode_folder") or clip.get("episode") or "").strip()
            if not current:
                return False

            def normalise(value: str) -> str:
                if value.startswith("Episode_"):
                    return value
                if value.startswith("Eps_"):
                    return f"Episode_{value[4:]}"
                return f"Episode_{value}"

            return normalise(current) == normalise(wanted)

        for c in clips:
            c_name = c.get("name", "")
            c_id = c.get("id", "")
            c_scene = str(c.get("scene", "")).strip()
            c_card = str(c.get("card", "")).strip()
            
            matched = False
            if body.target_type == "clip_ids" and (c_name in (body.clip_ids or []) or c_id in (body.clip_ids or [])):
                matched = True
            elif body.target_type == "scene" and body.scene and c_scene == str(body.scene).strip():
                matched = _episode_matches(c)
            elif body.target_type == "card" and body.card and c_card == str(body.card).strip():
                matched = True
            elif body.target_type == "all":
                matched = True
                
            if matched:
                target_clips.append(c)
                target_clip_names.append(c_name or c_id)

        resolved_lut = resolve_lut_file_path(body.custom_lut_path or body.custom_lut_name)

        cdl_dict = {
            "slope": list(body.slope or [1.0, 1.0, 1.0]),
            "offset": list(body.offset or [0.0, 0.0, 0.0]),
            "power": list(body.power or [1.0, 1.0, 1.0]),
            "saturation": body.saturation if body.saturation is not None else 1.0,
            "exposure": body.exposure if body.exposure is not None else 0.0,
            "contrast": body.contrast if body.contrast is not None else 1.0,
            "pivot": body.pivot if body.pivot is not None else 0.18,
            "temperature": body.temperature if body.temperature is not None else 0.0,
            "tint": body.tint if body.tint is not None else 0.0,
            "highlights": body.highlights if body.highlights is not None else 0.0,
            "shadows": body.shadows if body.shadows is not None else 0.0,
            "log_format": body.log_format or "",
            "notes": body.notes or "",
            "custom_lut_name": body.custom_lut_name,
            "custom_lut_path": resolved_lut or body.custom_lut_path,
            "custom_lut_mix": body.custom_lut_mix if body.custom_lut_mix is not None else 1.0,
        }

        # Build batch dictionary keyed by id, name, and stem
        batch_looks = {}
        for c in target_clips:
            c["cdl"] = cdl_dict.copy()
            c_name = c.get("name", "")
            c_id = c.get("id", "")
            stem = os.path.splitext(c_name)[0] if c_name else ""
            
            c_cdl_dict = cdl_dict.copy()
            c_cdl_dict["clip_name"] = c_name or c_id
            
            if c_name:
                batch_looks[c_name] = c_cdl_dict
            if c_id:
                batch_looks[c_id] = c_cdl_dict
            if stem:
                batch_looks[stem] = c_cdl_dict

        # Save to session_looks.json
        save_session_looks_batch(dest_dir, batch_looks)
        
        # Save to metadata.json through the atomic writer. A plain open(...,"w") can leave a
        # truncated document if the process dies, and it races a second writer.
        save_metadata_atomic(dest_dir, meta, "metadata.json")

        return {
            "ok": True,
            "applied_count": len(target_clips),
            "target_clips": target_clip_names
        }
    except Exception as e:
        logger.error(f"[ColorEngine] batch_apply error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


class MatchShotRequest(BaseModel):
    source_still: Optional[str] = None       # Path to current clip's still (source to be adjusted)
    reference_still: Optional[str] = None    # Path to reference clip's still (target look)
    source_base64: Optional[str] = None      # Live viewport frame snapshot (base64 data URL)
    reference_base64: Optional[str] = None   # Live reference frame snapshot (base64 data URL)
    log_format: Optional[str] = "arri_logc3"
    dest_dir: Optional[str] = None


@app.post("/api/color/match_shot")
async def color_match_shot(body: MatchShotRequest):
    """
    Auto Color Match: compute balanced CDL (slope, offset, power, saturation)
    that aligns the source shot's tonal distribution, black level, and chromatic balance
    to closely match the reference shot with broadcast-safe limits.
    """
    if not _COLOR_ENGINE_AVAILABLE:
        raise HTTPException(status_code=503, detail="Color Engine module not available")
    try:
        import base64
        import io
        import numpy as np
        from PIL import Image
        from cli.exporters import resolve_still

        def clean_media_path(p: str) -> str:
            if not p: return p
            norm = p.replace("\\", "/")
            if ":/" in norm:
                norm = "/" + norm.split(":/")[-1].lstrip("/")
            return norm

        def resolve_match_still(p: str, project_dir: Optional[str] = None) -> str:
            cleaned = clean_media_path(p)
            if os.path.exists(cleaned):
                return cleaned

            proj = project_dir
            if not proj:
                for marker in ["/stills/", "/ingested_raw/", "/proxies/", "/ingested_audio/"]:
                    if marker in cleaned:
                        proj = cleaned.split(marker)[0]
                        break

            res = resolve_still(cleaned, project_dir=proj)
            if res and os.path.exists(res):
                return res

            if proj:
                direct_cand = os.path.join(proj, cleaned.lstrip("/"))
                if os.path.exists(direct_cand):
                    return direct_cand
                res2 = resolve_still(cleaned, project_dir=proj)
                if res2 and os.path.exists(res2):
                    return res2

            return cleaned

        def load_image_from_source(b64_str: Optional[str], file_path: Optional[str], project_dir: Optional[str]) -> np.ndarray:
            if b64_str and "base64," in b64_str:
                raw_b64 = b64_str.split("base64,", 1)[1]
                img_data = base64.b64decode(raw_b64)
                img = Image.open(io.BytesIO(img_data)).convert("RGB")
                return np.array(img, dtype=np.float32) / 255.0

            if not file_path:
                raise ValueError("Neither base64 frame snapshot nor file path was provided")

            resolved = resolve_match_still(file_path, project_dir)
            if not os.path.exists(resolved):
                raise FileNotFoundError(f"Still image not found: {file_path}")

            img = Image.open(resolved).convert("RGB")
            return np.array(img, dtype=np.float32) / 255.0

        src_arr = load_image_from_source(body.source_base64, body.source_still, body.dest_dir)
        ref_arr = load_image_from_source(body.reference_base64, body.reference_still, body.dest_dir)

        # Exclude outer 10% margins to eliminate black letterbox bars, pillarboxes, and edge vignetting
        sh, sw, _ = src_arr.shape
        src_roi = src_arr[int(sh * 0.1):int(sh * 0.9), int(sw * 0.1):int(sw * 0.9)]
        rh, rw, _ = ref_arr.shape
        ref_roi = ref_arr[int(rh * 0.1):int(rh * 0.9), int(rw * 0.1):int(rw * 0.9)]

        # Rec.709 Luminance
        src_y = 0.2126 * src_roi[:,:,0] + 0.7152 * src_roi[:,:,1] + 0.0722 * src_roi[:,:,2]
        ref_y = 0.2126 * ref_roi[:,:,0] + 0.7152 * ref_roi[:,:,1] + 0.0722 * ref_roi[:,:,2]

        src_p02, src_p20, src_p50, src_p80, src_p98 = np.percentile(src_y, [2, 20, 50, 80, 98])
        ref_p02, ref_p20, ref_p50, ref_p80, ref_p98 = np.percentile(ref_y, [2, 20, 50, 80, 98])

        # 1. Shadow / Black Level Alignment (Offset via 2nd percentile, safe subtle range [-0.03, +0.03])
        offset_val = float(np.clip(ref_p02 - src_p02, -0.03, 0.03))
        offset = [round(offset_val, 4)] * 3

        # 2. Dynamic Range & Highlight Gain
        src_dyn = max(0.01, float(src_p98 - src_p02))
        ref_dyn = max(0.01, float(ref_p98 - ref_p02))
        gain = float(np.clip(ref_dyn / src_dyn, 0.85, 1.18))

        # 3. Chromatic Slope & White Balance (Midtones: 20th to 80th percentile)
        src_mask = (src_y >= src_p20) & (src_y <= src_p80)
        ref_mask = (ref_y >= ref_p20) & (ref_y <= ref_p80)

        src_mid_rgb = np.mean(src_roi[src_mask], axis=0) if np.any(src_mask) else np.mean(src_roi, axis=(0, 1))
        ref_mid_rgb = np.mean(ref_roi[ref_mask], axis=0) if np.any(ref_mask) else np.mean(ref_roi, axis=(0, 1))

        src_mid_y = 0.2126 * src_mid_rgb[0] + 0.7152 * src_mid_rgb[1] + 0.0722 * src_mid_rgb[2]
        ref_mid_y = 0.2126 * ref_mid_rgb[0] + 0.7152 * ref_mid_rgb[1] + 0.0722 * ref_mid_rgb[2]

        chroma_src = src_mid_rgb / (src_mid_y + 1e-5)
        chroma_ref = ref_mid_rgb / (ref_mid_y + 1e-5)
        chroma_ratio = chroma_ref / (chroma_src + 1e-5)

        raw_slope = gain * chroma_ratio
        # Normalize luminance scale of slope so it tunes color balance without runaway exposure shift
        luma_slope = 0.2126 * raw_slope[0] + 0.7152 * raw_slope[1] + 0.0722 * raw_slope[2]
        norm_slope = raw_slope * (gain / (luma_slope + 1e-5))
        slope = np.clip(norm_slope, 0.85, 1.18).round(4).tolist()

        # 4. Midtone Gamma / Curvature (Power)
        src_mid_mapped = src_p50 * gain + offset_val
        if src_mid_mapped > 0.01 and ref_p50 > 0.01:
            raw_power = float(np.log(ref_p50) / np.log(src_mid_mapped))
        else:
            raw_power = 1.0
        power_val = float(np.clip(raw_power, 0.90, 1.10))
        power = [round(power_val, 4)] * 3

        # 5. Saturation Alignment (Ratio of chroma deviations from luma)
        src_chroma_spread = float(np.mean(np.sqrt((src_roi[:,:,0] - src_y)**2 + (src_roi[:,:,2] - src_y)**2)))
        ref_chroma_spread = float(np.mean(np.sqrt((ref_roi[:,:,0] - ref_y)**2 + (ref_roi[:,:,2] - ref_y)**2)))
        sat = float(np.clip(ref_chroma_spread / (src_chroma_spread + 1e-5), 0.85, 1.20))

        # 6. Delta-E estimate: Perceptual error proxy between shots
        delta_e = float(np.sqrt(np.sum((ref_mid_rgb - src_mid_rgb) ** 2)) * 100.0)

        # Note: exposure is kept at clean 0.0 to prevent double-scaling with CDL parameters!
        logger.info(f"[MatchShot] balanced slope={slope} offset={offset} power={power} sat={sat:.2f} ΔE={delta_e:.2f}")

        return {
            "ok": True,
            "slope": slope,
            "offset": offset,
            "power": power,
            "exposure": 0.0,
            "saturation": round(sat, 3),
            "delta_e": round(delta_e, 2)
        }
    except Exception as e:
        logger.error(f"[MatchShot] Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

def resolve_lut_file_path(path_or_name: Optional[str]) -> Optional[str]:
    """Robust resolution of 3D LUT paths across absolute, library, Custom, and bundled directories."""
    if not path_or_name or str(path_or_name).strip() in ("", "none", "null", "undefined"):
        return None
    p = str(path_or_name).strip()
    
    # 1. Absolute path check
    if os.path.isabs(p) and os.path.exists(p):
        return p
        
    lib_dir = get_lut_library_dir()
    
    # 2. Direct relative path under lib_dir
    cand1 = os.path.join(lib_dir, p)
    if os.path.exists(cand1):
        return cand1
        
    # 3. Inside lib_dir/Custom/
    cand2 = os.path.join(lib_dir, "Custom", p)
    if os.path.exists(cand2):
        return cand2
        
    # 4. Search by basename across lib_dir tree
    base = os.path.basename(p)
    if os.path.exists(lib_dir):
        for root, _, files in os.walk(lib_dir):
            if base in files:
                return os.path.join(root, base)
                
    # 5. Bundled technical LUTs
    root_proj = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    bundled_cand = os.path.join(root_proj, "frontend", "public", "luts", p)
    if os.path.exists(bundled_cand):
        return bundled_cand
    bundled_base = os.path.join(root_proj, "frontend", "public", "luts", base)
    if os.path.exists(bundled_base):
        return bundled_base
        
    return None

@app.post("/api/color/cdl/export")
async def color_cdl_export(body: CDLExportRequest):
    """Generate and save a .cdl XML file to the project folder."""
    if not _COLOR_ENGINE_AVAILABLE:
        raise HTTPException(status_code=503, detail="Color Engine module not available")
    try:
        cdl = CDLParams(
            slope       = tuple(body.slope or [1.0, 1.0, 1.0]),
            offset      = tuple(body.offset or [0.0, 0.0, 0.0]),
            power       = tuple(body.power or [1.0, 1.0, 1.0]),
            saturation  = body.saturation if body.saturation is not None else 1.0,
            exposure    = body.exposure if body.exposure is not None else 0.0,
            contrast    = body.contrast if body.contrast is not None else 1.0,
            pivot       = body.pivot if body.pivot is not None else 0.18,
            temperature = body.temperature if body.temperature is not None else 0.0,
            tint        = body.tint if body.tint is not None else 0.0,
            highlights  = body.highlights if body.highlights is not None else 0.0,
            shadows     = body.shadows if body.shadows is not None else 0.0,
            clip_name   = body.clip_name or body.clip_id,
            log_format  = body.log_format or "",
            curves      = body.curves,
        )
        safe_name = (body.clip_name or body.clip_id).replace("/", "_").replace(" ", "_")
        dest = body.dest_dir or os.path.expanduser("~/Movies/LoaderFlow_Exports")
        
        custom_fn = ""
        if body.custom_export_name and body.custom_export_name.strip():
            custom_fn = re.sub(r'[^a-zA-Z0-9_\-\.]', '_', body.custom_export_name.strip())
            if not custom_fn.lower().endswith('.cdl'):
                custom_fn += ".cdl"
        out_fn = custom_fn if custom_fn else f"{safe_name}.cdl"
        out_path = os.path.join(dest, "cdl_exports", out_fn)
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        export_cdl_file(cdl, out_path)
        return {"ok": True, "path": out_path, "filename": out_fn}
    except Exception as e:
        logger.error(f"[ColorEngine] cdl_export error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/color/lut/export_cube")
async def color_lut_export_cube(body: CDLExportRequest):
    """Generate and save a .cube 3D LUT file (ASC CDL + Color Curves baked) to the project folder and LoaderFlow User_Graded Library."""
    if not _COLOR_ENGINE_AVAILABLE:
        raise HTTPException(status_code=503, detail="Color Engine module not available")
    try:
        size = body.lut_size if body.lut_size in (17, 33, 65) else 33
        
        # Robust resolution of custom base 3D LUT
        resolved_lut_path = resolve_lut_file_path(body.custom_lut_path or body.custom_lut_name)

        cdl = CDLParams(
            slope           = tuple(body.slope or [1.0, 1.0, 1.0]),
            offset          = tuple(body.offset or [0.0, 0.0, 0.0]),
            power           = tuple(body.power or [1.0, 1.0, 1.0]),
            saturation      = body.saturation if body.saturation is not None else 1.0,
            exposure        = body.exposure if body.exposure is not None else 0.0,
            contrast        = body.contrast if body.contrast is not None else 1.0,
            pivot           = body.pivot if body.pivot is not None else 0.18,
            temperature     = body.temperature if body.temperature is not None else 0.0,
            tint            = body.tint if body.tint is not None else 0.0,
            highlights      = body.highlights if body.highlights is not None else 0.0,
            shadows         = body.shadows if body.shadows is not None else 0.0,
            clip_name       = body.clip_name or body.clip_id,
            notes           = body.notes or "",
            log_format      = body.log_format or "",
            custom_lut_name = body.custom_lut_name,
            custom_lut_path = resolved_lut_path,
            custom_lut_mix  = body.custom_lut_mix if body.custom_lut_mix is not None else 1.0,
            curves          = body.curves,
        )
        safe_name = (body.clip_name or body.clip_id).replace("/", "_").replace(" ", "_")
        dest = body.dest_dir or os.path.expanduser("~/Movies/LoaderFlow_Exports")
        
        custom_fn = ""
        if body.custom_export_name and body.custom_export_name.strip():
            custom_fn = re.sub(r'[^a-zA-Z0-9_\-\.]', '_', body.custom_export_name.strip())
            if not custom_fn.lower().endswith('.cube'):
                custom_fn += f"_{size}pt.cube"
        elif body.notes and body.notes.strip():
            clean_notes = re.sub(r'[^a-zA-Z0-9_\-]', '_', body.notes.strip())[:32].strip('_')
            if clean_notes:
                custom_fn = f"{safe_name}_{clean_notes}_{size}pt.cube"
                
        out_fn = custom_fn if custom_fn else f"{safe_name}_{size}pt.cube"
        out_path = os.path.join(dest, "cdl_exports", out_fn)
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        export_cube_file(cdl, out_path, size=size)

        # Also automatically save copy to LoaderFlow User_Graded LUT library
        user_lib_path = ""
        lib_rel_name = ""
        try:
            lib_dir = get_lut_library_dir()
            # If Custom subfolder exists, save into Custom/User_Graded for nested picker compatibility
            custom_dir = os.path.join(lib_dir, "Custom")
            if os.path.exists(custom_dir):
                user_graded_dir = os.path.join(custom_dir, "User_Graded")
                lib_rel_name = f"Custom/User_Graded/{out_fn}"
            else:
                user_graded_dir = os.path.join(lib_dir, "User_Graded")
                lib_rel_name = f"User_Graded/{out_fn}"
                
            os.makedirs(user_graded_dir, exist_ok=True)
            user_lib_path = os.path.join(user_graded_dir, out_fn)
            shutil.copy2(out_path, user_lib_path)
        except Exception as copy_err:
            logger.warning(f"Could not copy LUT to User_Graded library: {copy_err}")

        return {
            "ok": True,
            "path": out_path,
            "filename": out_fn,
            "library_path": user_lib_path,
            "library_name": lib_rel_name or os.path.basename(out_path),
            "lut_size": size
        }
    except Exception as e:
        logger.error(f"[ColorEngine] lut_export_cube error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

class BRAWExportRequest(BaseModel):
    dest_dir: str
    clip_id: str
    clip_name: Optional[str] = ""
    ingested_path: Optional[str] = ""
    slope: Optional[List[float]] = [1.0, 1.0, 1.0]
    offset: Optional[List[float]] = [0.0, 0.0, 0.0]
    power: Optional[List[float]] = [1.0, 1.0, 1.0]
    saturation: Optional[float] = 1.0
    exposure: Optional[float] = 0.0
    contrast: Optional[float] = 1.0
    pivot: Optional[float] = 0.18
    temperature: Optional[float] = 0.0
    tint: Optional[float] = 0.0
    highlights: Optional[float] = 0.0
    shadows: Optional[float] = 0.0
    log_format: Optional[str] = ""
    iso: Optional[int] = 800
    kelvin: Optional[int] = 5600

@app.post("/api/color/braw/export_sidecar")
async def color_braw_export_sidecar(body: BRAWExportRequest):
    """
    Generate and save a .sidecar file for Blackmagic RAW footage.
    Places the .sidecar file both:
    1. Directly beside the ingested RAW master (for automatic DaVinci Resolve Camera RAW conforming)
    2. In dest_dir/cdl_exports/ for delivery handoff.
    """
    if not _COLOR_ENGINE_AVAILABLE:
        raise HTTPException(status_code=503, detail="Color Engine module not available")
    try:
        cdl = CDLParams(
            slope       = tuple(body.slope or [1.0, 1.0, 1.0]),
            offset      = tuple(body.offset or [0.0, 0.0, 0.0]),
            power       = tuple(body.power or [1.0, 1.0, 1.0]),
            saturation  = body.saturation if body.saturation is not None else 1.0,
            exposure    = body.exposure if body.exposure is not None else 0.0,
            contrast    = body.contrast if body.contrast is not None else 1.0,
            pivot       = body.pivot if body.pivot is not None else 0.18,
            temperature = body.temperature if body.temperature is not None else 0.0,
            tint        = body.tint if body.tint is not None else 0.0,
            highlights  = body.highlights if body.highlights is not None else 0.0,
            shadows     = body.shadows if body.shadows is not None else 0.0,
            clip_name   = body.clip_name or body.clip_id,
            log_format  = body.log_format or "bmd_gen5",
        )
        safe_name = (body.clip_name or body.clip_id).replace("/", "_").replace(" ", "_")
        
        written_paths = []
        
        # 1. Write next to master ingested RAW if path exists
        if body.ingested_path and os.path.exists(body.ingested_path):
            base_raw = os.path.splitext(body.ingested_path)[0]
            raw_sidecar = f"{base_raw}.sidecar"
            export_braw_sidecar_file(cdl, raw_sidecar, iso=body.iso or 800, kelvin=body.kelvin or 5600)
            written_paths.append(raw_sidecar)
            
        # 2. Write to project cdl_exports directory
        out_path = os.path.join(body.dest_dir, "cdl_exports", f"{safe_name}.sidecar")
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        export_braw_sidecar_file(cdl, out_path, iso=body.iso or 800, kelvin=body.kelvin or 5600)
        written_paths.append(out_path)

        return {"ok": True, "path": written_paths[0] if written_paths else out_path, "all_paths": written_paths}
    except Exception as e:
        logger.error(f"[ColorEngine] braw_export_sidecar error: {e}")
        raise HTTPException(status_code=500, detail=str(e))



# ─── Cross-process project lock (shared with SpeedFlow) ──────────────────────
# Lock directory: <project>/.flow_metadata.lock/
# Owner file: .flow_metadata.lock/owner.json
# {
#   "pid": 1234,
#   "host": "hostname",
#   "actor": "LoaderFlow" | "SpeedFlow",
#   "acquired_at": 1790000000
# }
# Stale after 120 seconds. Compatible with SpeedFlow's ProjectLock.

import socket
import errno

LOCK_DIR_NAME = ".flow_metadata.lock"
LOCK_STALE_AFTER = 120  # seconds

class LockOwner:
    def __init__(self, pid: int, host: str, actor: str, acquired_at: int):
        self.pid = pid
        self.host = host
        self.actor = actor
        self.acquired_at = acquired_at
    
    def to_dict(self):
        return {
            "pid": self.pid,
            "host": self.host,
            "actor": self.actor,
            "acquired_at": self.acquired_at
        }
    
    @classmethod
    def from_dict(cls, d: dict):
        return cls(
            pid=d.get("pid", 0),
            host=d.get("host", ""),
            actor=d.get("actor", ""),
            acquired_at=d.get("acquired_at", 0)
        )

def _get_lock_dir(dest_dir: str) -> str:
    return os.path.join(dest_dir, LOCK_DIR_NAME)

def _read_owner(lock_dir: str) -> Optional[LockOwner]:
    owner_path = os.path.join(lock_dir, "owner.json")
    try:
        with open(owner_path, "r", encoding="utf-8") as f:
            return LockOwner.from_dict(json.load(f))
    except Exception:
        return None

def _is_lock_stale(lock_dir: str) -> bool:
    owner = _read_owner(lock_dir)
    now = int(time.time())
    if owner:
        if now - owner.acquired_at > LOCK_STALE_AFTER:
            return True
    # Fallback: check directory mtime
    try:
        stat = os.stat(lock_dir)
        if now - int(stat.st_mtime) > LOCK_STALE_AFTER:
            return True
    except Exception:
        pass
    return False

def _describe_owner(lock_dir: str) -> str:
    owner = _read_owner(lock_dir)
    if owner:
        return f"{owner.actor} (pid {owner.pid}, host {owner.host}, since {owner.acquired_at})"
    return "an unknown writer"

def _acquire_project_lock(dest_dir: str, actor: str = "LoaderFlow", timeout_sec: float = 5.0):
    """
    Acquire the cross-process project lock.
    Returns lock_dir path on success, None on failure (timeout).
    """
    lock_dir = _get_lock_dir(dest_dir)
    deadline = time.time() + timeout_sec
    
    while True:
        try:
            os.makedirs(lock_dir, exist_ok=False)
            # Lock directory created - write owner.json
            owner = LockOwner(
                pid=os.getpid(),
                host=socket.gethostname(),
                actor=actor,
                acquired_at=int(time.time())
            )
            owner_path = os.path.join(lock_dir, "owner.json")
            with open(owner_path, "w", encoding="utf-8") as f:
                json.dump(owner.to_dict(), f)
            return lock_dir
        except OSError as e:
            if e.errno == errno.EEXIST:
                # Lock exists - check if stale
                if _is_lock_stale(lock_dir):
                    print(f"[Lock] Breaking stale lock held by {_describe_owner(lock_dir)}")
                    try:
                        shutil.rmtree(lock_dir)
                    except Exception:
                        pass
                    continue
                if time.time() >= deadline:
                    print(f"[Lock] Timeout waiting for lock held by {_describe_owner(lock_dir)}")
                    return None
                time.sleep(0.025)  # 25ms retry
            else:
                raise

def _release_project_lock(lock_dir: Optional[str]):
    """Release the project lock by removing the lock directory."""
    if lock_dir and os.path.exists(lock_dir):
        try:
            shutil.rmtree(lock_dir)
        except Exception:
            pass

# Backward-compatible process-local lock (for non-project operations)
metadata_lock = threading.Lock()

class PowerAssertionGuard:
    """
    Prevents macOS from entering idle sleep / system sleep / disk sleep during critical operations
    (Ingest, Transcode, Audio Sync, Delivery Export) using native Apple caffeinate.
    Thread-safe reference counting: caffeinate stays active as long as at least 1 job is running.
    """
    _proc = None
    _active_count = 0
    _lock = threading.Lock()

    @classmethod
    def acquire(cls, job_name: str = "Task"):
        with cls._lock:
            cls._active_count += 1
            if not sys.platform.startswith("darwin"):
                return
            if cls._proc is None or cls._proc.poll() is not None:
                try:
                    # -i: prevent idle sleep, -m: prevent disk sleep, -s: prevent system sleep on AC
                    cls._proc = subprocess.Popen(
                        ["/usr/bin/caffeinate", "-i", "-m", "-s"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True
                    )
                    print(f"[PowerGuard] macOS Caffeinate Sleep Prevention ACTIVATED for {job_name} (pid={cls._proc.pid})")
                except Exception as e:
                    print(f"[PowerGuard] Notice: Could not start caffeinate: {e}", file=sys.stderr)

    @classmethod
    def release(cls, job_name: str = "Task"):
        with cls._lock:
            cls._active_count = max(0, cls._active_count - 1)
            if not sys.platform.startswith("darwin"):
                return
            if cls._active_count == 0 and cls._proc is not None:
                try:
                    if cls._proc.poll() is None:
                        cls._proc.terminate()
                        try:
                            cls._proc.wait(timeout=1.0)
                        except subprocess.TimeoutExpired:
                            cls._proc.kill()
                    print(f"[PowerGuard] macOS Caffeinate Sleep Prevention RELEASED ({job_name} ended)")
                except Exception as e:
                    print(f"[PowerGuard] Notice: Error releasing caffeinate: {e}", file=sys.stderr)
                finally:
                    cls._proc = None

@atexit.register
def _cleanup_power_guard():
    if PowerAssertionGuard._proc is not None:
        try:
            PowerAssertionGuard._proc.terminate()
        except Exception:
            pass

def save_metadata_atomic(dest_dir: str, data: dict, filename: str = "metadata.json") -> bool:
    """
    Cross-process, crash-resilient atomic writer for metadata.json and audio_metadata.json.
    Uses a lock directory (.flow_metadata.lock/) with owner.json to coordinate with SpeedFlow.
    """
    if isinstance(data, str) and isinstance(filename, dict):
        filename, data = data, filename
    if not dest_dir or not isinstance(data, dict):
        return False
    try:
        os.makedirs(dest_dir, exist_ok=True)
        target_path = os.path.join(dest_dir, filename)
        
        # Acquire cross-process lock
        lock = _acquire_project_lock(dest_dir, actor="LoaderFlow", timeout_sec=5)
        if lock is None:
            return False
        
        try:
            # Write to unique temp file
            tmp_path = os.path.join(dest_dir, f".{filename}.tmp_{os.getpid()}_{threading.get_ident()}_{int(time.time()*1000)}")
            
            # Backup existing file
            if os.path.exists(target_path):
                try:
                    bak_path = target_path + ".bak"
                    shutil.copy2(target_path, bak_path)
                except Exception:
                    pass
            
            # Write temp file with sync
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=4, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            
            # Atomic replace
            os.replace(tmp_path, target_path)
            return True
        finally:
            # Release lock
            _release_project_lock(lock)
    except Exception as e:
        print(f"[Error] Failed to atomically save {filename} at {dest_dir}: {e}", file=sys.stderr)
        try:
            if 'tmp_path' in locals() and os.path.exists(tmp_path):
                os.remove(tmp_path)
        except Exception:
            pass
        return False

def load_metadata_safe(dest_dir: str, filename: str = "metadata.json") -> dict:
    """
    Thread-safe reader for metadata.json and audio_metadata.json with corrupt-file resilience.
    """
    if not dest_dir:
        return {"project_metadata": {}, "clips": []}
    target_path = os.path.join(dest_dir, filename)
    if not os.path.exists(target_path):
        return {"project_metadata": {}, "clips": []}
    
    with metadata_lock:
        try:
            with open(target_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"[Warning] Failed to read {filename} at {dest_dir}: {e}", file=sys.stderr)
            # Try reading backup if main is corrupted
            bak_path = target_path + ".bak"
            if os.path.exists(bak_path):
                try:
                    with open(bak_path, "r", encoding="utf-8") as bf:
                        print(f"[Notice] Recovering from {filename}.bak at {dest_dir}")
                        return json.load(bf)
                except Exception:
                    pass
            return {"project_metadata": {}, "clips": []}

def get_canonical_project_prefix(dest_dir: str, pm: dict = None, req_prefix: str = None) -> str:
    """
    Guarantees consistent canonical project prefix extraction.
    Checks explicit req_prefix -> project_metadata (project_prefix / project_code) -> directory name heuristic.
    """
    if req_prefix and req_prefix.strip():
        return req_prefix.strip()
    if pm is None:
        try:
            data = load_metadata_safe(dest_dir, "metadata.json")
            pm = data.get("project_metadata", {})
        except Exception:
            pm = {}
    prefix = (pm.get("project_prefix") or pm.get("project_code") or "").strip()
    if not prefix and dest_dir:
        folder_name = os.path.basename(os.path.normpath(dest_dir))
        if "_" in folder_name:
            cand = folder_name.split("_")[0].strip()
            if cand and len(cand) <= 8 and cand.isupper():
                prefix = cand
    return prefix


try:
    from api.config_manager import router as config_router, get_config, save_config
    app.include_router(config_router)
except ImportError:
    try:
        from config_manager import router as config_router, get_config, save_config
        app.include_router(config_router)
    except ImportError as e:
        print(f"Warning: Failed to import config_manager router: {e}")
        def get_config(): return {}
        def save_config(c): pass

try:
    from api.decklink_manager import router as decklink_router
    app.include_router(decklink_router)
except ImportError:
    try:
        from decklink_manager import router as decklink_router
        app.include_router(decklink_router)
    except Exception as e:
        print(f"Warning: DeckLink router not loaded: {e}")

try:
    from api.observer_manager import router as observer_router, get_observer_portal_html
    app.include_router(observer_router)
    @app.get("/observer", response_class=HTMLResponse)
    def serve_observer():
        return get_observer_portal_html()
except ImportError:
    try:
        from observer_manager import router as observer_router, get_observer_portal_html
        app.include_router(observer_router)
        @app.get("/observer", response_class=HTMLResponse)
        def serve_observer():
            return get_observer_portal_html()
    except Exception as e:
        print(f"Warning: Observer router not loaded: {e}")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Ensure FFmpeg is available
add_ffmpeg_to_path()

def init_lut_directories():
    if sys.platform == "darwin":
        base_dir = os.path.expanduser("~/Movies/LoaderFlow_LUTs")
    else:
        base_dir = os.path.expanduser("~/Videos/LoaderFlow_LUTs")
    brands = {
        "ARRI": "Expected filenames must contain 'logc' or 'logc3' or 'logc4'.\nExample: ARRI_LogC3_to_Rec709.cube",
        "BLACKMAGIC": "Expected filenames must contain 'film'.\nExample: Blackmagic_Film_to_Video.cube",
        "RED": "Expected filenames must contain 'log3g10'.\nExample: RED_Log3G10_to_Rec709.cube",
        "SONY": "Expected filenames must contain 'slog3' AND 'sgamut3cine' (or 'sgamut3').\nExample: Sony_SLog3_SGamut3.Cine_to_Rec709.cube",
        "CANON": "Expected filenames must contain 'clog' or 'clog2' or 'clog3'.\nExample: Canon_CLog3_to_Rec709.cube",
        "PANASONIC": "Expected filenames must contain 'vlog'.\nExample: Panasonic_VLog_to_Rec709.cube",
        "DJI": "Expected filenames must contain 'dlog' or 'dlog-m'.\nExample: DJI_DLogM_to_Rec709.cube",
        "FUJIFILM": "Expected filenames must contain 'flog' or 'flog2'.\nExample: Fujifilm_FLog2_to_Rec709.cube",
        "NIKON": "Expected filenames must contain 'nlog'.\nExample: Nikon_NLog_to_Rec709.cube",
        "GOPRO": "Expected filenames must contain 'gopro' or 'protune'.\nExample: GoPro_Flat_to_Rec709.cube",
        "User_Graded": "User graded custom 3D LUTs exported from LoaderFlow Live Inspector / Look Lab.\nExample: Scene1_Hero_33pt.cube",
        "Custom": "For any other custom LUTs."
    }
    os.makedirs(base_dir, exist_ok=True)
    for brand, readme_text in brands.items():
        brand_dir = os.path.join(base_dir, brand)
        os.makedirs(brand_dir, exist_ok=True)
        readme_path = os.path.join(brand_dir, "README.txt")
        if not os.path.exists(readme_path):
            with open(readme_path, "w") as f:
                f.write(f"LoaderFlow - Auto-CST LUT for {brand} Cameras\n")
                f.write("=" * 50 + "\n")
                f.write(readme_text + "\n")

    # Auto-seed mathematical factory preset IDTs
    import shutil
    base_presets = None
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidate = os.path.join(sys._MEIPASS, "presets", "LoaderFlow_LUTs")
        if os.path.exists(candidate):
            base_presets = candidate
    if not base_presets:
        candidate = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "presets", "LoaderFlow_LUTs")
        if os.path.exists(candidate):
            base_presets = candidate

    if base_presets and os.path.exists(base_presets):
        for root, _, files in os.walk(base_presets):
            rel_dir = os.path.relpath(root, base_presets)
            dest_dir = os.path.join(base_dir, rel_dir) if rel_dir != "." else base_dir
            os.makedirs(dest_dir, exist_ok=True)
            for f in files:
                if f.lower().endswith((".cube", ".dat", ".3dl")) and not f.startswith("._"):
                    src_file = os.path.join(root, f)
                    dest_file = os.path.join(dest_dir, f)
                    if not os.path.exists(dest_file):
                        try:
                            shutil.copy2(src_file, dest_file)
                        except Exception:
                            pass

init_lut_directories()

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

class ExportReportRequest(BaseModel):
    dest_dir: str
    report_type: str  # "pdf", "html", "csv", "xml_fcp", "xml_premiere"
    project_prefix: Optional[str] = None
    project_title: Optional[str] = None
    project_type: Optional[str] = "movie"
    director: Optional[str] = None
    dop: Optional[str] = None
    ph_studio: Optional[str] = None
    editor: Optional[str] = None
    loader: Optional[str] = None
    shoot_date: Optional[str] = None
    location: Optional[str] = None
    clips: Optional[list] = None

@app.post("/api/reports/export")
async def api_export_report(body: ExportReportRequest):
    """Trigger report generation based on report_type."""
    try:
        dest_dir = body.dest_dir
        # Load current project clips if not provided in request
        if not body.clips:
            meta = load_metadata_safe(dest_dir, "metadata.json")
            clips = meta.get("clips", [])
        else:
            clips = body.clips

        pm = {
            "project_title": body.project_title or "",
            "project_type": body.project_type or "movie",
            "director": body.director or "",
            "dop": body.dop or "",
            "ph_studio": body.ph_studio or "",
            "editor": body.editor or "",
            "loader": body.loader or "",
            "shoot_date": body.shoot_date or "",
            "location": body.location or "",
        }

        # Map report types to exporter functions
        reports_dir = os.path.join(dest_dir, "reports")
        
        if body.report_type == "pdf":
            out_path = os.path.join(reports_dir, "PDF", "DIT_Report.pdf")
            export_pdf_report(clips, out_path, pm)
        elif body.report_type == "html":
            out_path = os.path.join(reports_dir, "HTML", "shoot_list_report.html")
            export_html_report(clips, out_path, pm)
        elif body.report_type == "csv":
            out_path = os.path.join(reports_dir, "CSV", "report.csv")
            export_csv(clips, out_path, pm)
        elif body.report_type == "xml_fcp":
            out_path = os.path.join(reports_dir, "NLE", "timeline.fcpxml")
            export_fcpxml(clips, out_path)
        elif body.report_type == "xml_premiere":
            out_path = os.path.join(reports_dir, "NLE", "timeline.xml")
            export_premiere_xml(clips, out_path)
        else:
            raise HTTPException(status_code=400, detail=f"Unsupported report type: {body.report_type}")

        return {"ok": True, "path": out_path}
    except Exception as e:
        logger.error(f"[ReportExport] Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

class PathRequest(BaseModel):
    path: str

class OptimizeStillsRequest(BaseModel):
    dest_dir: str

# ─────────────────────────────────────────────
# License / DRM Endpoints
# ─────────────────────────────────────────────
from fastapi import Depends
from cli.license_manager import get_license_status, install_license

class LicenseActivateRequest(BaseModel):
    lic_path: str

def verify_license_access():
    try:
        status = get_license_status()
        if status and status.get("is_trial") and status.get("trial_expired"):
            raise HTTPException(status_code=403, detail="TRIAL_EXPIRED")
    except HTTPException:
        raise
    except Exception as e:
        logger.warning(f"License verification check fallback: {e}")
        return True
    return True

@app.get("/api/license/status")
def api_license_status():
    return get_license_status()

@app.post("/api/license/activate")
def api_license_activate(req: LicenseActivateRequest):
    success, msg = install_license(req.lic_path)
    if not success:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "ok", "message": msg}

@app.post("/api/license/pick_and_activate")
def api_license_pick_and_activate():
    from cli.utils import native_choose_file
    lic_path = native_choose_file(
        prompt="Select LoaderFlow License File (.lic)",
        allowed_extensions=["lic"]
    )
    if lic_path:
        success, msg = install_license(lic_path)
        if not success:
            raise HTTPException(status_code=400, detail=msg)
        return {"status": "ok", "message": msg}
    return {"status": "cancelled", "message": "No file selected"}

@app.post("/api/system/open_in_finder")
def open_in_finder(req: PathRequest):
    if not os.path.exists(req.path):
        raise HTTPException(status_code=404, detail="Path not found")
        
    import subprocess
    try:
        if sys.platform == "darwin":
            subprocess.run(["open", "-R", req.path])
        elif sys.platform == "win32":
            subprocess.run(f'explorer /select,"{os.path.normpath(req.path)}"', shell=True)
        else:
            subprocess.run(["xdg-open", os.path.dirname(req.path)])
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    return {"status": "ok"}

class IngestRequest(BaseModel):
    src_dirs: Optional[List[str]] = None
    src_dir: Optional[str] = None
    dest_dirs: List[str]
    project_title: Optional[str] = None
    project_type: Optional[str] = "movie"
    episode: Optional[str] = None
    project_code: Optional[str] = None
    director: Optional[str] = None
    dop: Optional[str] = None
    ph_studio: Optional[str] = None
    editor: Optional[str] = None
    loader: Optional[str] = None
    shoot_date: Optional[str] = None
    location: Optional[str] = None
    ingest_type: str = "camera"
    card_names: list[str] = []
    card_name: Optional[str] = None
    quick_mode: bool = False
    force_overwrite: bool = False
    backup_dirs: Optional[List[str]] = None
    copy_card_structure: bool = False

class TranscodeRequest(BaseModel):
    dest_dir: str
    lut: Optional[str] = None
    lut2: Optional[str] = None
    engine: str = "ffmpeg"
    project_type: Optional[str] = "movie"
    project_title: Optional[str] = None
    episode: Optional[str] = None
    burn_in_metadata: bool = False
    director: Optional[str] = None
    dop: Optional[str] = None
    ph_studio: Optional[str] = None
    editor: Optional[str] = None
    loader: Optional[str] = None
    shoot_date: Optional[str] = None
    location: Optional[str] = None
    rename_proxy: Optional[bool] = False
    rename_template: Optional[str] = "{prefix}_{basename}_SC{scene}_SH{shot}"
    quality: Optional[str] = "proxy"
    resolution: Optional[str] = "same"
    thermal_safe: Optional[bool] = True
    proxy_structure: Optional[str] = "flat"
    stills_structure: Optional[str] = "flat"
    skip_existing: Optional[bool] = True
    selected_cards: Optional[List[str]] = None
    card_lut_map: Optional[dict] = {}
    embed_sync_audio: bool = True

class TranscodeSingleRequest(BaseModel):
    src_file: str
    dest_dir: str
    lut: Optional[str] = None
    engine: str = "ffmpeg"
    quality: Optional[str] = "proxy"
    resolution: Optional[str] = "1080p"
    rename_proxy: Optional[bool] = False
    rename_template: Optional[str] = "{prefix}_{basename}_SC{scene}_SH{shot}"
    thermal_safe: Optional[bool] = False
    burn_in_metadata: Optional[bool] = False
    embed_sync_audio: bool = True

class CancelRequest(BaseModel):
    job_id: str

class FcpExportRequest(BaseModel):
    dest_dir: str
    project_prefix: Optional[str] = None
    project_title: Optional[str] = None
    project_type: Optional[str] = "movie"
    director: Optional[str] = None
    dop: Optional[str] = None
    ph_studio: Optional[str] = None
    editor: Optional[str] = None
    loader: Optional[str] = None
    shoot_date: Optional[str] = None
    location: Optional[str] = None
    clips: Optional[list] = None
    card_lut_map: Optional[dict] = {}
    skip_existing: Optional[bool] = True

class ExportFCPRequest(BaseModel):
    dest_dir: str
    target_dir: str

class ExportDeliveryRequest(BaseModel):
    dest_dir: str
    target_dir: str
    report_type: str
    report_date: Optional[str] = None
    episode_filter: Optional[str] = None
    scene_filter: Optional[str] = None
    card_filter: Optional[str] = None
    copy_raw: bool = True
    copy_proxy: bool = True
    copy_stills: bool = True
    copy_nle: bool = True
    rename_proxy: bool = False
    rename_template: Optional[str] = "{prefix}_{basename}_SC{scene}_SH{shot}"


class DeleteClipRequest(BaseModel):
    dest_dir: str
    clip_id: str
    card: Optional[str] = None

class TagRequest(BaseModel):
    dest_dir: str
    clip_id: str
    target_card: Optional[str] = None
    card: Optional[str] = None
    scene: Optional[str] = None
    shot: Optional[str] = None
    isolate_shot: Optional[bool] = None
    take: Optional[str] = None
    rating: Optional[str] = None
    notes: Optional[str] = None
    is_ot: Optional[bool] = None
    int_ext: Optional[str] = None
    location: Optional[str] = None
    shoot_date: Optional[str] = None
    episode: Optional[str] = None

class MoveClipRequest(BaseModel):
    source_dir: str
    target_dir: str
    clip_ids: list[str]

class CommitRequest(BaseModel):
    dest_dir: str
    # If true, also move root Inbox/ variant to proper locations
    promote_root_inbox: bool = True
    # If true, skip clips that are already in correct location
    skip_committed: bool = True

class InitProjectRequest(BaseModel):
    target_dir: str
    project_metadata: dict

class CreateEpisodeRequest(BaseModel):
    current_dest_dir: str
    episode_number: str

class PreviewStillsRequest(BaseModel):
    dest_dir: str
    lut: Optional[str] = None
    lut2: Optional[str] = None
    project_type: str = "movie"
    stills_structure: str = "by_card"
    selected_cards: list[str] = []
    card_lut_map: Optional[dict] = None
    skip_existing: bool = False
    clip_name: Optional[str] = None


@app.post("/api/transcode/cancel")
def cancel_transcode(req: CancelRequest):
    if req.job_id in job_cancel_events:
        job_cancel_events[req.job_id].set()
        return {"status": "cancelled"}
    return {"status": "not_found"}

class ScanRootRequest(BaseModel):
    target_dir: str

@app.post("/api/project/scan_root")
def scan_project_root(req: ScanRootRequest):
    target_dir = req.target_dir
    if not os.path.isdir(target_dir):
        return {"projects": []}
    
    projects = []
    
    # 1. Check if the root folder itself is a project (Movie)
    root_metadata_path = os.path.join(target_dir, "metadata.json")
    if os.path.isfile(root_metadata_path):
        try:
            data = load_metadata_safe(target_dir, "metadata.json")
            pm = data.get("project_metadata", {})
            projects.append({
                "title": pm.get("project_title", os.path.basename(target_dir)),
                "path": target_dir,
                "type": pm.get("project_type", "movie")
            })
            # If root has metadata, it's a standalone project, return it immediately
            return {"projects": projects}
        except Exception:
            pass
            
    # 2. If root has no metadata, scan immediate subdirectories (legacy separate projects).
    # A series is one root metadata.json with Episode_N folders inside each card; it is not a
    # parent folder of per-episode metadata files. `speedflow/` is SF's tree and is never a
    # LoaderFlow project.
    try:
        subdirs = [
            os.path.join(target_dir, d)
            for d in os.listdir(target_dir)
            if os.path.isdir(os.path.join(target_dir, d))
            and d not in ("speedflow", ".git", "__pycache__", "node_modules")
            and not d.startswith(".")
        ]
        for d in sorted(subdirs):
            meta_path = os.path.join(d, "metadata.json")
            if os.path.isfile(meta_path):
                try:
                    data = load_metadata_safe(d, "metadata.json")
                    pm = data.get("project_metadata", {})
                    projects.append({
                        "title": pm.get("project_title", os.path.basename(d)),
                        "path": d,
                        "type": pm.get("project_type", "series")
                    })
                except Exception:
                    pass
    except Exception:
        pass
        
    return {"projects": projects}

@app.get("/api/fs/disk_usage")
def get_disk_usage(path: str):
    if not path or not os.path.exists(path):
        raise HTTPException(status_code=404, detail="Path does not exist")
    try:
        usage = shutil.disk_usage(path)
        return {
            "path": path,
            "total": usage.total,
            "used": usage.used,
            "free": usage.free,
            "percent": round((usage.used / usage.total) * 100, 1) if usage.total > 0 else 0
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/fs/list")
def list_fs(path: str = ""):
    if not path:
        if sys.platform.startswith("win"):
            # Default to drives on Windows
            import string
            from ctypes import windll
            drives = []
            bitmask = windll.kernel32.GetLogicalDrives()
            for letter in string.ascii_uppercase:
                if bitmask & 1:
                    drives.append(f"{letter}:\\")
                bitmask >>= 1
            return {"current_path": "", "items": [{"name": d, "path": d, "is_dir": True} for d in drives]}
        else:
            # macOS / Linux default entry points
            items = []
            home = os.path.expanduser("~")
            if os.path.exists(home):
                items.append({"name": "Home Folder", "path": home.replace('\\', '/'), "is_dir": True})
            if os.path.exists("/"):
                items.append({"name": "Root (/) ", "path": "/", "is_dir": True})
            if sys.platform.startswith("darwin") and os.path.exists("/Volumes"):
                items.append({"name": "Volumes (External Drives)", "path": "/Volumes", "is_dir": True})
            return {"current_path": "", "items": items}
    
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="Path not found")
        
    try:
        items = []
        current_project_info = None
        
        # Check if current path itself is a LoaderFlow project
        if path and os.path.exists(path):
            current_meta_file = os.path.join(path, "metadata.json")
            if os.path.exists(current_meta_file):
                try:
                    c_data = load_metadata_safe(path, "metadata.json")
                    c_pm = c_data.get("project_metadata", {})
                    c_clips = c_data.get("clips", [])
                    current_project_info = {
                        "is_project": True,
                        "title": c_pm.get("project_title") or os.path.basename(path),
                        "type": c_pm.get("project_type", "movie"),
                        "director": c_pm.get("director", ""),
                        "dop": c_pm.get("dop", ""),
                        "shoot_date": c_pm.get("shoot_date", ""),
                        "clips_count": len(c_clips)
                    }
                except Exception:
                    pass

        for entry in os.scandir(path):
            is_dir = entry.is_dir()
            item_project_info = None
            if is_dir:
                item_meta_file = os.path.join(entry.path, "metadata.json")
                if os.path.exists(item_meta_file):
                    try:
                        i_data = load_metadata_safe(entry.path, "metadata.json")
                        i_pm = i_data.get("project_metadata", {})
                        i_clips = i_data.get("clips", [])
                        item_project_info = {
                            "is_project": True,
                            "title": i_pm.get("project_title") or entry.name,
                            "type": i_pm.get("project_type", "movie"),
                            "director": i_pm.get("director", ""),
                            "dop": i_pm.get("dop", ""),
                            "shoot_date": i_pm.get("shoot_date", ""),
                            "clips_count": len(i_clips)
                        }
                    except Exception:
                        pass

            items.append({
                "name": entry.name,
                "path": entry.path.replace('\\', '/'),
                "is_dir": is_dir,
                "project_info": item_project_info
            })
        
        # Sort directories first, projects with priority
        items.sort(key=lambda x: (not x["is_dir"], not (x.get("project_info") is not None), x["name"].lower()))
        
        parent = os.path.dirname(path) if path.strip('/\\') != "" else ""
        return {
            "current_path": path.replace('\\', '/'), 
            "parent_path": parent.replace('\\', '/'), 
            "items": items,
            "current_project": current_project_info
        }
    except Exception as e:
        raise HTTPException(status_code=403, detail=str(e))

@app.get("/api/fs/list_videos")
def list_videos(path: str):
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="Path not found")
        
    try:
        videos = []
        # All professional camera formats including RAW types
        valid_exts = {
            ".mov", ".mp4", ".mxf", ".avi",   # standard containers
            ".r3d",                              # RED RAW
            ".braw",                             # Blackmagic RAW
            ".crm",                              # Canon RAW Movie (Cinema EOS)
            ".ari", ".arri",                     # ARRI extra aliases
            ".dng",                              # DNG sequences
            ".rmd",                              # RED metadata sidecar (sometimes used)
            ".mkv", ".wmv", ".webm", ".flv",    # other video containers
        }
        for root, dirs, files in os.walk(path):
            for file in files:
                ext = os.path.splitext(file)[1].lower()
                if ext in valid_exts and not file.startswith("._"):
                    full_path = os.path.join(root, file).replace('\\', '/')
                    videos.append({
                        "name": file,
                        "path": full_path,
                        "rel_path": os.path.relpath(full_path, path).replace('\\', '/')
                    })
        
        videos.sort(key=lambda x: x["name"].lower())
        return {"current_path": path.replace('\\', '/'), "videos": videos}
    except Exception as e:
        raise HTTPException(status_code=403, detail=str(e))

def get_lut_library_dir():
    try:
        config = get_config()
        configured = config.get("lut_dir")
        if configured and os.path.exists(configured):
            return configured
    except Exception:
        pass
    if sys.platform == "darwin":
        return os.path.expanduser("~/Movies/LoaderFlow_LUTs")
    else:
        return os.path.expanduser("~/Videos/LoaderFlow_LUTs")

@app.get("/api/luts")
def list_luts():
    luts = []
    lut_dir = get_lut_library_dir()
    if os.path.exists(lut_dir):
        for root, _, files in os.walk(lut_dir):
            for file in files:
                if file.lower().endswith((".cube", ".dat", ".3dl")) and not file.startswith("._"):
                    full_path = os.path.join(root, file)
                    rel_path = os.path.relpath(full_path, lut_dir).replace('\\', '/')
                    brand = "Custom"
                    parts = rel_path.split('/')
                    if len(parts) > 1:
                        brand = parts[0]
                    luts.append({
                        "name": rel_path,
                        "path": full_path,
                        "brand": brand
                    })

    def _lut_sort_key(x):
        nl = x["name"].lower()
        if "user_graded" in nl:
            return (0, nl)
        return (1, nl)

    return {"luts": sorted(luts, key=_lut_sort_key), "path": lut_dir}

# ─── Live Video Scopes WebSocket Streamer (2nd Monitor Hub) ─────────────────
_scope_clients = set()
_latest_scope_frame = None

@app.websocket("/ws/scopes")
async def websocket_scopes(websocket: WebSocket):
    await websocket.accept()
    _scope_clients.add(websocket)
    # Send latest frame immediately on connection if available
    global _latest_scope_frame
    if _latest_scope_frame is not None:
        try:
            if isinstance(_latest_scope_frame, str):
                await websocket.send_text(_latest_scope_frame)
            elif isinstance(_latest_scope_frame, bytes):
                await websocket.send_bytes(_latest_scope_frame)
            else:
                await websocket.send_json(_latest_scope_frame)
        except Exception:
            pass
    try:
        while True:
            msg = await websocket.receive()
            if "text" in msg and msg["text"]:
                raw_text = msg["text"]
                _latest_scope_frame = raw_text
                for client in list(_scope_clients):
                    if client != websocket:
                        try:
                            await client.send_text(raw_text)
                        except Exception:
                            _scope_clients.discard(client)
            elif "bytes" in msg and msg["bytes"]:
                raw_bytes = msg["bytes"]
                _latest_scope_frame = raw_bytes
                for client in list(_scope_clients):
                    if client != websocket:
                        try:
                            await client.send_bytes(raw_bytes)
                        except Exception:
                            _scope_clients.discard(client)
    except (WebSocketDisconnect, Exception):
        pass
    finally:
        _scope_clients.discard(websocket)

@app.post("/api/scopes/close")
async def scopes_close():
    """Broadcast a close command to every connected scopes webview.

    BroadcastChannel does not cross separate WKWebView processes, so the
    FastAPI WS hub is the reliable dual-monitor close path.
    """
    payload = json.dumps({"type": "close", "cmd": "close"})
    for client in list(_scope_clients):
        try:
            await client.send_text(payload)
        except Exception:
            _scope_clients.discard(client)
    return {"ok": True, "clients": len(_scope_clients)}

@app.websocket("/ws/progress")
async def websocket_progress(websocket: WebSocket):
    await websocket.accept()
    try:
        while True:
            data = await websocket.receive_json()
            job_id = data.get("job_id")
            if job_id:
                while True:
                    state = job_progress.get(job_id)
                    if state:
                        await websocket.send_json(state)
                        if state.get("status") in ["completed", "error", "cancelled"] or state.get("overall_status") in ["completed", "error", "cancelled"]:
                            break
                    await asyncio.sleep(0.5)
    except WebSocketDisconnect:
        pass

def run_ingest(job_id: str, src_dirs: list, dest_dirs: list, ingest_type: str, card_names: list, project_metadata: dict, quick_mode: bool, backup_dirs: list, force_overwrite: bool = False, copy_card_structure: bool = False):
    PowerAssertionGuard.acquire(f"Ingest {job_id}")
    try:
        progress_dict = {}
        for d in dest_dirs:
            progress_dict[d] = {"status": "running", "progress": 0, "description": "Starting ingest..."}
        for d in backup_dirs:
            if d not in progress_dict:
                progress_dict[d] = {"status": "running", "progress": 0, "description": "Starting 1:1 card backup..."}
        job_progress[job_id] = {"overall_status": "running", "destinations": progress_dict}

        # Build a helper to resolve any subfolder path back to the registered root project dir.
        def resolve_dest_key(dest):
            registered = job_progress[job_id]["destinations"]
            if dest in registered:
                return dest
            candidate = dest
            while candidate and candidate != os.path.dirname(candidate):
                candidate = os.path.dirname(candidate)
                if candidate in registered:
                    return candidate
            return next(iter(registered), dest)

        _ingest_start_time = [time.time()]

        def on_progress(dest, filename, file_idx, total_files, status, percent):
            dest_key = resolve_dest_key(dest)

            # Guard: percent can be a string (e.g. hash value from "verified_log" callback)
            try:
                file_p = float(percent)
                file_p_clamped = max(0.0, min(100.0, file_p))
            except (TypeError, ValueError):
                file_p_clamped = 0.0

            # Calculate overall batch progress across all files (0% -> 98%)
            if total_files > 0:
                completed_files_fraction = max(0, file_idx - 1) / float(total_files)
                current_file_fraction = (file_p_clamped / 100.0) / float(total_files)
                batch_p = int(round((completed_files_fraction + current_file_fraction) * 98.0))
            else:
                batch_p = int(file_p_clamped * 0.98)

            target_p = max(0, min(98, batch_p))

            # Build descriptive status message
            status_lower = str(status).lower()
            if status_lower == "verifying":
                phase_label = f"🔍 Verifying ({int(file_p_clamped)}%)"
            elif status_lower == "copying":
                phase_label = f"📥 Copying ({int(file_p_clamped)}%)"
            elif status_lower == "verified_log":
                phase_label = "✅ Verified"
            else:
                phase_label = f"{int(file_p_clamped)}%"

            desc = f"{target_p}% ({file_idx}/{total_files} files) — {phase_label}"
            if filename:
                desc += f" — {filename}"

            dest_entry = job_progress[job_id]["destinations"].setdefault(dest_key, {
                "status": "running",
                "progress": target_p,
                "description": desc,
                "current_file": filename or "",
                "file_percent": int(file_p_clamped) if status_lower != "verified_log" else 100,
                "phase": status_lower,
                "ingest_log": []
            })

            if "ingest_log" not in dest_entry:
                dest_entry["ingest_log"] = []

            if status_lower == "verified_log":
                checksum_str = str(percent) if percent else "OK"
                if not any(item.get("file") == filename for item in dest_entry["ingest_log"]):
                    dest_entry["ingest_log"].append({
                        "file": filename,
                        "checksum": checksum_str
                    })
                return None

            dest_entry["status"] = "running"
            dest_entry["progress"] = target_p
            dest_entry["description"] = desc
            dest_entry["current_file"] = filename or ""
            dest_entry["file_percent"] = int(file_p_clamped)
            dest_entry["phase"] = status_lower

            all_progs = [d_info.get("progress", 0) for d_info in job_progress[job_id]["destinations"].values()]
            avg_p = int(sum(all_progs) / len(all_progs)) if all_progs else target_p
            update_global_io("running", "Ingest", f"{phase_label}: {filename or ''}", avg_p)

            # Signal cancel to the copy loop inside ingest.py.
            if job_progress.get(job_id, {}).get("cancel_requested", False):
                return False
            return None  # None = continue

        all_clips = []
        is_cancelled = False
        base_folder = "ingested_audio" if ingest_type == "sound" else "ingested_raw"
        prefix = project_metadata.get("project_prefix") or project_metadata.get("project_code", "") if project_metadata else ""

        for i, src in enumerate(src_dirs):
            if job_progress.get(job_id, {}).get("cancel_requested"):
                is_cancelled = True
                break
                
            card = card_names[i] if i < len(card_names) else f"Card_{i+1}"
            safe_card = f"{prefix}_{card}" if prefix and not card.startswith(prefix) else card
            safe_card = safe_card.replace(" ", "_")

            card_dest_dirs = [os.path.join(d, base_folder, safe_card) for d in dest_dirs]
            for c_dest in card_dest_dirs:
                os.makedirs(c_dest, exist_ok=True)

            stills_target = os.path.join(dest_dirs[0], "stills") if dest_dirs else None
            clips = scan_and_ingest(
                src, card_dest_dirs, 
                stills_dir=stills_target,
                ingest_type=ingest_type, 
                card_name=safe_card, 
                progress_callback=on_progress,
                quick_mode=quick_mode,
                cancel_callback=lambda: job_progress.get(job_id, {}).get("cancel_requested", False),
                backup_dirs=backup_dirs,
                force_overwrite=force_overwrite,
                copy_card_structure=copy_card_structure
            )
            if clips:
                all_clips.extend(clips)
        
        if all_clips:
            metadata_name = "audio_metadata.json" if ingest_type == "sound" else "metadata.json"
            for d in dest_dirs:
                existing_data = load_metadata_safe(d, metadata_name)
                if not existing_data.get("project_metadata") and project_metadata:
                    existing_data["project_metadata"] = project_metadata
                elif project_metadata:
                    existing_data["project_metadata"].update(project_metadata)
                
                existing_clips = existing_data.get("clips", [])
                
                def _clip_identity(clip_obj):
                    name_str = clip_obj.get('name') or ''
                    card_str = clip_obj.get('card') or clip_obj.get('card_name') or ''
                    chk_str = clip_obj.get('checksum') or ''
                    return f"{name_str}_{card_str}_{chk_str}"

                # Match newly ingested clips with existing clips by name, card, and checksum to prevent duplicates while respecting different cards
                existing_name_map = {_clip_identity(c): c for c in existing_clips if c.get('name')}
                for c in all_clips:
                    k = _clip_identity(c)
                    if k in existing_name_map and existing_name_map[k].get('id'):
                        c['id'] = existing_name_map[k]['id']

                from cli.utils import setup_uuid_for_clips
                setup_uuid_for_clips(existing_clips)
                setup_uuid_for_clips(all_clips)
                
                existing_map = {c.get("id"): c for c in existing_clips if c.get("id")}
                for c in all_clips:
                    cid = c.get("id")
                    if cid and cid in existing_map:
                        existing_map[cid].update(c)
                    else:
                        existing_clips.append(c)
                        if cid: existing_map[cid] = c
                
                existing_data["clips"] = existing_clips
                save_metadata_atomic(d, existing_data, metadata_name)

        is_cancelled = job_progress.get(job_id, {}).get("cancel_requested")
        if not is_cancelled:
            for d in dest_dirs:
                job_progress[job_id]["destinations"][d] = {"status": "running", "progress": 99, "description": "Flushing OS buffer to external storage (Hardware Sync)..."}
            update_global_io("flushing", "Ingest", "Flushing OS buffer to storage...", 99)
            safe_hardware_sync()

        for d in dest_dirs:
            if is_cancelled:
                job_progress[job_id]["destinations"][d] = {"status": "cancelled", "progress": 100, "description": "Ingest cancelled. Partial files saved."}
            else:
                job_progress[job_id]["destinations"][d] = {"status": "completed", "progress": 100, "description": "Ingest complete & safely synced to disk!"}
        job_progress[job_id]["overall_status"] = "cancelled" if is_cancelled else "completed"
        update_global_io("idle")
    except Exception as e:
        import traceback
        traceback.print_exc()
        update_global_io("idle")
        for d in dest_dirs:
            job_progress[job_id]["destinations"][d] = {"status": "error", "progress": 0, "description": str(e)}
        job_progress[job_id]["overall_status"] = "error"
    finally:
        PowerAssertionGuard.release(f"Ingest {job_id}")

@app.post("/api/ingest/cancel/{job_id}")
def cancel_ingest(job_id: str):
    state = job_progress.get(job_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Job not found")
    state["cancel_requested"] = True
    return {"status": "Cancellation requested"}

@app.get("/api/status/{job_id}")
def get_job_status(job_id: str):
    state = job_progress.get(job_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return state

@app.post("/api/ingest")
async def start_ingest(req: IngestRequest, background_tasks: BackgroundTasks):
    import uuid
    if not req.project_title:
        raise HTTPException(status_code=400, detail="Project Title is required")
        
    safe_project_title = f"{req.project_code}_{req.project_title.replace(' ', '_')}" if req.project_code else req.project_title.replace(" ", "_")
    if not req.dest_dirs or len(req.dest_dirs) == 0:
        raise HTTPException(status_code=400, detail="At least one Destination Directory is required")

    srcs = req.src_dirs if req.src_dirs else ([req.src_dir] if req.src_dir else [])
    cards = req.card_names if req.card_names else ([req.card_name] if req.card_name else [])
    if not srcs:
        raise HTTPException(status_code=400, detail="At least one Source Directory is required")

    project_dirs = []
    backup_project_dirs = []
    
    for dest_dir in req.dest_dirs:
        project_dir = dest_dir
        if os.path.basename(dest_dir) != safe_project_title:
            project_dir = os.path.join(dest_dir, safe_project_title)

        if req.copy_card_structure and req.backup_dirs and dest_dir in req.backup_dirs:
            # 1:1 Card Backup: Tetap masuk dalam Folder Project
            os.makedirs(project_dir, exist_ok=True)
            backup_project_dirs.append(project_dir)
        else:
            for folder in ["ingested_raw", "ingested_audio", "proxies", "stills", "reports", "davinci_project"]:
                os.makedirs(os.path.join(project_dir, folder), exist_ok=True)
            for sub in ["PDF", "CSV", "NLE", "HTML"]:
                os.makedirs(os.path.join(project_dir, "reports", sub), exist_ok=True)
            project_dirs.append(project_dir)
        
    job_id = str(uuid.uuid4())

    pm = {
        "project_title": req.project_title or "",
        "project_type": req.project_type or "movie",
        "episode": req.episode or "",
        "project_code": req.project_code or "",
        "director": req.director or "",
        "dop": req.dop or "",
        "ph_studio": req.ph_studio or "",
        "editor": req.editor or "",
        "loader": req.loader or "",
        "shoot_date": req.shoot_date or "",
        "location": req.location or "",
        "project_dirs": project_dirs + backup_project_dirs
    }
    # Pass backup_project_dirs specifically as backup_dirs if copy_card_structure is True
    passed_backup_dirs = backup_project_dirs if req.copy_card_structure else req.backup_dirs
    
    background_tasks.add_task(run_ingest, job_id, srcs, project_dirs, req.ingest_type, cards, pm, req.quick_mode, passed_backup_dirs, req.force_overwrite, req.copy_card_structure)
    return {"job_id": job_id, "project_dir": project_dirs[0], "project_dirs": project_dirs + backup_project_dirs}

@app.get("/api/system/io_status")
def get_system_io_status():
    return global_io_state

@app.get("/api/inspect_drive_bus")
def inspect_drive_bus(path: str):
    from cli.hardware_guard import get_drive_bus_info
    return get_drive_bus_info(path)

@app.post("/api/inspect_ingest_topology")
def inspect_ingest_topology_endpoint(payload: dict):
    from cli.hardware_guard import analyze_ingest_topology
    src = payload.get("src_path", "")
    dests = payload.get("dest_paths", [])
    return analyze_ingest_topology(src, dests)

@app.get("/api/clip/raw_metadata")
def get_clip_raw_metadata(path: str, dest_dir: Optional[str] = None, clip_name: Optional[str] = None):
    """Returns raw metadata for any footage file. Uses native SDK wrappers for BRAW/R3D, ffprobe for everything else."""
    target_path = path
    # If path not found directly, resolve using dest_dir or search
    if not target_path or not os.path.exists(target_path):
        resolved = None
        base = clip_name or (os.path.basename(path) if path else "")
        if dest_dir and os.path.exists(dest_dir):
            # 1. Check relative path under dest_dir
            if path:
                cand = os.path.join(dest_dir, path.lstrip("/\\"))
                if os.path.exists(cand):
                    resolved = cand
            
            # 2. Check metadata.json in dest_dir for clip
            if not resolved:
                try:
                    data = load_metadata_safe(dest_dir, "metadata.json")
                    for c in data.get("clips", []):
                        if (clip_name and c.get("name") == clip_name) or (path and (c.get("ingested_path") == path or c.get("original_path") == path or c.get("path") == path or os.path.basename(c.get("ingested_path", "")) == base or os.path.basename(c.get("name", "")) == base)):
                            for cand in [c.get("ingested_path"), c.get("path"), c.get("proxy_path"), c.get("original_path")]:
                                if cand and os.path.exists(cand):
                                    resolved = cand
                                    break
                            if resolved:
                                break
                except Exception:
                    pass
            
            # 3. Walk dest_dir for the file with matching basename
            if not resolved and base:
                for root, dirs, files in os.walk(dest_dir):
                    dirs[:] = [d for d in dirs if d != "speedflow"]
                    if base in files:
                        resolved = os.path.join(root, base)
                        break
        
        if resolved and os.path.exists(resolved):
            target_path = resolved
        else:
            # Fallback to cached clip data from metadata.json if file is unmounted
            if dest_dir and os.path.exists(dest_dir) and base:
                try:
                    data = load_metadata_safe(dest_dir, "metadata.json")
                    for c in data.get("clips", []):
                        if (clip_name and c.get("name") == clip_name) or os.path.basename(c.get("name", "")) == base:
                            return {
                                "file_path": c.get("ingested_path") or c.get("path") or path,
                                "file_name": c.get("name") or base,
                                "file_size_mb": round((c.get("file_size_bytes") or 0) / 1024 / 1024, 1),
                                "duration_seconds": c.get("duration_seconds", 0),
                                "container": c.get("container") or os.path.splitext(base)[1].upper().lstrip("."),
                                "bitrate_mbps": c.get("bitrate_mbps", 0),
                                "camera_brand": c.get("camera_brand", "Unknown"),
                                "log_profile": c.get("log_profile", "Rec.709"),
                                "camera_company": c.get("camera_brand", ""),
                                "camera_model": c.get("camera_model", ""),
                                "timecode": c.get("start_tc") or c.get("timecode", ""),
                                "video_codec": c.get("video_codec") or c.get("codec", ""),
                                "resolution": c.get("resolution", "Unknown"),
                                "fps": str(c.get("fps", "")),
                                "color_space": c.get("color_space", ""),
                                "color_primaries": c.get("color_primaries", ""),
                                "color_transfer": c.get("color_transfer", ""),
                                "pixel_format": c.get("pixel_format", ""),
                                "video_bitrate": "",
                                "audio_codec": c.get("audio_codec", ""),
                                "sample_rate": str(c.get("sample_rate", "")),
                                "channels": str(c.get("channels", "")),
                                "raw_format_tags": {"offline_notice": "File physically unmounted; displaying verified metadata from project database."},
                            }
                except Exception:
                    pass
            raise HTTPException(status_code=404, detail="File not found")

    path = target_path
    import subprocess, json as _json
    from api.config_manager import get_ffprobe_path
    from cli.ingest import detect_camera_info

    def safe_float(v, fallback=0.0):
        try: return float(v)
        except: return fallback

    ext = os.path.splitext(path)[1].lower()
    file_size_bytes = os.path.getsize(path)
    file_size_mb = round(file_size_bytes / 1024 / 1024, 1)
    file_name = os.path.basename(path)

    # ─── BRAW: use native BRAW SDK wrapper ───────────────────────────────────
    if ext == '.braw':
        try:
            from cli.transcoders.braw_wrapper import get_braw_info
            info = get_braw_info(path)
            duration_sec = info['frame_count'] / info['framerate'] if info.get('framerate') else 0

            # Also try ffprobe for MOV-style tags inside BRAW
            ffprobe = get_ffprobe_path()
            raw = {}
            try:
                r = subprocess.run([ffprobe, "-v", "error", "-show_format", "-of", "json", path], capture_output=True, text=True, timeout=5)
                raw = _json.loads(r.stdout) if r.stdout else {}
            except Exception:
                pass
            fmt_tags = raw.get("format", {}).get("tags", {})

            return {
                "file_path": path,
                "file_name": file_name,
                "file_size_mb": file_size_mb,
                "duration_seconds": round(duration_sec, 3),
                "container": "BRAW (Blackmagic RAW)",
                "bitrate_mbps": 0,
                "camera_brand": "BLACKMAGIC",
                "log_profile": "BMDFILM",
                "camera_company": "Blackmagic Design",
                "camera_model": fmt_tags.get("com.blackmagic-design.camera.cameraType", ""),
                "timecode": info.get("start_tc", ""),
                "video_codec": "Blackmagic RAW",
                "resolution": f"{info['width']}x{info['height']}",
                "fps": str(round(info['framerate'], 3)),
                "color_space": "Blackmagic Film",
                "color_primaries": "",
                "color_transfer": "",
                "pixel_format": "",
                "video_bitrate": "",
                "audio_codec": "",
                "sample_rate": "",
                "channels": "",
                "raw_format_tags": {k: v for k, v in fmt_tags.items() if v},
            }
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"BRAW SDK error: {e}")

    # ─── R3D: use native RED SDK wrapper ──────────────────────────────────────
    if ext == '.r3d':
        try:
            from cli.transcoders.red_wrapper import get_r3d_info
            info = get_r3d_info(path)
            fps = info.get('framerate', 24)
            duration_sec = info['frame_count'] / fps if fps else 0
            return {
                "file_path": path,
                "file_name": file_name,
                "file_size_mb": file_size_mb,
                "duration_seconds": round(duration_sec, 3),
                "container": "R3D (RED RAW)",
                "bitrate_mbps": 0,
                "camera_brand": "RED",
                "log_profile": "LOG3G10",
                "camera_company": "RED Digital Cinema",
                "camera_model": info.get("camera_model", ""),
                "timecode": info.get("start_tc", ""),
                "video_codec": "REDCODE RAW",
                "resolution": f"{info['width']}x{info['height']}",
                "fps": str(round(fps, 3)),
                "color_space": "REDWideGamutRGB",
                "color_primaries": "",
                "color_transfer": "Log3G10",
                "pixel_format": "",
                "video_bitrate": "",
                "audio_codec": "",
                "sample_rate": "",
                "channels": "",
                "raw_format_tags": {},
            }
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"RED SDK error: {e}")

    # ─── All other formats (MXF, MOV, MP4…): use ffprobe ─────────────────────
    ffprobe = get_ffprobe_path()
    cmd = [ffprobe, "-v", "error", "-show_format", "-show_streams", "-of", "json", path]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        raw = _json.loads(result.stdout)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"ffprobe failed: {e}")

    fmt = raw.get("format", {})
    fmt_tags = fmt.get("tags", {})

    video_stream = None
    audio_stream = None
    for s in raw.get("streams", []):
        if s.get("codec_type") == "video" and video_stream is None:
            video_stream = s
        elif s.get("codec_type") == "audio" and audio_stream is None:
            audio_stream = s

    bitrate_mbps = round(safe_float(fmt.get("bit_rate", 0)) / 1_000_000, 2)
    duration_sec = safe_float(fmt.get("duration", 0))

    # Camera info — combine ffprobe tags with detect_camera_info
    company = fmt_tags.get("company_name") or fmt_tags.get("com.apple.proapps.manufacturer", "")
    product = fmt_tags.get("product_name") or fmt_tags.get("com.blackmagic-design.camera.cameraType", "")
    camera_brand, log_profile = detect_camera_info(path, raw)

    # Video stream info
    v_codec = v_resolution = v_fps = v_color_space = v_color_primaries = v_color_transfer = v_pix_fmt = v_bitrate = ""
    if video_stream:
        v_codec = video_stream.get("tags", {}).get("encoder") or video_stream.get("codec_name", "") or video_stream.get("codec_tag_string", "")
        w = video_stream.get("width", 0)
        h = video_stream.get("height", 0)
        v_resolution = f"{w}x{h}" if w and h else "Unknown"
        rfr = video_stream.get("r_frame_rate", "0/0")
        try:
            num, den = rfr.split("/")
            v_fps = str(round(int(num)/int(den), 3)) if int(den) > 0 else rfr
        except:
            v_fps = rfr
        v_color_space = video_stream.get("color_space", "")
        v_color_primaries = video_stream.get("color_primaries", "")
        v_color_transfer = video_stream.get("color_transfer", "")
        v_pix_fmt = video_stream.get("pix_fmt", "")
        vbr = safe_float(video_stream.get("bit_rate", 0))
        v_bitrate = f"{round(vbr/1_000_000, 2)} Mbps" if vbr > 0 else ""

    # Audio stream info
    a_codec = a_sample_rate = a_channels = ""
    if audio_stream:
        a_codec = audio_stream.get("codec_name", "")
        a_sample_rate = audio_stream.get("sample_rate", "")
        a_channels = str(audio_stream.get("channels", ""))

    # Timecode
    timecode = fmt_tags.get("timecode", "")
    if not timecode:
        for s in raw.get("streams", []):
            tc = s.get("tags", {}).get("timecode")
            if tc:
                timecode = tc
                break

    # Shooting metadata (Blackmagic, RED, ARRI, Sony, Canon)
    iso = str(fmt_tags.get("com.blackmagic-design.camera.iso") or fmt_tags.get("iso", ""))
    shutter = str(fmt_tags.get("com.blackmagic-design.camera.shutterAngle") or fmt_tags.get("shutter", "") or fmt_tags.get("shutter_speed", ""))
    aperture = str(fmt_tags.get("com.blackmagic-design.camera.aperture") or fmt_tags.get("aperture", ""))
    wb = str(fmt_tags.get("com.blackmagic-design.camera.whiteBalanceKelvin") or fmt_tags.get("white_balance", ""))
    wb_tint = str(fmt_tags.get("com.blackmagic-design.camera.whiteBalanceTint", ""))
    if wb and wb_tint:
        wb = f"{wb}K (Tint {wb_tint})"
    elif wb and not wb.endswith("K"):
        wb = f"{wb}K"
    lens = str(fmt_tags.get("com.blackmagic-design.camera.lensType") or fmt_tags.get("lens", "") or fmt_tags.get("lens_model", ""))
    focal_length = str(fmt_tags.get("com.blackmagic-design.camera.lensFocalLength") or fmt_tags.get("focal_length", ""))
    if lens and focal_length and focal_length not in lens:
        lens = f"{lens} ({focal_length})"
    elif not lens and focal_length:
        lens = focal_length
    color_science = str(fmt_tags.get("com.blackmagic-design.camera.colorScience") or fmt_tags.get("color_science", ""))

    # Build enriched raw_format_tags — include Apple ProApps camera data
    enriched_tags = {k: v for k, v in fmt_tags.items() if v}

    return {
        "file_path": path,
        "file_name": file_name,
        "file_size_mb": file_size_mb,
        "duration_seconds": round(duration_sec, 3),
        "container": fmt.get("format_name", ""),
        "bitrate_mbps": bitrate_mbps,
        "camera_brand": camera_brand,
        "log_profile": log_profile,
        "camera_company": company,
        "camera_model": product,
        "timecode": timecode,
        "iso": iso,
        "shutter": shutter,
        "aperture": aperture,
        "white_balance": wb,
        "lens": lens,
        "color_science": color_science,
        "video_codec": v_codec,
        "resolution": v_resolution,
        "fps": v_fps,
        "color_space": v_color_space,
        "color_primaries": v_color_primaries,
        "color_transfer": v_color_transfer,
        "pixel_format": v_pix_fmt,
        "video_bitrate": v_bitrate,
        "audio_codec": a_codec,
        "sample_rate": a_sample_rate,
        "channels": a_channels,
        "raw_format_tags": enriched_tags,
    }

@app.get("/api/metadata")
def get_metadata(dest_dir: str):
    metadata_path = os.path.join(dest_dir, "metadata.json")
    if not os.path.exists(metadata_path):
        raise HTTPException(status_code=404, detail="metadata.json not found")
    data = load_metadata_safe(dest_dir, "metadata.json")
    
    # Auto-cleanup empty _quarantine if user deleted contents in Finder
    cleanup_empty_quarantine(dest_dir)
        
    # Auto-purge any stale quarantine clips from Shoot List (if user deleted _quarantine in Finder or legacy data)
    patched = False
    if data.get("clips"):
        cleaned_active_clips = []
        for c in data["clips"]:
            ip = str(c.get("ingested_path", "")).replace("\\", "/")
            pp = str(c.get("proxy_path", "")).replace("\\", "/")
            sp = str(c.get("still_path", "")).replace("\\", "/")
            card = str(c.get("card", ""))
            
            # If clip is in _quarantine, remove from active Shoot List
            if "_quarantine" in ip or "_quarantine" in pp or "_quarantine" in sp or card == "_quarantine":
                patched = True
                continue
            cleaned_active_clips.append(c)
        data["clips"] = cleaned_active_clips

    # Sort clips alphabetically by filename to ensure chronological sequence (fixes existing projects too!)
    if data.get("clips"):
        data["clips"].sort(key=lambda c: c.get("name", "").lower())
        
    # Auto-patch missing prefixes for existing clips
    prefix = data.get("project_metadata", {}).get("project_prefix") or data.get("project_metadata", {}).get("project_code")
    if prefix and data.get("clips"):
        for c in data["clips"]:
            current_card = c.get("card", "")
            if not current_card or not current_card.startswith(f"{prefix}_"):
                ipath = str(c.get("ingested_path", "")).replace("\\", "/")
                parts = ipath.split("/")
                for i, part in enumerate(parts):
                    if part in ("ingested_raw", "ingested_audio") and i + 1 < len(parts):
                        extracted = parts[i+1]
                        # Only patch if the extracted one actually has the prefix
                        if extracted.startswith(f"{prefix}_"):
                            c["card"] = extracted
                            patched = True
                        break
                        
    # Ensure every clip has a persistent unique UUID id
    if data.get("clips"):
        for c in data["clips"]:
            if not c.get("id"):
                import uuid
                c["id"] = str(uuid.uuid4())
                patched = True

    # Auto-link missing proxies with STRICT CARD ISOLATION (backward compatibility for old projects)
    if data.get("clips"):
        proxies_dir = os.path.join(dest_dir, "proxies")
        if os.path.exists(proxies_dir):
            proxy_map = {}
            for root_dir, _, files in os.walk(proxies_dir):
                rel_to_proxies = os.path.relpath(root_dir, proxies_dir).replace("\\", "/")
                card_part = rel_to_proxies.split("/")[0] if rel_to_proxies != "." else ""
                for f in files:
                    if f.endswith(".mov") or f.endswith(".mp4"):
                        base = os.path.splitext(f)[0].replace('_Proxy', '').upper()
                        full_p = os.path.join(root_dir, f).replace("\\", "/")
                        if card_part:
                            proxy_map[(card_part, base)] = full_p
                        if base not in proxy_map:
                            proxy_map[base] = full_p
            
            for c in data["clips"]:
                if not c.get("proxy_path"):
                    name_base = os.path.splitext(c.get("name", ""))[0].upper()
                    c_card = c.get("card", "")
                    if (c_card, name_base) in proxy_map:
                        c["proxy_path"] = proxy_map[(c_card, name_base)]
                        patched = True
                    elif name_base in proxy_map and not c_card:
                        c["proxy_path"] = proxy_map[name_base]
                        patched = True

    # Auto-patch absolute paths for cross-platform / cross-drive portability
    def reanchor_path(path_str, clip=None):
        if not path_str: return path_str
        norm = path_str.replace("\\", "/")
        dest_norm = dest_dir.replace("\\", "/")
        
        # If it's already correct and exists, don't touch
        if norm.startswith(dest_norm) and os.path.exists(norm):
            return path_str
            
        known_folders = ["/ingested_raw/", "/ingested_audio/", "/proxies/", "/stills/", "/export_xml/", "/reports/", "/davinci_project/"]
        
        # Helper to find file by basename if folder structure changed
        def find_by_basename(basename, folder_type):
            search_dirs = [os.path.join(dest_dir, "_inbox")]
            card_name = clip.get("card") if clip else None
            ep_name = clip.get("episode_folder") if clip else None
            
            if card_name and ep_name:
                search_dirs.append(os.path.join(dest_dir, "proxies", card_name, ep_name))
                search_dirs.append(os.path.join(dest_dir, "stills", card_name, ep_name))
                search_dirs.append(os.path.join(dest_dir, "ingested_raw", card_name, ep_name))
                # Legacy fallback
                search_dirs.append(os.path.join(dest_dir, "proxies", ep_name, card_name))
                search_dirs.append(os.path.join(dest_dir, "stills", ep_name, card_name))
                search_dirs.append(os.path.join(dest_dir, "ingested_raw", ep_name, card_name))
            elif card_name:
                search_dirs.append(os.path.join(dest_dir, "proxies", card_name))
                search_dirs.append(os.path.join(dest_dir, "stills", card_name))
                search_dirs.append(os.path.join(dest_dir, "ingested_raw", card_name))
            elif ep_name:
                search_dirs.append(os.path.join(dest_dir, "proxies", ep_name))
                search_dirs.append(os.path.join(dest_dir, "stills", ep_name))
                search_dirs.append(os.path.join(dest_dir, "ingested_raw", ep_name))
            else:
                search_dirs.append(dest_dir)
            
            for sdir in search_dirs:
                if not os.path.exists(sdir): continue
                for root, _, files in os.walk(sdir):
                    if folder_type in root.replace("\\", "/"):
                        if basename in files:
                            return os.path.join(root, basename).replace("\\", "/")
            return None

        for f in known_folders:
            if f in norm:
                idx = norm.rfind(f)
                rel_part = norm[idx+1:]
                basename = os.path.basename(rel_part)
                
                # 1. Try with episode folder under category root (proxies/Episode_X/..., stills/Episode_X/...)
                if clip and clip.get("episode_folder"):
                    ep_clean = clip["episode_folder"]
                    cat_name = f.strip("/")
                    cat_ep_path = os.path.join(dest_dir, cat_name, ep_clean, os.path.normpath(rel_part)).replace("\\", "/")
                    if os.path.exists(cat_ep_path):
                        return cat_ep_path
                    ep_path = os.path.join(dest_dir, ep_clean, os.path.normpath(rel_part)).replace("\\", "/")
                    if os.path.exists(ep_path):
                        return ep_path
                        
                # 2. Try _inbox (for ingested/stills)
                if f in ["/ingested_raw/", "/ingested_audio/", "/stills/"]:
                    inbox_path = os.path.join(dest_dir, "_inbox", os.path.normpath(rel_part)).replace("\\", "/")
                    if os.path.exists(inbox_path):
                        return inbox_path
                        
                # 3. Try direct
                direct_path = os.path.join(dest_dir, os.path.normpath(rel_part)).replace("\\", "/")
                if os.path.exists(direct_path):
                    return direct_path
                    
                # 4. Deep search by basename (fixes Scene_1 vs PRCJ_Scene_1 renames)
                found = find_by_basename(basename, f.strip("/"))
                if found:
                    return found
                    
                if direct_path != norm:
                    return direct_path
        return path_str

    if data.get("clips"):
        for c in data["clips"]:
            # Check and patch all path fields
            for field in ["ingested_path", "proxy_path", "still_path", "preview_still_path", "ingest_still_path"]:
                old_p = c.get(field)
                if old_p:
                    new_p = reanchor_path(old_p, c)
                    if new_p != old_p.replace("\\", "/"):
                        c[field] = new_p
                        patched = True
            
            # Check dictionaries
            for dict_field in ["still_paths", "preview_still_paths"]:
                if c.get(dict_field):
                    for k, old_p in list(c[dict_field].items()):
                        new_p = reanchor_path(old_p, c)
                        if new_p != old_p.replace("\\", "/"):
                            c[dict_field][k] = new_p
                            patched = True

    # ─── AUTO-DEDUPLICATE CLIPS (Strict Single-Entry per on-disk file / card) ───
    if data.get("clips"):
        from cli.ingest import extract_quick_thumbnail
        dedup_map = {}
        cleaned_clips = []
        for c in data["clips"]:
            name = c.get("name", "").strip()
            if not name: continue
            
            card = c.get("card", "").strip()
            # If card is not set or is generic/ingested_raw, infer from ingested_path
            if not card or card in ["ingested_raw", "_quarantine"]:
                ip = str(c.get("ingested_path", "")).replace("\\", "/")
                if "/ingested_raw/" in ip:
                    card = ip.split("/ingested_raw/")[1].split("/")[0]
                    c["card"] = card
                elif dest_dir:
                    card = os.path.basename(dest_dir)
                    c["card"] = card
                    
            key = (card.lower(), name.lower())
            
            if key in dedup_map:
                # Merge into existing entry (keep whichever had metadata notes or valid paths)
                existing_entry = dedup_map[key]
                for meta_key in ["scene", "shot", "take", "rating", "notes", "camera", "episode", "shoot_date", "description", "director_notes"]:
                    if not existing_entry.get(meta_key) and c.get(meta_key):
                        existing_entry[meta_key] = c[meta_key]
                if (not existing_entry.get("still_path") or not os.path.exists(existing_entry.get("still_path", ""))) and c.get("still_path") and os.path.exists(c.get("still_path")):
                    existing_entry["still_path"] = c["still_path"]
                    existing_entry["ingest_still_path"] = c.get("ingest_still_path") or c["still_path"]
                if not existing_entry.get("proxy_path") and c.get("proxy_path"):
                    existing_entry["proxy_path"] = c["proxy_path"]
                patched = True
            else:
                dedup_map[key] = c
                cleaned_clips.append(c)
                
        # Auto-heal thumbnails and missing camera metadata for all cleaned clips
        for c in cleaned_clips:
            c_name = c.get("name", "")
            c_card = c.get("card") or os.path.basename(dest_dir)
            stills_card_dir = os.path.join(dest_dir, "stills", c_card)
            base_name_no_ext = os.path.splitext(c_name)[0]
            expected_still = os.path.join(stills_card_dir, f"{base_name_no_ext}_Still.jpg")
            
            # Auto-heal missing camera metadata (brand, model, log profile)
            if not c.get("camera_brand") or c.get("camera_brand") in ["", "UNKNOWN", "GENERIC"]:
                from cli.ingest import detect_camera_details
                vid_cand = c.get("ingested_path") or c.get("original_path") or c.get("path") or ""
                if not vid_cand or not os.path.exists(vid_cand):
                    cand1 = os.path.join(dest_dir, "ingested_raw", c_card, c_name)
                    cand2 = os.path.join(dest_dir, "ingested_raw", c_name)
                    if os.path.exists(cand1): vid_cand = cand1
                    elif os.path.exists(cand2): vid_cand = cand2
                b, lp, cm = detect_camera_details(vid_cand or c_name)
                if b and b != "UNKNOWN":
                    c["camera_brand"] = b
                    c["log_profile"] = lp
                    if cm and not c.get("camera_model"):
                        c["camera_model"] = cm
                    patched = True
            
            curr_still = c.get("still_path") or c.get("ingest_still_path")
            if curr_still and os.path.exists(curr_still) and os.path.getsize(curr_still) > 0:
                c["still_path"] = curr_still
                c["ingest_still_path"] = curr_still
            elif os.path.exists(expected_still) and os.path.getsize(expected_still) > 0:
                c["still_path"] = expected_still
                c["ingest_still_path"] = expected_still
                patched = True
            else:
                # Check _inbox path where ingest parks stills before scene confirmation
                inbox_still = os.path.join(stills_card_dir, "_inbox", f"{base_name_no_ext}_RawThumb.jpg")
                if os.path.exists(inbox_still) and os.path.getsize(inbox_still) > 0:
                    c["still_path"] = inbox_still
                    c["ingest_still_path"] = inbox_still
                    patched = True
                else:
                    vid_path = c.get("ingested_path") or c.get("original_path")
                    if not vid_path or not os.path.exists(vid_path):
                        cand1 = os.path.join(dest_dir, "ingested_raw", c_card, c_name)
                        cand2 = os.path.join(dest_dir, "ingested_raw", c_name)
                        if os.path.exists(cand1):
                            vid_path = cand1
                            c["ingested_path"] = cand1
                            patched = True
                        elif os.path.exists(cand2):
                            vid_path = cand2
                            c["ingested_path"] = cand2
                            patched = True
                    if vid_path and os.path.exists(vid_path):
                        try:
                            os.makedirs(stills_card_dir, exist_ok=True)
                            extract_quick_thumbnail(vid_path, expected_still, c.get("duration_seconds", 0.0), camera_brand=c.get("camera_brand"))
                            if os.path.exists(expected_still) and os.path.getsize(expected_still) > 0:
                                c["still_path"] = expected_still
                                c["ingest_still_path"] = expected_still
                                patched = True
                        except Exception:
                            pass
                        
        if len(cleaned_clips) != len(data["clips"]):
            patched = True
        data["clips"] = cleaned_clips

    if patched:
        try:
            with metadata_lock:
                export_json(data.get("clips", []), metadata_path, data.get("project_metadata"), preserve_backend_paths=True)
        except Exception as e:
            print(f"Notice: Failed to auto-persist reanchored metadata: {e}")
    
    reports_dir = os.path.join(dest_dir, "reports")
    if os.path.exists(os.path.join(reports_dir, "HTML", "shoot_list_report.html")) or os.path.exists(os.path.join(reports_dir, "shoot_list_report.html")):
        data["has_reports"] = True
        
    # Inject file modification time for the frontend
    try:
        import time
        mtime = os.path.getmtime(metadata_path)
        if "project_metadata" not in data:
            data["project_metadata"] = {}
        data["project_metadata"]["last_modified"] = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(mtime))
    except Exception:
        pass
    
    return data

@app.get("/api/database/scan")
def scan_database(project_root: str):
    if not os.path.exists(project_root):
        raise HTTPException(status_code=400, detail="Invalid project root directory")
        
    all_clips = []
    
    # Recursively find all metadata.json. `speedflow/` is SpeedFlow's own tree: it may hold a
    # project file or a journal, but it is never LoaderFlow media or a LoaderFlow project.
    for root_dir, dirs, files in os.walk(project_root):
        dirs[:] = [
            d for d in dirs
            if d not in ("speedflow", ".git", "__pycache__", "node_modules")
            and not d.startswith(".")
        ]
        if "metadata.json" in files:
            try:
                data = load_metadata_safe(root_dir, "metadata.json")
                    
                project_metadata = data.get("project_metadata", {})
                shoot_date = project_metadata.get("shoot_date", "")
                project_title = project_metadata.get("project_title", "")
                location = project_metadata.get("location", "")
                director = project_metadata.get("director", "")
                dop = project_metadata.get("dop", "")
                episode = project_metadata.get("episode", "")
                
                clips = data.get("clips", [])
                for clip in clips:
                    # Enrich clip with folder location and project metadata
                    clip["folder_location"] = root_dir
                    clip["shoot_date"] = clip.get("shoot_date") or shoot_date
                    clip["project_title"] = project_title
                    clip["location"] = location
                    clip["director"] = director
                    clip["dop"] = dop
                    clip["episode"] = episode
                    
                    # Convert paths to be relative or accessible via API if needed
                    # but they are absolute already, so frontend can use /api/file
                    
                    all_clips.append(clip)
            except Exception as e:
                print(f"Failed to read metadata at {root_dir}: {e}")
                
    return {"clips": all_clips}

@app.post("/api/tag")
def update_tag(req: TagRequest):
    metadata_path = os.path.join(req.dest_dir, "metadata.json")
    if not os.path.exists(metadata_path):
        raise HTTPException(status_code=404, detail="metadata.json not found")
    
    data = load_metadata_safe(req.dest_dir, "metadata.json")
    clips = data.get("clips", [])
    found = False
    
    for c in clips:
        # Check id match first, fallback to ingested_path or (card + name), NEVER match name alone across cards!
        matched = False
        if c.get("id") and req.clip_id and c["id"] == req.clip_id:
            matched = True
        elif req.clip_id and c.get("ingested_path") and req.clip_id == c["ingested_path"]:
            matched = True
        elif req.clip_id and req.card and c.get("card") == req.card and (c.get("name") == req.clip_id or os.path.basename(c.get("name", "")) == req.clip_id):
            matched = True
        elif req.clip_id and (c.get("name") == req.clip_id or os.path.basename(c.get("name", "")) == req.clip_id) and not c.get("id"):
            matched = True
            
        if matched:
            if req.card is not None: c["card"] = req.card
            if req.scene is not None: c["scene"] = req.scene
            if req.shot is not None: c["shot"] = req.shot
            if req.isolate_shot is not None: c["isolate_shot"] = req.isolate_shot
            if req.take is not None: c["take"] = req.take
            if req.rating is not None: c["rating"] = req.rating.upper()
            if req.notes is not None: c["notes"] = req.notes
            if req.is_ot is not None: c["is_ot"] = req.is_ot
            if req.int_ext is not None: c["int_ext"] = req.int_ext
            if req.location is not None: c["location"] = req.location
            if req.shoot_date is not None: c["shoot_date"] = req.shoot_date
            
            c["clip_id"] = c.get("id") or f"{c.get('card', 'Unknown')}_{c.get('name', '')}"
            c["original_clip_name"] = c.get("name", "")
            if c.get("proxy_path"):
                c["proxy_clip_name"] = os.path.basename(c["proxy_path"])
            c["metadata"] = {
                "scene": c.get("scene", ""),
                "shot": c.get("shot", ""),
                "take": c.get("take", ""),
                "episode": c.get("episode", ""),
                "rating": c.get("rating", ""),
                "notes": c.get("notes", "")
            }
            
            # Episode tag update: update metadata
            if req.episode is not None:
                new_episode = req.episode.strip()
                c["episode"] = new_episode
                if new_episode:
                    ep_clean = new_episode
                    if ep_clean.startswith("Episode_"):
                        c["episode_folder"] = ep_clean
                    elif ep_clean.startswith("Eps_"):
                        c["episode_folder"] = f"Episode_{ep_clean[4:]}"
                    else:
                        c["episode_folder"] = f"Episode_{ep_clean}"
                else:
                    c["episode_folder"] = None

                # The metadata mirror is rebuilt above before the episode block, so without
                # this line the shoot list and reports keep the old episode even though the
                # top-level tag changed.
                if isinstance(c.get("metadata"), dict):
                    c["metadata"]["episode"] = c.get("episode", "")

            
            found = True
            break
            
    if not found:
        raise HTTPException(status_code=404, detail="Clip not found")
        
    save_metadata_atomic(req.dest_dir, data, "metadata.json")
    return {"status": "success"}

# ─── Bulk Rating Update ──────────────────────────────────────────────────────
# Updates rating for multiple clips at once. Useful for rough-cut preparation.
class BulkRatingRequest(BaseModel):
    dest_dir: str
    # List of clip_ids to update
    clip_ids: list[str]
    # Rating to apply: "OK", "ALT", "NG", or numeric "1"-"5"
    rating: str

@app.post("/api/clips/bulk_rating")
def bulk_update_rating(req: BulkRatingRequest):
    metadata_path = os.path.join(req.dest_dir, "metadata.json")
    if not os.path.exists(metadata_path):
        raise HTTPException(status_code=404, detail="metadata.json not found")

    data = load_metadata_safe(req.dest_dir, "metadata.json")
    clips = data.get("clips", [])
    rating = req.rating.upper()
    
    if rating not in ("OK", "ALT", "NG", "1", "2", "3", "4", "5"):
        raise HTTPException(status_code=400, detail=f"Invalid rating: {req.rating}")

    updated = 0
    for c in clips:
        c_id = c.get("id") or c.get("clip_id") or f"{c.get('card')}|{c.get('name')}"
        if c_id in req.clip_ids:
            c["rating"] = rating
            if isinstance(c.get("metadata"), dict):
                c["metadata"]["rating"] = rating
            updated += 1

    if updated > 0:
        save_metadata_atomic(req.dest_dir, data, "metadata.json")

    return {"status": "success", "updated": updated}

@app.post("/api/clip/delete")
def delete_clip(req: DeleteClipRequest):
    metadata_path = os.path.join(req.dest_dir, "metadata.json")
    if not os.path.exists(metadata_path):
        raise HTTPException(status_code=404, detail="metadata.json not found")

    data = load_metadata_safe(req.dest_dir, "metadata.json")
    clips = data.get("clips", [])
    original_length = len(clips)
    
    # Match specifically by ID first, then by (card, name), NEVER delete all clips of same name across cards!
    def is_clip_target(c):
        if c.get("id") and req.clip_id and c["id"] == req.clip_id:
            return True
        if req.clip_id and c.get("ingested_path") and req.clip_id == c["ingested_path"]:
            return True
        if getattr(req, "card", None) and c.get("card") == req.card and (c.get("name") == req.clip_id or os.path.basename(c.get("name", "")) == req.clip_id):
            return True
        if not c.get("id") and (c.get("name") == req.clip_id or os.path.basename(c.get("name", "")) == req.clip_id):
            return True
        return False
        
    target_clips = [c for c in clips if is_clip_target(c)]
    remaining_clips = [c for c in clips if not is_clip_target(c)]
    
    if not target_clips:
        raise HTTPException(status_code=404, detail="Clip not found")
        
    quarantine_dir = os.path.join(req.dest_dir, "_quarantine")
    os.makedirs(quarantine_dir, exist_ok=True)
    
    # Directly move all associated assets (RAW, proxy, still, audio) to _quarantine
    for c in target_clips:
        paths_to_quarantine = []
        raw_p = c.get("ingested_path")
        if raw_p:
            if not os.path.isabs(raw_p):
                raw_p = os.path.join(req.dest_dir, raw_p)
            paths_to_quarantine.append(raw_p)
            # Find sibling triad files (proxy, stills, audio)
            triad = find_triad_assets(req.dest_dir, raw_p)
            for tp in triad.get("all_paths", []):
                if tp not in paths_to_quarantine:
                    paths_to_quarantine.append(tp)
        else:
            # Fallback check proxy and still
            if c.get("proxy_path"):
                pp = c["proxy_path"]
                paths_to_quarantine.append(pp if os.path.isabs(pp) else os.path.join(req.dest_dir, pp))

        # --- Explicit sweep: ALL still fields from metadata (catches orphan stills not found by triad scan) ---
        _still_scalar_fields = [
            "still_path", "proxy_still_path", "ingest_still_path",
            "preview_still_path", "log_still", "lut1_still", "lut2_still"
        ]
        _still_dict_fields = ["still_paths", "preview_still_paths", "stills"]
        for _sf in _still_scalar_fields:
            _sp = c.get(_sf)
            if _sp:
                _sp = _sp if os.path.isabs(_sp) else os.path.join(req.dest_dir, _sp)
                if _sp not in paths_to_quarantine:
                    paths_to_quarantine.append(_sp)
        for _sdf in _still_dict_fields:
            _sd = c.get(_sdf)
            if isinstance(_sd, dict):
                for _sdv in _sd.values():
                    if _sdv:
                        _sdv = _sdv if os.path.isabs(_sdv) else os.path.join(req.dest_dir, _sdv)
                        if _sdv not in paths_to_quarantine:
                            paths_to_quarantine.append(_sdv)
                
        card_name = c.get("card") or c.get("card_name") or "Card_01"
        
        for p in paths_to_quarantine:
            if not os.path.exists(p) or p.startswith(quarantine_dir):
                continue
            try:
                rel = os.path.relpath(p, req.dest_dir)
            except Exception:
                rel = os.path.join(card_name, os.path.basename(p))
                
            target_quar = os.path.join(quarantine_dir, rel)
            robust_move(p, target_quar)

    # Prune empty directories
    try:
        from cli.utils import prune_empty_directories
        prune_empty_directories(os.path.join(req.dest_dir, "ingested_raw"))
        prune_empty_directories(os.path.join(req.dest_dir, "proxies"))
        prune_empty_directories(os.path.join(req.dest_dir, "stills"))
        prune_empty_directories(os.path.join(req.dest_dir, "ingested_audio"))
        prune_empty_directories(req.dest_dir, protected_names={"ingested_raw", "ingested_audio", "proxies", "stills", "reports", "davinci_project", "export_xml"})
        cleanup_empty_quarantine(req.dest_dir)
    except Exception:
        pass
        
    data["clips"] = remaining_clips
    save_metadata_atomic(req.dest_dir, data, "metadata.json")
    
    return {
        "status": "success", 
        "message": f"Clip deleted and moved to _quarantine/ with all associated media files."
    }

@app.post("/api/clips/move")
def move_clips(req: MoveClipRequest):
    src_meta_path = os.path.join(req.source_dir, "metadata.json")
    if not os.path.exists(src_meta_path):
        raise HTTPException(status_code=404, detail="Source metadata not found")
        
    src_data = load_metadata_safe(req.source_dir, "metadata.json")
        
    tgt_meta_path = os.path.join(req.target_dir, "metadata.json")
    tgt_data = {}
    if os.path.exists(tgt_meta_path):
        tgt_data = load_metadata_safe(req.target_dir, "metadata.json")
    else:
        tgt_data = {
            "project_metadata": src_data.get("project_metadata", {}).copy(),
            "clips": []
        }
        os.makedirs(req.target_dir, exist_ok=True)
        
    src_clips = src_data.get("clips", [])
    tgt_clips = tgt_data.get("clips", [])
    
    clips_to_move = []
    remaining_clips = []
    
    from cli.ingest import generate_mhl
    from cli.utils import prune_empty_directories
    from cli.exporters import export_gallery_report
    import datetime
    
    src_proj_title = src_data.get("project_metadata", {}).get("project_title") or os.path.basename(req.source_dir)
    tgt_proj_title = tgt_data.get("project_metadata", {}).get("project_title") or os.path.basename(req.target_dir)

    for c in src_clips:
        # Check by id, name, or card|name
        is_selected = (
            c.get("id") in req.clip_ids or 
            c.get("name") in req.clip_ids or 
            (c.get("card", "") + "|" + c.get("name", "")) in req.clip_ids
        )
        
        if is_selected:
            try:
                card_name = c.get("card") or "CAM_A"
                ep_dir = c.get("episode") or "_inbox"
                
                # 1. Move RAW Media Canonical
                src_raw = c.get("ingested_path") or c.get("original_path")
                if src_raw and not os.path.isabs(src_raw):
                    src_raw = os.path.join(req.source_dir, src_raw)
                
                if src_raw and os.path.exists(src_raw):
                    src_raw_parent = os.path.dirname(src_raw)
                    if src_raw_parent.lower().endswith(".rdc"):
                        rdc_name = os.path.basename(src_raw_parent)
                        tgt_rdc_dir = os.path.join(req.target_dir, "ingested_raw", card_name, rdc_name)
                        os.makedirs(os.path.dirname(tgt_rdc_dir), exist_ok=True)
                        if os.path.exists(tgt_rdc_dir):
                            for item in os.listdir(src_raw_parent):
                                s_f = os.path.join(src_raw_parent, item)
                                d_f = os.path.join(tgt_rdc_dir, item)
                                shutil.move(s_f, d_f)
                            shutil.rmtree(src_raw_parent, ignore_errors=True)
                        else:
                            shutil.move(src_raw_parent, tgt_rdc_dir)
                        c["ingested_path"] = os.path.join(tgt_rdc_dir, os.path.basename(src_raw))
                    else:
                        tgt_raw_file = os.path.join(req.target_dir, "ingested_raw", card_name, os.path.basename(src_raw))
                        os.makedirs(os.path.dirname(tgt_raw_file), exist_ok=True)
                        shutil.move(src_raw, tgt_raw_file)
                        c["ingested_path"] = tgt_raw_file

                # 2. Move Proxy File Canonical
                src_proxy = c.get("proxy_path")
                if src_proxy and not os.path.isabs(src_proxy):
                    src_proxy = os.path.join(req.source_dir, src_proxy)
                if src_proxy and os.path.exists(src_proxy):
                    tgt_proxy_file = os.path.join(req.target_dir, "proxies", card_name, ep_dir, os.path.basename(src_proxy))
                    os.makedirs(os.path.dirname(tgt_proxy_file), exist_ok=True)
                    shutil.move(src_proxy, tgt_proxy_file)
                    c["proxy_path"] = tgt_proxy_file

                # 3. Move Single Stills
                for k_still in ["still_path", "ingest_still_path", "preview_still_path"]:
                    src_st = c.get(k_still)
                    if src_st and not os.path.isabs(src_st):
                        src_st = os.path.join(req.source_dir, src_st)
                    if src_st and os.path.exists(src_st):
                        tgt_st_file = os.path.join(req.target_dir, "stills", card_name, ep_dir, os.path.basename(src_st))
                        os.makedirs(os.path.dirname(tgt_st_file), exist_ok=True)
                        shutil.move(src_st, tgt_st_file)
                        c[k_still] = tgt_st_file

                # 4. Move Still Dictionaries (lut1, lut2, log)
                for dict_key in ["still_paths", "preview_still_paths"]:
                    if c.get(dict_key) and isinstance(c[dict_key], dict):
                        for slot, st_path in list(c[dict_key].items()):
                            if st_path:
                                abs_st = st_path if os.path.isabs(st_path) else os.path.join(req.source_dir, st_path)
                                if os.path.exists(abs_st):
                                    tgt_dict_st = os.path.join(req.target_dir, "stills", card_name, ep_dir, os.path.basename(abs_st))
                                    os.makedirs(os.path.dirname(tgt_dict_st), exist_ok=True)
                                    shutil.move(abs_st, tgt_dict_st)
                                    c[dict_key][slot] = tgt_dict_st

                # 5. Move Synced Audio (if attached)
                src_audio = c.get("sync_audio_path") or c.get("synced_audio_path") or c.get("audio_path")
                if src_audio:
                    abs_aud = src_audio if os.path.isabs(src_audio) else os.path.join(req.source_dir, src_audio)
                    if os.path.exists(abs_aud):
                        tgt_aud_file = os.path.join(req.target_dir, "ingested_audio", card_name, os.path.basename(abs_aud))
                        os.makedirs(os.path.dirname(tgt_aud_file), exist_ok=True)
                        shutil.move(abs_aud, tgt_aud_file)
                        if "sync_audio_path" in c:
                            c["sync_audio_path"] = tgt_aud_file
                        if "synced_audio_path" in c:
                            c["synced_audio_path"] = tgt_aud_file
                        if "audio_path" in c:
                            c["audio_path"] = tgt_aud_file

                # Store original prefix if not present
                if "original_prefix" not in c:
                    src_prefix = src_data.get("project_metadata", {}).get("project_prefix", "")
                    if src_prefix:
                        c["original_prefix"] = src_prefix
                    
                # Update history & ownership in target clip
                history = c.get("move_history", [])
                history.append(src_proj_title)
                c["move_history"] = history
                c["project_title"] = tgt_proj_title
                c["transferred_from"] = src_proj_title
                c["transferred_at"] = datetime.datetime.now().isoformat()
                if "moved_to" in c:
                    del c["moved_to"]
                
                clips_to_move.append(c)
            except Exception as e:
                clip_label = c.get("name") or c.get("id", "unknown")
                print(f"[MoveClips Error] Failed to move {clip_label}: {e}")
                remaining_clips.append(c)
        else:
            remaining_clips.append(c)

    if not clips_to_move:
        raise HTTPException(status_code=400, detail="No matching clips found to move")

    # 1. Update Source Project: Clean Purge
    src_data["clips"] = remaining_clips
    export_json(src_data["clips"], src_meta_path, src_data.get("project_metadata"), preserve_backend_paths=False, overwrite=True)
    
    # Prune empty directories in Source Project
    try:
        prune_empty_directories(os.path.join(req.source_dir, "ingested_raw"))
        prune_empty_directories(os.path.join(req.source_dir, "proxies"))
        prune_empty_directories(os.path.join(req.source_dir, "stills"))
        prune_empty_directories(os.path.join(req.source_dir, "ingested_audio"))
        prune_empty_directories(req.source_dir, protected_names={"ingested_raw", "ingested_audio", "proxies", "stills", "reports", "davinci_project", "export_xml"})
    except Exception as pe:
        print(f"Notice: Source prune on move: {pe}")

    try:
        src_gallery_html = os.path.join(req.source_dir, "reports", "gallery_report.html")
        if os.path.exists(os.path.dirname(src_gallery_html)):
            export_gallery_report(src_data["clips"], src_gallery_html, src_data.get("project_metadata"))
    except Exception:
        pass

    # 2. Update Target Project
    tgt_clips.extend(clips_to_move)
    tgt_data["clips"] = tgt_clips
    export_json(tgt_data["clips"], tgt_meta_path, tgt_data.get("project_metadata"), preserve_backend_paths=False, overwrite=True)

    try:
        tgt_gallery_html = os.path.join(req.target_dir, "reports", "gallery_report.html")
        os.makedirs(os.path.dirname(tgt_gallery_html), exist_ok=True)
        export_gallery_report(tgt_data["clips"], tgt_gallery_html, tgt_data.get("project_metadata"))
    except Exception:
        pass

    # Generate MHL manifest per card inside ingested_raw/[CARD]/ (canonical location)
    try:
        from collections import defaultdict
        cards_clips_map = defaultdict(list)
        for cc in clips_to_move:
            if cc.get("checksum"):
                _card = cc.get("card") or "CAM_A"
                cards_clips_map[_card].append(cc)
        for _card_name, _card_clips in cards_clips_map.items():
            _card_dir = os.path.join(req.target_dir, "ingested_raw", _card_name)
            os.makedirs(_card_dir, exist_ok=True)
            generate_mhl(_card_dir, "xxhash64", _card_clips)
    except Exception as me:
        print(f"Notice: MHL generation on move: {me}")

    return {"status": "success", "moved_count": len(clips_to_move)}

@app.post("/api/project/init")
def init_project(req: InitProjectRequest):
    try:
        os.makedirs(req.target_dir, exist_ok=True)
        for sub in ["ingested_raw", "ingested_audio", "proxies", "stills", "reports", "davinci_project"]:
            os.makedirs(os.path.join(req.target_dir, sub), exist_ok=True)
        for sub in ["PDF", "CSV", "NLE", "HTML"]:
            os.makedirs(os.path.join(req.target_dir, "reports", sub), exist_ok=True)
            
        meta_path = os.path.join(req.target_dir, "metadata.json")
        if not os.path.exists(meta_path):
            data = {"project_metadata": req.project_metadata, "clips": []}
            save_metadata_atomic(req.target_dir, data, "metadata.json")
        return {"status": "success"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/project/create_episode")
def create_episode(req: CreateEpisodeRequest):
    try:
        base_dir = os.path.dirname(req.current_dest_dir)
        project_name = os.path.basename(base_dir) # typically project root
        
        # We assume req.current_dest_dir is like .../MyProject/EPS_01
        # so base_dir is .../MyProject
        # We need to create a new folder like .../MyProject/EPS_{req.episode_number}
        new_dir = os.path.join(base_dir, f"EPS_{req.episode_number}")
        os.makedirs(new_dir, exist_ok=True)
        
        # Copy metadata if exists
        src_meta = os.path.join(req.current_dest_dir, "metadata.json")
        if os.path.exists(src_meta):
            with open(src_meta, 'r') as f:
                src_data = json.load(f)
            
            pm = src_data.get("project_metadata", {}).copy()
            pm["episode"] = req.episode_number
            
            tgt_meta = os.path.join(new_dir, "metadata.json")
            export_json([], tgt_meta, pm, preserve_backend_paths=False)
            
        return {"status": "success", "new_dir": new_dir}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# ─── Project Commit ──────────────────────────────────────────────────────────
# Moves staged clips (with scene set) from _inbox/ or root Inbox/ to their
# final episode/scene folders. This is the explicit "commit" action that
# LoaderFlow operators trigger after tagging scenes/episodes.
# SpeedFlow calls this after its own commit preview (⌘↵) to sync both apps.
@app.post("/api/project/commit")
def commit_project(req: CommitRequest):
    metadata_path = os.path.join(req.dest_dir, "metadata.json")
    if not os.path.exists(metadata_path):
        raise HTTPException(status_code=404, detail="metadata.json not found")

    data = load_metadata_safe(req.dest_dir, "metadata.json")
    clips = data.get("clips", [])
    project_meta = data.get("project_metadata", {})
    project_prefix = get_canonical_project_prefix(req.dest_dir, project_meta)
    project_type = project_meta.get("project_type", "movie")

    moved_count = 0
    errors = []

    # 1) Handle root Inbox/ variant (optional)
    if req.promote_root_inbox:
        root_inbox_raw = os.path.join(req.dest_dir, "Inbox", "ingested_raw")
        root_inbox_proxy = os.path.join(req.dest_dir, "Inbox", "proxies")
        root_inbox_stills = os.path.join(req.dest_dir, "Inbox", "stills")
        
        for tree_name, root_inbox_tree in [("ingested_raw", root_inbox_raw), ("proxies", root_inbox_proxy), ("stills", root_inbox_stills)]:
            if os.path.isdir(root_inbox_tree):
                for card_dir in os.listdir(root_inbox_tree):
                    card_path = os.path.join(root_inbox_tree, card_dir)
                    if not os.path.isdir(card_path):
                        continue
                    for root, _, files in os.walk(card_path):
                        for f in files:
                            src_file = os.path.join(root, f)
                            # Find matching clip in metadata
                            matched_clip = None
                            for c in clips:
                                if c.get("name") == f or c.get("proxy_path", "").endswith(f) or c.get("ingested_path", "").endswith(f):
                                    if c.get("card") == card_dir:
                                        matched_clip = c
                                        break
                            if not matched_clip:
                                continue
                            scene = matched_clip.get("scene")
                            if not scene:
                                continue
                            
                            ep_clean = None
                            episode = matched_clip.get("episode_folder") or matched_clip.get("episode")
                            if project_type == "series" and episode:
                                ep_str = str(episode).strip()
                                if ep_str.startswith("Episode_"):
                                    ep_clean = ep_str
                                elif ep_str.startswith("Eps_"):
                                    ep_clean = f"Episode_{ep_str[4:]}"
                                else:
                                    ep_clean = f"Episode_{ep_str}"
                            
                            clip_prefix = matched_clip.get("original_prefix") or project_prefix
                            scene_folder = f"{clip_prefix}_Scene_{scene}" if clip_prefix else f"Scene_{scene}"
                            
                            if tree_name == "ingested_raw":
                                target_tree = os.path.join(req.dest_dir, "ingested_raw")
                            elif tree_name == "proxies":
                                target_tree = os.path.join(req.dest_dir, "proxies")
                            else:
                                target_tree = os.path.join(req.dest_dir, "stills")
                            
                            target_base = os.path.join(target_tree, card_dir)
                            if ep_clean:
                                target_base = os.path.join(target_base, ep_clean)
                            target_base = os.path.join(target_base, scene_folder)
                            
                            target_file = os.path.join(target_base, f)
                            robust_move(src_file, target_file)
                            
                            if tree_name == "ingested_raw":
                                matched_clip["ingested_path"] = target_file
                            elif tree_name == "proxies":
                                matched_clip["proxy_path"] = target_file
                                matched_clip["proxy_path_symlink"] = target_file
                            else:
                                matched_clip["still_path"] = target_file
                                matched_clip["preview_still_path"] = target_file
                            moved_count += 1

    # 2) Move clips with scene set from _inbox/ to episode/scene folders
    for c in clips:
        scene = c.get("scene")
        if not scene or req.skip_committed:
            continue

        card = c.get("card")
        episode = c.get("episode_folder") or c.get("episode")
        if not card:
            errors.append(f"Clip {c.get('name')} has no card")
            continue

        card_folder = f"{project_prefix}_{card}" if project_prefix and not card.startswith(project_prefix) else card
        ep_clean = None
        if project_type == "series" and episode:
            ep_str = str(episode).strip()
            if ep_str.startswith("Episode_"):
                ep_clean = ep_str
            elif ep_str.startswith("Eps_"):
                ep_clean = f"Episode_{ep_str[4:]}"
            else:
                ep_clean = f"Episode_{ep_str}"

        clip_prefix = c.get("original_prefix") or project_prefix
        scene_folder = f"{clip_prefix}_Scene_{scene}" if clip_prefix else f"Scene_{scene}"
        shot = c.get("shot")
        isolate = c.get("isolate_shot", False)
        shot_folder = None
        if isolate and shot:
            shot_folder = f"{clip_prefix}_Shot_{shot}" if clip_prefix else f"Shot_{shot}"

        def build_target(tree_name):
            base = os.path.join(req.dest_dir, tree_name, card_folder)
            if ep_clean:
                base = os.path.join(base, ep_clean)
            base = os.path.join(base, scene_folder)
            if shot_folder:
                base = os.path.join(base, shot_folder)
            return base

        raw_target_dir = build_target("ingested_raw")
        proxy_target_dir = build_target("proxies")
        stills_target_dir = build_target("stills")

        moved_any = False
        for field, target_dir in [
            ("ingested_path", raw_target_dir),
            ("proxy_path", proxy_target_dir),
            ("proxy_path_symlink", proxy_target_dir),
            ("still_path", stills_target_dir),
            ("preview_still_path", stills_target_dir),
            ("ingest_still_path", stills_target_dir),
            ("log_still", stills_target_dir),
            ("lut1_still", stills_target_dir),
            ("lut2_still", stills_target_dir),
        ]:
            src = c.get(field)
            if src and not os.path.isabs(src):
                src = os.path.join(req.dest_dir, src)
            if src and os.path.exists(src):
                filename = os.path.basename(src)
                dst = os.path.join(target_dir, filename)
                robust_move(src, dst)
                c[field] = dst
                moved_any = True

        for dict_field in ["still_paths", "preview_still_paths", "stills"]:
            if isinstance(c.get(dict_field), dict):
                for key, src in c[dict_field].items():
                    if src and not os.path.isabs(src):
                        src = os.path.join(req.dest_dir, src)
                    if src and os.path.exists(src):
                        filename = os.path.basename(src)
                        dst = os.path.join(stills_target_dir, filename)
                        robust_move(src, dst)
                        c[dict_field][key] = dst
                        moved_any = True

        if moved_any:
            moved_count += 1

    # 3) Prune empty _inbox directories
    for tree_name in ["ingested_raw", "proxies", "stills"]:
        tree_root = os.path.join(req.dest_dir, tree_name)
        if os.path.isdir(tree_root):
            for card_dir in os.listdir(tree_root):
                inbox_dir = os.path.join(tree_root, card_dir, "_inbox")
                if os.path.isdir(inbox_dir):
                    try:
                        from cli.utils import prune_empty_directories
                        prune_empty_directories(inbox_dir)
                        if not os.listdir(inbox_dir):
                            os.rmdir(inbox_dir)
                    except Exception:
                        pass

    # 4) Save updated metadata
    if moved_count > 0:
        save_metadata_atomic(req.dest_dir, data, "metadata.json")

    return {"status": "success", "moved_count": moved_count, "errors": errors}

def effective_proxy_quality(quality: Optional[str]) -> str:
    """Resolve the built-in 'proxy'/None default to a concrete codec quality.

    Linux/Windows (Chromium/WebKitGTK) cannot decode ProRes/DNxHD natively, so the default
    proxy is H.264 MP4 — instantly browser-playable with zero on-open web-cache transcode.
    macOS keeps ProRes (AVFoundation hardware decode) with identical 'proxy' semantics.
    """
    q = (quality or "proxy").strip().lower()
    if q in ("proxy", "default", "", "none"):
        return "h264_proxy" if not sys.platform.startswith("darwin") else "prores_proxy"
    return q


def _prewarm_web_cache(proxy_path: Optional[str]) -> None:
    """Build the H.264 web-playback cache in the same pass so the GUI never transcodes on open.

    Only codecs browsers cannot decode natively (ProRes/DNxHD/HEVC) are pre-warmed. H.264
    output is browser-compatible and served directly, so no cache is needed there.
    """
    if not proxy_path or not os.path.exists(proxy_path):
        return
    try:
        if not is_video_browser_compatible(proxy_path):
            get_cached_web_compatible_video(proxy_path)
    except Exception as e:
        logger.warning(f"[WebCachePrewarm] pre-warm failed for {proxy_path}: {e}")

def run_transcode_single(job_id: str, req: TranscodeSingleRequest):
    PowerAssertionGuard.acquire(f"Single Transcode {job_id}")
    try:
        cancel_event = threading.Event()
        job_cancel_events[job_id] = cancel_event
        job_progress[job_id] = {"status": "running", "progress": 0, "description": "Extracting metadata..."}

        quality = effective_proxy_quality(req.quality)

        import os
        from cli.ingest import detect_camera_info
        from cli.transcoder import transcode_video
        from cli.ingest import extract_quick_thumbnail
        
        src = req.src_file
        if not os.path.exists(src):
            raise Exception("Source file not found")
            
        base_name = os.path.splitext(os.path.basename(src))[0]
        clip_info = {
            "name": base_name,
            "original_path": src,
            "start_tc": "00:00:00:00",
            "resolution": "1920x1080",
            "fps": 25.0
        }
        
        lower_name = src.lower()
        if lower_name.endswith('.r3d'):
            clip_info["camera_brand"] = "RED"
            clip_info["log_profile"] = "LOG3G10"
            try:
                from cli.transcoders.red_wrapper import get_r3d_info
                r_info = get_r3d_info(src)
                clip_info["resolution"] = f"{r_info['width']}x{r_info['height']}"
                clip_info["fps"] = float(r_info['framerate'])
                clip_info["start_tc"] = r_info.get('start_tc', "00:00:00:00")
            except: pass
        elif lower_name.endswith('.braw'):
            clip_info["camera_brand"] = "BLACKMAGIC"
            clip_info["log_profile"] = "BMDFILM"
            try:
                from cli.transcoders.braw_wrapper import get_braw_info
                b_info = get_braw_info(src)
                clip_info["resolution"] = f"{b_info['width']}x{b_info['height']}"
                clip_info["fps"] = float(b_info['framerate'])
                clip_info["start_tc"] = b_info.get('start_tc', "00:00:00:00")
            except: pass
        else:
            try:
                from cli.transcoders.arri_wrapper import is_arri_file, get_arri_info
                if is_arri_file(src):
                    clip_info["camera_brand"] = "ARRI"
                    clip_info["log_profile"] = "LOGC4"
                    a_info = get_arri_info(src)
                    clip_info["resolution"] = f"{a_info['width']}x{a_info['height']}"
                    clip_info["fps"] = float(a_info['framerate'])
                    clip_info["start_tc"] = a_info.get('start_tc', "00:00:00:00")
                else:
                    from cli.ingest import extract_metadata
                    meta_info = extract_metadata(src)
                    if meta_info:
                        clip_info["resolution"] = meta_info.get("resolution", "1920x1080")
                        clip_info["fps"] = float(meta_info.get("fps", 25.0))
                        clip_info["start_tc"] = meta_info.get("start_tc", "00:00:00:00")
                        clip_info["camera_brand"] = meta_info.get("camera_brand", "GENERIC")
                        clip_info["log_profile"] = meta_info.get("log_profile", "REC709")
            except Exception as ex:
                print(f"Warning: Single transcode info extract failed: {ex}")
            
        # Determine target proxy and still output paths
        proxy_path = None
        still_path = None
        
        # Check if project metadata already defines the destination structure for this clip
        metadata_file = os.path.join(req.dest_dir, "metadata.json")
        if os.path.exists(metadata_file):
            try:
                meta = load_metadata_safe(req.dest_dir, "metadata.json")
                for c in meta.get("clips", []):
                    if c.get("ingested_path") == src or c.get("original_path") == src:
                        clip_info.update(c)
                        if c.get("proxy_path"):
                            proxy_path = c["proxy_path"]
                        if c.get("still_path"):
                            still_path = c["still_path"]
                        break
            except Exception as e:
                print(f"Warning: Could not read existing metadata for paths: {e}")

        # Compute output file extension based on quality
        out_ext = ".mov"
        if quality in ["h264_proxy", "h265_hq"]:
            out_ext = ".mp4"

        # Apply Auto-Rename template if requested
        proxy_basename = base_name
        if req.rename_proxy and req.rename_template:
            from cli.utils import format_custom_rename
            formatted_name = format_custom_rename(
                template=req.rename_template,
                clip=clip_info,
                project_prefix="",
                basename=base_name
            )
            if formatted_name:
                proxy_basename = formatted_name

        if not proxy_path:
            # Fallback path if not already registered in metadata.json
            if "ingested_raw" in src:
                proxy_path = src.replace("ingested_raw", "proxies")
                proxy_path = os.path.splitext(proxy_path)[0] + out_ext
            else:
                proxy_path = os.path.join(req.dest_dir, "proxies", f"{proxy_basename}{out_ext}")
                
        if not still_path:
            if "ingested_raw" in src:
                still_path = src.replace("ingested_raw", "stills")
                still_path = os.path.splitext(still_path)[0] + "_RawThumb.jpg"
            else:
                still_path = os.path.join(req.dest_dir, "stills", f"{base_name}_RawThumb.jpg")
                
        os.makedirs(os.path.dirname(proxy_path), exist_ok=True)
        os.makedirs(os.path.dirname(still_path), exist_ok=True)

        def progress_cb(prog):
            if not cancel_event.is_set():
                job_progress[job_id]["progress"] = prog
                job_progress[job_id]["description"] = f"Transcoding {base_name}... {prog}%"

        job_progress[job_id]["description"] = f"Transcoding {base_name}..."
        single_sync_audio = (clip_info.get("sync_audio_path") or clip_info.get("synced_audio_path") or clip_info.get("audio_path")) if getattr(req, "embed_sync_audio", True) else None
        single_sync_offset = clip_info.get("sync_offset", 0.0) if getattr(req, "embed_sync_audio", True) else 0.0
        if single_sync_audio and not os.path.isabs(single_sync_audio):
            single_sync_audio = os.path.join(req.dest_dir, single_sync_audio)
        transcode_video(
            src, proxy_path, quality=quality, resolution=req.resolution,
            thermal_safe=bool(req.thermal_safe), lut_path=req.lut, auto_cst=True,
            clip_info=clip_info, progress_callback=progress_cb,
            sync_audio_path=single_sync_audio, sync_offset=single_sync_offset,
            cancel_event=cancel_event, burn_in_metadata=req.burn_in_metadata
        )
        
        if cancel_event.is_set():
            job_progress[job_id] = {"status": "error", "progress": 0, "description": "Cancelled"}
            return
            
        job_progress[job_id]["description"] = "Extracting Still Image..."
        extract_quick_thumbnail(proxy_path if os.path.exists(proxy_path) else src, still_path, 1.0)

        # Pre-warm the web playback cache so the GUI plays this proxy instantly on open
        # (ProRes/DNxHD proxies get their H.264 cache built right here, once per file).
        job_progress[job_id]["description"] = "Warming web playback cache..."
        _prewarm_web_cache(proxy_path)
        
        # Update metadata.json to register the new proxy_path and still_path
        job_progress[job_id]["description"] = "Updating metadata..."
        try:
            metadata_file = os.path.join(req.dest_dir, "metadata.json")
            if os.path.exists(metadata_file):
                meta = load_metadata_safe(req.dest_dir, "metadata.json")
                
                clip_found = False
                for clip in meta.get("clips", []):
                    if clip.get("ingested_path") == src or clip.get("original_path") == src:
                        # Migrate orphaned proxy
                        # Only move the old proxy when the fresh transcode did NOT produce a
                        # file (e.g. transcode failed silently). Never clobber a newly
                        # transcoded proxy — with the Linux H.264 default the extension now
                        # differs from the old ProRes .mov (old_proxy != proxy_path), and
                        # moving the old stream over the new file would corrupt it.
                        old_proxy = clip.get("proxy_path")
                        if old_proxy and old_proxy != proxy_path and os.path.exists(old_proxy) and not os.path.exists(proxy_path):
                            import shutil
                            try:
                                os.makedirs(os.path.dirname(proxy_path), exist_ok=True)
                                shutil.move(old_proxy, proxy_path)
                            except Exception: pass

                        if os.path.exists(proxy_path):
                            clip["proxy_path"] = proxy_path
                            clip["proxy_clip_name"] = os.path.basename(proxy_path)
                            clip["original_clip_name"] = clip.get("name", "")
                            clip["clip_id"] = clip.get("id") or f"{clip.get('card', 'Unknown')}_{clip.get('name', '')}"
                            clip["metadata"] = {
                                "scene": clip.get("scene", ""),
                                "shot": clip.get("shot", ""),
                                "take": clip.get("take", ""),
                                "episode": clip.get("episode", ""),
                                "rating": clip.get("rating", ""),
                                "notes": clip.get("notes", "")
                            }
                            
                        # Migrate orphaned still (same guard: never clobber a freshly extracted still)
                        old_still = clip.get("still_path")
                        if old_still and old_still != still_path and os.path.exists(old_still) and not os.path.exists(still_path):
                            import shutil
                            try:
                                os.makedirs(os.path.dirname(still_path), exist_ok=True)
                                shutil.move(old_still, still_path)
                            except Exception: pass

                        if os.path.exists(still_path):
                            clip["still_path"] = still_path
                        
                        clip_found = True
                        break
                
                if clip_found:
                    save_metadata_atomic(req.dest_dir, meta, "metadata.json")
                    
                    # If reports exist, regenerate them to include the new proxy
                    project_type_val = meta.get("project_metadata", {}).get("project_type", "movie")
                    if project_type_val == "series":
                        reports_dir = _resolve_reports_dir(req.dest_dir)
                    else:
                        reports_dir = os.path.join(req.dest_dir, "reports")
                        
                    try:
                        pdf_dir = os.path.join(reports_dir, "PDF")
                        csv_dir = os.path.join(reports_dir, "CSV")
                        html_dir = os.path.join(reports_dir, "HTML")
                        os.makedirs(pdf_dir, exist_ok=True)
                        os.makedirs(csv_dir, exist_ok=True)
                        os.makedirs(html_dir, exist_ok=True)
                        from cli.exporters import export_html_report, export_html_editor_report, export_pdf_report, export_gallery_report, export_pdf_editor_report, export_csv
                        pm = meta.get("project_metadata")
                        export_html_report(meta["clips"], os.path.join(html_dir, "shoot_list_report.html"), pm)
                        export_html_editor_report(meta["clips"], os.path.join(html_dir, "editor_scene_report.html"), pm)
                        export_gallery_report(meta["clips"], os.path.join(html_dir, "gallery_report.html"), pm)
                        export_html_report(meta["clips"], os.path.join(reports_dir, "shoot_list_report.html"), pm)
                        export_html_editor_report(meta["clips"], os.path.join(reports_dir, "editor_scene_report.html"), pm)
                        export_gallery_report(meta["clips"], os.path.join(reports_dir, "gallery_report.html"), pm)
                        export_pdf_report(meta["clips"], os.path.join(pdf_dir, "DIT_Report.pdf"), pm)
                        export_pdf_editor_report(meta["clips"], os.path.join(pdf_dir, "Editor_Scene_Report.pdf"), pm)
                        export_csv(meta["clips"], os.path.join(csv_dir, "DIT_Report.csv"), pm)
                        export_csv(meta["clips"], os.path.join(csv_dir, "Editor_Scene_Report.csv"), pm)
                    except Exception as export_e:
                        print(f"Warning: Could not regenerate reports: {export_e}", file=sys.stderr)
        except Exception as meta_e:
            print(f"Warning: Could not update metadata.json: {meta_e}", file=sys.stderr)

        
        job_progress[job_id] = {"status": "success", "progress": 100, "description": "Completed"}
    except Exception as e:
        job_progress[job_id] = {"status": "error", "progress": 0, "description": f"Failed: {str(e)}"}
    finally:
        PowerAssertionGuard.release(f"Single Transcode {job_id}")

def run_transcode(job_id: str, dest_dir: str, lut: str = None, lut2: str = None, engine: str = "ffmpeg", project_type: str = "movie", rename_proxy: bool = False, rename_template: str = "{prefix}_{basename}_SC{scene}_SH{shot}", quality: str = "proxy", resolution: str = "same", thermal_safe: bool = True, proxy_structure: str = "flat", stills_structure: str = "flat", skip_existing: bool = True, selected_cards: list = None, card_lut_map: dict = None, project_title: str = None, episode: str = None, burn_in_metadata: bool = False, embed_sync_audio: bool = True):
    PowerAssertionGuard.acquire(f"Transcode {job_id}")
    try:
        cancel_event = threading.Event()
        job_cancel_events[job_id] = cancel_event
        transcode_log = []
        
        def update_state(status, progress, description):
            job_progress[job_id] = {
                "status": status,
                "progress": progress,
                "description": description,
                "transcode_log": transcode_log
            }
        
        update_state("running", 0, f"Starting transcode using {engine}...")
        
        data = load_metadata_safe(dest_dir, "metadata.json")
        metadata_path = os.path.join(dest_dir, "metadata.json")
            
        clips = data.get("clips", [])
        if not clips:
            raise Exception("No clips found in metadata.")
            
        proxy_dir = os.path.join(dest_dir, "proxies")
        stills_dir = os.path.join(dest_dir, "stills")
        
        # Clean LUTs once for all clips
        clean_lut1 = clean_ffmpeg_lut(lut, dest_dir)
        clean_lut2 = clean_ffmpeg_lut(lut2, dest_dir)
        
        failed_count = 0
        speed_profiles = {}
        from cli.transcoders.arri_wrapper import is_arri_file, extract_arri_still
        from cli.transcoders.red_wrapper import is_red_file, extract_single_frame as extract_red_frame
        from cli.transcoders.braw_wrapper import is_braw_file, extract_single_frame as extract_braw_frame
        if engine == "ffmpeg":
            # Resolve the built-in 'proxy' default to a concrete codec per platform (H.264 on
            # Linux/Windows so proxies are browser-playable; ProRes on macOS). The DaVinci engine
            # branch below intentionally keeps its own ProRes-only behaviour.
            quality = effective_proxy_quality(quality)
            out_ext = ".mp4" if quality in ("h264_proxy", "h265_hq") else ".mov"
            for idx, c in enumerate(clips):
                if cancel_event.is_set():
                    update_state("error", (idx / max(len(clips), 1)) * 100, "Transcode Cancelled by User")
                    break

                clip_name = c["name"]
                
                # Inject project-level tags so generate_proxy_filename can use them
                pm = data.get("project_metadata", {})
                _proj_title = project_title or pm.get("project_title", "")
                _episode    = c.get("episode") or episode or pm.get("episode", "")
                _proj_prefix = pm.get("project_prefix") or pm.get("project_code", "")
                c["_project_title"] = _proj_title
                c["_episode"]       = _episode
                c["_project_prefix"] = _proj_prefix
                
                # Backward compat: save ingest_still_path if not yet set
                # ingest_still_path = the permanent original RAW thumbnail (never overwritten by transcode)
                if not c.get("ingest_still_path") and c.get("still_path"):
                    # Always preserve the earliest known still as ingest_still_path (permanent RAW thumb)
                    c["ingest_still_path"] = c["still_path"]
                
                name_suffix = "_Proxy"
                proxy_basename = generate_proxy_filename(c, rename_proxy, suffix=name_suffix, template=rename_template)
                if rename_proxy:
                    c["renamed_to"] = generate_proxy_filename(c, True, suffix="", template=rename_template)
                else:
                    c.pop("renamed_to", None)
                
                c["clip_id"] = c.get("id") or f"{c.get('card', 'Unknown')}_{c.get('name', '')}"
                c["original_clip_name"] = c.get("name", "")
                c["proxy_clip_name"] = f"{proxy_basename}{out_ext}"
                c["metadata"] = {
                    "scene": c.get("scene", ""),
                    "shot": c.get("shot", ""),
                    "take": c.get("take", ""),
                    "episode": c.get("episode", ""),
                    "rating": c.get("rating", ""),
                    "notes": c.get("notes", "")
                }
                
                # Structure Logic
                card = c.get("card", "")
                if not card:
                    # Fallback logic if card was not provided during ingest
                    ingested_path = c.get("ingested_path", "")
                    if ingested_path:
                        # Depending on folder structure, card could be parent of parent etc.
                        # We try to find the folder directly inside 'ingested_raw' or 'ingested_audio'
                        parts = ingested_path.replace("\\", "/").split("/")
                        for i, part in enumerate(parts):
                            if part in ("ingested_raw", "ingested_audio") and i + 1 < len(parts):
                                card = parts[i+1]
                                break
                        if not card or card == "PRIVATE":
                             brand = c.get("camera_brand")
                             card = brand if brand else "Unknown_Card"
                    else:
                        brand = c.get("camera_brand")
                        card = brand if brand else "Unknown_Card"
                        
                # Skip if card is not in selected_cards
                if selected_cards and card not in selected_cards:
                    # Still consider it "done" for progress math but skipped
                    continue
                        
                raw_scene = str(c.get("scene", "")).strip().replace("/", "-").replace("\\", "-")
                raw_shot  = str(c.get("shot", "")).strip().replace("/", "-").replace("\\", "-")
                raw_take  = str(c.get("take", "")).strip().replace("/", "-").replace("\\", "-")
                isolate   = c.get("isolate_shot", False)
                
                # Fetch prefix first to use in scene folder names
                pm = data.get("project_metadata", {})
                project_prefix = get_canonical_project_prefix(dest_dir, pm)
                clip_prefix = c.get("original_prefix") or project_prefix
                
                scene_folder_parts = []
                if raw_scene:
                    scene_name = f"{clip_prefix}_Scene_{raw_scene}" if clip_prefix else f"Scene_{raw_scene}"
                    scene_folder_parts.append(scene_name)
                    if raw_shot and isolate:
                        shot_name = f"{clip_prefix}_Shot_{raw_shot}" if clip_prefix else f"Shot_{raw_shot}"
                        scene_folder_parts.append(shot_name)
                scene_folder_name = os.path.join(*scene_folder_parts) if scene_folder_parts else ""
                take_folder_name  = f"{clip_prefix}_Take_{raw_take}" if (raw_take and clip_prefix) else (f"Take_{raw_take}" if raw_take else "")
                
                card_folder = f"{clip_prefix}_{card}" if clip_prefix and not card.startswith(clip_prefix) else card

                # Episode/Inbox resolution per clip: proxies / [Card] / [Episode_X] / [Scene] / [clip]
                clip_ep = c.get("episode_folder") or c.get("episode")
                ep_clean = None
                if project_type == "series" and clip_ep:
                    ep_str = str(clip_ep).strip()
                    # Normalize to raw number (strip existing Episode_ or Eps_ prefix)
                    if ep_str.startswith("Episode_"):
                        ep_num = ep_str[8:]
                    elif ep_str.startswith("Eps_"):
                        ep_num = ep_str[4:]
                    else:
                        ep_num = ep_str
                    ep_clean = f"Episode_{ep_num}"
                
                proxy_base_parts = [dest_dir, "proxies"]
                stills_base_parts = [dest_dir, "stills"]
                if card_folder:
                    proxy_base_parts.append(card_folder)
                    stills_base_parts.append(card_folder)
                if ep_clean:
                    proxy_base_parts.append(ep_clean)
                    stills_base_parts.append(ep_clean)
                # Do NOT add episode-level _inbox here. If no episode, staging is handled
                # at scene level (clip goes to _inbox under card) or root Inbox/ variant.
                # Adding it here caused double _inbox (Card/_inbox/_inbox) when scene also missing.
                    
                curr_proxy_dir = os.path.join(*proxy_base_parts)
                curr_stills_dir = os.path.join(*stills_base_parts)
                
                if proxy_structure == "by_card":
                    if scene_folder_name:
                        clip_proxy_dir = os.path.join(curr_proxy_dir, scene_folder_name)
                    else:
                        # ── _INBOX: belum ada scene → parkir sementara ──
                        clip_proxy_dir = os.path.join(curr_proxy_dir, "_inbox")
                    os.makedirs(clip_proxy_dir, exist_ok=True)
                    proxy_path = os.path.join(clip_proxy_dir, f"{proxy_basename}{out_ext}")
                    symlink_path = None
                elif proxy_structure == "by_scene_take":
                    if scene_folder_name:
                        if take_folder_name:
                            scene_rel_dir = os.path.join(scene_folder_name, take_folder_name)
                        else:
                            scene_rel_dir = scene_folder_name
                    else:
                        # ── _INBOX: belum ada scene → parkir sementara ──
                        scene_rel_dir = "_inbox"
                    
                    clip_proxy_dir_scene = os.path.join(curr_proxy_dir, scene_rel_dir)
                    os.makedirs(clip_proxy_dir_scene, exist_ok=True)
                    proxy_path = os.path.join(clip_proxy_dir_scene, f"{proxy_basename}{out_ext}")
                    
                    clip_proxy_dir_card = os.path.join(curr_proxy_dir, card_folder)
                    os.makedirs(clip_proxy_dir_card, exist_ok=True)
                    symlink_path = os.path.join(clip_proxy_dir_card, f"{proxy_basename}{out_ext}")
                else:
                    # Flat structure
                    clip_proxy_dir = curr_proxy_dir
                    os.makedirs(clip_proxy_dir, exist_ok=True)
                    proxy_path = os.path.join(clip_proxy_dir, f"{proxy_basename}{out_ext}")
                    symlink_path = None
                    
                if stills_structure == "by_card":
                    if scene_folder_name:
                        still_base_path = os.path.join(curr_stills_dir, scene_folder_name)
                    else:
                        # ── _INBOX: belum ada scene → parkir sementara ──
                        still_base_path = os.path.join(curr_stills_dir, "_inbox")
                elif stills_structure == "by_scene_take":
                    if scene_folder_name:
                        if take_folder_name:
                            still_base_path = os.path.join(curr_stills_dir, scene_folder_name, take_folder_name)
                        else:
                            still_base_path = os.path.join(curr_stills_dir, scene_folder_name)
                    else:
                        # ── _INBOX: belum ada scene → parkir sementara ──
                        still_base_path = os.path.join(curr_stills_dir, "_inbox")
                else:
                    still_base_path = curr_stills_dir
                os.makedirs(still_base_path, exist_ok=True)
                
                still_path = os.path.join(still_base_path, f"{proxy_basename}_Still.jpg")
                
                import shutil
                
                # ── CLEANUP OLD PROXIES IF TAGS/FILENAME CHANGED ──
                old_proxy = c.get("proxy_path")
                if old_proxy and old_proxy != proxy_path and os.path.exists(old_proxy):
                    try:
                        os.remove(old_proxy)
                    except Exception as e:
                        print(f"Warning: Failed to remove old proxy {old_proxy}: {e}")
                
                old_symlink = c.get("proxy_path_symlink")
                if old_symlink and old_symlink != symlink_path and os.path.exists(old_symlink):
                    try:
                        os.remove(old_symlink)
                    except Exception as e:
                        print(f"Warning: Failed to remove old symlink {old_symlink}: {e}")
                            
                # Check skip existing based on the NEW target path
                if skip_existing and os.path.exists(proxy_path) and os.path.getsize(proxy_path) > 0:
                    c["proxy_path"] = proxy_path
                    c["proxy_clip_name"] = os.path.basename(proxy_path)
                    c["original_clip_name"] = c.get("name", "")
                    c["clip_id"] = c.get("id") or f"{card}_{c.get('name', '')}"
                    c["metadata"] = {
                        "scene": c.get("scene", ""),
                        "shot": c.get("shot", ""),
                        "take": c.get("take", ""),
                        "episode": c.get("episode", ""),
                        "rating": c.get("rating", ""),
                        "notes": c.get("notes", "")
                    }
                    if symlink_path:
                        c["proxy_path_symlink"] = symlink_path
                    
                    # Atomic save per clip
                    export_json(clips, metadata_path, data.get("project_metadata"), preserve_backend_paths=False)
                    
                    base_prog = (idx / len(clips)) * 100
                    update_state("running", base_prog + (100/len(clips)), f"Skipping {clip_name} (Already exists)")
                    transcode_log.append({"clip": clip_name, "status": "skipped"})
                    continue
                
                # Transcode logic (Proxy / Final)
                base_prog = (idx / len(clips)) * 100
                update_state("running", base_prog, f"Transcoding {idx+1}/{len(clips)}: {clip_name} to {quality.upper()}")
                
                ext = os.path.splitext(c.get("original_path", c.get("ingested_path", "")))[1].lower()
                
                # Default speeds if not profiled yet (seconds processed per real-time second)
                # MP4/MOV (FX3 etc) with HW accel can easily do 50+ fps (2x realtime). R3D might do 0.5x realtime.
                if ext not in speed_profiles:
                    speed_profiles[ext] = 2.0 if ext in ['.mp4', '.mov', '.mxf'] else 0.5
                
                job_start_time = time.time()
                current_clip_start_time = time.time()
                
                def update_progress(seconds):
                    dur = c.get("duration_seconds", 0.0)
                    if dur > 0:
                        pct = (seconds / dur) * (100 / len(clips)) * 0.5
                        job_progress[job_id]["progress"] = base_prog + pct
                        
                    # Calculate Codec-Aware ETA
                    elapsed = time.time() - current_clip_start_time
                    if elapsed > 2.0 and seconds > 0:
                        # Update speed profile for this extension (moving average)
                        current_speed = seconds / elapsed
                        speed_profiles[ext] = (speed_profiles[ext] * 0.7) + (current_speed * 0.3)
                    
                    # Calculate remaining time
                    total_eta = 0.0
                    
                    # 1. Remaining time for current clip
                    if dur > 0:
                        rem_sec_current = max(0, dur - seconds)
                        total_eta += rem_sec_current / speed_profiles[ext]
                        
                    # 2. Remaining time for future clips in the queue
                    for future_idx in range(idx + 1, len(clips)):
                        fc = clips[future_idx]
                        f_ext = os.path.splitext(fc.get("original_path", fc.get("ingested_path", "")))[1].lower()
                        f_dur = fc.get("duration_seconds", 0.0)
                        
                        f_speed = speed_profiles.get(f_ext, 2.0 if f_ext in ['.mp4', '.mov', '.mxf'] else 0.5)
                        total_eta += f_dur / f_speed
                        
                    # Format ETA string
                    eta_mins = int(total_eta // 60)
                    eta_secs = int(total_eta % 60)
                    job_progress[job_id]["eta"] = f"{eta_mins}m {eta_secs}s"
                        
                sync_audio_path = (c.get("sync_audio_path") or c.get("synced_audio_path") or c.get("audio_path")) if embed_sync_audio else None
                sync_offset = c.get("sync_offset", 0.0) if embed_sync_audio else 0.0
                if sync_audio_path and not os.path.isabs(sync_audio_path):
                    sync_audio_path = os.path.join(dest_dir, sync_audio_path)
                
                # Guard: check source file
                input_path = c.get("ingested_path", "")
                if not input_path or not os.path.exists(input_path):
                    print(f"Warning: Clip '{clip_name}' has no valid ingested_path ('{input_path}'), skipping transcode.")
                    failed_count += 1
                    transcode_log.append({"clip": clip_name, "status": "error", "reason": "missing_source"})
                    continue

                # Determine Embedded LUT
                embedded_lut_path = None
                raw_lut1_source = None
                c_lut = None
                # Default to "auto" so per-camera CST is used unless explicitly overridden.
                # This prevents the global LUT from being applied to all clips (e.g., ARRI LUT on BRAW/RED).
                c_mode = "auto"
                if card_lut_map and card:
                    c_lut = card_lut_map.get(card)
                    if isinstance(c_lut, dict):
                        c_mode = c_lut.get("mode")
                        if c_mode in ["manual", "selected", "custom"] and c_lut.get("path"):
                            raw_lut1_source = c_lut.get("path")
                            embedded_lut_path = c_lut.get("path")
                        elif c_mode == "auto":
                            auto_lut = find_auto_cst_lut(c.get("camera_brand") or "ARRI", c.get("log_profile"))
                            raw_lut1_source = auto_lut
                            embedded_lut_path = auto_lut
                    elif isinstance(c_lut, str) and c_lut.strip():
                        if c_lut.strip().lower() == "none":
                            c_mode = "none"
                        else:
                            raw_lut1_source = c_lut.strip()
                            embedded_lut_path = c_lut.strip()
                            
                # Fallback 1: global LUT 1 ONLY when card-level LUT is explicitly set to manual mode.
                # c_mode defaults to "auto" (per-camera CST). Global LUT applies only for
                # "manual"/"selected"/"custom" modes. "auto" uses per-camera CST (Fallback 2).
                # "none" means no LUT at all.
                if not embedded_lut_path and lut and c_mode in ("manual", "selected", "custom"):
                    raw_lut1_source = lut
                    embedded_lut_path = clean_lut1

                # Fallback 2: Auto-detect LUT from camera brand ONLY IF c_mode == 'auto'
                # CRITICAL: If user explicitly selected 'none' (None / As Source), NEVER apply any LUT or CST curve!
                if not embedded_lut_path and c_mode == "auto":
                    c_brand = c.get("camera_brand")
                    c_log = c.get("log_profile")
                    if not c_brand and input_path:
                        if is_arri_file(input_path):
                            c_brand = "ARRI"
                            c_log = "LOGC4"
                        else:
                            try:
                                from cli.ingest import detect_camera_brand_and_log
                                probed_brand, probed_log = detect_camera_brand_and_log(input_path)
                                if probed_brand:
                                    c_brand = probed_brand
                                    c_log = probed_log
                            except Exception:
                                pass
                    if c_brand:
                        auto_lut = find_auto_cst_lut(c_brand, c_log)
                        if auto_lut:
                            raw_lut1_source = auto_lut
                            embedded_lut_path = auto_lut

                # Fix path for ffmpeg if needed
                if embedded_lut_path and os.path.exists(embedded_lut_path) and c_mode != "none":
                    embedded_lut_path = clean_ffmpeg_lut(embedded_lut_path, dest_dir)
                else:
                    embedded_lut_path = None
                    
                is_proxy_graded = bool(embedded_lut_path)
                use_auto_cst = bool(c_mode == "auto")

                success = transcode_video(
                    input_path=input_path,
                    output_path=proxy_path,
                    quality=quality,
                    resolution=resolution,
                    thermal_safe=thermal_safe,
                    lut_path=embedded_lut_path,
                    auto_cst=use_auto_cst,
                    clip_info=c,
                    progress_callback=update_progress,
                    sync_audio_path=sync_audio_path,
                    sync_offset=sync_offset,
                    cancel_event=cancel_event,
                    burn_in_metadata=burn_in_metadata
                )
                
                if success:
                    c["proxy_path"] = proxy_path
                    if symlink_path and not os.path.exists(symlink_path):
                        try:
                            os.symlink(proxy_path, symlink_path)
                            c["proxy_path_symlink"] = symlink_path
                        except Exception as e:
                            print(f"Warning: Failed to create symlink: {e}")
                    update_state("running", base_prog + (100/len(clips)*0.5), f"Grabbing thumbnail for {clip_name}...")
                    
                    # ── TRANSCODE THUMBNAIL (For Shoot List Table and Report Table ONLY) ────
                    # Extract a thumbnail frame directly from the transcoded proxy.
                    # This thumbnail is strictly for Shoot List and Reports (HTML / PDF / CSV).
                    # It does NOT replace or touch Gallery stills (LUT 1 / LOG / LUT 2 in still_paths / preview_still_paths).
                    c_dur = float(c.get("duration_seconds") or 0.0)
                    c_tc  = c.get("start_tc") or c.get("timecode") or "00:00:00:00"
                    c_fps = float(c.get("fps") or 24.0)
                    c_name = c.get("name", "")
                    
                    proxy_thumb_path = os.path.join(still_base_path, f"{proxy_basename}_Thumb.jpg")
                    thumb_result = grab_still_from_proxy(
                        proxy_path=proxy_path,
                        still_path=proxy_thumb_path,
                        duration_seconds=c_dur,
                        start_tc=c_tc,
                        fps=c_fps,
                        clip_name=c_name,
                        scene=c.get("scene", ""),
                        take=c.get("take", ""),
                        rating=c.get("rating", ""),
                        notes=c.get("notes", ""),
                        lut_path=None,      # Frame from proxy as-is
                        output_suffix=None  # Saves as _Thumb.jpg
                    )
                    
                    if thumb_result and os.path.exists(thumb_result):
                        c["proxy_still_path"] = thumb_result
                        c["still_path"] = thumb_result
                        c["preview_still_path"] = thumb_result
                    
                    # ── Record embedded LUT name (metadata only, not related to Gallery) ───
                    lut1_source = raw_lut1_source or lut
                    if lut1_source:
                        base = os.path.splitext(os.path.basename(lut1_source))[0]
                        if "_cleaned_" in base:
                            base = base.split("_cleaned_")[0]
                        if base.lower().startswith("temp_lut_"):
                            base = base[9:]
                        c["lut1_name"] = base
                    if lut2:
                        base2 = os.path.splitext(os.path.basename(lut2))[0]
                        if "_cleaned_" in base2:
                            base2 = base2.split("_cleaned_")[0]
                        if base2.lower().startswith("temp_lut_"):
                            base2 = base2[9:]
                        c["lut2_name"] = base2
                        




                    # ── PRE-WARM WEB PLAYBACK CACHE ──
                    # ProRes/DNxHD proxies get their H.264 web cache built right here (once per
                    # file) so the GUI plays them instantly on open, no on-the-fly transcode.
                    _prewarm_web_cache(proxy_path)

                    # ── ATOMIC PER-CLIP IMMEDIATE METADATA SAVE ──
                    export_json(clips, metadata_path, data.get("project_metadata"), preserve_backend_paths=False)
                    
                    # ── AUTO-PRUNE _inbox JIKA SUDAH KOSONG ──
                    # Setelah clip dipromote ke scene folder, cek apakah _inbox
                    # di card ini sudah kosong. Jika iya, hapus supaya Farid
                    # tidak salah baca sebagai bug :)
                    if scene_folder_name:  # Hanya prune jika clip ini PUNYA scene
                        from cli.utils import prune_empty_directories
                        for _tree_dir in [curr_proxy_dir, curr_stills_dir]:
                            _inbox_dir = os.path.join(_tree_dir, "_inbox")
                            if os.path.isdir(_inbox_dir):
                                prune_empty_directories(_inbox_dir)
                                try:
                                    if not os.listdir(_inbox_dir):
                                        os.rmdir(_inbox_dir)
                                except Exception:
                                    pass
                    
                    transcode_log.append({"clip": clip_name, "status": "success"})
                else:
                    failed_count += 1
                    transcode_log.append({"clip": clip_name, "status": "error"})
        else:
            # DaVinci Resolve Engine
            script_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "resolve", "resolve_transcode.py")
            import subprocess
            
            if sys.platform.startswith("darwin"):
                fuscript = "/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/MacOS/fuscript"
                if not os.path.exists(fuscript):
                    fuscript = "/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Libraries/fuscript"
                if os.path.exists(fuscript):
                    cmd = [fuscript, "-l", "python3", script_path, dest_dir, "--quality", quality, "--resolution", resolution]
                else:
                    if getattr(sys, 'frozen', False):
                        cmd = [sys.executable, "--resolve-transcode", dest_dir, "--quality", quality, "--resolution", resolution]
                    else:
                        start_app_path = os.path.join(get_base_path(), "start_app.py")
                        cmd = [sys.executable, start_app_path, "--resolve-transcode", dest_dir, "--quality", quality, "--resolution", resolution]
            else:
                if getattr(sys, 'frozen', False):
                    cmd = [sys.executable, "--resolve-transcode", dest_dir, "--quality", quality, "--resolution", resolution]
                else:
                    start_app_path = os.path.join(get_base_path(), "start_app.py")
                    cmd = [sys.executable, start_app_path, "--resolve-transcode", dest_dir, "--quality", quality, "--resolution", resolution]
                    
            if rename_proxy:
                cmd.extend(["--rename", "--rename-template", rename_template])
                
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1 # Line buffered
            )
            
            for line in iter(process.stdout.readline, ''):
                line = line.strip()
                if line.startswith("PROGRESS:"):
                    try:
                        parts = line.split("|")
                        prog = float(parts[0].replace("PROGRESS:", "").strip())
                        desc = parts[1].strip() if len(parts) > 1 else "Rendering in Resolve..."
                        if cancel_event.is_set():
                            update_state("error", prog, "Transcode Cancelled by User")
                            break
                        update_state("running", prog, desc)
                    except:
                        pass
                elif line.startswith("ERROR:"):
                    raise Exception(line)
                    
            process.wait()
            if process.returncode != 0:
                raise Exception(f"Resolve transcode script failed with code {process.returncode}")
                
            # After render, grab stills using ffmpeg for the generated proxies
            for idx, c in enumerate(clips):
                clip_name = c["name"]
                
                pm = data.get("project_metadata", {})
                _proj_title = project_title or pm.get("project_title", "")
                _episode    = c.get("episode") or episode or pm.get("episode", "")
                _proj_prefix = pm.get("project_prefix") or pm.get("project_code", "")
                c["_project_title"] = _proj_title
                c["_episode"]       = _episode
                c["_project_prefix"] = _proj_prefix
                
                proxy_basename = generate_proxy_filename(c, rename_proxy, template=rename_template)
                if rename_proxy:
                    c["renamed_to"] = generate_proxy_filename(c, True, suffix="", template=rename_template)
                else:
                    c.pop("renamed_to", None)
                
                c["clip_id"] = c.get("id") or f"{c.get('card', 'Unknown')}_{c.get('name', '')}"
                c["original_clip_name"] = c.get("name", "")
                c["proxy_clip_name"] = f"{proxy_basename}.mov"
                c["metadata"] = {
                    "scene": c.get("scene", ""),
                    "shot": c.get("shot", ""),
                    "take": c.get("take", ""),
                    "episode": c.get("episode", ""),
                    "rating": c.get("rating", ""),
                    "notes": c.get("notes", "")
                }
                
                card = c.get("card", "")
                if not card:
                    ingested_path = c.get("ingested_path", "")
                    if ingested_path:
                        card = os.path.basename(os.path.dirname(ingested_path))
                    else:
                        card = "Unknown_Card"
                        
                raw_scene = str(c.get("scene", "")).strip().replace("/", "-").replace("\\", "-")
                raw_shot  = str(c.get("shot", "")).strip().replace("/", "-").replace("\\", "-")
                raw_take  = str(c.get("take", "")).strip().replace("/", "-").replace("\\", "-")
                isolate   = c.get("isolate_shot", False)
                
                pm = data.get("project_metadata", {})
                project_prefix = pm.get("project_prefix") or pm.get("project_code", "")
                clip_prefix = c.get("original_prefix", project_prefix)
                
                scene_folder_parts = []
                if raw_scene:
                    scene_name = f"{clip_prefix}_Scene_{raw_scene}" if clip_prefix else f"Scene_{raw_scene}"
                    scene_folder_parts.append(scene_name)
                    if raw_shot and isolate:
                        shot_name = f"{clip_prefix}_Shot_{raw_shot}" if clip_prefix else f"Shot_{raw_shot}"
                        scene_folder_parts.append(shot_name)
                scene_folder_name = os.path.join(*scene_folder_parts) if scene_folder_parts else ""
                take_folder_name  = f"{clip_prefix}_Take_{raw_take}" if (raw_take and clip_prefix) else (f"Take_{raw_take}" if raw_take else "")
                
                card_folder = f"{clip_prefix}_{card}" if clip_prefix and not card.startswith(clip_prefix) else card
                
                # Episode/Inbox resolution per clip: proxies / [Card] / [Episode_X] / [Scene] / [clip]
                clip_ep = c.get("episode_folder") or c.get("episode")
                ep_clean = None
                if project_type == "series" and clip_ep:
                    ep_str = str(clip_ep).strip()
                    # Normalize to raw number (strip existing Episode_ or Eps_ prefix)
                    if ep_str.startswith("Episode_"):
                        ep_num = ep_str[8:]
                    elif ep_str.startswith("Eps_"):
                        ep_num = ep_str[4:]
                    else:
                        ep_num = ep_str
                    ep_clean = f"Episode_{ep_num}"
                
                proxy_base_parts = [dest_dir, "proxies"]
                stills_base_parts = [dest_dir, "stills"]
                if card_folder:
                    proxy_base_parts.append(card_folder)
                    stills_base_parts.append(card_folder)
                if ep_clean:
                    proxy_base_parts.append(ep_clean)
                    stills_base_parts.append(ep_clean)
                # Do NOT add episode-level _inbox here. If no episode, staging is handled
                # at scene level (clip goes to _inbox under card) or root Inbox/ variant.
                    
                curr_proxy_dir = os.path.join(*proxy_base_parts)
                curr_stills_dir = os.path.join(*stills_base_parts)
                
                flat_proxy_path = os.path.join(proxy_dir, f"{proxy_basename}.mov")
                
                if proxy_structure == "by_card":
                    if scene_folder_name:
                        clip_proxy_dir = os.path.join(curr_proxy_dir, scene_folder_name)
                    else:
                        # ── _INBOX: belum ada scene → parkir sementara ──
                        clip_proxy_dir = os.path.join(curr_proxy_dir, "_inbox")
                    os.makedirs(clip_proxy_dir, exist_ok=True)
                    proxy_path = os.path.join(clip_proxy_dir, f"{proxy_basename}.mov")
                    symlink_path = None
                elif proxy_structure == "by_scene_take":
                    if scene_folder_name:
                        if take_folder_name:
                            scene_rel_dir = os.path.join(scene_folder_name, take_folder_name)
                        else:
                            scene_rel_dir = scene_folder_name
                    else:
                        # ── _INBOX: belum ada scene → parkir sementara ──
                        scene_rel_dir = "_inbox"
                    
                    clip_proxy_dir_scene = os.path.join(curr_proxy_dir, scene_rel_dir)
                    os.makedirs(clip_proxy_dir_scene, exist_ok=True)
                    proxy_path = os.path.join(clip_proxy_dir_scene, f"{proxy_basename}.mov")
                    
                    clip_proxy_dir_card = os.path.join(curr_proxy_dir, card_folder)
                    os.makedirs(clip_proxy_dir_card, exist_ok=True)
                    symlink_path = os.path.join(clip_proxy_dir_card, f"{proxy_basename}.mov")
                else:
                    clip_proxy_dir = curr_proxy_dir
                    os.makedirs(clip_proxy_dir, exist_ok=True)
                    proxy_path = os.path.join(curr_proxy_dir, f"{proxy_basename}.mov")
                    symlink_path = None
                    
                if os.path.exists(flat_proxy_path) and flat_proxy_path != proxy_path:
                    try:
                        os.rename(flat_proxy_path, proxy_path)
                    except Exception:
                        proxy_path = flat_proxy_path
                        
                if symlink_path and os.path.exists(proxy_path) and not os.path.exists(symlink_path):
                    try:
                        os.symlink(proxy_path, symlink_path)
                        c["proxy_path_symlink"] = symlink_path
                    except Exception as e:
                        print(f"Warning: Failed to create symlink: {e}")
                        
                if stills_structure == "by_card":
                    if scene_folder_name:
                        still_base_path = os.path.join(curr_stills_dir, scene_folder_name)
                    else:
                        # ── _INBOX: belum ada scene → parkir sementara ──
                        still_base_path = os.path.join(curr_stills_dir, "_inbox")
                elif stills_structure == "by_scene_take":
                    if scene_folder_name:
                        if take_folder_name:
                            still_base_path = os.path.join(curr_stills_dir, scene_folder_name, take_folder_name)
                        else:
                            still_base_path = os.path.join(curr_stills_dir, scene_folder_name)
                    else:
                        # ── _INBOX: belum ada scene → parkir sementara ──
                        still_base_path = os.path.join(curr_stills_dir, "_inbox")
                else:
                    still_base_path = curr_stills_dir
                os.makedirs(still_base_path, exist_ok=True)
                
                if os.path.exists(proxy_path):
                    c["proxy_path"] = proxy_path
                    update_state("running", 100, f"Grabbing thumbnail for {clip_name}...")
                    
                    c_dur = float(c.get("duration_seconds") or 0.0)
                    c_tc = c.get("start_tc") or c.get("timecode") or "00:00:00:00"
                    c_fps = float(c.get("fps") or 24.0)
                    c_name = c.get("name", "")

                    # ── TRANSCODE THUMBNAIL (For Shoot List Table and Report Table ONLY) ────
                    # Extract a thumbnail frame directly from the transcoded proxy.
                    # This thumbnail is strictly for Shoot List and Reports (HTML / PDF / CSV).
                    # It does NOT replace or touch Gallery stills (LUT 1 / LOG / LUT 2 in still_paths / preview_still_paths).
                    proxy_thumb_path = os.path.join(still_base_path, f"{proxy_basename}_Thumb.jpg")
                    thumb_result = grab_still_from_proxy(
                        proxy_path=proxy_path,
                        still_path=proxy_thumb_path,
                        duration_seconds=c_dur,
                        start_tc=c_tc,
                        fps=c_fps,
                        clip_name=c_name,
                        scene=c.get("scene", ""),
                        take=c.get("take", ""),
                        rating=c.get("rating", ""),
                        notes=c.get("notes", ""),
                        lut_path=None,
                        output_suffix=None
                    )
                    if thumb_result and os.path.exists(thumb_result):
                        c["proxy_still_path"] = thumb_result
                        c["still_path"] = thumb_result
                        c["preview_still_path"] = thumb_result
                        
                    if lut:
                        c["lut1_name"] = os.path.splitext(os.path.basename(lut))[0]
                    if lut2:
                        c["lut2_name"] = os.path.splitext(os.path.basename(lut2))[0]
                        
                    transcode_log.append({"clip": clip_name, "status": "success"})
                else:
                    failed_count += 1
                    transcode_log.append({"clip": clip_name, "status": "error"})
            
        export_json(clips, metadata_path, data.get("project_metadata"), preserve_backend_paths=False)
        
        # Regenerate reports if they exist to update gallery images
        reports_dir = os.path.join(dest_dir, "reports")
        if os.path.exists(reports_dir):
            try:
                pdf_dir = os.path.join(reports_dir, "PDF")
                csv_dir = os.path.join(reports_dir, "CSV")
                html_dir = os.path.join(reports_dir, "HTML")
                os.makedirs(pdf_dir, exist_ok=True)
                os.makedirs(csv_dir, exist_ok=True)
                os.makedirs(html_dir, exist_ok=True)
                from cli.exporters import export_html_report, export_html_editor_report, export_pdf_report, export_gallery_report, export_pdf_editor_report, export_csv
                pm = data.get("project_metadata")
                export_html_report(clips, os.path.join(html_dir, "shoot_list_report.html"), pm)
                export_html_editor_report(clips, os.path.join(html_dir, "editor_scene_report.html"), pm)
                export_gallery_report(clips, os.path.join(html_dir, "gallery_report.html"), pm)
                export_html_report(clips, os.path.join(reports_dir, "shoot_list_report.html"), pm)
                export_html_editor_report(clips, os.path.join(reports_dir, "editor_scene_report.html"), pm)
                export_gallery_report(clips, os.path.join(reports_dir, "gallery_report.html"), pm)
                export_pdf_report(clips, os.path.join(pdf_dir, "DIT_Report.pdf"), pm)
                export_pdf_editor_report(clips, os.path.join(pdf_dir, "Editor_Scene_Report.pdf"), pm)
                export_csv(clips, os.path.join(csv_dir, "DIT_Report.csv"), pm)
                export_csv(clips, os.path.join(csv_dir, "Editor_Scene_Report.csv"), pm)
            except Exception as e:
                print(f"Warning: Failed to regenerate reports after transcode: {e}")
        
        final_msg = f"Completed ({len(clips) - failed_count}/{len(clips)} successful)"
        if failed_count > 0:
            final_msg += f" - {failed_count} failed."
            
        update_state("running", 99, "Flushing hardware cache to external storage...")
        update_global_io("flushing", "Transcode", "Flushing hardware cache to storage...", 99)
        safe_hardware_sync()
        update_global_io("idle")

        update_state("completed", 100, final_msg)
        
        # Cleanup temp LUTs
        if clean_lut1 and os.path.exists(clean_lut1) and clean_lut1 != lut:
            os.remove(clean_lut1)
        if clean_lut2 and os.path.exists(clean_lut2) and clean_lut2 != lut2:
            os.remove(clean_lut2)
            
    except Exception as e:
        print(f"Error in background transcode: {e}")
        job_progress[job_id] = {"status": "error", "progress": 0, "description": str(e)}
        # Cleanup temp LUTs on error
        try:
            if 'clean_lut1' in locals() and clean_lut1 and os.path.exists(clean_lut1) and clean_lut1 != lut:
                os.remove(clean_lut1)
            if 'clean_lut2' in locals() and clean_lut2 and os.path.exists(clean_lut2) and clean_lut2 != lut2:
                os.remove(clean_lut2)
        except:
            pass
    finally:
        PowerAssertionGuard.release(f"Transcode {job_id}")

@app.post("/api/transcode", dependencies=[Depends(verify_license_access)])
async def start_transcode(req: TranscodeRequest, background_tasks: BackgroundTasks):

        
    # Save project metadata to metadata.json atomically
    metadata_path = os.path.join(req.dest_dir, "metadata.json")
    if os.path.exists(metadata_path):
        try:
            data = load_metadata_safe(req.dest_dir, "metadata.json")
            pm = data.get("project_metadata", {})
            pm["project_title"] = req.project_title or pm.get("project_title", "")
            pm["director"] = req.director or pm.get("director", "")
            pm["dop"] = req.dop or pm.get("dop", "")
            pm["ph_studio"] = req.ph_studio or pm.get("ph_studio", "")
            pm["editor"] = req.editor or pm.get("editor", "")
            pm["loader"] = req.loader or pm.get("loader", "")
            pm["shoot_date"] = req.shoot_date or pm.get("shoot_date", "")
            pm["location"] = req.location or pm.get("location", "")
            data["project_metadata"] = pm
            save_metadata_atomic(req.dest_dir, data, "metadata.json")
        except Exception as e:
            print(f"Error updating project metadata: {e}")
            
    job_id = str(uuid.uuid4())
    job_progress[job_id] = {"status": "pending", "progress": 0}
    background_tasks.add_task(
        run_transcode, 
        job_id, 
        req.dest_dir, 
        req.lut, 
        req.lut2, 
        req.engine, 
        req.project_type, 
        req.rename_proxy, 
        req.rename_template,
        req.quality, 
        req.resolution, 
        req.thermal_safe, 
        req.proxy_structure, 
        req.stills_structure, 
        req.skip_existing, 
        req.selected_cards,
        req.card_lut_map,
        req.project_title,
        req.episode,
        req.burn_in_metadata,
        req.embed_sync_audio
    )
    return {"job_id": job_id}

@app.post("/api/transcode_single")
async def start_transcode_single(req: TranscodeSingleRequest, background_tasks: BackgroundTasks):
    job_id = str(uuid.uuid4())
    job_progress[job_id] = {"status": "pending", "progress": 0}
    background_tasks.add_task(run_transcode_single, job_id, req)
    return {"job_id": job_id}

def run_preview_stills(job_id: str, dest_dir: str, lut: str, lut2: str, project_type: str, stills_structure: str, selected_cards: list, card_lut_map: dict, skip_existing: bool, clip_name: Optional[str] = None):
    PowerAssertionGuard.acquire(f"Preview Stills {job_id}")
    try:
        from cli.transcoders.arri_wrapper import is_arri_file, extract_arri_still
        from cli.transcoders.red_wrapper import is_red_file, extract_single_frame as extract_red_frame
        from cli.transcoders.braw_wrapper import is_braw_file, extract_single_frame as extract_braw_frame

        metadata_path = os.path.join(dest_dir, "metadata.json")
        data = load_metadata_safe(dest_dir, "metadata.json")
            
        clips = data.get("clips", [])
        
        target_clips = []
        for c in clips:
            card = c.get("card", "")
            if not card:
                ingested_path = c.get("ingested_path", "")
                if ingested_path:
                    parts = ingested_path.replace("\\", "/").split("/")
                    for i, part in enumerate(parts):
                        if part in ("ingested_raw", "ingested_audio") and i + 1 < len(parts):
                            card = parts[i+1]
                            break
                    if not card or card == "PRIVATE":
                        brand = c.get("camera_brand")
                        card = brand if brand else "Unknown_Card"
                else:
                    brand = c.get("camera_brand")
                    card = brand if brand else "Unknown_Card"
                    
            if clip_name:
                if c.get("name") == clip_name or os.path.basename(c.get("ingested_path", "")) == clip_name:
                    target_clips.append(c)
                continue

            if selected_cards and card not in selected_cards:
                prefix = data.get("project_metadata", {}).get("project_prefix") or data.get("project_metadata", {}).get("project_code", "")
                if f"{prefix}_{card}" not in selected_cards and card.replace(f"{prefix}_", "") not in selected_cards:
                    continue
                
            target_clips.append(c)
        
        total = len(target_clips)
        count = 0
        single_clip_res = None
        
        for c in target_clips:
            count += 1
            clip_name_str = c["name"]
            job_progress[job_id] = {"status": "running", "progress": (count/total)*100 if total > 0 else 100, "description": f"Grabbing stills for {clip_name_str}..."}
            
            pm = data.get("project_metadata", {})
            project_prefix = pm.get("project_prefix") or pm.get("project_code", "")
            clip_prefix = c.get("original_prefix", project_prefix)
            card = c.get("card", "")
            card_folder = f"{clip_prefix}_{card}" if clip_prefix and not card.startswith(clip_prefix) else card
            
            raw_scene = str(c.get("scene", "")).strip().replace("/", "-").replace("\\", "-")
            raw_shot  = str(c.get("shot", "")).strip().replace("/", "-").replace("\\", "-")
            raw_take  = str(c.get("take", "")).strip().replace("/", "-").replace("\\", "-")
            isolate   = c.get("isolate_shot", False)
            
            scene_folder_parts = []
            if raw_scene:
                scene_name = f"{clip_prefix}_Scene_{raw_scene}" if clip_prefix else f"Scene_{raw_scene}"
                scene_folder_parts.append(scene_name)
                if raw_shot and isolate:
                    shot_name = f"{clip_prefix}_Shot_{raw_shot}" if clip_prefix else f"Shot_{raw_shot}"
                    scene_folder_parts.append(shot_name)
            scene_folder_name = os.path.join(*scene_folder_parts) if scene_folder_parts else ""
            take_folder_name  = f"{clip_prefix}_Take_{raw_take}" if (raw_take and clip_prefix) else (f"Take_{raw_take}" if raw_take else "")
            
            curr_stills_dir = os.path.join(dest_dir, "stills")
            
            if stills_structure == "by_card":
                if scene_folder_name:
                    still_base_path = os.path.join(curr_stills_dir, card_folder, scene_folder_name)
                else:
                    # ── _INBOX: belum ada scene → parkir sementara ──
                    still_base_path = os.path.join(curr_stills_dir, card_folder, "_inbox")
            elif stills_structure == "by_scene_take":
                if scene_folder_name:
                    if take_folder_name:
                        still_base_path = os.path.join(curr_stills_dir, scene_folder_name, take_folder_name)
                    else:
                        still_base_path = os.path.join(curr_stills_dir, scene_folder_name)
                else:
                    # ── _INBOX: belum ada scene → parkir sementara ──
                    still_base_path = os.path.join(curr_stills_dir, "_inbox")
            else:
                still_base_path = curr_stills_dir
            os.makedirs(still_base_path, exist_ok=True)
            
            basename = os.path.splitext(clip_name_str)[0]
            log_path = os.path.join(still_base_path, f"{basename}_Still.jpg")
            
            # Migrate existing stills to the new folder if tags changed
            import shutil
            for k_path in ["still_path", "ingest_still_path", "preview_still_path"]:
                old_p = c.get(k_path)
                if old_p:
                    new_p = os.path.join(still_base_path, os.path.basename(old_p))
                    if old_p != new_p and os.path.exists(old_p):
                        try:
                            os.makedirs(os.path.dirname(new_p), exist_ok=True)
                            shutil.move(old_p, new_p)
                        except Exception: pass
                    c[k_path] = new_p
            
            for dict_k in ["still_paths", "preview_still_paths"]:
                if c.get(dict_k) and isinstance(c[dict_k], dict):
                    for k, p in list(c[dict_k].items()):
                        if p:
                            new_p = os.path.join(still_base_path, os.path.basename(p))
                            if p != new_p and os.path.exists(p):
                                try:
                                    os.makedirs(os.path.dirname(new_p), exist_ok=True)
                                    shutil.move(p, new_p)
                                except Exception: pass
                            c[dict_k][k] = new_p
            
            input_path = c.get("ingested_path")
            if input_path and not os.path.isabs(input_path):
                input_path = os.path.join(dest_dir, input_path)
            elif input_path and not os.path.exists(input_path):
                # Try relative fallback from dest_dir
                for cand in [
                    os.path.join(dest_dir, "ingested_raw", card, os.path.basename(input_path)),
                    os.path.join(dest_dir, "ingested_raw", card_folder, os.path.basename(input_path)),
                    os.path.join(dest_dir, os.path.basename(input_path))
                ]:
                    if os.path.exists(cand):
                        input_path = cand
                        break
            if not input_path or not os.path.exists(input_path):
                continue
                
            stills = {}
            
            is_arri = False
            is_braw = False
            is_r3d = False
            
            try:
                from cli.transcoders.arri_wrapper import is_arri_file
                if is_arri_file(input_path): is_arri = True
                
                from cli.transcoders.braw_wrapper import is_braw_file
                if is_braw_file(input_path): is_braw = True
                
                from cli.transcoders.red_wrapper import is_red_file
                if is_red_file(input_path): is_r3d = True
            except: pass
            
            is_image = False
            temp_jpg = os.path.join(still_base_path, f"{basename}_temp.jpg")
            r3d_log_temp = os.path.join(still_base_path, f"{basename}_r3d_log_temp.jpg")
            r3d_baseline_temp = os.path.join(still_base_path, f"{basename}_r3d_baseline_temp.jpg")
            braw_log_temp = os.path.join(still_base_path, f"{basename}_braw_log_temp.jpg")
            braw_baseline_temp = os.path.join(still_base_path, f"{basename}_braw_baseline_temp.jpg")
            
            mid_frame = int(c.get("duration_frames", 0)) // 2 if c.get("duration_frames") else 0
            
            # For ARRI: extract raw (ungraded) still for Log view, but use proxy for graded stills.
            # The proxy already has art-cmd embedded look (LogC4→Rec709) applied, so LUT1/LUT2
            # stills must come from proxy_path to match what the user sees in playback.
            arri_log_src = None  # source for log still (ungraded ARRI raw frame)
            r3d_log_src = None   # source for RED Log view (pure Log3G10)
            r3d_baseline_src = None # source for RED LUT1 and LUT2 views (clean IPP2 Rec709)
            braw_log_src = None  # source for BRAW Log view (pure BMDFilm)
            braw_baseline_src = None # source for BRAW LUT1 and LUT2 views (clean Rec.709 baseline)
            
            existing_proxy = c.get("proxy_path") or c.get("proxy_path_symlink")
            if existing_proxy:
                if not os.path.isabs(existing_proxy):
                    existing_proxy = os.path.join(dest_dir, existing_proxy)
                if not os.path.exists(str(existing_proxy)):
                    existing_proxy = None
            
            if is_arri:
                from cli.transcoders.arri_wrapper import extract_arri_still
                if extract_arri_still(input_path, mid_frame, temp_jpg):
                    arri_log_src = temp_jpg  # raw ungraded LogC4 frame for Log view
                    if existing_proxy:
                        # Use proxy for LUT stills (already graded by art-cmd embedded look)
                        input_path = existing_proxy
                        is_image = False
                    else:
                        input_path = temp_jpg
                        is_image = True
            elif is_braw:
                from cli.transcoders.braw_wrapper import extract_single_frame as extract_braw_frame
                try:
                    # 1. Pure BMDFilm for Log view (unmanaged RAW Log)
                    extract_braw_frame(input_path, braw_log_temp, mid_frame, auto_cst=False)
                    if os.path.exists(braw_log_temp):
                        braw_log_src = braw_log_temp
                    # 2. Clean Rec.709 / Gamma 2.4 baseline for LUT1 and LUT2
                    extract_braw_frame(input_path, braw_baseline_temp, mid_frame, auto_cst=True)
                    if os.path.exists(braw_baseline_temp):
                        braw_baseline_src = braw_baseline_temp
                except Exception as braw_err:
                    print(f"Warning: BRAW frame extraction failed: {braw_err}", file=sys.stderr)
            elif is_r3d:
                from cli.transcoders.red_wrapper import extract_single_frame as extract_r3d_frame
                try:
                    # 1. Pure RWG/Log3G10 for Log view
                    extract_r3d_frame(input_path, r3d_log_temp, mid_frame, use_cst=False)
                    if os.path.exists(r3d_log_temp):
                        r3d_log_src = r3d_log_temp
                    # 2. Clean IPP2 Rec709/BT.1886 baseline for LUT1 and LUT2
                    extract_r3d_frame(input_path, r3d_baseline_temp, mid_frame, use_cst=True)
                    if os.path.exists(r3d_baseline_temp):
                        r3d_baseline_src = r3d_baseline_temp
                except Exception as r3d_err:
                    print(f"Warning: R3D frame extraction failed: {r3d_err}", file=sys.stderr)
            
            c_dur = float(c.get("duration_seconds") or 0.0)
            c_tc = c.get("start_tc") or c.get("timecode") or "00:00:00:00"
            c_fps = float(c.get("fps") or 24.0)
            c_name = c.get("name", "")

            # 1. Log Still
            log_source = r3d_log_src if r3d_log_src else (braw_log_src if braw_log_src else (arri_log_src if arri_log_src else input_path))
            log_is_img = True if (r3d_log_src or braw_log_src or arri_log_src) else is_image
            res_log = grab_still_from_proxy(
                proxy_path=log_source,
                still_path=log_path, duration_seconds=c_dur,
                start_tc=c_tc, fps=c_fps, clip_name=c_name,
                scene=c.get("scene", ""), take=c.get("take", ""), rating=c.get("rating", ""),
                notes=c.get("notes", ""), lut_path=None, output_suffix="Log",
                is_image=log_is_img
            )
            if res_log: stills["log"] = res_log
            
            card_lut = None
            if card_lut_map:
                c_lut_info = card_lut_map.get(card, {})
                if c_lut_info.get("mode") in ["selected", "custom", "manual"]:
                    card_lut = c_lut_info.get("path")
            
            lut_to_use = lut if lut else card_lut
            clean_lut1 = clean_ffmpeg_lut(lut_to_use, dest_dir) if lut_to_use else None
            if clean_lut1:
                # Apply 3D LUT on pure camera Log signal (r3d_log_src / braw_log_src / arri_log_src)
                # to prevent double IDT/CST gamma distortion (matches cli/transcoder.py line 200/262)
                lut1_source = r3d_log_src if r3d_log_src else (braw_log_src if braw_log_src else (arri_log_src if arri_log_src else (existing_proxy or input_path)))
                lut1_is_img = True if (r3d_log_src or braw_log_src or arri_log_src) else is_image
                res_lut1 = grab_still_from_proxy(
                    proxy_path=lut1_source, still_path=log_path, duration_seconds=c_dur,
                    start_tc=c_tc, fps=c_fps, clip_name=c_name,
                    scene=c.get("scene", ""), take=c.get("take", ""), rating=c.get("rating", ""),
                    notes=c.get("notes", ""), lut_path=clean_lut1, output_suffix="LUT1", is_image=lut1_is_img
                )
                if res_lut1: stills["lut1"] = res_lut1
                if os.path.exists(clean_lut1) and clean_lut1 != lut_to_use:
                    try: os.remove(clean_lut1)
                    except: pass
            elif r3d_baseline_src or braw_baseline_src or existing_proxy:
                # No artistic LUT: create clean Rec709 baseline for LUT1
                lut1_source = r3d_baseline_src if r3d_baseline_src else (braw_baseline_src if braw_baseline_src else existing_proxy)
                lut1_is_img = True if (r3d_baseline_src or braw_baseline_src) else False
                res_lut1 = grab_still_from_proxy(
                    proxy_path=lut1_source, still_path=log_path, duration_seconds=c_dur,
                    start_tc=c_tc, fps=c_fps, clip_name=c_name,
                    scene=c.get("scene", ""), take=c.get("take", ""), rating=c.get("rating", ""),
                    notes=c.get("notes", ""), lut_path=None, output_suffix="LUT1", is_image=lut1_is_img
                )
                if res_lut1: stills["lut1"] = res_lut1
                
            clean_lut2 = clean_ffmpeg_lut(lut2, dest_dir) if lut2 else None
            if clean_lut2:
                # Apply 3D LUT2 on pure camera Log signal without double CST
                lut2_source = r3d_log_src if r3d_log_src else (braw_log_src if braw_log_src else (arri_log_src if arri_log_src else (existing_proxy or input_path)))
                lut2_is_img = True if (r3d_log_src or braw_log_src or arri_log_src) else is_image
                res_lut2 = grab_still_from_proxy(
                    proxy_path=lut2_source, still_path=log_path, duration_seconds=c_dur,
                    start_tc=c_tc, fps=c_fps, clip_name=c_name,
                    scene=c.get("scene", ""), take=c.get("take", ""), rating=c.get("rating", ""),
                    notes=c.get("notes", ""), lut_path=clean_lut2, output_suffix="LUT2", is_image=lut2_is_img
                )
                if res_lut2: stills["lut2"] = res_lut2
                if os.path.exists(clean_lut2) and clean_lut2 != lut2:
                    try: os.remove(clean_lut2)
                    except: pass
            
            # Clean up temporary extracted frames
            for temp_f in [temp_jpg, r3d_log_temp, r3d_baseline_temp, braw_log_temp, braw_baseline_temp]:
                if os.path.exists(temp_f):
                    try: os.remove(temp_f)
                    except: pass
                
            if lut_to_use:
                c["lut1_name"] = os.path.splitext(os.path.basename(lut_to_use))[0]
            else:
                c.pop("lut1_name", None)
                
            if lut2:
                c["lut2_name"] = os.path.splitext(os.path.basename(lut2))[0]
            else:
                c.pop("lut2_name", None)

            if stills:
                c["preview_still_paths"] = stills
                c["preview_still_path"] = stills.get("lut1") or stills.get("lut2") or stills.get("log") or log_path
                
                # Cleanup stale stills that are no longer generated this run.
                # Check BOTH still_paths and old preview_still_paths as source of stale files.
                # This ensures symmetrical cleanup for all LUT combinations:
                #   LUT1+LUT2 → both kept
                #   LUT1 only → LUT2 file deleted from disk
                #   LUT2 only → LUT1 file deleted from disk
                #   No LUT    → both LUT1 and LUT2 files deleted from disk
                old_preview = c.get("still_paths", {})
                if not isinstance(old_preview, dict): old_preview = {}
                # Symmetrical cleanup: for any LUT key NOT generated this run,
                # delete the stale file from disk (handles LUT1-only, LUT2-only, or neither).
                for k in ["lut1", "lut2"]:
                    if k not in stills:
                        old_p = old_preview.get(k)
                        if old_p and os.path.exists(old_p):
                            try: os.remove(old_p)
                            except Exception: pass
                        old_preview.pop(k, None)

                
                for k, v in stills.items():
                    old_preview[k] = v
                c["still_paths"] = old_preview
                
                if stills.get("log") and not c.get("ingest_still_path"):
                    c["ingest_still_path"] = stills["log"]
                
                single_clip_res = c

                
        export_json(clips, metadata_path, data.get("project_metadata"), preserve_backend_paths=False)
        
        # Regenerate gallery report in both reports/ and reports/HTML/ to update gallery images
        reports_dir = os.path.join(dest_dir, "reports")
        html_reports_dir = os.path.join(reports_dir, "HTML")
        if os.path.exists(reports_dir):
            try:
                from cli.exporters import export_gallery_report
                os.makedirs(html_reports_dir, exist_ok=True)
                export_gallery_report(clips, os.path.join(html_reports_dir, "gallery_report.html"), data.get("project_metadata"))
                export_gallery_report(clips, os.path.join(reports_dir, "gallery_report.html"), data.get("project_metadata"))
            except Exception as e:
                print(f"Warning: Failed to regenerate reports after preview stills: {e}")
                
        job_progress[job_id] = {
            "status": "completed", 
            "progress": 100, 
            "description": "Preview Stills completed!",
            "single_clip": single_clip_res if clip_name else None
        }
    except Exception as e:
        job_progress[job_id] = {"status": "error", "progress": 0, "description": str(e)}
    finally:
        PowerAssertionGuard.release(f"Preview Stills {job_id}")

@app.post("/api/transcode/preview_stills")
def start_preview_stills(req: PreviewStillsRequest, background_tasks: BackgroundTasks):
    job_id = f"stills_{int(time.time())}"
    job_progress[job_id] = {"status": "running", "progress": 0, "description": "Initializing Preview Stills..."}
    background_tasks.add_task(
        run_preview_stills, 
        job_id, 
        req.dest_dir, 
        req.lut, 
        req.lut2, 
        req.project_type,
        req.stills_structure,
        req.selected_cards,
        req.card_lut_map,
        req.skip_existing,
        req.clip_name
    )
    return {"job_id": job_id}

def run_export_organized_task(job_id: str, req: FcpExportRequest):
    PowerAssertionGuard.acquire(f"Organized Export {job_id}")
    try:
        job_progress[job_id] = {"status": "running", "progress": 10, "description": "Preparing export data..."}
        
        metadata_path = os.path.join(req.dest_dir, "metadata.json")
        if not os.path.exists(metadata_path):
            raise Exception("metadata.json not found")
            
        data = load_metadata_safe(req.dest_dir, "metadata.json")
        
        # Update project metadata with current UI values
        pm = data.get("project_metadata", {})
        pm["project_title"] = req.project_title or pm.get("project_title", "")
        pm["director"] = req.director or pm.get("director", "")
        pm["dop"] = req.dop or pm.get("dop", "")
        pm["ph_studio"] = req.ph_studio or pm.get("ph_studio", "")
        pm["editor"] = req.editor or pm.get("editor", "")
        pm["loader"] = req.loader or pm.get("loader", "")
        pm["shoot_date"] = req.shoot_date or pm.get("shoot_date", "")
        pm["location"] = req.location or pm.get("location", "")
        data["project_metadata"] = pm
        
        if req.clips is not None:
            # Smart Merge: Only update fields that the user can edit in the UI.
            # This protects backend paths (like still_paths) from being overwritten by stale UI state.
            # Map by ID first, fallback to name
            ui_clips_map = {c.get("id") or c["name"]: c for c in req.clips}
            for c in data["clips"]:
                key = c.get("id") or c["name"]
                if key in ui_clips_map:
                    ui_clip = ui_clips_map[key]
                    c["card"] = ui_clip.get("card", c.get("card", ""))
                    c["scene"] = ui_clip.get("scene", c.get("scene", ""))
                    c["shot"] = ui_clip.get("shot", c.get("shot", ""))
                    c["isolate_shot"] = ui_clip.get("isolate_shot", c.get("isolate_shot", False))
                    c["take"] = ui_clip.get("take", c.get("take", ""))
                    c["rating"] = ui_clip.get("rating", c.get("rating", ""))
                    c["notes"] = ui_clip.get("notes", c.get("notes", ""))
                    c["is_ot"] = ui_clip.get("is_ot", c.get("is_ot", False))
                    c["int_ext"] = ui_clip.get("int_ext", c.get("int_ext", ""))
                    c["location"] = ui_clip.get("location", c.get("location", ""))
                    c["episode"] = ui_clip.get("episode", c.get("episode", ""))
                    c["shoot_date"] = ui_clip.get("shoot_date", c.get("shoot_date", ""))
                    c["camera"] = ui_clip.get("camera", c.get("camera", ""))
        # Save back to file
        save_metadata_atomic(req.dest_dir, data, "metadata.json")
            
        clips = data.get("clips", [])
        if not clips:
            raise Exception("No clips found")
            
        import shutil
        prefix = get_canonical_project_prefix(req.dest_dir, pm, req.project_prefix)
        
        for c in clips:
            card = c.get("card", "")
            if not card:
                ingested_path = c.get("ingested_path", "")
                if ingested_path:
                    parts = ingested_path.replace("\\", "/").split("/")
                    for i, part in enumerate(parts):
                        if part in ("ingested_raw", "ingested_audio") and i + 1 < len(parts):
                            card = parts[i+1]
                            break
                    if not card or card == "PRIVATE":
                        brand = c.get("camera_brand")
                        card = brand if brand else "Unknown_Card"
                else:
                    brand = c.get("camera_brand")
                    card = brand if brand else "Unknown_Card"
                    
            scene = str(c.get("scene", "")).strip().replace("/", "-").replace("\\", "-")
            shot = str(c.get("shot", "")).strip().replace("/", "-").replace("\\", "-")
            isolate = c.get("isolate_shot", False)
            episode = str(c.get("episode", "")).strip().replace("/", "-").replace("\\", "-")
            
            # Use original prefix if this is a moved clip, otherwise use current project's prefix
            clip_prefix = c.get("original_prefix") or prefix
            
            # Build subfolder hierarchy: Card -> Episode (if series) -> Scene
            project_type_val = req.project_type or pm.get("project_type", "movie")
            if project_type_val == "series" and episode:
                ep_clean = str(episode).strip()
                if ep_clean.startswith("Episode_"):
                    ep_folder = ep_clean
                elif ep_clean.startswith("Eps_"):
                    ep_folder = f"Episode_{ep_clean[4:]}"
                else:
                    ep_folder = f"Episode_{ep_clean}"
                c["episode_folder"] = ep_folder
            else:
                ep_folder = None
                c["episode_folder"] = None
                
            scene_parts = []
            if scene:
                scene_name = f"{clip_prefix}_Scene_{scene}" if clip_prefix else f"Scene_{scene}"
                scene_parts.append(scene_name)
                if shot and isolate:
                    shot_name = f"{clip_prefix}_Shot_{shot}" if clip_prefix else f"Shot_{shot}"
                    scene_parts.append(shot_name)
            scene_subfolder = os.path.join(*scene_parts) if scene_parts else "_inbox"
            card_folder = f"{clip_prefix}_{card}" if clip_prefix and not card.startswith(clip_prefix) else card
            
            raw_base = os.path.join(req.dest_dir, "ingested_raw")
            proxy_base = os.path.join(req.dest_dir, "proxies")
            stills_base = os.path.join(req.dest_dir, "stills")

            def move_file(current_path, base_dir, card_dir, ep_dir, end_subfolder):
                if not current_path:
                    return current_path
                
                parts = [base_dir]
                if card_dir:
                    parts.append(card_dir)
                if ep_dir:
                    parts.append(ep_dir)
                if end_subfolder:
                    parts.append(end_subfolder)
                target_dir = os.path.join(*parts)
                
                if not os.path.exists(current_path):
                    # Check if file is already inside card_dir (STRICT CARD ISOLATION — NEVER scan across other cards!)
                    filename_only = os.path.basename(current_path)
                    card_search_dir = os.path.join(base_dir, card_dir) if card_dir else base_dir
                    if os.path.exists(card_search_dir):
                        for root_check, _, files_check in os.walk(card_search_dir):
                            if filename_only in files_check:
                                current_path = os.path.join(root_check, filename_only)
                                break

                if not os.path.exists(current_path):
                    return current_path
                
                filename = os.path.basename(current_path)
                target_path = os.path.join(target_dir, filename)
                
                if os.path.abspath(current_path) != os.path.abspath(target_path):
                    os.makedirs(target_dir, exist_ok=True)
                    try:
                        if os.path.exists(target_path):
                            if os.path.abspath(current_path) != os.path.abspath(target_path):
                                os.remove(target_path)
                        shutil.move(current_path, target_path)
                        return target_path
                    except Exception as e:
                        print(f"Error moving {current_path} to {target_path}: {e}")
                        return current_path
                return target_path
                
            # Move RAW -> ingested_raw/[CARD]/[Episode_X]/[Scene]/
            if c.get("ingested_path"):
                c["ingested_path"] = move_file(c["ingested_path"], raw_base, card_folder, ep_folder, scene_subfolder)
                
            # Move Proxy -> proxies/[CARD]/[Episode_X]/[Scene]/
            if c.get("proxy_path"):
                if c.get("renamed_to"):
                    c["proxy_path"] = move_file(c["proxy_path"], proxy_base, card_folder, ep_folder, "")
                else:
                    c["proxy_path"] = move_file(c["proxy_path"], proxy_base, card_folder, ep_folder, scene_subfolder)
                c["proxy_path_symlink"] = None
                
            # Move Stills -> stills/[CARD]/[Episode_X]/[Scene]/
            for dict_key in ["still_paths", "preview_still_paths"]:
                if c.get(dict_key) and isinstance(c[dict_key], dict):
                    for k, p in list(c[dict_key].items()):
                        if p:
                            c[dict_key][k] = move_file(p, stills_base, card_folder, ep_folder, scene_subfolder)

            for key in ["still_path", "preview_still_path", "ingest_still_path"]:
                if c.get(key):
                    c[key] = move_file(c[key], stills_base, card_folder, ep_folder, scene_subfolder)

        # ── CONSOLIDATE UN-PREFIXED SCENE FOLDERS (e.g. Scene_4 -> BM_Scene_4) ──
        if prefix:
            for _tree in ["proxies", "stills"]:
                _tree_root = os.path.join(req.dest_dir, _tree)
                if os.path.isdir(_tree_root):
                    for _card_dir in os.listdir(_tree_root):
                        _card_path = os.path.join(_tree_root, _card_dir)
                        if os.path.isdir(_card_path) and not _card_dir.startswith("."):
                            for _item in os.listdir(_card_path):
                                if _item.startswith("Scene_"):
                                    _sc_num = _item[6:]
                                    _target_sc_name = f"{prefix}_Scene_{_sc_num}"
                                    _src_sc_dir = os.path.join(_card_path, _item)
                                    _dst_sc_dir = os.path.join(_card_path, _target_sc_name)
                                    if os.path.isdir(_src_sc_dir):
                                        os.makedirs(_dst_sc_dir, exist_ok=True)
                                        for _sf in os.listdir(_src_sc_dir):
                                            _src_f = os.path.join(_src_sc_dir, _sf)
                                            _dst_f = os.path.join(_dst_sc_dir, _sf)
                                            if not os.path.exists(_dst_f):
                                                shutil.move(_src_f, _dst_f)
                                            else:
                                                try: os.remove(_src_f)
                                                except Exception: pass
                                        try:
                                            os.rmdir(_src_sc_dir)
                                        except Exception:
                                            pass

        # Save metadata again since paths have changed
        data["clips"] = clips
        save_metadata_atomic(req.dest_dir, data, "metadata.json")
        
        # ── AUTO-PRUNE _inbox KOSONG SETELAH METADATA UPDATE ──
        try:
            from cli.utils import prune_empty_directories
            for _tree in ["proxies", "stills"]:
                _tree_root = os.path.join(req.dest_dir, _tree)
                if os.path.isdir(_tree_root):
                    for _card_dir in os.listdir(_tree_root):
                        _inbox_dir = os.path.join(_tree_root, _card_dir, "_inbox")
                        if os.path.isdir(_inbox_dir):
                            prune_empty_directories(_inbox_dir)
                            try:
                                if not os.listdir(_inbox_dir):
                                    os.rmdir(_inbox_dir)
                            except Exception:
                                pass
        except Exception as _pe:
            print(f"Notice: _inbox prune after update_metadata: {_pe}")
            
        project_metadata = data.get("project_metadata", {})
        
        audio_clips = []
        audio_metadata_path = os.path.join(req.dest_dir, "audio_metadata.json")
        if os.path.exists(audio_metadata_path):
            with open(audio_metadata_path, "r") as f:
                audio_data = json.load(f)
                audio_clips = audio_data.get("clips", [])

        # Setup standard output directories
        root_reports_dir = os.path.join(req.dest_dir, "reports")
        pdf_reports_dir = os.path.join(root_reports_dir, "PDF")
        csv_reports_dir = os.path.join(root_reports_dir, "CSV")
        nle_exports_dir = os.path.join(root_reports_dir, "NLE")
        html_reports_dir = os.path.join(root_reports_dir, "HTML")
        root_xml_dir = os.path.join(req.dest_dir, "export_xml")
        root_davinci_dir = os.path.join(req.dest_dir, "davinci_project")
        
        for d in [root_reports_dir, pdf_reports_dir, csv_reports_dir, nle_exports_dir, html_reports_dir, root_xml_dir, root_davinci_dir]:
            os.makedirs(d, exist_ok=True)

        # 1. Global NLE Timelines
        export_edl(clips, os.path.join(nle_exports_dir, "timeline.edl"))
        export_edl(clips, os.path.join(root_xml_dir, "timeline.edl"))
        export_ale(clips, os.path.join(nle_exports_dir, "metadata.ale"), project_metadata)
        export_ale(clips, os.path.join(root_xml_dir, "metadata.ale"), project_metadata)
        export_fcpxml(clips, os.path.join(nle_exports_dir, "timeline_ok.fcpxml"), ok_only=True, audio_clips_data=audio_clips)
        export_fcpxml(clips, os.path.join(root_xml_dir, "timeline_ok.fcpxml"), ok_only=True, audio_clips_data=audio_clips)
        export_fcpxml(clips, os.path.join(nle_exports_dir, "timeline_all.fcpxml"), ok_only=False, audio_clips_data=audio_clips)
        export_fcpxml(clips, os.path.join(root_xml_dir, "timeline_all.fcpxml"), ok_only=False, audio_clips_data=audio_clips)
        export_premiere_xml(clips, os.path.join(nle_exports_dir, "timeline_ok.xml"), ok_only=True, audio_clips_data=audio_clips)
        export_premiere_xml(clips, os.path.join(root_xml_dir, "timeline_ok.xml"), ok_only=True, audio_clips_data=audio_clips)
        export_premiere_xml(clips, os.path.join(nle_exports_dir, "timeline_all.xml"), ok_only=False, audio_clips_data=audio_clips)
        export_premiere_xml(clips, os.path.join(root_xml_dir, "timeline_all.xml"), ok_only=False, audio_clips_data=audio_clips)

        # 2. Global Reports (HTML, PDF, CSV)
        export_html_report(clips, os.path.join(html_reports_dir, "shoot_list_report.html"), project_metadata)
        export_html_editor_report(clips, os.path.join(html_reports_dir, "shoot_list_report_editor.html"), project_metadata)
        from cli.exporters import export_gallery_report, export_csv
        export_gallery_report(clips, os.path.join(html_reports_dir, "gallery_report.html"), project_metadata)
        export_csv(clips, os.path.join(csv_reports_dir, "DIT_Report.csv"), project_metadata)
        export_csv(clips, os.path.join(csv_reports_dir, "Editor_Scene_Report.csv"), project_metadata)
        try:
            export_pdf_report(clips, os.path.join(pdf_reports_dir, "DIT_Report.pdf"), project_metadata)
        except Exception as e:
            print(f"Warning: PDF export failed: {e}")
        try:
            export_pdf_editor_report(clips, os.path.join(pdf_reports_dir, "Editor_Scene_Report.pdf"), project_metadata)
        except Exception as e:
            print(f"Warning: Editor PDF export failed: {e}")
            
        for stray_f in os.listdir(root_reports_dir):
            if stray_f.endswith((".pdf", ".html", ".csv", ".edl", ".xml", ".fcpxml")):
                stray_p = os.path.join(root_reports_dir, stray_f)
                if os.path.isfile(stray_p):
                    try:
                        os.remove(stray_p)
                    except Exception:
                        pass

        # 3. Series Per-Episode Reports & Timelines (if Series)
        if req.project_type == "series":
            episodes = {}
            for c in clips:
                ep = c.get("episode_folder")
                if not ep:
                    continue
                if ep not in episodes:
                    episodes[ep] = []
                episodes[ep].append(c)

            for ep_folder, ep_clips in episodes.items():
                export_fcpxml(ep_clips, os.path.join(nle_exports_dir, f"{ep_folder}_timeline_ok.fcpxml"), ok_only=True, audio_clips_data=audio_clips)
                export_fcpxml(ep_clips, os.path.join(nle_exports_dir, f"{ep_folder}_timeline_all.fcpxml"), ok_only=False, audio_clips_data=audio_clips)
                export_html_report(ep_clips, os.path.join(html_reports_dir, f"{ep_folder}_shoot_list_report.html"), project_metadata)
                export_csv(ep_clips, os.path.join(csv_reports_dir, f"{ep_folder}_DIT_Report.csv"), project_metadata)
                try:
                    export_pdf_report(ep_clips, os.path.join(pdf_reports_dir, f"{ep_folder}_DIT_Report.pdf"), project_metadata)
                except Exception as e:
                    print(f"Warning: Episode PDF export failed for {ep_folder}: {e}")

        # Cleanup any empty legacy / orphan directories in ingested_raw, proxies, stills, ingested_audio, and root
        try:
            from cli.utils import prune_empty_directories
            prune_empty_directories(os.path.join(req.dest_dir, "ingested_raw"))
            prune_empty_directories(os.path.join(req.dest_dir, "proxies"))
            prune_empty_directories(os.path.join(req.dest_dir, "stills"))
            prune_empty_directories(os.path.join(req.dest_dir, "ingested_audio"))
            prune_empty_directories(req.dest_dir, protected_names={"ingested_raw", "ingested_audio", "proxies", "stills", "reports", "davinci_project", "export_xml"})
        except Exception as e:
            print(f"Notice: Orphan folder cleanup error: {e}")

        job_progress[job_id] = {"status": "running", "progress": 99, "description": "Flushing OS buffer to external storage (Hardware Sync)..."}
        update_global_io("flushing", "Organize", "Flushing OS buffer to storage...", 99)
        safe_hardware_sync()
        update_global_io("idle")

        job_progress[job_id] = {"status": "completed", "progress": 100, "description": "Export & disk sync completed!"}
        
    except Exception as e:
        update_global_io("idle")
        job_progress[job_id] = {"status": "error", "progress": 0, "description": str(e)}
    finally:
        PowerAssertionGuard.release(f"Organized Export {job_id}")

@app.post("/api/export_organized")
def start_export_organized(req: FcpExportRequest, background_tasks: BackgroundTasks):
    job_id = f"export_{int(time.time())}"
    job_progress[job_id] = {"status": "running", "progress": 0, "description": "Initializing Export..."}
    background_tasks.add_task(run_export_organized_task, job_id, req)
    return {"job_id": job_id}

def run_export_delivery_task(job_id: str, req: ExportDeliveryRequest):
    PowerAssertionGuard.acquire(f"Delivery Export {job_id}")
    try:
        job_progress[job_id] = {"status": "running", "progress": 5, "description": "Preparing Export Delivery..."}
        
        report_req = GenerateReportRequest(
            dest_dir=req.dest_dir,
            report_type=req.report_type,
            report_date=req.report_date,
            episode_filter=req.episode_filter,
            scene_filter=req.scene_filter,
            card_filter=req.card_filter
        )
        date_clips, pm, target_date, tanggal_str = _get_filtered_report_data(report_req)
        
        if not date_clips:
            raise Exception("No clips found for the active filter")
            
        total_clips = len(date_clips)
        processed_clips = 0
        failed_copies = []
        
        # Determine Root Delivery Folder Name & Location
        ep_suffix = f"_Eps{req.episode_filter}" if req.episode_filter else ""
        sc_suffix = f"_Scene_{req.scene_filter}" if req.scene_filter else ""
        card_suffix = f"_Card_{req.card_filter}" if req.card_filter else ""
        if req.report_type == 'daily':
            safe_date = target_date.strftime("%Y-%m-%d") if target_date else (req.report_date or "Daily")
            delivery_root_name = f"DIT_Daily_Report_{safe_date}{ep_suffix}{card_suffix}"
        elif req.report_type == 'editor':
            delivery_root_name = f"Editor_Scene_Report{ep_suffix}{sc_suffix}"
        else:
            delivery_root_name = f"DIT_Report_Global{ep_suffix}{card_suffix}"
            
        delivery_root = os.path.join(req.target_dir, delivery_root_name)
        os.makedirs(delivery_root, exist_ok=True)
        
        from cli.exporters import export_pdf_report, export_pdf_editor_report, export_pdf_daily_report, export_fcpxml, export_premiere_xml, get_best_still
                
        def _heal_path(p):
            if not p: return ""
            if os.path.exists(p): return p
            parts = p.replace('\\', '/').split('/')
            for marker in ['_inbox', 'ingested_raw', 'proxies', 'stills', 'ingested_audio']:
                if marker in parts:
                    idx = parts.index(marker)
                    full1 = os.path.join(req.dest_dir, '/'.join(parts[idx:]))
                    if os.path.exists(full1): return full1
                    if idx > 0:
                        full2 = os.path.join(req.dest_dir, '/'.join(parts[idx-1:]))
                        if os.path.exists(full2): return full2
            return p

        def _find_proxy_file(clip, project_dir):
            for k in ["proxy_path", "transcoded_path", "proxy_path_symlink"]:
                cand = _heal_path(clip.get(k))
                if cand and os.path.exists(cand):
                    return cand
            # Deep fallback in proxies directory
            proxies_dir = os.path.join(project_dir, "proxies")
            if os.path.exists(proxies_dir):
                raw_name = clip.get("name", "")
                raw_base = os.path.splitext(raw_name)[0]
                card = clip.get("card", "")
                card_dir = os.path.join(proxies_dir, card)
                search_dirs = [card_dir, proxies_dir] if os.path.exists(card_dir) else [proxies_dir]
                for s_dir in search_dirs:
                    for root, _, files in os.walk(s_dir):
                        for f in files:
                            if f.lower().endswith(('.mov', '.mp4', '.mkv', '.m4v')):
                                f_base = os.path.splitext(f)[0]
                                if f_base == raw_base or f_base == f"{raw_base}_Proxy" or f"_{raw_base}_" in f"_{f_base}_" or f_base.startswith(f"{raw_base}_") or f_base.endswith(f"_{raw_base}"):
                                    return os.path.join(root, f)
            return None

        def _find_stills_files(clip, project_dir):
            stills_found = []
            best_still = get_best_still(clip, project_dir)
            if best_still and os.path.exists(best_still):
                stills_found.append(best_still)
            for k in ["still_path", "ingest_still_path", "preview_still_path"]:
                cand = _heal_path(clip.get(k))
                if cand and os.path.exists(cand) and cand not in stills_found:
                    stills_found.append(cand)
            if isinstance(clip.get("still_paths"), dict):
                for sp in clip["still_paths"].values():
                    if sp:
                        h_sp = _heal_path(sp)
                        if h_sp and os.path.exists(h_sp) and h_sp not in stills_found:
                            stills_found.append(h_sp)
            if not stills_found:
                stills_dir = os.path.join(project_dir, "stills")
                if os.path.exists(stills_dir):
                    raw_name = clip.get("name", "")
                    raw_base = os.path.splitext(raw_name)[0]
                    for root, _, files in os.walk(stills_dir):
                        for f in files:
                            if f.lower().endswith(('.jpg', '.jpeg', '.png')):
                                f_base = os.path.splitext(f)[0]
                                if raw_base in f_base:
                                    cand = os.path.join(root, f)
                                    if cand not in stills_found:
                                        stills_found.append(cand)
            return stills_found

        def _safe_copy_file(src, dst):
            if not src or not os.path.exists(src):
                raise FileNotFoundError(f"Source file not found: {src}")
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            try:
                if os.path.isdir(src):
                    if os.path.exists(dst):
                        shutil.rmtree(dst)
                    shutil.copytree(src, dst)
                else:
                    shutil.copy2(src, dst)
                    if os.path.getsize(src) > 0 and os.path.getsize(dst) == 0:
                        try:
                            os.remove(dst)
                        except Exception:
                            pass
                        raise IOError(f"Copied file resulted in 0 bytes (disk full or write error): {dst}")
            except Exception as copy_err:
                if os.path.exists(dst) and not os.path.isdir(dst):
                    try:
                        if os.path.getsize(dst) == 0:
                            os.remove(dst)
                    except Exception:
                        pass
                raise copy_err

        # Pre-flight Disk Space Validation
        def _get_path_size(p):
            if not p or not os.path.exists(p): return 0
            if os.path.isdir(p):
                total_sz = 0
                for root, _, files in os.walk(p):
                    for f in files:
                        fp = os.path.join(root, f)
                        try: total_sz += os.path.getsize(fp)
                        except Exception: pass
                return total_sz
            try:
                return os.path.getsize(p)
            except Exception:
                return 0

        estimated_bytes = 0
        for c in date_clips:
            if req.copy_raw:
                raw_cand = c.get("path") or c.get("ingested_path") or c.get("original_path")
                s_raw = _heal_path(raw_cand)
                estimated_bytes += _get_path_size(s_raw)
            if req.copy_proxy:
                s_proxy = _find_proxy_file(c, req.dest_dir)
                estimated_bytes += _get_path_size(s_proxy)
            if req.copy_stills:
                for s_st in _find_stills_files(c, req.dest_dir):
                    estimated_bytes += _get_path_size(s_st)

        # Allow 50MB extra overhead for reports and XMLs
        estimated_bytes += 50 * 1024 * 1024

        try:
            shuttle_usage = shutil.disk_usage(req.target_dir)
            if shuttle_usage.free < estimated_bytes:
                def _fmt_sz(b):
                    for u in ['B', 'KB', 'MB', 'GB', 'TB']:
                        if b < 1024: return f"{b:.2f} {u}"
                        b /= 1024
                    return f"{b:.2f} PB"
                raise Exception(f"Insufficient disk space on shuttle drive! Required: ~{_fmt_sz(estimated_bytes)}, Available: {_fmt_sz(shuttle_usage.free)}")
        except Exception as space_err:
            if "Insufficient disk space" in str(space_err):
                raise space_err

        import copy
        report_clips = copy.deepcopy(date_clips)

        for idx, c in enumerate(date_clips):
            processed_clips += 1
            progress = 10 + int((processed_clips / total_clips) * 75)
            job_progress[job_id] = {"status": "running", "progress": progress, "description": f"Copying {processed_clips}/{total_clips}..."}
            
            rep_clip = report_clips[idx]
            ep = c.get("episode", "")
            sc = c.get("scene", "")
            sh = c.get("shot", "")
            card = c.get("card", "Unknown_Card")
            
            # Standard Sub-parts hierarchy matching preview: [Episode_XX /] Scene_XX
            sub_parts = []
            if (pm.get("project_type") == "series" or req.episode_filter) and ep:
                ep_clean = str(ep).strip()
                ep_name = ep_clean if ep_clean.startswith("Episode_") else f"Episode_{ep_clean}"
                sub_parts.append(ep_name)
            if sc:
                sub_parts.append(f"Scene_{sc}")
            else:
                sub_parts.append("No_Scene")

            # Canonical tree per preview: {delivery_root}/{card}/{sub_parts}/(RAW|PROXY|STILLS)
            scene_folder = os.path.join(delivery_root, card, *sub_parts)
            raw_folder = os.path.join(scene_folder, "RAW")
            proxy_folder = os.path.join(scene_folder, "PROXY")
            stills_folder = os.path.join(scene_folder, "STILLS")

            # 1. Copy RAW
            if req.copy_raw:
                raw_candidate = c.get("path") or c.get("ingested_path") or c.get("original_path")
                src_raw = _heal_path(raw_candidate)
                if src_raw and os.path.exists(src_raw):
                    try:
                        dest_raw = os.path.join(raw_folder, os.path.basename(src_raw))
                        _safe_copy_file(src_raw, dest_raw)
                    except Exception as e:
                        failed_copies.append(f"RAW '{c.get('name')}': {e}")
                        print(f"Failed to copy raw {src_raw}: {e}")

            # 2. Copy PROXY (with auto-rename support and subfolder structure)
            if req.copy_proxy:
                src_proxy = _find_proxy_file(c, req.dest_dir)
                if src_proxy and os.path.exists(src_proxy):
                    try:
                        os.makedirs(proxy_folder, exist_ok=True)
                        if req.rename_proxy:
                            c["_project_title"] = pm.get("project_title") or ""
                            c["_project_prefix"] = pm.get("project_prefix") or pm.get("project_code") or ""
                            c["_episode"] = c.get("episode") or pm.get("episode") or ""
                            template = req.rename_template or None
                            new_proxy_basename = generate_proxy_filename(c, True, suffix="_Proxy", template=template)
                            ext = os.path.splitext(src_proxy)[1]
                            dest_proxy = os.path.join(proxy_folder, f"{new_proxy_basename}{ext}")
                            rep_clip["renamed_to"] = f"{new_proxy_basename}{ext}"
                            rep_clip["proxy_filename"] = f"{new_proxy_basename}{ext}"
                        else:
                            dest_proxy = os.path.join(proxy_folder, os.path.basename(src_proxy))
                            
                        rep_clip["proxy_path"] = dest_proxy
                            
                        # Clean up stale proxy for this clip in target destination
                        raw_clip_base = os.path.splitext(c.get("name", ""))[0]
                        if raw_clip_base and os.path.exists(proxy_folder):
                            for f_p in os.listdir(proxy_folder):
                                f_p_base, _ = os.path.splitext(f_p)
                                if raw_clip_base == f_p_base or f"_{raw_clip_base}_" in f"_{f_p_base}_" or f"_{raw_clip_base}" in f_p_base or f"{raw_clip_base}_" in f_p_base:
                                    old_p_path = os.path.join(proxy_folder, f_p)
                                    if os.path.abspath(old_p_path) != os.path.abspath(dest_proxy):
                                        try:
                                            os.remove(old_p_path)
                                        except Exception:
                                            pass
                        
                        _safe_copy_file(src_proxy, dest_proxy)
                    except Exception as e:
                        failed_copies.append(f"Proxy '{c.get('name')}': {e}")
                        print(f"Failed to copy proxy {src_proxy}: {e}")

            # 3. Copy STILLS (with auto-rename descriptor support)
            if req.copy_stills:
                stills_files = _find_stills_files(c, req.dest_dir)
                if stills_files:
                    try:
                        os.makedirs(stills_folder, exist_ok=True)
                        first_dest_still = None
                        for s_src in stills_files:
                            if req.rename_proxy:
                                c["_project_title"] = pm.get("project_title") or ""
                                c["_project_prefix"] = pm.get("project_prefix") or pm.get("project_code") or ""
                                c["_episode"] = c.get("episode") or pm.get("episode") or ""
                                new_still_basename = generate_proxy_filename(c, True, suffix="", template=req.rename_template or None)
                                s_ext = os.path.splitext(s_src)[1]
                                s_base = os.path.splitext(os.path.basename(s_src))[0]
                                descriptor = ""
                                for tag in ["_Still_LUT1", "_Still_LUT2", "_Still_LOG", "_RawThumb", "_Still"]:
                                    if tag in s_base:
                                        descriptor = tag
                                        break
                                dest_still = os.path.join(stills_folder, f"{new_still_basename}{descriptor}{s_ext}")
                            else:
                                dest_still = os.path.join(stills_folder, os.path.basename(s_src))
                                
                            _safe_copy_file(s_src, dest_still)
                            if not first_dest_still:
                                first_dest_still = dest_still
                                
                        if first_dest_still:
                            rep_clip["still_path"] = first_dest_still
                            rep_clip["ingest_still_path"] = first_dest_still
                    except Exception as se:
                        failed_copies.append(f"Stills '{c.get('name')}': {se}")
                        print(f"Failed to copy stills for {c.get('name')}: {se}")

        if failed_copies:
            raise Exception(f"Failed to copy {len(failed_copies)} asset(s): " + "; ".join(failed_copies[:3]))

        # 4. Generate the PDF Report at the root of the delivery folder with renamed clip names!
        job_progress[job_id] = {"status": "running", "progress": 90, "description": "Generating Delivery Report PDF..."}
        try:
            pdf_filename = f"{delivery_root_name}.pdf"
            pdf_path = os.path.join(delivery_root, pdf_filename)
            if req.report_type == 'daily':
                export_pdf_daily_report(report_clips, pdf_path, pm, target_date)
            elif req.report_type == 'editor':
                export_pdf_editor_report(report_clips, pdf_path, pm)
            else:
                export_pdf_report(report_clips, pdf_path, pm)
        except Exception as e:
            print(f"Failed to generate delivery report PDF: {e}")

        # 5. Generate NLE Conforming XMLs inside NLE_Timeline/ with renamed clip names!
        if req.copy_nle:
            try:
                nle_dir = os.path.join(delivery_root, "NLE_Timeline")
                os.makedirs(nle_dir, exist_ok=True)
                export_fcpxml(report_clips, os.path.join(nle_dir, f"{delivery_root_name}.fcpxml"), False)
                export_premiere_xml(report_clips, os.path.join(nle_dir, f"{delivery_root_name}.xml"), False)
            except Exception as e:
                print(f"Failed to generate NLE conforming timelines: {e}")
            
        job_progress[job_id] = {"status": "completed", "progress": 100, "description": "Delivery Export completed!"}
    except Exception as e:
        job_progress[job_id] = {"status": "error", "progress": 0, "description": str(e)}
    finally:
        PowerAssertionGuard.release(f"Delivery Export {job_id}")

@app.post("/api/export_delivery")
def start_export_delivery(req: ExportDeliveryRequest, background_tasks: BackgroundTasks):
    job_id = f"export_delivery_{int(time.time())}"
    job_progress[job_id] = {"status": "running", "progress": 0, "description": "Initializing Export Delivery..."}
    background_tasks.add_task(run_export_delivery_task, job_id, req)
    return {"job_id": job_id}


@app.post("/api/export_fcp")
def run_export_fcp(req: ExportFCPRequest):
    metadata_path = os.path.join(req.dest_dir, "metadata.json")
    if not os.path.exists(metadata_path):
        raise HTTPException(status_code=404, detail="metadata.json not found")
        
    data = load_metadata_safe(req.dest_dir, "metadata.json")
        
    clips = data.get("clips", [])
    if not clips:
        raise HTTPException(status_code=400, detail="No clips found")
        
    audio_clips = []
    audio_metadata_path = os.path.join(req.dest_dir, "audio_metadata.json")
    if os.path.exists(audio_metadata_path):
        audio_data = load_metadata_safe(req.dest_dir, "audio_metadata.json")
        audio_clips = audio_data.get("clips", [])
            
    fcpxml_ok_path = os.path.join(req.target_dir, "timeline_ok.fcpxml")
    export_fcpxml(clips, fcpxml_ok_path, ok_only=True, audio_clips_data=audio_clips)
    
    fcpxml_all_path = os.path.join(req.target_dir, "timeline_all.fcpxml")
    export_fcpxml(clips, fcpxml_all_path, ok_only=False, audio_clips_data=audio_clips)
    
    xml_ok_path = os.path.join(req.target_dir, "timeline_ok.xml")
    export_premiere_xml(clips, xml_ok_path, ok_only=True, audio_clips_data=audio_clips)
    
    xml_all_path = os.path.join(req.target_dir, "timeline_all.xml")
    export_premiere_xml(clips, xml_all_path, ok_only=False, audio_clips_data=audio_clips)
    
    otio_ok_path = os.path.join(req.target_dir, "timeline_ok.otio")
    export_otio(clips, otio_ok_path, ok_only=True, audio_clips_data=audio_clips, project_metadata=data.get("project_metadata", {}))
    
    otio_all_path = os.path.join(req.target_dir, "timeline_all.otio")
    export_otio(clips, otio_all_path, ok_only=False, audio_clips_data=audio_clips, project_metadata=data.get("project_metadata", {}))
    
    sf_manifest_path = os.path.join(req.target_dir, "speedflow_manifest.json")
    export_speedflow_manifest(clips, sf_manifest_path, data.get("project_metadata", {}))
    
    return {
        "status": "success",
        "fcpxml_ok_path": fcpxml_ok_path,
        "fcpxml_all_path": fcpxml_all_path,
        "otio_ok_path": otio_ok_path,
        "otio_all_path": otio_all_path,
        "speedflow_manifest_path": sf_manifest_path
    }

class FcpSendRequest(BaseModel):
    dest_dir: str
    ok_only: bool = True

@app.post("/api/fcp/send")
def send_to_fcp(req: FcpSendRequest):
    import subprocess
    import sys
    
    xml_dir = os.path.join(req.dest_dir, "export_xml")
    os.makedirs(xml_dir, exist_ok=True)
    
    try:
        data = load_metadata_safe(req.dest_dir, "metadata.json")
        c_list = data.get("clips", [])
        audio_c_list = []
        audio_meta_path = os.path.join(req.dest_dir, "audio_metadata.json")
        if os.path.exists(audio_meta_path):
            a_data = load_metadata_safe(req.dest_dir, "audio_metadata.json")
            audio_c_list = a_data.get("clips", [])
        
        fcpxml_ok_path = os.path.join(xml_dir, "timeline_ok.fcpxml")
        fcpxml_all_path = os.path.join(xml_dir, "timeline_all.fcpxml")
        
        export_fcpxml(c_list, fcpxml_ok_path, ok_only=True, audio_clips_data=audio_c_list)
        export_fcpxml(c_list, fcpxml_all_path, ok_only=False, audio_clips_data=audio_c_list)
        
        target_file = fcpxml_ok_path if req.ok_only else fcpxml_all_path
        
        if sys.platform.startswith("darwin"):
            fcp_app = "/Applications/Final Cut Pro.app"
            env = os.environ.copy()
            env.pop("DYLD_LIBRARY_PATH", None)
            env.pop("LD_LIBRARY_PATH", None)
            if os.path.exists(fcp_app):
                subprocess.run(["open", "-a", "Final Cut Pro", target_file], env=env)
                return {"status": "success", "file": target_file}
            else:
                subprocess.run(["open", "-R", target_file], env=env)
                return {"status": "success", "file": target_file, "message": "FCP not installed, revealed in Finder"}
        else:
            return {"status": "success", "file": target_file}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

class SpeedflowExportRequest(BaseModel):
    dest_dir: str
    extract_stills: bool = True

@app.post("/api/speedflow/export")
def run_speedflow_export(req: SpeedflowExportRequest):
    metadata_path = os.path.join(req.dest_dir, "metadata.json")
    if not os.path.exists(metadata_path):
        raise HTTPException(status_code=404, detail="metadata.json not found")
        
    data = load_metadata_safe(req.dest_dir, "metadata.json")
    clips = data.get("clips", [])
    if not clips:
        raise HTTPException(status_code=400, detail="No clips found in project")
        
    if req.extract_stills:
        try:
            extract_speedflow_3frame_stills(clips, req.dest_dir)
            save_metadata_atomic(req.dest_dir, data, "metadata.json")
        except Exception as e:
            logger.warning(f"SpeedFlow 3-frame still extraction notice: {e}")
            
    sf_manifest_path = os.path.join(req.dest_dir, "speedflow_manifest.json")
    sfproj_path = os.path.join(req.dest_dir, "timeline.sfproj")
    nle_dir = os.path.join(req.dest_dir, "reports", "NLE")
    os.makedirs(nle_dir, exist_ok=True)
    
    export_speedflow_manifest(clips, sf_manifest_path, data.get("project_metadata", {}))
    export_speedflow_manifest(clips, os.path.join(nle_dir, "speedflow_manifest.json"), data.get("project_metadata", {}))
    export_speedflow_manifest(clips, os.path.join(nle_dir, "timeline.sfproj"), data.get("project_metadata", {}))
    
    return {
        "ok": True,
        "manifest_path": sf_manifest_path,
        "sfproj_path": sfproj_path,
        "total_clips": len(clips)
    }

@app.post("/api/speedflow/launch")
def run_speedflow_launch(req: SpeedflowExportRequest):
    import subprocess
    import sys
    
    res = run_speedflow_export(req)
    sfproj_path = res.get("sfproj_path") or os.path.join(req.dest_dir, "timeline.sfproj")
    
    if sys.platform.startswith("darwin"):
        speedflow_apps = [
            "/Applications/SpeedFlow.app",
            os.path.expanduser("~/Applications/SpeedFlow.app")
        ]
        app_path = next((p for p in speedflow_apps if os.path.exists(p)), None)
        env = os.environ.copy()
        env.pop("DYLD_LIBRARY_PATH", None)
        env.pop("LD_LIBRARY_PATH", None)
        if app_path:
            subprocess.run(["open", "-a", app_path, sfproj_path], env=env)
            return {"ok": True, "status": "launched", "app": app_path}
        else:
            subprocess.run(["open", "-R", sfproj_path], env=env)
            return {"ok": True, "status": "revealed", "message": "SpeedFlow project revealed in Finder"}
    elif sys.platform.startswith("win"):
        try:
            os.startfile(sfproj_path)
            return {"ok": True, "status": "launched"}
        except Exception:
            return {"ok": True, "status": "revealed"}
    else:
        subprocess.run(["xdg-open", sfproj_path])
        return {"ok": True, "status": "launched"}


@app.get("/api/resolve/status")
def check_resolve_status():
    import subprocess
    import sys
    is_running = False
    try:
        if sys.platform.startswith("win"):
            output = subprocess.check_output('tasklist | findstr /I "Resolve.exe"', shell=True, text=True)
            if "Resolve.exe" in output:
                is_running = True
        else:
            output = subprocess.check_output(['pgrep', '-x', 'Resolve'], text=True)
            if output.strip():
                is_running = True
    except subprocess.CalledProcessError:
        is_running = False
    except Exception as e:
        print(f"Error checking Resolve status: {e}")
        is_running = False
        
    return {"is_running": is_running}

@app.post("/api/resolve")
def run_resolve(req: FcpExportRequest):
    metadata_path = os.path.join(req.dest_dir, "metadata.json")
    if os.path.exists(metadata_path) and req.clips is not None:
        try:
            data = load_metadata_safe(req.dest_dir, "metadata.json")
            data["clips"] = req.clips
            save_metadata_atomic(req.dest_dir, data, "metadata.json")
        except Exception as e:
            print(f"Warning: Could not save updated metadata during resolve: {e}")

    script_path = os.path.join(get_base_path(), "resolve", "resolve_import.py")
    
    if sys.platform.startswith("darwin"):
        fuscript = "/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/MacOS/fuscript"
        if not os.path.exists(fuscript):
            fuscript = "/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Libraries/fuscript"
        if os.path.exists(fuscript):
            cmd = [fuscript, "-l", "python3", script_path, req.dest_dir]
        else:
            if getattr(sys, 'frozen', False):
                cmd = [sys.executable, "--resolve-import", req.dest_dir]
            else:
                start_app_path = os.path.join(get_base_path(), "start_app.py")
                cmd = [sys.executable, start_app_path, "--resolve-import", req.dest_dir]
    else:
        if getattr(sys, 'frozen', False):
            cmd = [sys.executable, "--resolve-import", req.dest_dir]
        else:
            start_app_path = os.path.join(get_base_path(), "start_app.py")
            cmd = [sys.executable, start_app_path, "--resolve-import", req.dest_dir]
    try:
        import subprocess
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        return {"status": "success", "output": result.stdout}
    except subprocess.CalledProcessError as e:
        err_msg = e.stderr or e.stdout or ""
        if not err_msg:
            err_msg = "Could not connect to DaVinci Resolve. Please make sure DaVinci Resolve is OPEN and running!"
        raise HTTPException(status_code=500, detail=f"Resolve import failed: {err_msg}")

class ReportActionRequest(BaseModel):
    dest_dir: str
    report_type: Optional[str] = None
    target_dir: Optional[str] = None
    report_date: Optional[str] = None

class SyncAutoRequest(BaseModel):
    dest_dir: str
    pairs: Optional[list] = None

def run_auto_sync(job_id: str, dest_dir: str, pairs: list):
    PowerAssertionGuard.acquire(f"Audio Sync {job_id}")
    try:
        import os
        import json
        import time
        import glob
        import shutil
        from api.sync_engine import sync_clip
        
        job_progress[job_id] = {"status": "running", "progress": 0, "description": "Initializing sync...", "errors": []}
        
        metadata_path = os.path.join(dest_dir, "metadata.json")
        audio_dir = os.path.join(dest_dir, "ingested_audio")
        
        if not os.path.exists(metadata_path):
            raise Exception("No clips found to sync (metadata.json missing)")
            
        wav_files = []
        if os.path.exists(audio_dir):
            for root, _, files in os.walk(audio_dir):
                for f in files:
                    if f.lower().endswith(".wav"):
                        wav_files.append(os.path.join(root, f))
                    
        if not wav_files:
            raise Exception("No WAV files found in ingested_audio")
            
        data = load_metadata_safe(dest_dir, "metadata.json")
        clips = data.get("clips", [])
            
        synced_count = 0
        tmp_dir = os.path.join(dest_dir, "tmp_sync")
        
        unmatched_clips = []
        error_clips = []
        synced_clips = []
        
        for idx, clip in enumerate(clips):
            job_progress[job_id]["progress"] = (idx / max(len(clips), 1)) * 100
            
            clip_name = clip.get("name", "Unknown")
            
            if not str(clip.get("ingested_path", "")).lower().endswith((".mp4", ".mov", ".mxf")):
                continue
                
            video_path = clip.get("ingested_path")
            if not video_path or not os.path.exists(video_path):
                continue
                
            valid_wavs = wav_files
            if pairs:
                video_card = clip.get("card", "")
                matching_audio_cards = [p.get("audio_card") for p in pairs if p.get("video_card") == video_card]
                if not matching_audio_cards:
                    continue
                valid_wavs = [w for w in wav_files if any(ac in w for ac in matching_audio_cards)]
                
            if not valid_wavs:
                unmatched_clips.append({"clip": clip_name})
                continue

            job_progress[job_id]["description"] = f"Syncing {clip_name}..."
                
            best_offset = None
            best_confidence = 0
            best_wav = None
            clip_has_error = False
            
            for wav in valid_wavs:
                try:
                    result = sync_clip(video_path, wav, tmp_dir)
                    if result:
                        if len(result) == 3:
                            offset, confidence, _ = result
                        else:
                            offset, confidence = result
                    else:
                        offset, confidence = None, 0
                        
                    if offset is not None and confidence > best_confidence:
                        best_confidence = confidence
                        best_offset = offset
                        best_wav = wav
                except Exception as e:
                    clip_has_error = True
                    err_msg = f"Error on {clip_name} with {os.path.basename(wav)}: {str(e)}"
                    print(err_msg)
                    error_clips.append({"clip": clip_name, "reason": err_msg})
                    
            if best_wav and best_confidence > 0.05:
                clip["sync_audio_path"] = best_wav
                clip["sync_offset"] = best_offset
                synced_clips.append({"clip": clip_name, "wav": os.path.basename(best_wav)})
                synced_count += 1
            else:
                if not clip_has_error:
                    unmatched_clips.append({"clip": clip_name})
                
        data["clips"] = clips
        if error_clips or unmatched_clips or synced_clips:
            data["sync_report"] = {
                "synced_clips": synced_clips,
                "unmatched_clips": unmatched_clips,
                "error_clips": error_clips
            }
            
        save_metadata_atomic(dest_dir, data, "metadata.json")
            
        if os.path.exists(tmp_dir):
            shutil.rmtree(tmp_dir, ignore_errors=True)
            
        final_msg = f"Sync completed! {synced_count} clips synced."
        if error_clips:
            final_msg += f" ({len(error_clips)} errors)"
            
        job_progress[job_id]["progress"] = 100
        job_progress[job_id]["status"] = "completed"
        job_progress[job_id]["description"] = final_msg
        job_progress[job_id]["result"] = {
            "synced_clips": synced_clips,
            "unmatched_clips": unmatched_clips,
            "error_clips": error_clips
        }
        
    except Exception as e:
        job_progress[job_id] = {"status": "error", "progress": 0, "description": str(e), "result": {"error_clips": [{"clip": "System", "reason": str(e)}]}}
    finally:
        PowerAssertionGuard.release(f"Audio Sync {job_id}")

@app.post("/api/sync/auto")
def auto_sync_audio(req: SyncAutoRequest, background_tasks: BackgroundTasks):
    job_id = f"sync_{int(time.time())}"
    job_progress[job_id] = {"status": "running", "progress": 0, "description": "Initializing Sync..."}
    background_tasks.add_task(run_auto_sync, job_id, req.dest_dir, req.pairs)
    return {"job_id": job_id}

class GenerateReportRequest(BaseModel):
    dest_dir: str
    report_type: str  # 'global', 'editor', 'daily'
    report_date: Optional[str] = None
    episode_filter: Optional[str] = None
    scene_filter: Optional[str] = None
    card_filter: Optional[str] = None
    include_cover: Optional[bool] = False
    cover_still_path: Optional[str] = None

class SetReportCoverRequest(BaseModel):
    dest_dir: str
    cover_still_path: Optional[str] = None
    include_cover: Optional[bool] = True
    report_type: Optional[str] = "global"

def _get_filtered_report_data(req: GenerateReportRequest):
    metadata_path = os.path.join(req.dest_dir, "metadata.json")
    if not os.path.exists(metadata_path):
        raise HTTPException(status_code=404, detail="metadata.json not found")
        
    data = load_metadata_safe(req.dest_dir, "metadata.json")
        
    clips = data.get("clips", [])
    project_metadata = dict(data.get("project_metadata", {}))
    project_metadata["dest_dir"] = req.dest_dir
    project_metadata["_project_dir"] = req.dest_dir

    for c in clips:
        # Fallback logic mirroring the UI: card -> path -> camera_brand -> Unknown_Card
        if not c.get("card"):
            ingest_path = c.get("ingested_path", "")
            if ingest_path:
                parts = ingest_path.replace("\\", "/").split("/")
                for i, p in enumerate(parts):
                    # Match only ingested_raw or ingested_audio like UI, so we don't accidentally grab 'ingested_raw' as the card name if inside _inbox/
                    if p in ("ingested_raw", "ingested_audio") and i + 1 < len(parts):
                        c["card"] = parts[i+1]
                        break
            
            # If still not found, try camera_brand
            if not c.get("card") or c.get("card") == "PRIVATE":
                brand = c.get("camera_brand")
                c["card"] = brand if brand else "Unknown_Card"

    if req.episode_filter:
        clips = [c for c in clips if str(c.get("episode", "")).strip() == req.episode_filter.strip()]
        project_metadata = dict(project_metadata)
        project_metadata["_report_episode"] = req.episode_filter

    if getattr(req, "scene_filter", None):
        sf_clean = str(req.scene_filter).strip().lower()
        clips = [c for c in clips if str(c.get("scene", "")).strip().lower() == sf_clean]
        project_metadata = dict(project_metadata)
        project_metadata["_report_scene"] = req.scene_filter

    if getattr(req, "card_filter", None):
        cf_clean = str(req.card_filter).strip().lower()
        clips = [c for c in clips if str(c.get("card", "")).strip().lower() == cf_clean]
        project_metadata = dict(project_metadata)
        project_metadata["_report_card"] = req.card_filter

    tanggal_str = None
    target_date = None

    if req.report_type == 'daily':
        if not req.report_date:
            raise HTTPException(status_code=400, detail="report_date is required for daily report")
        from datetime import datetime
        try:
            target_date = datetime.strptime(req.report_date[:10], "%Y-%m-%d").date()
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD.")
            
        from cli.exporters import _format_tanggal_indonesia, _resolve_shooting_date
        tanggal_str = _format_tanggal_indonesia(target_date)
        
        daily_clips = []
        for c in clips:
            sd = _resolve_shooting_date(c, project_metadata)
            clip_date = None
            for fmt in ("%d %B %Y", "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
                try:
                    clip_date = datetime.strptime(sd, fmt).date()
                    break
                except Exception:
                    continue
            if clip_date == target_date:
                daily_clips.append(c)
        clips = daily_clips

    return clips, project_metadata, target_date, tanggal_str

def _resolve_reports_dir(dest_dir: str, episode_filter: Optional[str] = None, project_type: Optional[str] = None):
    r_dir = os.path.join(dest_dir, "reports")
    os.makedirs(r_dir, exist_ok=True)
    return r_dir

@app.post("/api/reports/generate_html")
def generate_report_html_endpoint(req: GenerateReportRequest):
    clips, project_metadata, target_date, tanggal_str = _get_filtered_report_data(req)
    reports_dir = _resolve_reports_dir(req.dest_dir, req.episode_filter, project_metadata.get("project_type"))
    html_dir = os.path.join(reports_dir, "HTML")
    os.makedirs(html_dir, exist_ok=True)
    
    ep_suffix = f"_Eps{req.episode_filter}" if req.episode_filter else ""
    sc_suffix = f"_Scene_{req.scene_filter}" if getattr(req, "scene_filter", None) else ""
    card_suffix = f"_Card_{req.card_filter}" if getattr(req, "card_filter", None) else ""
    
    from cli.exporters import export_html_report, export_html_editor_report
    
    if req.report_type == 'global':
        filename = f"preview_global{ep_suffix}{card_suffix}.html"
        output_path = os.path.join(html_dir, filename)
        export_html_report(clips, output_path, project_metadata)
        
    elif req.report_type == 'editor':
        filename = f"preview_editor{ep_suffix}{sc_suffix}.html"
        output_path = os.path.join(html_dir, filename)
        export_html_editor_report(clips, output_path, project_metadata)
        
    elif req.report_type == 'daily':
        safe_date = target_date.strftime("%Y-%m-%d")
        filename = f"preview_daily_{safe_date}{ep_suffix}{sc_suffix}{card_suffix}.html"
        output_path = os.path.join(html_dir, filename)
        export_html_report(clips, output_path, project_metadata, report_title="Daily DIT Report", date_str=tanggal_str)
        
    elif req.report_type == 'gallery':
        from cli.exporters import export_gallery_report
        filename = f"gallery_report{ep_suffix}{sc_suffix}{card_suffix}.html"
        output_path = os.path.join(html_dir, filename)
        export_gallery_report(clips, output_path, project_metadata)
    else:
        raise HTTPException(status_code=400, detail="Unknown report type")
        
    rel_file = os.path.relpath(output_path, req.dest_dir).replace("\\", "/")
    return {"status": "success", "file": rel_file}


@app.post("/api/reports/set_cover")
def set_report_cover(req: SetReportCoverRequest):
    meta = load_metadata_safe(req.dest_dir, "metadata.json")
    if not meta.get("project_metadata"):
        meta["project_metadata"] = {}
    pm = meta["project_metadata"]
    pm["cover_still_path"] = req.cover_still_path
    pm["include_cover"] = req.include_cover
    if "report_covers" not in pm:
        pm["report_covers"] = {}
    if req.report_type:
        pm["report_covers"][req.report_type] = req.cover_still_path
    save_metadata_atomic(req.dest_dir, meta, "metadata.json")
    return {"status": "success", "cover_still_path": req.cover_still_path, "include_cover": req.include_cover}


@app.post("/api/reports/generate_pdf")
def generate_report_pdf_endpoint(req: GenerateReportRequest):
    clips, project_metadata, target_date, tanggal_str = _get_filtered_report_data(req)
    reports_dir = _resolve_reports_dir(req.dest_dir, req.episode_filter, project_metadata.get("project_type"))
    pdf_dir = os.path.join(reports_dir, "PDF")
    os.makedirs(pdf_dir, exist_ok=True)
    
    ep_suffix = f"_Eps{req.episode_filter}" if req.episode_filter else ""
    sc_suffix = f"_Scene_{req.scene_filter}" if getattr(req, "scene_filter", None) else ""
    card_suffix = f"_Card_{req.card_filter}" if getattr(req, "card_filter", None) else ""
    
    # Resolve cover settings
    eff_include_cover = req.include_cover if req.include_cover is not None else project_metadata.get("include_cover", False)
    
    eff_cover_still = req.cover_still_path
    if not eff_cover_still and project_metadata.get("report_covers"):
        eff_cover_still = project_metadata["report_covers"].get(req.report_type)
    if not eff_cover_still:
        eff_cover_still = project_metadata.get("cover_still_path")
    
    from cli.exporters import export_pdf_report, export_pdf_editor_report, export_pdf_daily_report
    
    if req.report_type == 'global':
        filename = f"DIT_Report{ep_suffix}{card_suffix}.pdf"
        output_path = os.path.join(pdf_dir, filename)
        export_pdf_report(clips, output_path, project_metadata, include_cover=eff_include_cover, cover_still_path=eff_cover_still)
        
    elif req.report_type == 'editor':
        filename = f"Editor_Scene_Report{ep_suffix}{sc_suffix}.pdf"
        output_path = os.path.join(pdf_dir, filename)
        export_pdf_editor_report(clips, output_path, project_metadata, include_cover=eff_include_cover, cover_still_path=eff_cover_still)
        
    elif req.report_type == 'daily':
        safe_date = target_date.strftime("%Y-%m-%d")
        filename = f"DIT_Daily_Report_{safe_date}{ep_suffix}{sc_suffix}{card_suffix}.pdf"
        output_path = os.path.join(pdf_dir, filename)
        export_pdf_daily_report(clips, output_path, project_metadata, target_date, include_cover=eff_include_cover, cover_still_path=eff_cover_still)
    else:
        raise HTTPException(status_code=400, detail="Unknown report type")
        
    import subprocess
    try:
        if sys.platform.startswith("darwin"):
            env = os.environ.copy()
            env.pop("DYLD_LIBRARY_PATH", None)
            env.pop("LD_LIBRARY_PATH", None)
            subprocess.run(["open", output_path], env=env)
        elif sys.platform.startswith("win"):
            os.startfile(output_path)
        else:
            subprocess.run(["xdg-open", output_path])
    except Exception as e:
        print(f"Failed to open PDF: {e}")
        
    return {"status": "success", "file": f"PDF/{filename}"}


@app.post("/api/reports/open")
def open_report(req: ReportActionRequest):
    import subprocess
    reports_dir = os.path.join(req.dest_dir, "reports")
    html_dir = os.path.join(reports_dir, "HTML")
    
    def _find_report_file(candidates):
        for c in candidates:
            if os.path.exists(c):
                return c
        return candidates[0] if candidates else ""

    if req.report_type == 'pdf':
        file_path = _find_report_file([os.path.join(reports_dir, "PDF", "DIT_Report.pdf"), os.path.join(reports_dir, "DIT_Report.pdf")])
    elif req.report_type == 'pdf_editor':
        file_path = _find_report_file([os.path.join(reports_dir, "PDF", "Editor_Scene_Report.pdf"), os.path.join(reports_dir, "Editor_Scene_Report.pdf")])
    elif req.report_type == 'pdf_daily':
        import glob
        daily_pdfs = sorted(glob.glob(os.path.join(reports_dir, "PDF", "DIT_Daily_Report_*.pdf")) + glob.glob(os.path.join(reports_dir, "PDF", "DIT_Report_Harian_*.pdf")) + glob.glob(os.path.join(reports_dir, "DIT_Daily_Report_*.pdf")), reverse=True)
        file_path = daily_pdfs[0] if daily_pdfs else os.path.join(reports_dir, "PDF", "DIT_Report.pdf")
    elif req.report_type == 'html_shoot':
        file_path = _find_report_file([os.path.join(html_dir, "shoot_list_report.html"), os.path.join(reports_dir, "shoot_list_report.html")])
    elif req.report_type == 'html_editor':
        file_path = _find_report_file([os.path.join(html_dir, "shoot_list_report_editor.html"), os.path.join(reports_dir, "shoot_list_report_editor.html")])
    elif req.report_type == 'html_daily':
        if req.report_date:
            file_path = _find_report_file([os.path.join(html_dir, f"DIT_Daily_Report_{req.report_date}.html"), os.path.join(reports_dir, f"DIT_Daily_Report_{req.report_date}.html")])
        else:
            import glob
            daily_htmls = sorted(glob.glob(os.path.join(html_dir, "DIT_Daily_Report_*.html")) + glob.glob(os.path.join(html_dir, "DIT_Report_Harian_*.html")) + glob.glob(os.path.join(reports_dir, "DIT_Daily_Report_*.html")), reverse=True)
            file_path = daily_htmls[0] if daily_htmls else os.path.join(html_dir, "DIT_Daily_Report_N_A.html")
    elif req.report_type == 'html_gallery':
        file_path = _find_report_file([os.path.join(html_dir, "gallery_report.html"), os.path.join(reports_dir, "gallery_report.html")])
    elif req.report_type == 'root_folder':
        file_path = req.dest_dir
    elif req.report_type in ['fcpxml', 'fcp', 'xml', 'nle_timeline', 'nle_folder', 'edl', 'ale', 'otio']:
        xml_dir = os.path.join(req.dest_dir, "export_xml")
        nle_dir = os.path.join(req.dest_dir, "reports", "NLE")
        os.makedirs(xml_dir, exist_ok=True)
        os.makedirs(nle_dir, exist_ok=True)
        try:
            data = load_metadata_safe(req.dest_dir, "metadata.json")
            c_list = data.get("clips", [])
            audio_c_list = []
            audio_meta_path = os.path.join(req.dest_dir, "audio_metadata.json")
            if os.path.exists(audio_meta_path):
                a_data = load_metadata_safe(req.dest_dir, "audio_metadata.json")
                audio_c_list = a_data.get("clips", [])
            export_fcpxml(c_list, os.path.join(xml_dir, "timeline_all.fcpxml"), ok_only=False, audio_clips_data=audio_c_list)
            export_fcpxml(c_list, os.path.join(xml_dir, "timeline_ok.fcpxml"), ok_only=True, audio_clips_data=audio_c_list)
            export_premiere_xml(c_list, os.path.join(xml_dir, "timeline_all.xml"), ok_only=False, audio_clips_data=audio_c_list)
            export_premiere_xml(c_list, os.path.join(xml_dir, "timeline_ok.xml"), ok_only=True, audio_clips_data=audio_c_list)
            export_edl(c_list, os.path.join(xml_dir, "timeline.edl"))
            export_ale(c_list, os.path.join(xml_dir, "metadata.ale"), data.get("project_metadata", {}))
            export_otio(c_list, os.path.join(xml_dir, "timeline_ok.otio"), ok_only=True, audio_clips_data=audio_c_list, project_metadata=data.get("project_metadata", {}))
            export_otio(c_list, os.path.join(xml_dir, "timeline_all.otio"), ok_only=False, audio_clips_data=audio_c_list, project_metadata=data.get("project_metadata", {}))
            export_speedflow_manifest(c_list, os.path.join(xml_dir, "speedflow_manifest.json"), data.get("project_metadata", {}))
            
            export_edl(c_list, os.path.join(nle_dir, "timeline.edl"))
            export_ale(c_list, os.path.join(nle_dir, "metadata.ale"), data.get("project_metadata", {}))
            export_otio(c_list, os.path.join(nle_dir, "timeline_ok.otio"), ok_only=True, audio_clips_data=audio_c_list, project_metadata=data.get("project_metadata", {}))
            export_otio(c_list, os.path.join(nle_dir, "timeline_all.otio"), ok_only=False, audio_clips_data=audio_c_list, project_metadata=data.get("project_metadata", {}))
            export_speedflow_manifest(c_list, os.path.join(nle_dir, "speedflow_manifest.json"), data.get("project_metadata", {}))
            export_speedflow_manifest(c_list, os.path.join(nle_dir, "timeline.sfproj"), data.get("project_metadata", {}))
        except Exception as e:
            logger.warning(f"Error updating NLE exports in open_report: {e}")

        if req.report_type == 'edl':
            file_path = os.path.join(xml_dir, "timeline.edl")
        elif req.report_type == 'ale':
            file_path = os.path.join(xml_dir, "metadata.ale")
        elif req.report_type == 'otio':
            file_path = os.path.join(xml_dir, "timeline_ok.otio")
        else:
            file_path = xml_dir
    elif req.report_type == 'speedflow':
        return run_speedflow_launch(SpeedflowExportRequest(dest_dir=req.dest_dir, extract_stills=True))
    elif req.report_type == 'davinci':
        return run_resolve(FcpExportRequest(dest_dir=req.dest_dir, target_dir=req.dest_dir))
    else:
        raise HTTPException(status_code=400, detail="Invalid report type")


    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Path not found")
        
    try:
        if sys.platform.startswith("darwin"):
            env = os.environ.copy()
            env.pop("DYLD_LIBRARY_PATH", None)
            env.pop("LD_LIBRARY_PATH", None)
            subprocess.run(["open", file_path], env=env)
        elif sys.platform.startswith("win"):
            os.startfile(file_path)
        else:
            subprocess.run(["xdg-open", file_path])
        return {"status": "success"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/reports/copy")
def copy_reports(req: ReportActionRequest):
    if not req.target_dir:
        raise HTTPException(status_code=400, detail="Target directory required")
        
    reports_dir = os.path.join(req.dest_dir, "reports")
    if not os.path.exists(reports_dir):
        raise HTTPException(status_code=404, detail="Reports directory not found")
        
    try:
        import shutil
        import re
        
        folder_name = "LoaderFlow_Reports"
        metadata_path = os.path.join(req.dest_dir, "metadata.json")
        if os.path.exists(metadata_path):
            with open(metadata_path, "r") as f:
                data = json.load(f)
                project_title = data.get("project_metadata", {}).get("project_title", "")
                if project_title:
                    clean_title = re.sub(r'[^a-zA-Z0-9_\-]', '_', project_title)
                    folder_name = f"LoaderFlow_Reports_{clean_title}"
                    
        dest_deliverables = os.path.join(req.target_dir, folder_name)
        
        # If it already exists, remove it first to overwrite
        if os.path.exists(dest_deliverables):
            shutil.rmtree(dest_deliverables)
            
        os.makedirs(dest_deliverables, exist_ok=True)
        
        shutil.copytree(reports_dir, os.path.join(dest_deliverables, "reports"))
        
        # Also copy stills for HTML report portability
        stills_dir = os.path.join(req.dest_dir, "stills")
        if os.path.exists(stills_dir):
            shutil.copytree(stills_dir, os.path.join(dest_deliverables, "stills"))
            
        # Also copy export_xml
        xml_dir = os.path.join(req.dest_dir, "export_xml")
        if os.path.exists(xml_dir):
            shutil.copytree(xml_dir, os.path.join(dest_deliverables, "export_xml"))
            
        # Copy MHL files from the root
        import glob
        mhl_files = glob.glob(os.path.join(req.dest_dir, "*.mhl"))
        for mhl_file in mhl_files:
            shutil.copy2(mhl_file, dest_deliverables)
            
        return {"status": "success", "copied_to": dest_deliverables}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/get-system-user")
def get_system_user():
    """Returns the current OS username to auto-populate the Loader/Operator field."""
    try:
        import getpass
        username = getpass.getuser()
    except Exception:
        try:
            username = os.environ.get("USER") or os.environ.get("USERNAME") or "Unknown"
        except Exception:
            username = "Unknown"
    return {"username": username}

@app.get("/api/trial-status")
def get_trial_status():
    import base64
    import time
    from pathlib import Path
    
    trial_file = Path.home() / ".loaderflow_trial"
    trial_duration_days = 30
    
    try:
        if not trial_file.exists():
            # First launch, save current time
            now = time.time()
            data = json.dumps({"start": now})
            encoded = base64.b64encode(data.encode()).decode()
            trial_file.write_text(encoded)
            return {"days_remaining": trial_duration_days, "expired": False}
        else:
            # Read existing time
            encoded = trial_file.read_text().strip()
            data = json.loads(base64.b64decode(encoded).decode())
            start_time = data.get("start", 0)
            elapsed_days = (time.time() - start_time) / (24 * 3600)
            remaining = int(trial_duration_days - elapsed_days)
            
            if remaining <= 0:
                return {"days_remaining": 0, "expired": True}
            else:
                return {"days_remaining": remaining, "expired": False}
    except Exception as e:
        print(f"Error checking trial status: {e}")
        # For a soft lock, just return expired to be safe if they corrupted the file
        return {"days_remaining": 0, "expired": True}

@app.get("/api/luts/status")
def get_lut_status():
    base_dir = get_lut_library_dir()
    if not os.path.exists(base_dir):
        init_lut_directories()
    
    status = {}
    for brand in ["ARRI", "SONY", "BLACKMAGIC", "RED", "Canon", "Panasonic", "FUJIFILM", "Nikon", "Custom"]:
        brand_dir = os.path.join(base_dir, brand)
        if os.path.exists(brand_dir):
            allowed_exts = (".cube", ".dat", ".3dl")
            luts = [f for f in os.listdir(brand_dir) if f.lower().endswith(allowed_exts)]
            status[brand] = len(luts)
        else:
            status[brand] = 0
            
    return {"status": "ok", "counts": status, "path": base_dir}

@app.post("/api/luts/restore_factory_presets")
def restore_factory_presets():
    init_lut_directories()
    return get_lut_status()

@app.get("/api/luts/official_portals")
def get_official_lut_portals():
    return {
        "portals": [
            {
                "brand": "Sony",
                "title": "Sony Pro Official S-Log3 LUTs",
                "url": "https://pro.sony/en_GB/products/luts",
                "desc": "Official LC-709, LC-709TypeA, and Cine+709 3D LUTs for FX3, FX6, FX9, VENICE."
            },
            {
                "brand": "ARRI",
                "title": "ARRI Official Look Library & LUT Generator",
                "url": "https://www.arri.com/en/learn-help/learn-help-camera-system/tools/lut-generator",
                "desc": "Official ARRI LogC3 and LogC4 transforms for ALEXA 35, ALEXA Mini, and AMIRA."
            },
            {
                "brand": "RED",
                "title": "RED Digital Cinema LUT Downloads",
                "url": "https://www.red.com/download/red-lut-kit",
                "desc": "Official RED IPP2 SDR/HDR Core 3D LUT packages."
            },
            {
                "brand": "Blackmagic Design",
                "title": "Blackmagic Design Support & LUTs",
                "url": "https://www.blackmagicdesign.com/support",
                "desc": "Official Generation 5 Film to Video and Extended Video LUT packages."
            },
            {
                "brand": "Panasonic",
                "title": "Panasonic LUMIX V-Log LUT Library",
                "url": "https://pro-av.panasonic.net/en/products/varicam_lut/",
                "desc": "Official VariCam & LUMIX V-Log to V-709 3D LUTs."
            },
            {
                "brand": "Canon",
                "title": "Canon Cinema EOS LUT Library",
                "url": "https://www.usa.canon.com/support/p/cinema-eos-c300-mark-iii",
                "desc": "Official Canon C-Log2 and C-Log3 3D LUT transforms."
            }
        ]
    }

@app.post("/api/luts/open_folder")
def open_lut_folder():
    base_dir = get_lut_library_dir()
    if not os.path.exists(base_dir):
        init_lut_directories()
        
    import subprocess
    try:
        if sys.platform == "darwin":
            subprocess.run(["open", base_dir])
        elif sys.platform == "win32":
            os.startfile(base_dir)
        else:
            subprocess.run(["xdg-open", base_dir])
        return {"success": True}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

def get_licenses_path():
    candidates = [
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "LICENSES.txt"),
        os.path.join(getattr(sys, "_MEIPASS", ""), "LICENSES.txt"),
        os.path.join(os.path.dirname(sys.executable), "LICENSES.txt"),
        os.path.join(os.path.dirname(sys.executable), "..", "Resources", "LICENSES.txt"),
        "LICENSES.txt"
    ]
    for c in candidates:
        if c and os.path.exists(c):
            return os.path.abspath(c)
    return None

class OpenUrlRequest(BaseModel):
    url: str

@app.post("/api/system/open_url")
def open_system_url(req: OpenUrlRequest):
    import subprocess
    import webbrowser
    url = req.url.strip()
    if not (url.startswith("http://") or url.startswith("https://") or url.startswith("mailto:")):
        raise HTTPException(status_code=400, detail="Invalid URL protocol")
    try:
        if sys.platform == "darwin":
            subprocess.run(["open", url])
        elif sys.platform == "win32":
            os.startfile(url)
        else:
            webbrowser.open(url)
        return {"success": True}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/system/licenses_text")
def get_licenses_text():
    lic_path = get_licenses_path()
    if lic_path and os.path.exists(lic_path):
        try:
            with open(lic_path, "r", encoding="utf-8", errors="ignore") as f:
                return {"success": True, "text": f.read(), "path": lic_path}
        except Exception as e:
            return {"success": False, "error": str(e), "text": ""}
    return {"success": False, "error": "LICENSES.txt not found", "text": "LICENSES.txt not found."}

@app.post("/api/system/open_licenses_file")
def open_licenses_file():
    import subprocess
    lic_path = get_licenses_path()
    if not lic_path or not os.path.exists(lic_path):
        raise HTTPException(status_code=404, detail="LICENSES.txt not found on system")
    try:
        if sys.platform == "darwin":
            subprocess.run(["open", lic_path])
        elif sys.platform == "win32":
            os.startfile(lic_path)
        else:
            subprocess.run(["xdg-open", lic_path])
        return {"success": True, "path": lic_path}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/settings/pick_lut_dir")
def pick_lut_dir():
    from cli.utils import native_choose_folder
    chosen = native_choose_folder(prompt="Select LUT Directory")
    if chosen:
        try:
            config = get_config()
            config["lut_dir"] = chosen
            save_config(config)
        except Exception:
            pass
        return {"path": chosen}
    return {"path": None}

@app.post("/api/settings/pick_lut_file")
def pick_lut_file():
    from cli.utils import native_choose_file
    chosen = native_choose_file(
        prompt="Select 3D LUT File",
        allowed_extensions=["cube", "dat", "3dl"]
    )
    if chosen:
        return {"path": chosen}
    return {"path": None}


def stream_prores_on_the_fly(path: str):
    import subprocess
    from fastapi.responses import StreamingResponse
    from cli.transcoder import get_ffmpeg_path
    
    def stream_generator():
        cmd = [
            get_ffmpeg_path(), "-i", path,
            "-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8", "-crf", "35", "-b:v", "0",
            "-vf", "scale=-2:540",
            "-c:a", "libvorbis",
            "-f", "webm",
            "pipe:1"
        ]
        process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            while True:
                data = process.stdout.read(8192)
                if not data:
                    break
                yield data
        finally:
            process.stdout.close()
            try:
                process.kill()
                process.wait()
            except:
                pass
                
    return StreamingResponse(stream_generator(), media_type="video/webm")

_browser_compatibility_cache = {}

def is_video_browser_compatible(fpath: str) -> bool:
    """Checks whether a video container/codec can be decoded natively by WebKit/AVFoundation/Browsers."""
    if not os.path.exists(fpath):
        return True
    ext = os.path.splitext(fpath)[1].lower()
    if ext not in ('.mov', '.mp4', '.m4v', '.webm', '.mxf', '.mkv', '.avi', '.ts'):
        return False
    if ext in ('.mxf', '.mkv', '.avi', '.ts'):
        return False

    mtime = os.path.getmtime(fpath)
    cache_key = (fpath, mtime)
    if cache_key in _browser_compatibility_cache:
        return _browser_compatibility_cache[cache_key]

    try:
        from cli.ingest import get_ffprobe_path
        ffprobe = get_ffprobe_path()
        r = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name", "-of", "default=noprint_wrappers=1:nokey=1", fpath],
            capture_output=True, text=True, timeout=3
        )
        codec = r.stdout.strip().lower()
        if not codec:
            _browser_compatibility_cache[cache_key] = False
            return False

        # Formats that browsers cannot decode
        if any(unsupported in codec for unsupported in ('dnxhd', 'dnxhr', 'rawvideo', 'v210', 'cfhd')):
            _browser_compatibility_cache[cache_key] = False
            return False

        # HEVC / H.265 and ProRes are not supported by Chromium / WebKit on Linux or Windows HTML5 video
        if not sys.platform.startswith("darwin"):
            if 'hevc' in codec or 'h265' in codec or 'prores' in codec:
                _browser_compatibility_cache[cache_key] = False
                return False
        else:
            if 'prores' not in codec and 'h264' not in codec and 'hevc' not in codec and 'avc' not in codec:
                _browser_compatibility_cache[cache_key] = False
                return False

        # Standard H.264 / AVC or VP8/VP9/AV1
        if any(c in codec for c in ('h264', 'avc', 'vp8', 'vp9', 'av01', 'av1')):
            _browser_compatibility_cache[cache_key] = True
            return True

        res = (ext in ('.mp4', '.m4v') and sys.platform.startswith("darwin"))
        _browser_compatibility_cache[cache_key] = res
        return res
    except Exception as e:
        logger.warning(f"[is_video_browser_compatible] ffprobe check fallback for {fpath}: {e}")
        if not sys.platform.startswith("darwin") and ext in ('.mov', '.mxf', '.mp4', '.m4v'):
            _browser_compatibility_cache[cache_key] = False
            return False
        _browser_compatibility_cache[cache_key] = True
        return True


_web_video_cache_lock = threading.Lock()


def _resolve_web_cache_dir() -> str:
    """Persistent web-compatible cache directory (survives across app launches).

    On Flatpak this resolves to ~/.var/app/com.loaderflow.studio/cache/loaderflow/web_proxy_cache
    (writable + persistent), unlike the sandbox /tmp which is wiped on every launch — which
    previously forced a full re-transcode of every ProRes proxy at each app start.
    """
    cache_home = os.environ.get("XDG_CACHE_HOME")
    if not cache_home:
        cache_home = os.path.join(os.path.expanduser("~"), ".cache")
    cache_dir = os.path.join(cache_home, "loaderflow", "web_proxy_cache")
    try:
        os.makedirs(cache_dir, exist_ok=True)
    except Exception:
        pass
    return cache_dir


def build_web_compatible_cmd(fpath: str, out_path: str, extra_flags: Optional[list] = None) -> list:
    from cli.transcoder import get_ffmpeg_path
    cmd = [
        get_ffmpeg_path(), "-y", "-i", fpath,
        # Downscale to ~1280 before encode: 2-4x faster + much smaller cache than full-res.
        "-vf", "scale='min(1280,iw)':-2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "25",
        # Short GOP (24) + no B-frames + fastdecode tune: reverse-shuttle friendly seeks
        "-g", "24", "-bf", "0", "-tune", "fastdecode",
        "-c:a", "aac", "-b:a", "128k",
        "-dn", "-sn",
    ]
    if extra_flags:
        cmd.extend(extra_flags)
    cmd.append(out_path)
    return cmd


def web_compat_cache_key(fpath: str) -> str:
    import hashlib
    mtime = os.path.getmtime(fpath) if os.path.exists(fpath) else 0
    # faststart (non-fragmented) outputs only — WebKit's media loader does not play the
    # earlier empty_moov / fragmented outputs, which caused the player to fall back to raw.
    return hashlib.md5(f"webcompat_fast_v1|{fpath}_{mtime}".encode("utf-8")).hexdigest()


def web_compat_cache_path(fpath: str):
    """Returns the cached H.264 MP4 path for fpath if it exists and is valid, else None."""
    out_mp4 = os.path.join(_resolve_web_cache_dir(), f"{web_compat_cache_key(fpath)}.mp4")
    if os.path.exists(out_mp4) and os.path.getsize(out_mp4) > 1024:
        return out_mp4
    return None


def get_cached_web_compatible_video(fpath: str) -> str:
    """Fast-transcodes unplayable video (ProRes, DNxHD, HEVC on non-macOS, MXF, etc.) to a web-compatible H.264 MP4.

    Output is a non-fragmented MP4 with the moov box moved to the front (+faststart) so the
    WebKit media loader can play it on first byte. The full transcode runs first (a few seconds
    with the fast 720p profile), then the file is served from the persistent cache — instant on
    every subsequent request, including across app launches.
    """
    cached = web_compat_cache_path(fpath)
    if cached:
        return cached

    from cli.transcoder import get_ffmpeg_path
    cache_dir = _resolve_web_cache_dir()
    base_h = f"{web_compat_cache_key(fpath)}.batch"
    tmp_mp4 = os.path.join(cache_dir, f"{base_h}.tmp.mp4")
    out_mp4 = os.path.join(cache_dir, f"{web_compat_cache_key(fpath)}.mp4")

    with _web_video_cache_lock:
        cached = web_compat_cache_path(fpath)
        if cached:
            return cached
        cmd = build_web_compatible_cmd(fpath, tmp_mp4, ["-movflags", "+faststart"])
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            if os.path.exists(tmp_mp4) and os.path.getsize(tmp_mp4) > 1024:
                os.replace(tmp_mp4, out_mp4)
                return out_mp4
        except Exception as e:
            logger.warning(f"[WebVideoCache] Fast-transcode fallback for {fpath}: {e}")
        finally:
            if os.path.exists(tmp_mp4):
                try: os.remove(tmp_mp4)
                except: pass
        return out_mp4 if os.path.exists(out_mp4) else fpath


@app.api_route("/api/file/web_video", methods=["GET", "HEAD"])
def get_web_video(path: str, dest_dir: Optional[str] = None):
    """Serve a 100% browser-playable MP4 for any video file.

    Browser-playable sources are served directly; everything else (ProRes, HEVC, DNxHD,
    MXF, ...) is fast-transcoded to a cached faststart H.264 MP4 and served with range
    support. WebKitGTK cannot play fragmented/empty_moov MP4s, so the main player never
    falls back to the raw master when a proxy exists.
    """
    from fastapi.responses import FileResponse
    from api.config_manager import resolve_project_file_path
    target_path = resolve_project_file_path(path, dest_dir) or path
    if not os.path.exists(target_path):
        raise HTTPException(status_code=404, detail="File not found")

    if is_video_browser_compatible(target_path):
        ext = os.path.splitext(target_path)[1].lower()
        media_type = 'video/mp4' if ext in ('.mp4', '.m4v') else 'video/quicktime'
        return FileResponse(target_path, media_type=media_type, headers={"Accept-Ranges": "bytes"})

    cached_mp4 = get_cached_web_compatible_video(target_path)
    if cached_mp4 and cached_mp4 != target_path and os.path.exists(cached_mp4) and os.path.getsize(cached_mp4) > 1024:
        return FileResponse(cached_mp4, media_type="video/mp4", headers={"Accept-Ranges": "bytes"})

    logger.warning(f"[WebVideoCache] could not produce web-compatible proxy for {target_path}")
    raise HTTPException(status_code=415, detail="Unable to produce web-compatible proxy for this file")


@app.api_route("/api/video/resolve_playable", methods=["GET", "HEAD"])
def resolve_playable_video(path: str, dest_dir: Optional[str] = None):
    """Returns whether a file is browser compatible, and if not, provides the local transcoded MP4 path and web streaming URL."""
    import urllib.parse
    from api.config_manager import resolve_project_file_path
    target_path = resolve_project_file_path(path, dest_dir) or path
    if not os.path.exists(target_path):
        raise HTTPException(status_code=404, detail="File not found")

    dest_param = f"&dest_dir={urllib.parse.quote(dest_dir)}" if dest_dir else ""
    if is_video_browser_compatible(target_path):
        return {
            "compatible": True,
            "local_path": target_path,
            "web_url": f"http://127.0.0.1:8000/api/file?path={urllib.parse.quote(target_path)}{dest_param}"
        }

    cached_mp4 = get_cached_web_compatible_video(target_path)
    is_valid_mp4 = bool(cached_mp4 and cached_mp4.lower().endswith(".mp4") and os.path.exists(cached_mp4))
    return {
        "compatible": False,
        "local_path": cached_mp4 if is_valid_mp4 else None,
        "web_url": f"http://127.0.0.1:8000/api/file/web_video?path={urllib.parse.quote(target_path)}{dest_param}"
    }


@app.api_route("/api/file", methods=["GET", "HEAD"])
def get_file(path: str, dest_dir: Optional[str] = None):
    from fastapi.responses import FileResponse
    from cli.exporters import resolve_still
    from api.config_manager import resolve_project_file_path

    def make_file_response(fpath: str):
        ext = os.path.splitext(fpath)[1].lower()
        media_type = None
        if ext in ('.mov', '.qt'):
            media_type = 'video/quicktime'
        elif ext == '.mp4':
            media_type = 'video/mp4'
        elif ext == '.m4v':
            media_type = 'video/x-m4v'
        elif ext == '.webm':
            media_type = 'video/webm'
        elif ext in ('.jpg', '.jpeg'):
            media_type = 'image/jpeg'
        elif ext == '.png':
            media_type = 'image/png'
        elif ext == '.webp':
            media_type = 'image/webp'

        return FileResponse(
            fpath,
            media_type=media_type,
            headers={
                "Accept-Ranges": "bytes",
                "Cache-Control": "public, max-age=3600"
            }
        )
    
    # 1. Resolve path using universal volume-agnostic / cross-drive resolver
    target_path = resolve_project_file_path(path, dest_dir)
    if target_path and os.path.exists(target_path):
        ext = os.path.splitext(target_path)[1].lower()
        if ext in ('.mov', '.mxf', '.mkv', '.avi', '.ts'):
            if not is_video_browser_compatible(target_path):
                try:
                    cached_mp4 = get_cached_web_compatible_video(target_path)
                    return make_file_response(cached_mp4)
                except Exception as e:
                    logger.warning(f"[API] Web proxy transcode fallback failed for {target_path}: {e}")
                    if not sys.platform.startswith("darwin"):
                        return stream_prores_on_the_fly(target_path)
        return make_file_response(target_path)

    # 3. Automatic fallback for still images (relative or migrated)
    if path.lower().endswith(('.jpg', '.jpeg', '.png', '.webp')):
        path_fwd = path.replace("\\", "/")
        project_dir = dest_dir
        if not project_dir:
            if "/stills/" in path_fwd:
                project_dir = path_fwd.split("/stills/")[0]
            elif "/ingested_raw/" in path_fwd:
                project_dir = path_fwd.split("/ingested_raw/")[0]
            elif "/proxies/" in path_fwd:
                project_dir = path_fwd.split("/proxies/")[0]
            
        resolved = resolve_still(path, project_dir=project_dir)
        if resolved and os.path.exists(resolved):
            return make_file_response(resolved)

    # 4. Cross-platform / volume-agnostic fallback for 3D LUT (.cube) files
    if path.lower().endswith('.cube') or 'loaderflow_luts' in path.lower():
        clean_fwd = path.replace('\\', '/')
        rel_sub = None
        for m in ['LoaderFlow_LUTs/', 'loaderflow_luts/']:
            if m.lower() in clean_fwd.lower():
                idx = clean_fwd.lower().index(m.lower())
                rel_sub = clean_fwd[idx + len(m):]
                break
        search_dirs = [
            os.path.expanduser('~/Videos/LoaderFlow_LUTs'),
            os.path.expanduser('~/Movies/LoaderFlow_LUTs'),
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'presets', 'LoaderFlow_LUTs'),
        ]
        if dest_dir:
            search_dirs.insert(0, os.path.join(dest_dir, 'LoaderFlow_LUTs'))
        for base in search_dirs:
            if rel_sub:
                cand = os.path.join(base, rel_sub.replace('/', os.sep))
                if os.path.exists(cand):
                    return FileResponse(cand)
            base_cand = os.path.join(base, os.path.basename(path))
            if os.path.exists(base_cand):
                return FileResponse(base_cand)

    raise HTTPException(status_code=404, detail="File not found")

@app.post("/api/workspace/optimize-stills")
def optimize_stills(req: OptimizeStillsRequest):
    if not req.dest_dir or not os.path.exists(req.dest_dir):
        raise HTTPException(status_code=400, detail="Invalid destination directory")
    
    import json
    from PIL import Image

    def convert_image(png_path):
        jpg_path = png_path[:-4] + '.jpg'
        try:
            img = Image.open(png_path)
            img = img.convert('RGB')
            img.save(jpg_path, 'JPEG', quality=90)
            os.remove(png_path)
            return True
        except Exception as e:
            print(f"Failed to convert {png_path}: {e}")
            return False

    def update_json(json_path):
        try:
            with open(json_path, 'r') as f:
                content = f.read()
            
            new_content = content.replace('_Still.png', '_Still.jpg')
            new_content = new_content.replace('_RawThumb.png', '_RawThumb.jpg')
            new_content = new_content.replace('_temp.png', '_temp.jpg')
            new_content = new_content.replace('_Still_LUT1.png', '_Still_LUT1.jpg')
            new_content = new_content.replace('_Still_LUT2.png', '_Still_LUT2.jpg')
            new_content = new_content.replace('_Still_Log.png', '_Still_Log.jpg')
            
            if new_content != content:
                with open(json_path, 'w') as f:
                    f.write(new_content)
        except Exception as e:
            print(f"Failed to update {json_path}: {e}")

    converted_count = 0
    for root, dirs, files in os.walk(req.dest_dir):
        dirs[:] = [d for d in dirs if d != "speedflow"]
        for f in files:
            if f.endswith('.png') and ('_Still' in f or '_RawThumb' in f or '_temp' in f):
                png_path = os.path.join(root, f)
                if convert_image(png_path):
                    converted_count += 1
                    
    for root, dirs, files in os.walk(req.dest_dir):
        dirs[:] = [d for d in dirs if d != "speedflow"]
        for f in files:
            if f.endswith('.json'):
                json_path = os.path.join(root, f)
                update_json(json_path)
                
    return {"status": "ok", "converted": converted_count}

@app.get("/api/workspace/{b64_dest_dir}/{rest_of_path:path}")
def serve_workspace_file(b64_dest_dir: str, rest_of_path: str):
    import base64
    from fastapi.responses import FileResponse
    try:
        # Add padding back if it was stripped
        pad = len(b64_dest_dir) % 4
        if pad:
            b64_dest_dir += "=" * (4 - pad)
        dest_dir = base64.urlsafe_b64decode(b64_dest_dir).decode("utf-8")
        file_path = os.path.join(dest_dir, rest_of_path)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid workspace path: {str(e)}")
        
    # Removed _web.mp4 fallback logic per user request
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="File not found")
        
    if not sys.platform.startswith("darwin") and file_path.lower().endswith(('.mov', '.mxf')):
        return stream_prores_on_the_fly(file_path)
        
    return FileResponse(file_path)

def format_byte_size(bytes_size: int) -> str:
    if bytes_size < 1024:
        return f"{bytes_size} B"
    elif bytes_size < 1024 * 1024:
        return f"{bytes_size / 1024:.1f} KB"
    elif bytes_size < 1024 * 1024 * 1024:
        return f"{bytes_size / (1024 * 1024):.1f} MB"
    else:
        return f"{bytes_size / (1024 * 1024 * 1024):.2f} GB"

def get_registered_project_info(dest_dir: str):
    registered_cards = set()
    registered_clip_paths = set()
    registered_clip_keys = set()
    registered_basenames = set()
    
    # 1. Video metadata.json
    meta_file = os.path.join(dest_dir, "metadata.json")
    if os.path.exists(meta_file):
        try:
            with open(meta_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                for clip in data.get("clips", []):
                    card = str(clip.get("card", "")).strip()
                    name = str(clip.get("name", "")).strip()
                    base = os.path.splitext(name)[0]
                    if card:
                        registered_cards.add(card)
                        registered_cards.add(card.lower())
                    if card and name:
                        registered_clip_keys.add((card.lower(), name.lower()))
                    if base:
                        registered_basenames.add(base.lower())
                    
                    for p_key in ("ingested_path", "proxy_path", "proxy_path_symlink", "still_path", "ingest_still_path", "preview_still_path"):
                        p_val = clip.get(p_key)
                        if p_val:
                            registered_clip_paths.add(os.path.normpath(os.path.abspath(p_val)).lower())
                    
                    # Register Gallery stills (dict): still_paths & preview_still_paths
                    # Tanpa ini, LUT1/Log/LUT2 stills bisa false-positive orphan di Project Explorer
                    for dict_key in ("still_paths", "preview_still_paths"):
                        d = clip.get(dict_key)
                        if d and isinstance(d, dict):
                            for p_val in d.values():
                                if p_val:
                                    registered_clip_paths.add(os.path.normpath(os.path.abspath(p_val)).lower())
                    
                    # Register prefixed card alias (e.g. "BM_ARRI01") derived from
                    # actual file paths — prevents prefixed card folders from being
                    # false-positive orphans in Project Explorer
                    for _p_key in ("proxy_path", "ingested_path"):
                        _p = clip.get(_p_key)
                        if _p and card:
                            # Walk up path to find the folder directly under proxies/stills/ingested_raw
                            _parts = os.path.normpath(_p).replace("\\", "/").split("/")
                            for _anchor in ("proxies", "stills", "ingested_raw", "ingested_audio"):
                                if _anchor in _parts:
                                    _idx = _parts.index(_anchor)
                                    if _idx + 1 < len(_parts):
                                        _card_dir = _parts[_idx + 1]
                                        if _card_dir not in ("_inbox", "_quarantine", "_orphans"):
                                            registered_cards.add(_card_dir)
                                            registered_cards.add(_card_dir.lower())
                                    break
        except Exception:
            pass

    # 2. Audio audio_metadata.json
    audio_meta_file = os.path.join(dest_dir, "audio_metadata.json")
    if os.path.exists(audio_meta_file):
        try:
            with open(audio_meta_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                for clip in data.get("clips", []):
                    card = str(clip.get("card", "")).strip()
                    name = str(clip.get("name", "")).strip()
                    if card:
                        registered_cards.add(card)
                        registered_cards.add(card.lower())
                    if card and name:
                        registered_clip_keys.add((card.lower(), name.lower()))
                    ingested_path = clip.get("ingested_path")
                    if ingested_path:
                        registered_clip_paths.add(os.path.normpath(os.path.abspath(ingested_path)).lower())
        except Exception:
            pass

    return registered_cards, registered_clip_paths, registered_clip_keys, registered_basenames

def build_dir_tree(current_path: str, max_depth: int = 5, current_depth: int = 0, registered_cards: set = None, registered_clip_paths: set = None, registered_clip_keys: set = None, registered_basenames: set = None, parent_name: str = "", is_in_quarantine: bool = False, root_path: str = "") -> Optional[dict]:
    try:
        stat = os.stat(current_path)
    except Exception:
        return None
        
    name = os.path.basename(current_path) or current_path
    norm_path = os.path.normpath(os.path.abspath(current_path))
    actual_root = root_path or current_path
    
    is_current_quarantine_root = name in ["_quarantine", "_orphans", "_inbox"]
    is_current_quarantine = is_in_quarantine or is_current_quarantine_root
    
    if os.path.isfile(current_path):
        ext = os.path.splitext(name)[1].lower()
        is_orphan_file = False
        if not is_current_quarantine:
            rel_proj = os.path.relpath(current_path, actual_root).replace("\\", "/")
            top_dir = rel_proj.split("/")[0] if "/" in rel_proj else ""
            
            # System root files and standard report/project files are NEVER orphan
            if not top_dir and (name.endswith(('.mhl', '.json', '.bak', '.drp', '.xml', '.fcpxml', '.csv', '.html', '.pdf')) or name.startswith('.')):
                is_orphan_file = False
            elif top_dir in ["reports", "davinci_project"]:
                is_orphan_file = False
            elif ext in ['.mp4', '.mov', '.braw', '.mxf', '.r3d', '.ari', '.arx', '.crm', '.wav', '.jpg', '.jpeg', '.png']:
                norm_lower = norm_path.lower()
                key = (parent_name.lower(), name.lower())
                name_base = os.path.splitext(name)[0].lower()
                
                if registered_clip_paths and norm_lower in registered_clip_paths:
                    is_orphan_file = False
                elif registered_clip_keys and key in registered_clip_keys:
                    is_orphan_file = False
                elif registered_basenames and any(base in name_base for base in registered_basenames):
                    is_orphan_file = False
                else:
                    is_orphan_file = True

        return {
            "name": name,
            "path": current_path,
            "type": "file",
            "size_bytes": stat.st_size,
            "size": format_byte_size(stat.st_size),
            "ext": ext,
            "is_orphan": is_orphan_file,
            "is_quarantine": is_current_quarantine,
            "is_quarantine_root": False,
            "modified": int(stat.st_mtime)
        }
        
    children = []
    total_dir_size = 0
    total_files = 0
    
    if current_depth < max_depth:
        try:
            with os.scandir(current_path) as entries:
                # Sort: directories first, then alphabetical
                sorted_entries = sorted(entries, key=lambda e: (not e.is_dir(), e.name.lower()))
                for entry in sorted_entries:
                    # Skip hidden system metadata
                    if entry.name.startswith(".") or entry.name in ["Thumbs.db", "$RECYCLE.BIN", "System Volume Information"]:
                        continue
                    child_node = build_dir_tree(entry.path, max_depth, current_depth + 1, registered_cards, registered_clip_paths, registered_clip_keys, registered_basenames, parent_name=name, is_in_quarantine=is_current_quarantine, root_path=actual_root)
                    if child_node:
                        children.append(child_node)
                        total_dir_size += child_node.get("size_bytes", 0)
                        if child_node.get("type") == "file":
                            total_files += 1
                        else:
                            total_files += child_node.get("file_count", 0)
        except (PermissionError, FileNotFoundError):
            pass

    is_orphan_dir = False
    if not is_current_quarantine and parent_name in ["ingested_raw", "ingested_audio"] and registered_cards is not None:
        if name not in registered_cards and name.lower() not in registered_cards:
            is_orphan_dir = True

    return {
        "name": name,
        "path": current_path,
        "type": "directory",
        "size_bytes": total_dir_size,
        "size": format_byte_size(total_dir_size),
        "file_count": total_files,
        "is_orphan": is_orphan_dir,
        "is_quarantine": is_current_quarantine,
        "is_quarantine_root": is_current_quarantine_root,
        "children": children
    }

@app.get("/api/project/tree")
def get_project_tree(dest_dir: str, max_depth: int = 5):
    if not dest_dir or not os.path.exists(dest_dir):
        raise HTTPException(status_code=404, detail="Project destination directory not found")
    cleanup_empty_quarantine(dest_dir)
    registered_cards, registered_clip_paths, registered_clip_keys, registered_basenames = get_registered_project_info(dest_dir)
    tree = build_dir_tree(dest_dir, max_depth=max_depth, registered_cards=registered_cards, registered_clip_paths=registered_clip_paths, registered_clip_keys=registered_clip_keys, registered_basenames=registered_basenames, root_path=dest_dir)
    return {"status": "ok", "tree": tree}

@app.get("/api/project/storage_telemetry")
def get_project_storage_telemetry(dest_dir: str):
    """Calculate project folder storage usage and drive volume capacity."""
    if not dest_dir or not os.path.exists(dest_dir):
        raise HTTPException(status_code=404, detail="Project directory not found")
    
    total_project_bytes = 0
    raw_master_bytes = 0
    proxy_bytes = 0
    audio_bytes = 0
    stills_bytes = 0

    try:
        for root, dirs, files in os.walk(dest_dir):
            rel_root = os.path.relpath(root, dest_dir)
            for f in files:
                if f.startswith("."):
                    continue
                fp = os.path.join(root, f)
                try:
                    sz = os.path.getsize(fp)
                    total_project_bytes += sz
                    if "ingested_raw" in rel_root:
                        raw_master_bytes += sz
                    elif "proxies" in rel_root:
                        proxy_bytes += sz
                    elif "ingested_audio" in rel_root:
                        audio_bytes += sz
                    elif "stills" in rel_root:
                        stills_bytes += sz
                except (OSError, IOError):
                    pass
    except Exception as e:
        logger.warning(f"Error calculating project storage size: {e}")

    disk_total = 0
    disk_used = 0
    disk_free = 0
    try:
        usage = shutil.disk_usage(dest_dir)
        disk_total = usage.total
        disk_used = usage.used
        disk_free = usage.free
    except Exception as e:
        logger.warning(f"Error getting disk usage for {dest_dir}: {e}")

    return {
        "ok": True,
        "project_total_bytes": total_project_bytes,
        "project_total_formatted": format_byte_size(total_project_bytes),
        "raw_master_bytes": raw_master_bytes,
        "raw_master_formatted": format_byte_size(raw_master_bytes),
        "proxy_bytes": proxy_bytes,
        "proxy_formatted": format_byte_size(proxy_bytes),
        "audio_bytes": audio_bytes,
        "audio_formatted": format_byte_size(audio_bytes),
        "stills_bytes": stills_bytes,
        "stills_formatted": format_byte_size(stills_bytes),
        "disk_total_bytes": disk_total,
        "disk_total_formatted": format_byte_size(disk_total),
        "disk_free_bytes": disk_free,
        "disk_free_formatted": format_byte_size(disk_free),
        "disk_used_bytes": disk_used,
        "disk_used_formatted": format_byte_size(disk_used),
        "disk_free_percent": round((disk_free / disk_total * 100), 1) if disk_total > 0 else 0
    }

# ─── Multi-SSD Project Consolidate & Merge ───
from api.project_merger import inspect_project_for_merge, execute_project_merge

class ProjectMergeInspectRequest(BaseModel):
    target_dest_dir: str
    source_project_dir: str

class ProjectMergeExecuteRequest(BaseModel):
    target_dest_dir: str
    source_project_dir: str
    include_raw: Optional[bool] = True
    include_proxies: Optional[bool] = True
    include_stills: Optional[bool] = True
    include_audio: Optional[bool] = True
    copy_mode: Optional[str] = "copy" # "copy" | "move"

@app.post("/api/project/merge/inspect")
def api_inspect_project_merge(req: ProjectMergeInspectRequest):
    """Inspect another project folder (e.g. on second SSD) to preview what cards/clips will be consolidated."""
    res = inspect_project_for_merge(req.target_dest_dir, req.source_project_dir)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", "Project inspection failed"))
    return res

@app.post("/api/project/merge/execute")
def api_execute_project_merge(req: ProjectMergeExecuteRequest):
    """Execute 1-click consolidation of cards, proxies, stills, audio, and metadata into active project."""
    res = execute_project_merge(
        target_dir=req.target_dest_dir,
        source_dir=req.source_project_dir,
        include_raw=req.include_raw if req.include_raw is not None else True,
        include_proxies=req.include_proxies if req.include_proxies is not None else True,
        include_stills=req.include_stills if req.include_stills is not None else True,
        include_audio=req.include_audio if req.include_audio is not None else True,
        copy_mode=req.copy_mode or "copy"
    )
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", "Project consolidation failed"))
    return res

class RevealPathRequest(BaseModel):
    path: str

@app.post("/api/system/reveal_in_finder")
def reveal_in_finder(req: RevealPathRequest):
    if not req.path or not os.path.exists(req.path):
        raise HTTPException(status_code=404, detail="Path not found")
    try:
        if sys.platform == "darwin":
            subprocess.run(["open", "-R", req.path], check=True)
        elif sys.platform == "win32":
            subprocess.run(["explorer", f"/select,{os.path.normpath(req.path)}"], check=True)
        else:
            subprocess.run(["xdg-open", os.path.dirname(req.path)], check=True)
        return {"status": "ok"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

class FolderManageRequest(BaseModel):
    dest_dir: str
    folder_path: str
    target_card_name: Optional[str] = None
    camera: Optional[str] = None
    episode: Optional[str] = None
    permanent: Optional[bool] = False

def find_triad_assets(dest_dir: str, target_path: str) -> dict:
    """
    Finds all associated files/folders across the triad (ingested_raw, proxies, stills, ingested_audio)
    for a given file or folder path.
    """
    dest_dir = os.path.normpath(os.path.abspath(dest_dir))
    target_path = os.path.normpath(os.path.abspath(target_path))
    
    is_dir = os.path.isdir(target_path)
    quarantine_dir = os.path.join(dest_dir, "_quarantine")
    
    # Identify anchor and card name
    rel_p = ""
    try:
        rel_p = os.path.relpath(target_path, dest_dir).replace("\\", "/")
    except Exception:
        pass
        
    parts = rel_p.split("/") if rel_p else []
    anchor = parts[0] if parts else ""
    
    all_paths = []
    card_name = ""
    clean_stem = ""
    
    if is_dir:
        card_name = os.path.basename(target_path)
        if anchor == "_quarantine":
            if len(parts) >= 3 and parts[1] in ["ingested_raw", "proxies", "stills", "ingested_audio"]:
                card_name = parts[2]
            elif len(parts) >= 2:
                card_name = parts[1]
        elif anchor in ["ingested_raw", "proxies", "stills", "ingested_audio"]:
            if len(parts) >= 2:
                card_name = parts[1]
            
        all_paths.append(target_path)
        # Search sibling card directories in canonical project folders
        for tree in ["ingested_raw", "proxies", "stills", "ingested_audio"]:
            if card_name:
                p = os.path.join(dest_dir, tree, card_name)
                if os.path.exists(p) and p not in all_paths:
                    all_paths.append(p)
                
        # Also check inside _quarantine
        if os.path.exists(quarantine_dir) and card_name:
            for root, dirs, _ in os.walk(quarantine_dir):
                for d in dirs:
                    if d.lower() == card_name.lower():
                        dp = os.path.join(root, d)
                        if dp not in all_paths:
                            all_paths.append(dp)
                            
        return {
            "is_dir": True,
            "card_name": card_name,
            "clean_stem": None,
            "all_paths": all_paths
        }
    else:
        # File node
        file_name = os.path.basename(target_path)
        raw_stem = os.path.splitext(file_name)[0]
        
        # Determine card_name from parent hierarchy
        parent_dir = os.path.dirname(target_path)
        parent_name = os.path.basename(parent_dir)
        # If file is directly in project root, parent_name == project folder name - don't use as card
        is_root_level = (os.path.normpath(parent_dir) == dest_dir)
        if is_root_level:
            card_name = ""
        elif anchor == "_quarantine":
            if len(parts) >= 4 and parts[1] in ["ingested_raw", "proxies", "stills", "ingested_audio"]:
                card_name = parts[2]
            elif len(parts) >= 3:
                card_name = parts[1]
            else:
                card_name = ""
        elif anchor in ["ingested_raw", "proxies", "stills", "ingested_audio"]:
            if len(parts) >= 3:
                card_name = parts[1]
            elif len(parts) == 2:
                card_name = parts[1]
            else:
                card_name = ""
        else:
            card_name = parent_name
            
        # Extract clean clip stem by removing common suffixes
        clean_stem = raw_stem
        for suffix in ["_Proxy_Thumb", "_Proxy", "_Still_LUT1", "_Still_LUT2", "_Still_Log", "_Still", "_LUT1", "_LUT2", "_Log", "_RawThumb", "_Preview", "_Thumb"]:
            if clean_stem.endswith(suffix):
                clean_stem = clean_stem[:-len(suffix)]
                break
                
        all_paths.append(target_path)
        
        # Build search dirs — always include canonical subdirs
        search_dirs = []
        if card_name:
            search_dirs += [
                os.path.join(dest_dir, "ingested_raw", card_name),
                os.path.join(dest_dir, "proxies", card_name),
                os.path.join(dest_dir, "stills", card_name),
                os.path.join(dest_dir, "ingested_audio", card_name),
            ]
        search_dirs += [
            os.path.join(dest_dir, "ingested_raw"),
            os.path.join(dest_dir, "proxies"),
            os.path.join(dest_dir, "stills"),
            os.path.join(dest_dir, "ingested_audio"),
            quarantine_dir
        ]
        
        # Also scan project root itself for sibling files (root-level orphans)
        if is_root_level:
            search_dirs.insert(0, dest_dir)
        
        MEDIA_EXTS = {'.mp4', '.mov', '.braw', '.mxf', '.r3d', '.ari', '.arx', '.crm',
                      '.wav', '.mp3', '.aac', '.jpg', '.jpeg', '.png'}
        SKIP_NAMES = {"metadata.json", "metadata.json.bak", "audio_metadata.json",
                      "Thumbs.db", ".DS_Store"}
        
        for sdir in search_dirs:
            if os.path.exists(sdir):
                # For project root, only look at direct children (non-recursive) to avoid scanning entire project
                if os.path.normpath(sdir) == dest_dir:
                    try:
                        with os.scandir(sdir) as it:
                            for entry in it:
                                if entry.is_file() and not entry.name.startswith(".") and entry.name not in SKIP_NAMES:
                                    if os.path.splitext(entry.name)[1].lower() in MEDIA_EXTS:
                                        f_stem = os.path.splitext(entry.name)[0]
                                        if clean_stem.lower() in f_stem.lower() or f_stem.lower().startswith(clean_stem.lower()):
                                            fp = os.path.normpath(entry.path)
                                            if fp not in all_paths:
                                                all_paths.append(fp)
                    except Exception:
                        pass
                else:
                    for root, _, files in os.walk(sdir):
                        for f in files:
                            if f.startswith(".") or f in SKIP_NAMES:
                                continue
                            f_stem = os.path.splitext(f)[0]
                            # Match if clean_stem is in filename or matches prefix
                            if clean_stem.lower() in f_stem.lower() or f_stem.lower().startswith(clean_stem.lower()):
                                fp = os.path.join(root, f)
                                if fp not in all_paths:
                                    all_paths.append(fp)
                                
        return {
            "is_dir": False,
            "card_name": card_name,
            "clean_stem": clean_stem,
            "all_paths": all_paths
        }

def cleanup_empty_quarantine(dest_dir: str):
    """If _quarantine folder is empty, immediately delete it completely from disk."""
    quarantine_dir = os.path.join(dest_dir, "_quarantine")
    if os.path.exists(quarantine_dir):
        has_files = False
        for root, dirs, files in os.walk(quarantine_dir):
            valid_files = [f for f in files if f not in [".DS_Store", "Thumbs.db"] and not f.startswith("._")]
            if valid_files:
                has_files = True
                break
        if not has_files:
            shutil.rmtree(quarantine_dir, ignore_errors=True)

def robust_move(src: str, dst: str):
    """Atomic move: tries os.rename first (same-filesystem, instant),
    falls back to shutil.copy2 + os.remove for cross-device (exFAT, etc)."""
    if not os.path.exists(src):
        return
    if os.path.abspath(src) == os.path.abspath(dst):
        return
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.exists(dst):
        if os.path.isdir(dst):
            shutil.rmtree(dst, ignore_errors=True)
        else:
            try:
                os.remove(dst)
            except Exception:
                pass
    try:
        os.rename(src, dst)
    except OSError:
        if os.path.isdir(src):
            shutil.copytree(src, dst, dirs_exist_ok=True)
            shutil.rmtree(src, ignore_errors=True)
        else:
            shutil.copy2(src, dst)
            try:
                os.remove(src)
            except Exception:
                pass

def purge_quarantine_triad_assets(dest_dir: str, clean_stem: str):
    """
    Purges/deletes any stale proxies, stills, and audio for clean_stem from _quarantine/
    during a fresh re-ingest, ensuring no leftovers remain in quarantine.
    """
    quarantine_dir = os.path.join(dest_dir, "_quarantine")
    if not os.path.exists(quarantine_dir) or not clean_stem:
        return
        
    for root, _, files in os.walk(quarantine_dir):
        for f in files:
            if f.startswith(".") or f in ["Thumbs.db", ".DS_Store"]:
                continue
            f_stem = os.path.splitext(f)[0]
            if clean_stem.lower() in f_stem.lower() or f_stem.lower().startswith(clean_stem.lower()):
                src_path = os.path.join(root, f)
                try:
                    os.remove(src_path)
                except Exception:
                    pass
                    
    # Prune empty quarantine directories
    try:
        from cli.utils import prune_empty_directories
        prune_empty_directories(quarantine_dir)
        cleanup_empty_quarantine(dest_dir)
    except Exception:
        pass

@app.post("/api/project/quarantine_folder")
def quarantine_folder(req: FolderManageRequest):
    if not req.folder_path or not os.path.exists(req.folder_path):
        raise HTTPException(status_code=404, detail="Folder not found")
        
    dest_dir = req.dest_dir or os.path.dirname(os.path.dirname(req.folder_path))
    quarantine_dir = os.path.join(dest_dir, "_quarantine")
    os.makedirs(quarantine_dir, exist_ok=True)
    
    triad = find_triad_assets(dest_dir, req.folder_path)
    primary_new_path = ""
    errors = []
    
    try:
        for p in triad["all_paths"]:
            if not os.path.exists(p):
                continue
            if os.path.normpath(p).startswith(os.path.normpath(quarantine_dir)):
                continue
                
            try:
                rel = os.path.relpath(p, dest_dir)
            except Exception:
                rel = os.path.basename(p)
            
            target_quar = os.path.join(quarantine_dir, rel)
            
            try:
                robust_move(p, target_quar)
                if os.path.normpath(p) == os.path.normpath(os.path.abspath(req.folder_path)):
                    primary_new_path = target_quar
            except Exception as move_err:
                errors.append(f"{os.path.basename(p)}: {move_err}")
                
        # Auto-prune empty canonical folders
        try:
            from cli.utils import prune_empty_directories
            prune_empty_directories(os.path.join(dest_dir, "ingested_raw"))
            prune_empty_directories(os.path.join(dest_dir, "proxies"))
            prune_empty_directories(os.path.join(dest_dir, "stills"))
            prune_empty_directories(os.path.join(dest_dir, "ingested_audio"))
        except Exception:
            pass

        if errors and not primary_new_path:
            raise HTTPException(status_code=500, detail="Move failed: " + "; ".join(errors))
            
        return {
            "status": "ok",
            "new_path": primary_new_path or os.path.join(quarantine_dir, os.path.basename(req.folder_path)),
            "warnings": errors if errors else None
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/project/restore_quarantine")
def restore_quarantine(req: FolderManageRequest):
    return reingest_folder(req)

def safe_delete_or_trash(target_p: str, permanent: bool = False):
    """Safely moves a file/folder to Trash, or removes permanently. Failsafe across external drives."""
    if not os.path.exists(target_p):
        return
    if permanent:
        if os.path.isdir(target_p):
            shutil.rmtree(target_p, ignore_errors=True)
        else:
            try:
                os.remove(target_p)
            except Exception:
                pass
        return

    # Try OS Trash first
    trashed = False
    if sys.platform == "darwin":
        try:
            cmd = f'tell application "Finder" to delete POSIX file "{os.path.abspath(target_p)}"'
            r = subprocess.run(["osascript", "-e", cmd], capture_output=True, text=True, timeout=5)
            if r.returncode == 0:
                trashed = True
        except Exception:
            pass
            
        if not trashed:
            try:
                user_trash = os.path.expanduser("~/.Trash")
                if os.path.exists(user_trash):
                    target_name = os.path.basename(target_p)
                    trash_dest = os.path.join(user_trash, target_name)
                    if os.path.exists(trash_dest):
                        stem, ext = os.path.splitext(target_name)
                        trash_dest = os.path.join(user_trash, f"{stem}_{int(time.time())}{ext}")
                    shutil.move(target_p, trash_dest)
                    trashed = True
            except Exception:
                pass
                
    # Fallback to permanent delete if OS trash was blocked
    if not trashed and os.path.exists(target_p):
        if os.path.isdir(target_p):
            shutil.rmtree(target_p, ignore_errors=True)
        else:
            try:
                os.remove(target_p)
            except Exception:
                pass

@app.post("/api/project/delete_folder")
def delete_folder(req: FolderManageRequest):
    if not req.folder_path or not os.path.exists(req.folder_path):
        raise HTTPException(status_code=404, detail="Folder not found")
        
    dest_dir = req.dest_dir or os.path.dirname(os.path.dirname(req.folder_path))
    
    triad = find_triad_assets(dest_dir, req.folder_path)
    card_name = triad["card_name"]
    clean_stem = triad["clean_stem"]
    
    try:
        for target_p in triad["all_paths"]:
            safe_delete_or_trash(target_p, req.permanent)
            
        # Ensure the primary target is deleted even if not in triad all_paths
        if os.path.exists(req.folder_path):
            safe_delete_or_trash(req.folder_path, req.permanent)
                        
        # Clean up metadata.json
        meta_file = os.path.join(dest_dir, "metadata.json")
        if os.path.exists(meta_file):
            try:
                data = load_metadata_safe(dest_dir, "metadata.json")
                orig_len = len(data.get("clips", []))
                if triad["is_dir"] and card_name:
                    data["clips"] = [c for c in data.get("clips", []) if c.get("card") != card_name and not (c.get("ingested_path") and card_name in c.get("ingested_path"))]
                elif clean_stem:
                    data["clips"] = [c for c in data.get("clips", []) if clean_stem.lower() not in os.path.splitext(c.get("name", ""))[0].lower()]
                if len(data.get("clips", [])) != orig_len:
                    save_metadata_atomic(dest_dir, data, "metadata.json")
            except Exception:
                pass

        # Auto-cleanup empty parent directories in canonical folders and delete empty _quarantine immediately
        try:
            from cli.utils import prune_empty_directories
            prune_empty_directories(os.path.join(dest_dir, "ingested_raw"))
            prune_empty_directories(os.path.join(dest_dir, "proxies"))
            prune_empty_directories(os.path.join(dest_dir, "stills"))
            prune_empty_directories(os.path.join(dest_dir, "ingested_audio"))
            prune_empty_directories(dest_dir, protected_names={"ingested_raw", "ingested_audio", "proxies", "stills", "reports", "davinci_project", "export_xml"})
            cleanup_empty_quarantine(dest_dir)
        except Exception:
            pass
            
        return {"status": "ok", "deleted": req.folder_path, "associated_deleted_count": len(triad["all_paths"])}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/project/reingest_folder")
@app.post("/api/project/reindex_folder")
def reingest_folder(req: FolderManageRequest):
    """
    Re-Ingest (Bukan sekadar Re-Index):
    1. Memastikan foldering kanonikal di ingested_raw/[CARD]/
    2. Menghapus (purge) sisa proxy/still lama di _quarantine/ agar bersih
    3. Full metadata probe (ffprobe: fps, resolution, duration, timecode, brand, profile)
    4. Generate fresh Still Thumbnail langsung dari file RAW master
    5. Pendaftaran bersih ke Shoot List (metadata.json) dengan status proxy pending
    6. Menghapus folder _quarantine jika sudah kosong
    """
    if not req.folder_path or not os.path.exists(req.folder_path):
        raise HTTPException(status_code=404, detail="Folder not found")
        
    dest_dir = req.dest_dir
    meta_file = os.path.join(dest_dir, "metadata.json")
    if not os.path.exists(meta_file):
        raise HTTPException(status_code=404, detail="metadata.json not found in project")
        
    with open(meta_file, "r", encoding="utf-8") as f:
        meta_data = json.load(f)
        
    existing_clips = meta_data.get("clips", [])
    video_exts = ('.mp4', '.mov', '.braw', '.mxf', '.r3d', '.ari', '.arx', '.crm')
    from api.config_manager import get_ffprobe_path
    from cli.ingest import detect_camera_info, extract_quick_thumbnail
    
    scan_target = req.folder_path
    if not os.path.exists(scan_target):
        raise HTTPException(status_code=404, detail="Target not found")
        
    files_to_process = []
    if os.path.isfile(scan_target):
        if scan_target.lower().endswith(video_exts) and not os.path.basename(scan_target).startswith('.'):
            # Extract card name from path or req
            triad = find_triad_assets(dest_dir, scan_target)
            c_name = req.target_card_name or triad.get("card_name") or "Card_01"
            if c_name in ["_inbox", "_quarantine", "ingested_raw", "proxies", "stills"]:
                c_name = "Card_01"
            files_to_process.append((scan_target, os.path.basename(scan_target), c_name))
        else:
            # If a still or proxy file was selected, find the matching RAW
            triad = find_triad_assets(dest_dir, scan_target)
            c_name = req.target_card_name or triad.get("card_name") or "Card_01"
            if c_name in ["_inbox", "_quarantine", "ingested_raw", "proxies", "stills"]:
                c_name = "Card_01"
            # Search for RAW file in ingested_raw or _quarantine
            for search_root in [os.path.join(dest_dir, "ingested_raw"), os.path.join(dest_dir, "_quarantine")]:
                if os.path.exists(search_root):
                    for root, _, files in os.walk(search_root):
                        for file in files:
                            if file.lower().endswith(video_exts) and not file.startswith('.'):
                                if not triad["clean_stem"] or triad["clean_stem"].lower() in file.lower():
                                    files_to_process.append((os.path.join(root, file), file, c_name))
    else:
        # Directory selected
        card_dir_name = os.path.basename(scan_target)
        c_name = req.target_card_name or (card_dir_name if card_dir_name not in ["_quarantine", "ingested_raw", "proxies", "stills", "_inbox"] else "Card_01")
        
        # Scan inside scan_target for video files
        for root, _, files in os.walk(scan_target):
            parent_dir = os.path.basename(root)
            eff_card = req.target_card_name or (parent_dir if parent_dir not in ["_quarantine", "ingested_raw", "proxies", "stills", "_inbox"] else c_name)
            for file in files:
                if file.lower().endswith(video_exts) and not file.startswith('.'):
                    files_to_process.append((os.path.join(root, file), file, eff_card))
                    
        # If no video files found in scan_target, search corresponding card in ingested_raw or _quarantine
        if not files_to_process:
            for fallback_root in [os.path.join(dest_dir, "ingested_raw", c_name), os.path.join(dest_dir, "_quarantine")]:
                if os.path.exists(fallback_root):
                    for root, _, files in os.walk(fallback_root):
                        for file in files:
                            if file.lower().endswith(video_exts) and not file.startswith('.'):
                                files_to_process.append((os.path.join(root, file), file, c_name))
                    
    added_count = 0
    updated_count = 0
    
    for file_path, file_name, c_name in files_to_process:
        # Extract clean stem
        raw_stem = os.path.splitext(file_name)[0]
        clean_stem = raw_stem
        for suffix in ["_Proxy_Thumb", "_Proxy", "_Still_LUT1", "_Still_LUT2", "_Still_Log", "_Still", "_LUT1", "_LUT2", "_Log", "_RawThumb", "_Preview", "_Thumb"]:
            if clean_stem.endswith(suffix):
                clean_stem = clean_stem[:-len(suffix)]
                break
                
        # 1. Ensure Canonical Foldering in ingested_raw/<CARD>/
        canonical_raw_dir = os.path.join(dest_dir, "ingested_raw", c_name)
        os.makedirs(canonical_raw_dir, exist_ok=True)
        canonical_raw_file = os.path.join(canonical_raw_dir, file_name)
        if os.path.abspath(file_path) != os.path.abspath(canonical_raw_file):
            robust_move(file_path, canonical_raw_file)
            file_path = canonical_raw_file
            
        # 2. Purge any stale proxies, stills, or audio leftover in _quarantine/ for this clip
        purge_quarantine_triad_assets(dest_dir, clean_stem)
            
        norm_fp = os.path.normpath(file_path)
        file_size_bytes = os.path.getsize(file_path) if os.path.exists(file_path) else 0
        brand, profile = detect_camera_info(file_path)
        
        duration_sec = 0.0
        fps = 25.0
        resolution = "1920x1080"
        timecode = "00:00:00:00"
        
        try:
            ffprobe = get_ffprobe_path()
            r = subprocess.run([ffprobe, "-v", "error", "-show_format", "-show_streams", "-of", "json", file_path], capture_output=True, text=True, timeout=5)
            if r.stdout:
                probe_data = json.loads(r.stdout)
                duration_sec = float(probe_data.get("format", {}).get("duration", 0))
                for s in probe_data.get("streams", []):
                    if s.get("codec_type") == "video":
                        resolution = f"{s.get('width', 1920)}x{s.get('height', 1080)}"
                        r_fps = s.get("r_frame_rate", "25/1")
                        if "/" in r_fps:
                            num, den = r_fps.split("/")
                            fps = float(num) / float(den) if float(den) > 0 else 25.0
                        break
        except Exception:
            pass
            
        base_name_no_ext = os.path.splitext(file_name)[0]
        
        # 3. Extract FRESH Still Thumbnail directly from RAW Master
        stills_card_dir = os.path.join(dest_dir, "stills", c_name)
        os.makedirs(stills_card_dir, exist_ok=True)
        still_target = os.path.join(stills_card_dir, f"{base_name_no_ext}_Still.jpg")
        try:
            extract_quick_thumbnail(file_path, still_target, duration_sec, camera_brand=brand)
        except Exception as e:
            logger.warning(f"Could not generate quick still for {file_name}: {e}")
            
        still_path_val = still_target if os.path.exists(still_target) else ""
        
        # 4. Proxy status set to pending for fresh generation
        proxy_path_val = None
        proxy_status_val = "pending"
        still_paths_dict = {}
        
        # 5. Inherit Card Date if clip date is not set
        card_date = ""
        for c in existing_clips:
            if c.get("card") == c_name and c.get("date"):
                card_date = c.get("date")
                break
            
        # De-duplication match in existing_clips:
        matched_clip = None
        for c in existing_clips:
            c_ingested = os.path.normpath(c.get("ingested_path", ""))
            if c_ingested == norm_fp:
                matched_clip = c
                break
            if c.get("name") == file_name and c.get("card") == c_name:
                matched_clip = c
                break
            if c.get("name") == file_name and not os.path.exists(c.get("ingested_path", "")):
                matched_clip = c
                break
                
        if matched_clip:
            # Update existing clip in-place
            matched_clip["ingested_path"] = file_path
            matched_clip["card"] = c_name
            matched_clip["size_bytes"] = file_size_bytes
            matched_clip["size_mb"] = round(file_size_bytes / 1024 / 1024, 1)
            matched_clip["duration_seconds"] = round(duration_sec, 2)
            matched_clip["fps"] = round(fps, 3)
            matched_clip["resolution"] = resolution
            if req.camera and req.camera.strip():
                matched_clip["camera"] = req.camera.strip()
            if req.episode and req.episode.strip():
                matched_clip["episode"] = req.episode.strip()
            if card_date and not matched_clip.get("date"):
                matched_clip["date"] = card_date
            matched_clip["still_path"] = still_path_val
            matched_clip["ingest_still_path"] = still_path_val
            matched_clip["still_paths"] = {}
            matched_clip["proxy_path"] = None
            matched_clip["proxy_status"] = "pending"
            matched_clip["status"] = "ready"
            updated_count += 1
        else:
            # Add new clip
            new_clip_obj = {
                "name": file_name,
                "card": c_name,
                "ingested_path": file_path,
                "still_path": still_path_val,
                "ingest_still_path": still_path_val,
                "still_paths": {},
                "proxy_path": None,
                "proxy_status": "pending",
                "size_bytes": file_size_bytes,
                "size_mb": round(file_size_bytes / 1024 / 1024, 1),
                "duration_seconds": round(duration_sec, 2),
                "fps": round(fps, 3),
                "resolution": resolution,
                "timecode": timecode,
                "camera_brand": brand,
                "log_profile": profile,
                "camera": req.camera.strip() if req.camera and req.camera.strip() else "",
                "episode": req.episode.strip() if req.episode and req.episode.strip() else "",
                "date": card_date,
                "scene": "",
                "shot": "",
                "take": "",
                "rating": "OK",
                "status": "ready"
            }
            existing_clips.append(new_clip_obj)
            added_count += 1
            
    # Clean up duplicate entries in existing_clips (keep only unique (name, card, size_bytes))
    seen_unique = set()
    cleaned_clips = []
    for c in existing_clips:
        key = (c.get("name"), c.get("card"), c.get("size_bytes"))
        if key not in seen_unique:
            seen_unique.add(key)
            cleaned_clips.append(c)
            
    meta_data["clips"] = cleaned_clips
    save_metadata_atomic(dest_dir, meta_data, "metadata.json")
    
    # Auto-delete empty _quarantine folder immediately
    cleanup_empty_quarantine(dest_dir)
    
    return {
        "status": "ok",
        "added_clips_count": added_count,
        "updated_clips_count": updated_count,
        "total_clips": len(cleaned_clips)
    }

@app.post("/api/project/regenerate_stills")
def regenerate_stills(req: FolderManageRequest):
    """Regenerates missing thumbnails and cleans duplicates across the entire project."""
    dest_dir = req.dest_dir
    meta_file = os.path.join(dest_dir, "metadata.json")
    if not os.path.exists(meta_file):
        raise HTTPException(status_code=404, detail="metadata.json not found")
        
    with open(meta_file, "r", encoding="utf-8") as f:
        meta_data = json.load(f)
        
    from cli.ingest import extract_quick_thumbnail
    seen_unique = set()
    cleaned_clips = []
    fixed_stills_count = 0
    
    for c in meta_data.get("clips", []):
        key = (c.get("name"), c.get("card"), c.get("size_bytes"))
        if key in seen_unique:
            continue
        seen_unique.add(key)
        
        c_still = c.get("still_path") or c.get("ingest_still_path")
        c_video = c.get("ingested_path") or c.get("original_path")
        
        if (not c_still or not os.path.exists(c_still)) and c_video and os.path.exists(c_video):
            c_card = c.get("card") or os.path.basename(dest_dir)
            stills_card_dir = os.path.join(dest_dir, "stills", c_card)
            os.makedirs(stills_card_dir, exist_ok=True)
            base_name_no_ext = os.path.splitext(c.get("name", "clip"))[0]
            still_target = os.path.join(stills_card_dir, f"{base_name_no_ext}_Still.jpg")
            
            try:
                extract_quick_thumbnail(c_video, still_target, c.get("duration_seconds", 0.0), camera_brand=c.get("camera_brand"))
                if os.path.exists(still_target) and os.path.getsize(still_target) > 0:
                    c["still_path"] = still_target
                    c["ingest_still_path"] = still_target
                    fixed_stills_count += 1
            except Exception as e:
                logger.warning(f"Error regenerating still for {c.get('name')}: {e}")
                
        cleaned_clips.append(c)
        
    meta_data["clips"] = cleaned_clips
    with open(meta_file, "w", encoding="utf-8") as f:
        json.dump(meta_data, f, indent=2)
    return {"ok": True, "fixed_stills_count": fixed_stills_count}
        
@app.post("/api/project/repair_structure")
def api_repair_project_structure(req: FolderManageRequest):
    """Automatically scans for loose media files in project root or orphan stills in parent dir and restores them."""
    from tools.repair_project_structure import repair_project_structure
    res = repair_project_structure(req.dest_dir)
    if res.get("status") == "error":
        raise HTTPException(status_code=400, detail=res.get("message"))
    return res

frontend_dist = os.path.join(get_base_path(), "frontend", "dist")
if os.path.exists(frontend_dist):
    from fastapi.responses import FileResponse
    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.responses import Response
    
    class NoCacheMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request, call_next):
            response = await call_next(request)
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
            return response
    
    app.add_middleware(NoCacheMiddleware)
    

    @app.get("/")
    async def serve_index():
        return FileResponse(os.path.join(frontend_dist, "index.html"), headers={"Cache-Control": "no-cache, no-store, must-revalidate"})
    
    @app.get("/scopes.html")
    async def serve_scopes():
        scopes_path = os.path.join(frontend_dist, "scopes.html")
        if not os.path.exists(scopes_path):
            scopes_path = os.path.join(get_base_path(), "frontend", "public", "scopes.html")
        if os.path.exists(scopes_path):
            return FileResponse(scopes_path, headers={"Cache-Control": "no-cache, no-store, must-revalidate"})
        return FileResponse(os.path.join(frontend_dist, "index.html"), headers={"Cache-Control": "no-cache, no-store, must-revalidate"})
    
    app.mount("/", StaticFiles(directory=frontend_dist, html=False), name="static")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("api.main:app", host="0.0.0.0", port=8000, reload=True, access_log=False)
