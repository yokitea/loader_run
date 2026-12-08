"""Transcode: the proxy/master workers and the endpoints that start them."""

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


@router.post("/api/transcode", dependencies=[Depends(verify_license_access)])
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

@router.post("/api/transcode/cancel")
def cancel_transcode(req: CancelRequest):
    if req.job_id in job_cancel_events:
        job_cancel_events[req.job_id].set()
        return {"status": "cancelled"}
    return {"status": "not_found"}

@router.post("/api/transcode/preview_stills")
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

@router.post("/api/transcode_single")
async def start_transcode_single(req: TranscodeSingleRequest, background_tasks: BackgroundTasks):
    job_id = str(uuid.uuid4())
    job_progress[job_id] = {"status": "pending", "progress": 0}
    background_tasks.add_task(run_transcode_single, job_id, req)
    return {"job_id": job_id}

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
                elif project_type == "series":
                    proxy_base_parts.append("_inbox")
                    stills_base_parts.append("_inbox")
                    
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
                c_mode = None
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
                            
                # Fallback 1: global LUT 1 if card-level LUT is not explicitly set (and c_mode is not explicitly 'none')
                if not embedded_lut_path and lut and c_mode != "none":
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
                elif project_type == "series":
                    proxy_base_parts.append("_inbox")
                    stills_base_parts.append("_inbox")
                    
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
