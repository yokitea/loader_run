"""Project catalog scan and clip moves."""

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


@router.get("/api/database/scan")
def scan_database(project_root: str):
    if not os.path.exists(project_root):
        raise HTTPException(status_code=400, detail="Invalid project root directory")
        
    all_clips = []
    
    # Recursively find all metadata.json
    for root_dir, dirs, files in os.walk(project_root):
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

@router.post("/api/clips/move")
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
    with project_lock(req.source_dir):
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
    with project_lock(req.target_dir):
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
