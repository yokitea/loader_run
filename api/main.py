import os
import sys

# **The package imports below need the repo root on sys.path.** Started as a
# module (`uvicorn api.main:app`) it already is; executed as a script
# (`python api/main.py`) sys.path[0] is api/ and `import api.*` would fail. This
# is the one bootstrap, and it is idempotent.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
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

from api.routers.speedflow import router as speedflow_router
from api.project_helpers import cleanup_empty_quarantine, find_triad_assets, robust_move
from api.routers.project import router as project_router
from api.routers.metadata import router as metadata_router
from api.paths import (
    get_base_path,
    get_lut_library_dir,
    resolve_dest_path,
    resolve_lut_file_path,
)
from api.routers.tag import router as tag_router
from api.routers.clip import router as clip_router
from api.runtime_state import (
    PowerAssertionGuard,
    global_io_state,
    job_cancel_events,
    job_progress,
    safe_hardware_sync,
    update_global_io,
)
from api.web_cache import (
    _browser_compatibility_cache,
    _prewarm_web_cache,
    _resolve_web_cache_dir,
    _web_video_cache_lock,
    build_web_compatible_cmd,
    get_cached_web_compatible_video,
    is_video_browser_compatible,
    stream_prores_on_the_fly,
    web_compat_cache_key,
    web_compat_cache_path,
)
from api.media_services import (
    effective_proxy_quality,
    find_auto_cst_lut,
    get_canonical_project_prefix,
    verify_license_access,
)
from api.report_helpers import _get_filtered_report_data, _resolve_reports_dir
from api.license_gate import LicenseGateMiddleware
from api.routers.ingest import router as ingest_router
from api.routers.transcode import router as transcode_router
from api.routers.export import router as export_router
from api.routers.reports import router as reports_router
from api.routers.resolve import router as resolve_router
from api.routers.system import router as system_router
from api.routers.luts import router as luts_router
from api.routers.scopes import router as scopes_router
from api.routers.media_files import router as media_files_router
from api.routers.fcp import router as fcp_router
from api.routers.catalog import router as catalog_router
from api.routers.jobs import router as jobs_router
from api.routers.color import router as color_router
from api.edition import APP_EDITION, APP_VERSION, _IS_STUDIO, _detect_edition
from api.metadata_io import load_metadata_safe, metadata_lock, save_metadata_atomic
from api.models import (
    AnalyzeStillRequest, CDLSaveRequest, CDLExportRequest, CDLBatchApplyRequest, DetectFormatRequest, RefreshStillRequest, SetThumbnailFrameRequest, UpdateMarksRequest, MatchShotRequest, BRAWExportRequest, ExportReportRequest, PathRequest, OptimizeStillsRequest, LicenseActivateRequest, IngestRequest, TranscodeRequest, TranscodeSingleRequest, CancelRequest, FcpExportRequest, ExportFCPRequest, ExportDeliveryRequest, DeleteClipRequest, TagRequest, MoveClipRequest, InitProjectRequest, CreateEpisodeRequest, PreviewStillsRequest, ScanRootRequest, FcpSendRequest, SpeedflowExportRequest, ReportActionRequest, SyncAutoRequest, GenerateReportRequest, SetReportCoverRequest, OpenUrlRequest, ProjectMergeInspectRequest, ProjectMergeExecuteRequest, RevealPathRequest, FolderManageRequest)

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

    # **A stream that cannot say what it is.** uvicorn asks
    # `sys.stdout.isatty()` when it configures its log formatter, and this
    # wrapper replaced stdout without answering. Not a tty is the honest
    # answer: the output is a log line either way.
    def isatty(self):
        return False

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

sys.stdout = LoggerWriter(logging.info, _orig_stdout)
sys.stderr = LoggerWriter(logging.error, _orig_stderr)






# Add project root to path
sys.path.append(get_base_path())

from cli.utils import add_ffmpeg_to_path, generate_proxy_filename, clean_ffmpeg_lut
from cli.project_lock import project_lock
from cli.ingest import scan_and_ingest
from cli.transcoder import transcode_video, grab_still_from_proxy
from cli.exporters import (
    export_json, export_edl, export_html_report, export_html_editor_report,
    export_fcpxml, export_pdf_report, export_ale, export_pdf_daily_report,
    export_pdf_editor_report, export_premiere_xml, export_otio,
    extract_speedflow_3frame_stills, export_speedflow_manifest,
    export_speedflow_timeline, normalise_episode_folder
)
import shutil
import atexit
import subprocess


# ─── Runtime Edition Detection ───────────────────────────────────────────────


app = FastAPI(title=f"LoaderFlow {APP_EDITION.title()} API")
app.include_router(speedflow_router)
app.include_router(project_router)
app.include_router(color_router)
app.include_router(jobs_router)
app.include_router(catalog_router)
app.include_router(fcp_router)
app.include_router(media_files_router)
app.include_router(scopes_router)
app.include_router(luts_router)
app.include_router(system_router)
app.include_router(resolve_router)
app.include_router(reports_router)
app.include_router(export_router)
app.include_router(transcode_router)
app.include_router(ingest_router)
app.include_router(clip_router)
app.include_router(tag_router)
app.include_router(metadata_router)



# ────────────────────────────────────────────────────────────
# COLOR ENGINE ENDPOINTS (Studio Edition)
# ────────────────────────────────────────────────────────────








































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

# One gate for every /api route. The allowlist lives in api/access_policy.py;
# routers must not grow their own per-endpoint license dependencies.
# Added before CORS so CORS stays the outermost layer and 403s keep its headers.
app.add_middleware(LicenseGateMiddleware)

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






# ─────────────────────────────────────────────
# License / DRM Endpoints
# ─────────────────────────────────────────────
from fastapi import Depends
from cli.license_manager import get_license_status, install_license






























# ─── Live Video Scopes WebSocket Streamer (2nd Monitor Hub) ─────────────────
































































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





































# ─── Multi-SSD Project Consolidate & Merge ───
from api.project_merger import inspect_project_for_merge, execute_project_merge

















        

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
    # Loopback by default; see start_app.py::run_server for why LAN is opt-in.
    host = os.environ.get('LOADERFLOW_BIND', '127.0.0.1').strip() or '127.0.0.1'
    uvicorn.run("api.main:app", host=host, port=8000, reload=True, access_log=False)
