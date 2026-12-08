"""DaVinci Resolve integration: status and the import job."""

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


@router.get("/api/resolve/status")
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

@router.post("/api/resolve")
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
