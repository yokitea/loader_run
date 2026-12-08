"""The preview scopes WebSocket hub and the progress stream."""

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

_scope_clients = set()
_latest_scope_frame = None


@router.websocket("/ws/scopes")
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

@router.post("/api/scopes/close")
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

@router.websocket("/ws/progress")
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
