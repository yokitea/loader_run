"""LUT library discovery, portals and folder pickers."""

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
from api.paths import get_base_path, get_lut_library_dir, init_lut_directories, resolve_dest_path, resolve_lut_file_path
from api.runtime_state import PowerAssertionGuard, global_io_state, job_cancel_events, job_progress, safe_hardware_sync, update_global_io
from api.web_cache import _browser_compatibility_cache, _prewarm_web_cache, _resolve_web_cache_dir, _web_video_cache_lock, build_web_compatible_cmd, get_cached_web_compatible_video, is_video_browser_compatible, stream_prores_on_the_fly, web_compat_cache_key, web_compat_cache_path
from api.media_services import effective_proxy_quality, find_auto_cst_lut, get_canonical_project_prefix, verify_license_access
from api.report_helpers import _get_filtered_report_data, _resolve_reports_dir
from api.edition import APP_EDITION, APP_VERSION, _IS_STUDIO, _detect_edition
from api.config_manager import get_config, save_config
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


@router.get("/api/luts")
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

@router.get("/api/luts/status")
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

@router.post("/api/luts/restore_factory_presets")
def restore_factory_presets():
    init_lut_directories()
    return get_lut_status()

@router.get("/api/luts/official_portals")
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

@router.post("/api/luts/open_folder")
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

@router.post("/api/settings/pick_lut_dir")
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

@router.post("/api/settings/pick_lut_file")
def pick_lut_file():
    from cli.utils import native_choose_file
    chosen = native_choose_file(
        prompt="Select 3D LUT File",
        allowed_extensions=["cube", "dat", "3dl"]
    )
    if chosen:
        return {"path": chosen}
    return {"path": None}
