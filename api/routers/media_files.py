"""Media and workspace file serving, plus the still optimiser."""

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
from api.models import AnalyzeStillRequest, CDLSaveRequest, CDLExportRequest, CDLBatchApplyRequest, DetectFormatRequest, RefreshStillRequest, SetThumbnailFrameRequest, UpdateMarksRequest, MatchShotRequest, BRAWExportRequest, ExportReportRequest, PathRequest, OptimizeStillsRequest, LicenseActivateRequest, IngestRequest, TranscodeRequest, TranscodeSingleRequest, CancelRequest, FcpExportRequest, ExportFCPRequest, ExportDeliveryRequest, DeleteClipRequest, TagRequest, MoveClipRequest, InitProjectRequest, CreateEpisodeRequest, PreviewRequest, PreviewStillsRequest, ScanRootRequest, FcpSendRequest, SpeedflowExportRequest, ReportActionRequest, SyncAutoRequest, GenerateReportRequest, SetReportCoverRequest, OpenUrlRequest, ProjectMergeInspectRequest, ProjectMergeExecuteRequest, RevealPathRequest, FolderManageRequest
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


@router.api_route("/api/file/web_video", methods=["GET", "HEAD"])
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

@router.api_route("/api/video/resolve_playable", methods=["GET", "HEAD"])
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

@router.api_route("/api/file", methods=["GET", "HEAD"])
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

@router.get("/api/workspace/{b64_dest_dir}/{rest_of_path:path}")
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

@router.post("/api/workspace/optimize-stills")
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
                tmp_path = json_path + '.tmp'
                with open(tmp_path, 'w') as f:
                    f.write(new_content)
                os.replace(tmp_path, json_path)
        except Exception as e:
            print(f"Failed to update {json_path}: {e}")

    converted_count = 0
    for root, dirs, files in os.walk(req.dest_dir):
        for f in files:
            if f.endswith('.png') and ('_Still' in f or '_RawThumb' in f or '_temp' in f):
                png_path = os.path.join(root, f)
                if convert_image(png_path):
                    converted_count += 1
                    
    for root, dirs, files in os.walk(req.dest_dir):
        for f in files:
            if f.endswith('.json'):
                json_path = os.path.join(root, f)
                update_json(json_path)
                
    return {"status": "ok", "converted": converted_count}


def _resolve_ffplay():
    """Locate an ffplay binary: system PATH first, then bundled next to ffmpeg."""
    exe = "ffplay.exe" if os.name == "nt" else "ffplay"
    found = shutil.which(exe)
    if found:
        return found
    base = get_base_path()
    for cand in (
        os.path.join(base, "ffmpeg", "bin", exe),
        os.path.join(base, "ffmpeg", exe),
        os.path.join(os.path.dirname(base), "Resources", "ffmpeg", "bin", exe),
    ):
        if os.path.exists(cand):
            return cand
    return None


@router.post("/api/preview")
def preview_clip(req: PreviewRequest):
    """Open a clip in an external fullscreen player (ffplay, else OS default)."""
    if not os.path.exists(req.clip_path):
        raise HTTPException(status_code=404, detail="File not found")

    if req.mode == "decklink":
        raise HTTPException(status_code=501, detail="DeckLink preview is pending hardware installation.")

    ffplay = _resolve_ffplay()
    if ffplay:
        subprocess.Popen([ffplay, "-fs", "-autoexit", req.clip_path],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"status": "success", "player": "ffplay"}

    if sys.platform.startswith("darwin"):
        subprocess.Popen(["open", "-a", "QuickTime Player", req.clip_path])
    elif sys.platform.startswith("win"):
        os.startfile(req.clip_path)
    else:
        subprocess.Popen(["xdg-open", req.clip_path])
    return {"status": "success", "player": "os-default"}
