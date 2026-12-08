"""Delivery and organised-folder exports, plus the auto-sync worker."""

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


@router.post("/api/export_organized")
def start_export_organized(req: FcpExportRequest, background_tasks: BackgroundTasks):
    job_id = f"export_{int(time.time())}"
    job_progress[job_id] = {"status": "running", "progress": 0, "description": "Initializing Export..."}
    background_tasks.add_task(run_export_organized_task, job_id, req)
    return {"job_id": job_id}

@router.post("/api/export_delivery")
def start_export_delivery(req: ExportDeliveryRequest, background_tasks: BackgroundTasks):
    job_id = f"export_delivery_{int(time.time())}"
    job_progress[job_id] = {"status": "running", "progress": 0, "description": "Initializing Export Delivery..."}
    background_tasks.add_task(run_export_delivery_task, job_id, req)
    return {"job_id": job_id}

def run_export_organized_task(job_id: str, req: FcpExportRequest):
    PowerAssertionGuard.acquire(f"Organized Export {job_id}")
    try:
        job_progress[job_id] = {"status": "running", "progress": 10, "description": "Preparing export data..."}
        
        metadata_path = os.path.join(req.dest_dir, "metadata.json")
        if not os.path.exists(metadata_path):
            raise Exception("metadata.json not found")
            
        data = load_metadata_safe(req.dest_dir, "metadata.json")
        
        # Update project metadata with current UI values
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
        
        if req.clips is not None:
            # Smart Merge: Only update fields that the user can edit in the UI.
            # This protects backend paths (like still_paths) from being overwritten by stale UI state.
            # Map by ID first, fallback to name
            ui_clips_map = {c.get("id") or c["name"]: c for c in req.clips}
            for c in data["clips"]:
                key = c.get("id") or c["name"]
                if key in ui_clips_map:
                    ui_clip = ui_clips_map[key]
                    c["card"] = ui_clip.get("card", c.get("card", ""))
                    c["scene"] = ui_clip.get("scene", c.get("scene", ""))
                    c["shot"] = ui_clip.get("shot", c.get("shot", ""))
                    c["isolate_shot"] = ui_clip.get("isolate_shot", c.get("isolate_shot", False))
                    c["take"] = ui_clip.get("take", c.get("take", ""))
                    c["rating"] = ui_clip.get("rating", c.get("rating", ""))
                    c["notes"] = ui_clip.get("notes", c.get("notes", ""))
                    c["is_ot"] = ui_clip.get("is_ot", c.get("is_ot", False))
                    c["int_ext"] = ui_clip.get("int_ext", c.get("int_ext", ""))
                    c["location"] = ui_clip.get("location", c.get("location", ""))
                    c["episode"] = ui_clip.get("episode", c.get("episode", ""))
                    c["shoot_date"] = ui_clip.get("shoot_date", c.get("shoot_date", ""))
                    c["camera"] = ui_clip.get("camera", c.get("camera", ""))
        # Save back to file
        save_metadata_atomic(req.dest_dir, data, "metadata.json")
            
        clips = data.get("clips", [])
        if not clips:
            raise Exception("No clips found")
            
        import shutil
        prefix = get_canonical_project_prefix(req.dest_dir, pm, req.project_prefix)
        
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
                    
            scene = str(c.get("scene", "")).strip().replace("/", "-").replace("\\", "-")
            shot = str(c.get("shot", "")).strip().replace("/", "-").replace("\\", "-")
            isolate = c.get("isolate_shot", False)
            episode = str(c.get("episode", "")).strip().replace("/", "-").replace("\\", "-")
            
            # Use original prefix if this is a moved clip, otherwise use current project's prefix
            clip_prefix = c.get("original_prefix") or prefix
            
            # Build subfolder hierarchy: Card -> Episode (if series) -> Scene
            project_type_val = req.project_type or pm.get("project_type", "movie")
            if project_type_val == "series" and episode:
                ep_clean = str(episode).strip()
                if ep_clean.startswith("Episode_"):
                    ep_folder = ep_clean
                elif ep_clean.startswith("Eps_"):
                    ep_folder = f"Episode_{ep_clean[4:]}"
                else:
                    ep_folder = f"Episode_{ep_clean}"
                c["episode_folder"] = ep_folder
            else:
                ep_folder = None
                c["episode_folder"] = None
                
            scene_parts = []
            if scene:
                scene_name = f"{clip_prefix}_Scene_{scene}" if clip_prefix else f"Scene_{scene}"
                scene_parts.append(scene_name)
                if shot and isolate:
                    shot_name = f"{clip_prefix}_Shot_{shot}" if clip_prefix else f"Shot_{shot}"
                    scene_parts.append(shot_name)
            scene_subfolder = os.path.join(*scene_parts) if scene_parts else "_inbox"
            card_folder = f"{clip_prefix}_{card}" if clip_prefix and not card.startswith(clip_prefix) else card
            
            raw_base = os.path.join(req.dest_dir, "ingested_raw")
            proxy_base = os.path.join(req.dest_dir, "proxies")
            stills_base = os.path.join(req.dest_dir, "stills")

            def move_file(current_path, base_dir, card_dir, ep_dir, end_subfolder):
                if not current_path:
                    return current_path
                
                parts = [base_dir]
                if card_dir:
                    parts.append(card_dir)
                if ep_dir:
                    parts.append(ep_dir)
                if end_subfolder:
                    parts.append(end_subfolder)
                target_dir = os.path.join(*parts)
                
                if not os.path.exists(current_path):
                    # Check if file is already inside card_dir (STRICT CARD ISOLATION — NEVER scan across other cards!)
                    filename_only = os.path.basename(current_path)
                    card_search_dir = os.path.join(base_dir, card_dir) if card_dir else base_dir
                    if os.path.exists(card_search_dir):
                        for root_check, _, files_check in os.walk(card_search_dir):
                            if filename_only in files_check:
                                current_path = os.path.join(root_check, filename_only)
                                break

                if not os.path.exists(current_path):
                    return current_path
                
                filename = os.path.basename(current_path)
                target_path = os.path.join(target_dir, filename)
                
                if os.path.abspath(current_path) != os.path.abspath(target_path):
                    os.makedirs(target_dir, exist_ok=True)
                    try:
                        if os.path.exists(target_path):
                            if os.path.abspath(current_path) != os.path.abspath(target_path):
                                os.remove(target_path)
                        shutil.move(current_path, target_path)
                        return target_path
                    except Exception as e:
                        print(f"Error moving {current_path} to {target_path}: {e}")
                        return current_path
                return target_path
                
            # Move RAW -> ingested_raw/[CARD]/[Episode_X]/[Scene]/
            if c.get("ingested_path"):
                c["ingested_path"] = move_file(c["ingested_path"], raw_base, card_folder, ep_folder, scene_subfolder)
                
            # Move Proxy -> proxies/[CARD]/[Episode_X]/[Scene]/
            if c.get("proxy_path"):
                if c.get("renamed_to"):
                    c["proxy_path"] = move_file(c["proxy_path"], proxy_base, card_folder, ep_folder, "")
                else:
                    c["proxy_path"] = move_file(c["proxy_path"], proxy_base, card_folder, ep_folder, scene_subfolder)
                c["proxy_path_symlink"] = None
                
            # Move Stills -> stills/[CARD]/[Episode_X]/[Scene]/
            for dict_key in ["still_paths", "preview_still_paths"]:
                if c.get(dict_key) and isinstance(c[dict_key], dict):
                    for k, p in list(c[dict_key].items()):
                        if p:
                            c[dict_key][k] = move_file(p, stills_base, card_folder, ep_folder, scene_subfolder)

            for key in ["still_path", "preview_still_path", "ingest_still_path"]:
                if c.get(key):
                    c[key] = move_file(c[key], stills_base, card_folder, ep_folder, scene_subfolder)

        # ── CONSOLIDATE UN-PREFIXED SCENE FOLDERS (e.g. Scene_4 -> BM_Scene_4) ──
        if prefix:
            for _tree in ["proxies", "stills"]:
                _tree_root = os.path.join(req.dest_dir, _tree)
                if os.path.isdir(_tree_root):
                    for _card_dir in os.listdir(_tree_root):
                        _card_path = os.path.join(_tree_root, _card_dir)
                        if os.path.isdir(_card_path) and not _card_dir.startswith("."):
                            for _item in os.listdir(_card_path):
                                if _item.startswith("Scene_"):
                                    _sc_num = _item[6:]
                                    _target_sc_name = f"{prefix}_Scene_{_sc_num}"
                                    _src_sc_dir = os.path.join(_card_path, _item)
                                    _dst_sc_dir = os.path.join(_card_path, _target_sc_name)
                                    if os.path.isdir(_src_sc_dir):
                                        os.makedirs(_dst_sc_dir, exist_ok=True)
                                        for _sf in os.listdir(_src_sc_dir):
                                            _src_f = os.path.join(_src_sc_dir, _sf)
                                            _dst_f = os.path.join(_dst_sc_dir, _sf)
                                            if not os.path.exists(_dst_f):
                                                shutil.move(_src_f, _dst_f)
                                            else:
                                                try: os.remove(_src_f)
                                                except Exception: pass
                                        try:
                                            os.rmdir(_src_sc_dir)
                                        except Exception:
                                            pass

        # Save metadata again since paths have changed
        data["clips"] = clips
        save_metadata_atomic(req.dest_dir, data, "metadata.json")
        
        # ── AUTO-PRUNE _inbox KOSONG SETELAH METADATA UPDATE ──
        try:
            from cli.utils import prune_empty_directories
            for _tree in ["proxies", "stills"]:
                _tree_root = os.path.join(req.dest_dir, _tree)
                if os.path.isdir(_tree_root):
                    for _card_dir in os.listdir(_tree_root):
                        _inbox_dir = os.path.join(_tree_root, _card_dir, "_inbox")
                        if os.path.isdir(_inbox_dir):
                            prune_empty_directories(_inbox_dir)
                            try:
                                if not os.listdir(_inbox_dir):
                                    os.rmdir(_inbox_dir)
                            except Exception:
                                pass
        except Exception as _pe:
            print(f"Notice: _inbox prune after update_metadata: {_pe}")
            
        project_metadata = data.get("project_metadata", {})
        
        audio_clips = []
        audio_metadata_path = os.path.join(req.dest_dir, "audio_metadata.json")
        if os.path.exists(audio_metadata_path):
            with open(audio_metadata_path, "r") as f:
                audio_data = json.load(f)
                audio_clips = audio_data.get("clips", [])

        # Setup standard output directories
        root_reports_dir = os.path.join(req.dest_dir, "reports")
        pdf_reports_dir = os.path.join(root_reports_dir, "PDF")
        csv_reports_dir = os.path.join(root_reports_dir, "CSV")
        nle_exports_dir = os.path.join(root_reports_dir, "NLE")
        html_reports_dir = os.path.join(root_reports_dir, "HTML")
        root_xml_dir = os.path.join(req.dest_dir, "export_xml")
        root_davinci_dir = os.path.join(req.dest_dir, "davinci_project")
        
        for d in [root_reports_dir, pdf_reports_dir, csv_reports_dir, nle_exports_dir, html_reports_dir, root_xml_dir, root_davinci_dir]:
            os.makedirs(d, exist_ok=True)

        # 1. Global NLE Timelines
        export_edl(clips, os.path.join(nle_exports_dir, "timeline.edl"))
        export_edl(clips, os.path.join(root_xml_dir, "timeline.edl"))
        export_ale(clips, os.path.join(nle_exports_dir, "metadata.ale"), project_metadata)
        export_ale(clips, os.path.join(root_xml_dir, "metadata.ale"), project_metadata)
        export_fcpxml(clips, os.path.join(nle_exports_dir, "timeline_ok.fcpxml"), ok_only=True, audio_clips_data=audio_clips)
        export_fcpxml(clips, os.path.join(root_xml_dir, "timeline_ok.fcpxml"), ok_only=True, audio_clips_data=audio_clips)
        export_fcpxml(clips, os.path.join(nle_exports_dir, "timeline_all.fcpxml"), ok_only=False, audio_clips_data=audio_clips)
        export_fcpxml(clips, os.path.join(root_xml_dir, "timeline_all.fcpxml"), ok_only=False, audio_clips_data=audio_clips)
        export_premiere_xml(clips, os.path.join(nle_exports_dir, "timeline_ok.xml"), ok_only=True, audio_clips_data=audio_clips)
        export_premiere_xml(clips, os.path.join(root_xml_dir, "timeline_ok.xml"), ok_only=True, audio_clips_data=audio_clips)
        export_premiere_xml(clips, os.path.join(nle_exports_dir, "timeline_all.xml"), ok_only=False, audio_clips_data=audio_clips)
        export_premiere_xml(clips, os.path.join(root_xml_dir, "timeline_all.xml"), ok_only=False, audio_clips_data=audio_clips)

        # 2. Global Reports (HTML, PDF, CSV)
        export_html_report(clips, os.path.join(html_reports_dir, "shoot_list_report.html"), project_metadata)
        export_html_editor_report(clips, os.path.join(html_reports_dir, "shoot_list_report_editor.html"), project_metadata)
        from cli.exporters import export_gallery_report, export_csv
        export_gallery_report(clips, os.path.join(html_reports_dir, "gallery_report.html"), project_metadata)
        export_csv(clips, os.path.join(csv_reports_dir, "DIT_Report.csv"), project_metadata)
        export_csv(clips, os.path.join(csv_reports_dir, "Editor_Scene_Report.csv"), project_metadata)
        try:
            export_pdf_report(clips, os.path.join(pdf_reports_dir, "DIT_Report.pdf"), project_metadata)
        except Exception as e:
            print(f"Warning: PDF export failed: {e}")
        try:
            export_pdf_editor_report(clips, os.path.join(pdf_reports_dir, "Editor_Scene_Report.pdf"), project_metadata)
        except Exception as e:
            print(f"Warning: Editor PDF export failed: {e}")
            
        for stray_f in os.listdir(root_reports_dir):
            if stray_f.endswith((".pdf", ".html", ".csv", ".edl", ".xml", ".fcpxml")):
                stray_p = os.path.join(root_reports_dir, stray_f)
                if os.path.isfile(stray_p):
                    try:
                        os.remove(stray_p)
                    except Exception:
                        pass

        # 3. Series Per-Episode Reports & Timelines (if Series)
        if req.project_type == "series":
            episodes = {}
            for c in clips:
                ep = c.get("episode_folder")
                if not ep:
                    continue
                if ep not in episodes:
                    episodes[ep] = []
                episodes[ep].append(c)

            for ep_folder, ep_clips in episodes.items():
                export_fcpxml(ep_clips, os.path.join(nle_exports_dir, f"{ep_folder}_timeline_ok.fcpxml"), ok_only=True, audio_clips_data=audio_clips)
                export_fcpxml(ep_clips, os.path.join(nle_exports_dir, f"{ep_folder}_timeline_all.fcpxml"), ok_only=False, audio_clips_data=audio_clips)
                export_html_report(ep_clips, os.path.join(html_reports_dir, f"{ep_folder}_shoot_list_report.html"), project_metadata)
                export_csv(ep_clips, os.path.join(csv_reports_dir, f"{ep_folder}_DIT_Report.csv"), project_metadata)
                try:
                    export_pdf_report(ep_clips, os.path.join(pdf_reports_dir, f"{ep_folder}_DIT_Report.pdf"), project_metadata)
                except Exception as e:
                    print(f"Warning: Episode PDF export failed for {ep_folder}: {e}")

        # Cleanup any empty legacy / orphan directories in ingested_raw, proxies, stills, ingested_audio, and root
        try:
            from cli.utils import prune_empty_directories
            prune_empty_directories(os.path.join(req.dest_dir, "ingested_raw"))
            prune_empty_directories(os.path.join(req.dest_dir, "proxies"))
            prune_empty_directories(os.path.join(req.dest_dir, "stills"))
            prune_empty_directories(os.path.join(req.dest_dir, "ingested_audio"))
            prune_empty_directories(req.dest_dir, protected_names={"ingested_raw", "ingested_audio", "proxies", "stills", "reports", "davinci_project", "export_xml"})
        except Exception as e:
            print(f"Notice: Orphan folder cleanup error: {e}")

        job_progress[job_id] = {"status": "running", "progress": 99, "description": "Flushing OS buffer to external storage (Hardware Sync)..."}
        update_global_io("flushing", "Organize", "Flushing OS buffer to storage...", 99)
        safe_hardware_sync()
        update_global_io("idle")

        job_progress[job_id] = {"status": "completed", "progress": 100, "description": "Export & disk sync completed!"}
        
    except Exception as e:
        update_global_io("idle")
        job_progress[job_id] = {"status": "error", "progress": 0, "description": str(e)}
    finally:
        PowerAssertionGuard.release(f"Organized Export {job_id}")

def run_export_delivery_task(job_id: str, req: ExportDeliveryRequest):
    PowerAssertionGuard.acquire(f"Delivery Export {job_id}")
    try:
        job_progress[job_id] = {"status": "running", "progress": 5, "description": "Preparing Export Delivery..."}
        
        report_req = GenerateReportRequest(
            dest_dir=req.dest_dir,
            report_type=req.report_type,
            report_date=req.report_date,
            episode_filter=req.episode_filter,
            scene_filter=req.scene_filter,
            card_filter=req.card_filter
        )
        date_clips, pm, target_date, tanggal_str = _get_filtered_report_data(report_req)
        
        if not date_clips:
            raise Exception("No clips found for the active filter")
            
        total_clips = len(date_clips)
        processed_clips = 0
        failed_copies = []
        
        # Determine Root Delivery Folder Name & Location
        ep_suffix = f"_Eps{req.episode_filter}" if req.episode_filter else ""
        sc_suffix = f"_Scene_{req.scene_filter}" if req.scene_filter else ""
        card_suffix = f"_Card_{req.card_filter}" if req.card_filter else ""
        if req.report_type == 'daily':
            safe_date = target_date.strftime("%Y-%m-%d") if target_date else (req.report_date or "Daily")
            delivery_root_name = f"DIT_Daily_Report_{safe_date}{ep_suffix}{card_suffix}"
        elif req.report_type == 'editor':
            delivery_root_name = f"Editor_Scene_Report{ep_suffix}{sc_suffix}"
        else:
            delivery_root_name = f"DIT_Report_Global{ep_suffix}{card_suffix}"
            
        delivery_root = os.path.join(req.target_dir, delivery_root_name)
        os.makedirs(delivery_root, exist_ok=True)
        
        from cli.exporters import export_pdf_report, export_pdf_editor_report, export_pdf_daily_report, export_fcpxml, export_premiere_xml, get_best_still
                
        def _heal_path(p):
            if not p: return ""
            if os.path.exists(p): return p
            parts = p.replace('\\', '/').split('/')
            for marker in ['_inbox', 'ingested_raw', 'proxies', 'stills', 'ingested_audio']:
                if marker in parts:
                    idx = parts.index(marker)
                    full1 = os.path.join(req.dest_dir, '/'.join(parts[idx:]))
                    if os.path.exists(full1): return full1
                    if idx > 0:
                        full2 = os.path.join(req.dest_dir, '/'.join(parts[idx-1:]))
                        if os.path.exists(full2): return full2
            return p

        def _find_proxy_file(clip, project_dir):
            for k in ["proxy_path", "transcoded_path", "proxy_path_symlink"]:
                cand = _heal_path(clip.get(k))
                if cand and os.path.exists(cand):
                    return cand
            # Deep fallback in proxies directory
            proxies_dir = os.path.join(project_dir, "proxies")
            if os.path.exists(proxies_dir):
                raw_name = clip.get("name", "")
                raw_base = os.path.splitext(raw_name)[0]
                card = clip.get("card", "")
                card_dir = os.path.join(proxies_dir, card)
                search_dirs = [card_dir, proxies_dir] if os.path.exists(card_dir) else [proxies_dir]
                for s_dir in search_dirs:
                    for root, _, files in os.walk(s_dir):
                        for f in files:
                            if f.lower().endswith(('.mov', '.mp4', '.mkv', '.m4v')):
                                f_base = os.path.splitext(f)[0]
                                if f_base == raw_base or f_base == f"{raw_base}_Proxy" or f"_{raw_base}_" in f"_{f_base}_" or f_base.startswith(f"{raw_base}_") or f_base.endswith(f"_{raw_base}"):
                                    return os.path.join(root, f)
            return None

        def _find_stills_files(clip, project_dir):
            stills_found = []
            best_still = get_best_still(clip, project_dir)
            if best_still and os.path.exists(best_still):
                stills_found.append(best_still)
            for k in ["still_path", "ingest_still_path", "preview_still_path"]:
                cand = _heal_path(clip.get(k))
                if cand and os.path.exists(cand) and cand not in stills_found:
                    stills_found.append(cand)
            if isinstance(clip.get("still_paths"), dict):
                for sp in clip["still_paths"].values():
                    if sp:
                        h_sp = _heal_path(sp)
                        if h_sp and os.path.exists(h_sp) and h_sp not in stills_found:
                            stills_found.append(h_sp)
            if not stills_found:
                stills_dir = os.path.join(project_dir, "stills")
                if os.path.exists(stills_dir):
                    raw_name = clip.get("name", "")
                    raw_base = os.path.splitext(raw_name)[0]
                    for root, _, files in os.walk(stills_dir):
                        for f in files:
                            if f.lower().endswith(('.jpg', '.jpeg', '.png')):
                                f_base = os.path.splitext(f)[0]
                                if raw_base in f_base:
                                    cand = os.path.join(root, f)
                                    if cand not in stills_found:
                                        stills_found.append(cand)
            return stills_found

        def _safe_copy_file(src, dst):
            if not src or not os.path.exists(src):
                raise FileNotFoundError(f"Source file not found: {src}")
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            try:
                if os.path.isdir(src):
                    if os.path.exists(dst):
                        shutil.rmtree(dst)
                    shutil.copytree(src, dst)
                else:
                    shutil.copy2(src, dst)
                    if os.path.getsize(src) > 0 and os.path.getsize(dst) == 0:
                        try:
                            os.remove(dst)
                        except Exception:
                            pass
                        raise IOError(f"Copied file resulted in 0 bytes (disk full or write error): {dst}")
            except Exception as copy_err:
                if os.path.exists(dst) and not os.path.isdir(dst):
                    try:
                        if os.path.getsize(dst) == 0:
                            os.remove(dst)
                    except Exception:
                        pass
                raise copy_err

        # Pre-flight Disk Space Validation
        def _get_path_size(p):
            if not p or not os.path.exists(p): return 0
            if os.path.isdir(p):
                total_sz = 0
                for root, _, files in os.walk(p):
                    for f in files:
                        fp = os.path.join(root, f)
                        try: total_sz += os.path.getsize(fp)
                        except Exception: pass
                return total_sz
            try:
                return os.path.getsize(p)
            except Exception:
                return 0

        estimated_bytes = 0
        for c in date_clips:
            if req.copy_raw:
                raw_cand = c.get("path") or c.get("ingested_path") or c.get("original_path")
                s_raw = _heal_path(raw_cand)
                estimated_bytes += _get_path_size(s_raw)
            if req.copy_proxy:
                s_proxy = _find_proxy_file(c, req.dest_dir)
                estimated_bytes += _get_path_size(s_proxy)
            if req.copy_stills:
                for s_st in _find_stills_files(c, req.dest_dir):
                    estimated_bytes += _get_path_size(s_st)

        # Allow 50MB extra overhead for reports and XMLs
        estimated_bytes += 50 * 1024 * 1024

        try:
            shuttle_usage = shutil.disk_usage(req.target_dir)
            if shuttle_usage.free < estimated_bytes:
                def _fmt_sz(b):
                    for u in ['B', 'KB', 'MB', 'GB', 'TB']:
                        if b < 1024: return f"{b:.2f} {u}"
                        b /= 1024
                    return f"{b:.2f} PB"
                raise Exception(f"Insufficient disk space on shuttle drive! Required: ~{_fmt_sz(estimated_bytes)}, Available: {_fmt_sz(shuttle_usage.free)}")
        except Exception as space_err:
            if "Insufficient disk space" in str(space_err):
                raise space_err

        import copy
        report_clips = copy.deepcopy(date_clips)

        for idx, c in enumerate(date_clips):
            processed_clips += 1
            progress = 10 + int((processed_clips / total_clips) * 75)
            job_progress[job_id] = {"status": "running", "progress": progress, "description": f"Copying {processed_clips}/{total_clips}..."}
            
            rep_clip = report_clips[idx]
            ep = c.get("episode", "")
            sc = c.get("scene", "")
            sh = c.get("shot", "")
            card = c.get("card", "Unknown_Card")
            
            # Standard Sub-parts hierarchy matching preview: [Episode_XX /] Scene_XX
            sub_parts = []
            if (pm.get("project_type") == "series" or req.episode_filter) and ep:
                ep_clean = str(ep).strip()
                ep_name = ep_clean if ep_clean.startswith("Episode_") else f"Episode_{ep_clean}"
                sub_parts.append(ep_name)
            if sc:
                sub_parts.append(f"Scene_{sc}")
            else:
                sub_parts.append("No_Scene")

            # Canonical tree per preview: {delivery_root}/{card}/{sub_parts}/(RAW|PROXY|STILLS)
            scene_folder = os.path.join(delivery_root, card, *sub_parts)
            raw_folder = os.path.join(scene_folder, "RAW")
            proxy_folder = os.path.join(scene_folder, "PROXY")
            stills_folder = os.path.join(scene_folder, "STILLS")

            # 1. Copy RAW
            if req.copy_raw:
                raw_candidate = c.get("path") or c.get("ingested_path") or c.get("original_path")
                src_raw = _heal_path(raw_candidate)
                if src_raw and os.path.exists(src_raw):
                    try:
                        dest_raw = os.path.join(raw_folder, os.path.basename(src_raw))
                        _safe_copy_file(src_raw, dest_raw)
                    except Exception as e:
                        failed_copies.append(f"RAW '{c.get('name')}': {e}")
                        print(f"Failed to copy raw {src_raw}: {e}")

            # 2. Copy PROXY (with auto-rename support and subfolder structure)
            if req.copy_proxy:
                src_proxy = _find_proxy_file(c, req.dest_dir)
                if src_proxy and os.path.exists(src_proxy):
                    try:
                        os.makedirs(proxy_folder, exist_ok=True)
                        if req.rename_proxy:
                            c["_project_title"] = pm.get("project_title") or ""
                            c["_project_prefix"] = pm.get("project_prefix") or pm.get("project_code") or ""
                            c["_episode"] = c.get("episode") or pm.get("episode") or ""
                            template = req.rename_template or None
                            new_proxy_basename = generate_proxy_filename(c, True, suffix="_Proxy", template=template)
                            ext = os.path.splitext(src_proxy)[1]
                            dest_proxy = os.path.join(proxy_folder, f"{new_proxy_basename}{ext}")
                            rep_clip["renamed_to"] = f"{new_proxy_basename}{ext}"
                            rep_clip["proxy_filename"] = f"{new_proxy_basename}{ext}"
                        else:
                            dest_proxy = os.path.join(proxy_folder, os.path.basename(src_proxy))
                            
                        rep_clip["proxy_path"] = dest_proxy
                            
                        # Clean up stale proxy for this clip in target destination
                        raw_clip_base = os.path.splitext(c.get("name", ""))[0]
                        if raw_clip_base and os.path.exists(proxy_folder):
                            for f_p in os.listdir(proxy_folder):
                                f_p_base, _ = os.path.splitext(f_p)
                                if raw_clip_base == f_p_base or f"_{raw_clip_base}_" in f"_{f_p_base}_" or f"_{raw_clip_base}" in f_p_base or f"{raw_clip_base}_" in f_p_base:
                                    old_p_path = os.path.join(proxy_folder, f_p)
                                    if os.path.abspath(old_p_path) != os.path.abspath(dest_proxy):
                                        try:
                                            os.remove(old_p_path)
                                        except Exception:
                                            pass
                        
                        _safe_copy_file(src_proxy, dest_proxy)
                    except Exception as e:
                        failed_copies.append(f"Proxy '{c.get('name')}': {e}")
                        print(f"Failed to copy proxy {src_proxy}: {e}")

            # 3. Copy STILLS (with auto-rename descriptor support)
            if req.copy_stills:
                stills_files = _find_stills_files(c, req.dest_dir)
                if stills_files:
                    try:
                        os.makedirs(stills_folder, exist_ok=True)
                        first_dest_still = None
                        for s_src in stills_files:
                            if req.rename_proxy:
                                c["_project_title"] = pm.get("project_title") or ""
                                c["_project_prefix"] = pm.get("project_prefix") or pm.get("project_code") or ""
                                c["_episode"] = c.get("episode") or pm.get("episode") or ""
                                new_still_basename = generate_proxy_filename(c, True, suffix="", template=req.rename_template or None)
                                s_ext = os.path.splitext(s_src)[1]
                                s_base = os.path.splitext(os.path.basename(s_src))[0]
                                descriptor = ""
                                for tag in ["_Still_LUT1", "_Still_LUT2", "_Still_LOG", "_RawThumb", "_Still"]:
                                    if tag in s_base:
                                        descriptor = tag
                                        break
                                dest_still = os.path.join(stills_folder, f"{new_still_basename}{descriptor}{s_ext}")
                            else:
                                dest_still = os.path.join(stills_folder, os.path.basename(s_src))
                                
                            _safe_copy_file(s_src, dest_still)
                            if not first_dest_still:
                                first_dest_still = dest_still
                                
                        if first_dest_still:
                            rep_clip["still_path"] = first_dest_still
                            rep_clip["ingest_still_path"] = first_dest_still
                    except Exception as se:
                        failed_copies.append(f"Stills '{c.get('name')}': {se}")
                        print(f"Failed to copy stills for {c.get('name')}: {se}")

        if failed_copies:
            raise Exception(f"Failed to copy {len(failed_copies)} asset(s): " + "; ".join(failed_copies[:3]))

        # 4. Generate the PDF Report at the root of the delivery folder with renamed clip names!
        job_progress[job_id] = {"status": "running", "progress": 90, "description": "Generating Delivery Report PDF..."}
        try:
            pdf_filename = f"{delivery_root_name}.pdf"
            pdf_path = os.path.join(delivery_root, pdf_filename)
            if req.report_type == 'daily':
                export_pdf_daily_report(report_clips, pdf_path, pm, target_date)
            elif req.report_type == 'editor':
                export_pdf_editor_report(report_clips, pdf_path, pm)
            else:
                export_pdf_report(report_clips, pdf_path, pm)
        except Exception as e:
            print(f"Failed to generate delivery report PDF: {e}")

        # 5. Generate NLE Conforming XMLs inside NLE_Timeline/ with renamed clip names!
        if req.copy_nle:
            try:
                nle_dir = os.path.join(delivery_root, "NLE_Timeline")
                os.makedirs(nle_dir, exist_ok=True)
                export_fcpxml(report_clips, os.path.join(nle_dir, f"{delivery_root_name}.fcpxml"), False)
                export_premiere_xml(report_clips, os.path.join(nle_dir, f"{delivery_root_name}.xml"), False)
            except Exception as e:
                print(f"Failed to generate NLE conforming timelines: {e}")
            
        job_progress[job_id] = {"status": "completed", "progress": 100, "description": "Delivery Export completed!"}
    except Exception as e:
        job_progress[job_id] = {"status": "error", "progress": 0, "description": str(e)}
    finally:
        PowerAssertionGuard.release(f"Delivery Export {job_id}")

@router.post("/api/sync/auto")
def auto_sync_audio(req: SyncAutoRequest, background_tasks: BackgroundTasks):
    job_id = f"sync_{int(time.time())}"
    job_progress[job_id] = {"status": "running", "progress": 0, "description": "Initializing Sync..."}
    background_tasks.add_task(run_auto_sync, job_id, req.dest_dir, req.pairs)
    return {"job_id": job_id}

def run_auto_sync(job_id: str, dest_dir: str, pairs: list):
    PowerAssertionGuard.acquire(f"Audio Sync {job_id}")
    try:
        import os
        import json
        import time
        import glob
        import shutil
        from api.sync_engine import sync_clip
        
        job_progress[job_id] = {"status": "running", "progress": 0, "description": "Initializing sync...", "errors": []}
        
        metadata_path = os.path.join(dest_dir, "metadata.json")
        audio_dir = os.path.join(dest_dir, "ingested_audio")
        
        if not os.path.exists(metadata_path):
            raise Exception("No clips found to sync (metadata.json missing)")
            
        wav_files = []
        if os.path.exists(audio_dir):
            for root, _, files in os.walk(audio_dir):
                for f in files:
                    if f.lower().endswith(".wav"):
                        wav_files.append(os.path.join(root, f))
                    
        if not wav_files:
            raise Exception("No WAV files found in ingested_audio")
            
        data = load_metadata_safe(dest_dir, "metadata.json")
        clips = data.get("clips", [])
            
        synced_count = 0
        tmp_dir = os.path.join(dest_dir, "tmp_sync")
        
        unmatched_clips = []
        error_clips = []
        synced_clips = []
        
        for idx, clip in enumerate(clips):
            job_progress[job_id]["progress"] = (idx / max(len(clips), 1)) * 100
            
            clip_name = clip.get("name", "Unknown")
            
            if not str(clip.get("ingested_path", "")).lower().endswith((".mp4", ".mov", ".mxf")):
                continue
                
            video_path = clip.get("ingested_path")
            if not video_path or not os.path.exists(video_path):
                continue
                
            valid_wavs = wav_files
            if pairs:
                video_card = clip.get("card", "")
                matching_audio_cards = [p.get("audio_card") for p in pairs if p.get("video_card") == video_card]
                if not matching_audio_cards:
                    continue
                valid_wavs = [w for w in wav_files if any(ac in w for ac in matching_audio_cards)]
                
            if not valid_wavs:
                unmatched_clips.append({"clip": clip_name})
                continue

            job_progress[job_id]["description"] = f"Syncing {clip_name}..."
                
            best_offset = None
            best_confidence = 0
            best_wav = None
            clip_has_error = False
            
            for wav in valid_wavs:
                try:
                    result = sync_clip(video_path, wav, tmp_dir)
                    if result:
                        if len(result) == 3:
                            offset, confidence, _ = result
                        else:
                            offset, confidence = result
                    else:
                        offset, confidence = None, 0
                        
                    if offset is not None and confidence > best_confidence:
                        best_confidence = confidence
                        best_offset = offset
                        best_wav = wav
                except Exception as e:
                    clip_has_error = True
                    err_msg = f"Error on {clip_name} with {os.path.basename(wav)}: {str(e)}"
                    print(err_msg)
                    error_clips.append({"clip": clip_name, "reason": err_msg})
                    
            if best_wav and best_confidence > 0.05:
                clip["sync_audio_path"] = best_wav
                clip["sync_offset"] = best_offset
                synced_clips.append({"clip": clip_name, "wav": os.path.basename(best_wav)})
                synced_count += 1
            else:
                if not clip_has_error:
                    unmatched_clips.append({"clip": clip_name})
                
        data["clips"] = clips
        if error_clips or unmatched_clips or synced_clips:
            data["sync_report"] = {
                "synced_clips": synced_clips,
                "unmatched_clips": unmatched_clips,
                "error_clips": error_clips
            }
            
        save_metadata_atomic(dest_dir, data, "metadata.json")
            
        if os.path.exists(tmp_dir):
            shutil.rmtree(tmp_dir, ignore_errors=True)
            
        final_msg = f"Sync completed! {synced_count} clips synced."
        if error_clips:
            final_msg += f" ({len(error_clips)} errors)"
            
        job_progress[job_id]["progress"] = 100
        job_progress[job_id]["status"] = "completed"
        job_progress[job_id]["description"] = final_msg
        job_progress[job_id]["result"] = {
            "synced_clips": synced_clips,
            "unmatched_clips": unmatched_clips,
            "error_clips": error_clips
        }
        
    except Exception as e:
        job_progress[job_id] = {"status": "error", "progress": 0, "description": str(e), "result": {"error_clips": [{"clip": "System", "reason": str(e)}]}}
    finally:
        PowerAssertionGuard.release(f"Audio Sync {job_id}")
