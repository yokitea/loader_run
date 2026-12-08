"""Ingest: start, cancel, and the worker that copies a card."""

import os
import sys
import re
import shutil
import json
import asyncio
from fastapi import APIRouter, FastAPI, HTTPException, BackgroundTasks, WebSocket, WebSocketDisconnect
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


@router.post("/api/ingest")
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

@router.post("/api/ingest/cancel/{job_id}")
def cancel_ingest(job_id: str):
    state = job_progress.get(job_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Job not found")
    state["cancel_requested"] = True
    return {"status": "Cancellation requested"}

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
