"""Report generation, export and shell-open endpoints."""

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
from cli.exporters import export_json, export_csv, export_edl, export_html_report, export_html_editor_report, export_fcpxml, export_pdf_report, export_ale, export_pdf_daily_report, export_pdf_editor_report, export_premiere_xml, export_otio, extract_speedflow_3frame_stills, export_speedflow_manifest, export_speedflow_timeline, normalise_episode_folder
import shutil
import atexit
import subprocess
from fastapi import Depends
from cli.license_manager import get_license_status, install_license
from api.project_merger import inspect_project_for_merge, execute_project_merge
from api.routers.resolve import run_resolve
from api.routers.speedflow import run_speedflow_launch

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/api/reports/export")
async def api_export_report(body: ExportReportRequest):
    """Trigger report generation based on report_type."""
    try:
        dest_dir = body.dest_dir
        # Load current project clips if not provided in request
        if not body.clips:
            meta = load_metadata_safe(dest_dir, "metadata.json")
            clips = meta.get("clips", [])
        else:
            clips = body.clips

        pm = {
            "project_title": body.project_title or "",
            "project_type": body.project_type or "movie",
            "director": body.director or "",
            "dop": body.dop or "",
            "ph_studio": body.ph_studio or "",
            "editor": body.editor or "",
            "loader": body.loader or "",
            "shoot_date": body.shoot_date or "",
            "location": body.location or "",
        }

        # Map report types to exporter functions
        reports_dir = os.path.join(dest_dir, "reports")
        
        if body.report_type == "pdf":
            out_path = os.path.join(reports_dir, "PDF", "DIT_Report.pdf")
            export_pdf_report(clips, out_path, pm)
        elif body.report_type == "html":
            out_path = os.path.join(reports_dir, "HTML", "shoot_list_report.html")
            export_html_report(clips, out_path, pm)
        elif body.report_type == "csv":
            out_path = os.path.join(reports_dir, "CSV", "report.csv")
            export_csv(clips, out_path, pm)
        elif body.report_type == "xml_fcp":
            out_path = os.path.join(reports_dir, "NLE", "timeline.fcpxml")
            export_fcpxml(clips, out_path)
        elif body.report_type == "xml_premiere":
            out_path = os.path.join(reports_dir, "NLE", "timeline.xml")
            export_premiere_xml(clips, out_path)
        else:
            raise HTTPException(status_code=400, detail=f"Unsupported report type: {body.report_type}")

        return {"ok": True, "path": out_path}
    except Exception as e:
        logger.error(f"[ReportExport] Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/api/reports/generate_html")
def generate_report_html_endpoint(req: GenerateReportRequest):
    clips, project_metadata, target_date, tanggal_str = _get_filtered_report_data(req)
    reports_dir = _resolve_reports_dir(req.dest_dir, req.episode_filter, project_metadata.get("project_type"))
    html_dir = os.path.join(reports_dir, "HTML")
    os.makedirs(html_dir, exist_ok=True)
    
    ep_suffix = f"_Eps{req.episode_filter}" if req.episode_filter else ""
    sc_suffix = f"_Scene_{req.scene_filter}" if getattr(req, "scene_filter", None) else ""
    card_suffix = f"_Card_{req.card_filter}" if getattr(req, "card_filter", None) else ""
    
    from cli.exporters import export_html_report, export_html_editor_report
    
    if req.report_type == 'global':
        filename = f"preview_global{ep_suffix}{card_suffix}.html"
        output_path = os.path.join(html_dir, filename)
        export_html_report(clips, output_path, project_metadata)
        
    elif req.report_type == 'editor':
        filename = f"preview_editor{ep_suffix}{sc_suffix}.html"
        output_path = os.path.join(html_dir, filename)
        export_html_editor_report(clips, output_path, project_metadata)
        
    elif req.report_type == 'daily':
        safe_date = target_date.strftime("%Y-%m-%d")
        filename = f"preview_daily_{safe_date}{ep_suffix}{sc_suffix}{card_suffix}.html"
        output_path = os.path.join(html_dir, filename)
        export_html_report(clips, output_path, project_metadata, report_title="Daily DIT Report", date_str=tanggal_str)
        
    elif req.report_type == 'gallery':
        from cli.exporters import export_gallery_report
        filename = f"gallery_report{ep_suffix}{sc_suffix}{card_suffix}.html"
        output_path = os.path.join(html_dir, filename)
        export_gallery_report(clips, output_path, project_metadata)
    else:
        raise HTTPException(status_code=400, detail="Unknown report type")
        
    rel_file = os.path.relpath(output_path, req.dest_dir).replace("\\", "/")
    return {"status": "success", "file": rel_file}

@router.post("/api/reports/set_cover")
def set_report_cover(req: SetReportCoverRequest):
    meta = load_metadata_safe(req.dest_dir, "metadata.json")
    if not meta.get("project_metadata"):
        meta["project_metadata"] = {}
    pm = meta["project_metadata"]
    pm["cover_still_path"] = req.cover_still_path
    pm["include_cover"] = req.include_cover
    if "report_covers" not in pm:
        pm["report_covers"] = {}
    if req.report_type:
        pm["report_covers"][req.report_type] = req.cover_still_path
    save_metadata_atomic(req.dest_dir, meta, "metadata.json")
    return {"status": "success", "cover_still_path": req.cover_still_path, "include_cover": req.include_cover}

@router.post("/api/reports/generate_pdf")
def generate_report_pdf_endpoint(req: GenerateReportRequest):
    clips, project_metadata, target_date, tanggal_str = _get_filtered_report_data(req)
    reports_dir = _resolve_reports_dir(req.dest_dir, req.episode_filter, project_metadata.get("project_type"))
    pdf_dir = os.path.join(reports_dir, "PDF")
    os.makedirs(pdf_dir, exist_ok=True)
    
    ep_suffix = f"_Eps{req.episode_filter}" if req.episode_filter else ""
    sc_suffix = f"_Scene_{req.scene_filter}" if getattr(req, "scene_filter", None) else ""
    card_suffix = f"_Card_{req.card_filter}" if getattr(req, "card_filter", None) else ""
    
    # Resolve cover settings
    eff_include_cover = req.include_cover if req.include_cover is not None else project_metadata.get("include_cover", False)
    
    eff_cover_still = req.cover_still_path
    if not eff_cover_still and project_metadata.get("report_covers"):
        eff_cover_still = project_metadata["report_covers"].get(req.report_type)
    if not eff_cover_still:
        eff_cover_still = project_metadata.get("cover_still_path")
    
    from cli.exporters import export_pdf_report, export_pdf_editor_report, export_pdf_daily_report
    
    if req.report_type == 'global':
        filename = f"DIT_Report{ep_suffix}{card_suffix}.pdf"
        output_path = os.path.join(pdf_dir, filename)
        export_pdf_report(clips, output_path, project_metadata, include_cover=eff_include_cover, cover_still_path=eff_cover_still)
        
    elif req.report_type == 'editor':
        filename = f"Editor_Scene_Report{ep_suffix}{sc_suffix}.pdf"
        output_path = os.path.join(pdf_dir, filename)
        export_pdf_editor_report(clips, output_path, project_metadata, include_cover=eff_include_cover, cover_still_path=eff_cover_still)
        
    elif req.report_type == 'daily':
        safe_date = target_date.strftime("%Y-%m-%d")
        filename = f"DIT_Daily_Report_{safe_date}{ep_suffix}{sc_suffix}{card_suffix}.pdf"
        output_path = os.path.join(pdf_dir, filename)
        export_pdf_daily_report(clips, output_path, project_metadata, target_date, include_cover=eff_include_cover, cover_still_path=eff_cover_still)
    else:
        raise HTTPException(status_code=400, detail="Unknown report type")
        
    import subprocess
    try:
        if sys.platform.startswith("darwin"):
            env = os.environ.copy()
            env.pop("DYLD_LIBRARY_PATH", None)
            env.pop("LD_LIBRARY_PATH", None)
            subprocess.run(["open", output_path], env=env)
        elif sys.platform.startswith("win"):
            os.startfile(output_path)
        else:
            subprocess.run(["xdg-open", output_path])
    except Exception as e:
        print(f"Failed to open PDF: {e}")
        
    return {"status": "success", "file": f"PDF/{filename}"}

@router.post("/api/reports/open")
def open_report(req: ReportActionRequest):
    import subprocess
    reports_dir = os.path.join(req.dest_dir, "reports")
    html_dir = os.path.join(reports_dir, "HTML")
    
    def _find_report_file(candidates):
        for c in candidates:
            if os.path.exists(c):
                return c
        return candidates[0] if candidates else ""

    if req.report_type == 'pdf':
        file_path = _find_report_file([os.path.join(reports_dir, "PDF", "DIT_Report.pdf"), os.path.join(reports_dir, "DIT_Report.pdf")])
    elif req.report_type == 'pdf_editor':
        file_path = _find_report_file([os.path.join(reports_dir, "PDF", "Editor_Scene_Report.pdf"), os.path.join(reports_dir, "Editor_Scene_Report.pdf")])
    elif req.report_type == 'pdf_daily':
        import glob
        daily_pdfs = sorted(glob.glob(os.path.join(reports_dir, "PDF", "DIT_Daily_Report_*.pdf")) + glob.glob(os.path.join(reports_dir, "PDF", "DIT_Report_Harian_*.pdf")) + glob.glob(os.path.join(reports_dir, "DIT_Daily_Report_*.pdf")), reverse=True)
        file_path = daily_pdfs[0] if daily_pdfs else os.path.join(reports_dir, "PDF", "DIT_Report.pdf")
    elif req.report_type == 'html_shoot':
        file_path = _find_report_file([os.path.join(html_dir, "shoot_list_report.html"), os.path.join(reports_dir, "shoot_list_report.html")])
    elif req.report_type == 'html_editor':
        file_path = _find_report_file([os.path.join(html_dir, "shoot_list_report_editor.html"), os.path.join(reports_dir, "shoot_list_report_editor.html")])
    elif req.report_type == 'html_daily':
        if req.report_date:
            file_path = _find_report_file([os.path.join(html_dir, f"DIT_Daily_Report_{req.report_date}.html"), os.path.join(reports_dir, f"DIT_Daily_Report_{req.report_date}.html")])
        else:
            import glob
            daily_htmls = sorted(glob.glob(os.path.join(html_dir, "DIT_Daily_Report_*.html")) + glob.glob(os.path.join(html_dir, "DIT_Report_Harian_*.html")) + glob.glob(os.path.join(reports_dir, "DIT_Daily_Report_*.html")), reverse=True)
            file_path = daily_htmls[0] if daily_htmls else os.path.join(html_dir, "DIT_Daily_Report_N_A.html")
    elif req.report_type == 'html_gallery':
        file_path = _find_report_file([os.path.join(html_dir, "gallery_report.html"), os.path.join(reports_dir, "gallery_report.html")])
    elif req.report_type == 'root_folder':
        file_path = req.dest_dir
    elif req.report_type in ['fcpxml', 'fcp', 'xml', 'nle_timeline', 'nle_folder', 'edl', 'ale', 'otio']:
        xml_dir = os.path.join(req.dest_dir, "export_xml")
        nle_dir = os.path.join(req.dest_dir, "reports", "NLE")
        os.makedirs(xml_dir, exist_ok=True)
        os.makedirs(nle_dir, exist_ok=True)
        try:
            data = load_metadata_safe(req.dest_dir, "metadata.json")
            c_list = data.get("clips", [])
            audio_c_list = []
            audio_meta_path = os.path.join(req.dest_dir, "audio_metadata.json")
            if os.path.exists(audio_meta_path):
                a_data = load_metadata_safe(req.dest_dir, "audio_metadata.json")
                audio_c_list = a_data.get("clips", [])
            export_fcpxml(c_list, os.path.join(xml_dir, "timeline_all.fcpxml"), ok_only=False, audio_clips_data=audio_c_list)
            export_fcpxml(c_list, os.path.join(xml_dir, "timeline_ok.fcpxml"), ok_only=True, audio_clips_data=audio_c_list)
            export_premiere_xml(c_list, os.path.join(xml_dir, "timeline_all.xml"), ok_only=False, audio_clips_data=audio_c_list)
            export_premiere_xml(c_list, os.path.join(xml_dir, "timeline_ok.xml"), ok_only=True, audio_clips_data=audio_c_list)
            export_edl(c_list, os.path.join(xml_dir, "timeline.edl"))
            export_ale(c_list, os.path.join(xml_dir, "metadata.ale"), data.get("project_metadata", {}))
            export_otio(c_list, os.path.join(xml_dir, "timeline_ok.otio"), ok_only=True, audio_clips_data=audio_c_list, project_metadata=data.get("project_metadata", {}))
            export_otio(c_list, os.path.join(xml_dir, "timeline_all.otio"), ok_only=False, audio_clips_data=audio_c_list, project_metadata=data.get("project_metadata", {}))
            export_speedflow_manifest(c_list, os.path.join(xml_dir, "speedflow_manifest.json"), data.get("project_metadata", {}))
            
            export_edl(c_list, os.path.join(nle_dir, "timeline.edl"))
            export_ale(c_list, os.path.join(nle_dir, "metadata.ale"), data.get("project_metadata", {}))
            export_otio(c_list, os.path.join(nle_dir, "timeline_ok.otio"), ok_only=True, audio_clips_data=audio_c_list, project_metadata=data.get("project_metadata", {}))
            export_otio(c_list, os.path.join(nle_dir, "timeline_all.otio"), ok_only=False, audio_clips_data=audio_c_list, project_metadata=data.get("project_metadata", {}))
            export_speedflow_manifest(c_list, os.path.join(nle_dir, "speedflow_manifest.json"), data.get("project_metadata", {}))
            # The real timeline, in SF's own schema, where SF opens it.
            export_speedflow_timeline(c_list, os.path.join(req.dest_dir, "speedflow", "timeline.sfproj"), data.get("project_metadata", {}))
        except Exception as e:
            logger.warning(f"Error updating NLE exports in open_report: {e}")

        if req.report_type == 'edl':
            file_path = os.path.join(xml_dir, "timeline.edl")
        elif req.report_type == 'ale':
            file_path = os.path.join(xml_dir, "metadata.ale")
        elif req.report_type == 'otio':
            file_path = os.path.join(xml_dir, "timeline_ok.otio")
        else:
            file_path = xml_dir
    elif req.report_type == 'speedflow':
        return run_speedflow_launch(SpeedflowExportRequest(dest_dir=req.dest_dir, extract_stills=True))
    elif req.report_type == 'davinci':
        return run_resolve(FcpExportRequest(dest_dir=req.dest_dir, target_dir=req.dest_dir))
    else:
        raise HTTPException(status_code=400, detail="Invalid report type")


    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Path not found")
        
    try:
        if sys.platform.startswith("darwin"):
            env = os.environ.copy()
            env.pop("DYLD_LIBRARY_PATH", None)
            env.pop("LD_LIBRARY_PATH", None)
            subprocess.run(["open", file_path], env=env)
        elif sys.platform.startswith("win"):
            os.startfile(file_path)
        else:
            subprocess.run(["xdg-open", file_path])
        return {"status": "success"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/api/reports/copy")
def copy_reports(req: ReportActionRequest):
    if not req.target_dir:
        raise HTTPException(status_code=400, detail="Target directory required")
        
    reports_dir = os.path.join(req.dest_dir, "reports")
    if not os.path.exists(reports_dir):
        raise HTTPException(status_code=404, detail="Reports directory not found")
        
    try:
        import shutil
        import re
        
        folder_name = "LoaderFlow_Reports"
        metadata_path = os.path.join(req.dest_dir, "metadata.json")
        if os.path.exists(metadata_path):
            with open(metadata_path, "r") as f:
                data = json.load(f)
                project_title = data.get("project_metadata", {}).get("project_title", "")
                if project_title:
                    clean_title = re.sub(r'[^a-zA-Z0-9_\-]', '_', project_title)
                    folder_name = f"LoaderFlow_Reports_{clean_title}"
                    
        dest_deliverables = os.path.join(req.target_dir, folder_name)
        
        # If it already exists, remove it first to overwrite
        if os.path.exists(dest_deliverables):
            shutil.rmtree(dest_deliverables)
            
        os.makedirs(dest_deliverables, exist_ok=True)
        
        shutil.copytree(reports_dir, os.path.join(dest_deliverables, "reports"))
        
        # Also copy stills for HTML report portability
        stills_dir = os.path.join(req.dest_dir, "stills")
        if os.path.exists(stills_dir):
            shutil.copytree(stills_dir, os.path.join(dest_deliverables, "stills"))
            
        # Also copy export_xml
        xml_dir = os.path.join(req.dest_dir, "export_xml")
        if os.path.exists(xml_dir):
            shutil.copytree(xml_dir, os.path.join(dest_deliverables, "export_xml"))
            
        # Copy MHL files from the root
        import glob
        mhl_files = glob.glob(os.path.join(req.dest_dir, "*.mhl"))
        for mhl_file in mhl_files:
            shutil.copy2(mhl_file, dest_deliverables)
            
        return {"status": "success", "copied_to": dest_deliverables}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
