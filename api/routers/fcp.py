"""Final Cut Pro hand-off endpoints."""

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


@router.post("/api/export_fcp")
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

@router.post("/api/fcp/send")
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
