"""Edition, licence, system info and finder/open-url endpoints."""

from fastapi import APIRouter
import os
import sys
import re
import shutil
import json
import asyncio
from fastapi import FastAPI, HTTPException, BackgroundTasks, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from api.project_helpers import cleanup_empty_quarantine, find_triad_assets, robust_move
from api.paths import get_base_path, get_lut_library_dir, resolve_dest_path, resolve_lut_file_path
from api.runtime_state import PowerAssertionGuard, global_io_state, job_cancel_events, job_progress, safe_hardware_sync, update_global_io
from api.web_cache import _browser_compatibility_cache, _prewarm_web_cache, _resolve_web_cache_dir, _web_video_cache_lock, build_web_compatible_cmd, get_cached_web_compatible_video, is_video_browser_compatible, stream_prores_on_the_fly, web_compat_cache_key, web_compat_cache_path
from api.media_services import effective_proxy_quality, find_auto_cst_lut, get_canonical_project_prefix, verify_license_access
from api.report_helpers import _get_filtered_report_data, _resolve_reports_dir
from api.edition import APP_EDITION, APP_VERSION, _IS_STUDIO, _detect_edition
from api.metadata_io import load_metadata_safe, metadata_lock, save_metadata_atomic
from api.models import AnalyzeStillRequest, CDLSaveRequest, CDLExportRequest, CDLBatchApplyRequest, DetectFormatRequest, RefreshStillRequest, SetThumbnailFrameRequest, UpdateMarksRequest, MatchShotRequest, BRAWExportRequest, ExportReportRequest, PathRequest, OptimizeStillsRequest, LicenseActivateRequest, IngestRequest, TranscodeRequest, TranscodeSingleRequest, CancelRequest, FcpExportRequest, ExportFCPRequest, ExportDeliveryRequest, DeleteClipRequest, TagRequest, MoveClipRequest, InitProjectRequest, CreateEpisodeRequest, PreviewStillsRequest, ScanRootRequest, FcpSendRequest, SpeedflowExportRequest, ReportActionRequest, SyncAutoRequest, GenerateReportRequest, SetReportCoverRequest, OpenUrlRequest, ProjectMergeInspectRequest, ProjectMergeExecuteRequest, RevealPathRequest, FolderManageRequest
from typing import Optional, List, Dict
import threading
import time
import logging
import uuid
import atexit
from cli.utils import add_ffmpeg_to_path, generate_proxy_filename, clean_ffmpeg_lut
from cli.project_lock import project_lock
from cli.ingest import scan_and_ingest
from cli.transcoder import transcode_video, grab_still_from_proxy
from cli.exporters import export_json, export_edl, export_html_report, export_html_editor_report, export_fcpxml, export_pdf_report, export_ale, export_pdf_daily_report, export_pdf_editor_report, export_premiere_xml, export_otio, extract_speedflow_3frame_stills, export_speedflow_manifest, export_speedflow_timeline, normalise_episode_folder
import shutil
import atexit
import subprocess
from fastapi import Depends
from cli.license_manager import get_license_status, install_license
from api.project_merger import inspect_project_for_merge, execute_project_merge

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/api/system/edition")
def get_system_edition():
    license_status = get_license_status()
    return {
        "edition": APP_EDITION,
        "version": APP_VERSION,
        "tagline": "Flagship Production & DIT Suite" if _IS_STUDIO else "Professional DIT & Ingest Suite",
        "is_studio": _IS_STUDIO,
        "product": license_status.get("product") or "loaderflow",
        "product_label": license_status.get("product_label") or "LoaderFlow",
        "tier": license_status.get("tier") or "DEMO",
        "features": license_status.get("features") or [],
    }

@router.get("/api/license/status")
def api_license_status():
    return get_license_status()

@router.post("/api/license/activate")
def api_license_activate(req: LicenseActivateRequest):
    success, msg = install_license(req.lic_path)
    if not success:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "ok", "message": msg}

@router.post("/api/license/pick_and_activate")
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

@router.post("/api/system/open_in_finder")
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

@router.get("/api/fs/disk_usage")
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

@router.get("/api/fs/list")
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
            if sys.platform.startswith("linux"):
                # same entry points as the native Tauri command (filesystem.rs)
                if os.path.exists("/run/media"):
                    items.append({"name": "External Drives (/run/media)", "path": "/run/media", "is_dir": True})
                if os.path.exists("/media"):
                    items.append({"name": "Media (/media)", "path": "/media", "is_dir": True})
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

@router.get("/api/fs/list_videos")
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

@router.get("/api/system/io_status")
def get_system_io_status():
    return global_io_state

@router.get("/api/inspect_drive_bus")
def inspect_drive_bus(path: str):
    from cli.hardware_guard import get_drive_bus_info
    return get_drive_bus_info(path)

@router.post("/api/inspect_ingest_topology")
def inspect_ingest_topology_endpoint(payload: dict):
    from cli.hardware_guard import analyze_ingest_topology
    src = payload.get("src_path", "")
    dests = payload.get("dest_paths", [])
    return analyze_ingest_topology(src, dests)

@router.get("/api/get-system-user")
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

@router.get("/api/trial-status")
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

@router.post("/api/system/open_url")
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

@router.get("/api/system/licenses_text")
def get_licenses_text():
    lic_path = get_licenses_path()
    if lic_path and os.path.exists(lic_path):
        try:
            with open(lic_path, "r", encoding="utf-8", errors="ignore") as f:
                return {"success": True, "text": f.read(), "path": lic_path}
        except Exception as e:
            return {"success": False, "error": str(e), "text": ""}
    return {"success": False, "error": "LICENSES.txt not found", "text": "LICENSES.txt not found."}

@router.post("/api/system/open_licenses_file")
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

@router.post("/api/system/reveal_in_finder")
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
