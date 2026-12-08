"""Colour engine endpoints: formats, stills, CDL save/export, LUT export, BRAW sidecar."""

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

# ─── Studio Edition: Color Engine ───
try:
    from cli.color_engine.stop_exposure import (
        analyze_still_image, detect_log_format,
        get_supported_formats, ZONE_PALETTE
    )
    from cli.color_engine.cdl_engine import (
        CDLParams, export_cdl_file, export_cube_file, export_braw_sidecar_file,
        load_session_looks, save_session_look, save_session_looks_batch, get_clip_look
    )
    _COLOR_ENGINE_AVAILABLE = True
except ImportError as _ce_err:
    logger.warning(f"[ColorEngine] Module not available: {_ce_err}")
    _COLOR_ENGINE_AVAILABLE = False

router = APIRouter()


@router.get("/api/color/formats")
def color_get_formats():
    """Return list of supported log formats for the dropdown."""
    if not _COLOR_ENGINE_AVAILABLE:
        raise HTTPException(status_code=503, detail="Color Engine module not available")
    return {"formats": get_supported_formats()}

@router.post("/api/color/detect_format")
def color_detect_format(body: DetectFormatRequest):
    """Detect the camera brand, model, and matching log format for a given footage file."""
    path = body.file_path or ""
    # If path doesn't exist, try resolving via dest_dir
    if (not path or not os.path.exists(path)) and body.dest_dir:
        cand = os.path.join(body.dest_dir, path.lstrip("/\\")) if path else ""
        if cand and os.path.exists(cand):
            path = cand
        elif body.clip_name:
            for r, _, files in os.walk(os.path.join(body.dest_dir, "ingested_raw")):
                if body.clip_name in files:
                    path = os.path.join(r, body.clip_name)
                    break
    
    from cli.ingest import detect_camera_details, get_ffprobe_path
    
    # Try with ffprobe data if path exists
    ff_data = None
    if path and os.path.exists(path):
        try:
            ffprobe = get_ffprobe_path()
            r = subprocess.run([ffprobe, "-v", "error", "-show_format", "-show_streams", "-of", "json", path], capture_output=True, text=True, timeout=5)
            if r.stdout:
                ff_data = json.loads(r.stdout)
        except Exception:
            pass
            
    brand, profile, model = detect_camera_details(path or body.clip_name or "", ff_data)
    
    # Map profile & brand to log_format ID
    log_format = ""
    if brand == "SONY" or profile in ["SLOG3", "SLOG2"]:
        log_format = "sony_slog3"
    elif brand == "ARRI" or profile in ["LOGC", "LOGC4"]:
        log_format = "arri_logc4" if (profile == "LOGC4" or "35" in str(model)) else "arri_logc3"
    elif brand == "RED" or profile == "LOG3G10":
        log_format = "red_log3g10"
    elif brand == "BLACKMAGIC" or profile == "BMDFILM":
        log_format = "bmd_gen5"
    elif brand == "CANON" or "CLOG" in profile:
        log_format = "canon_clog3" if "3" in profile else "canon_clog2"
    elif brand == "PANASONIC" or profile == "VLOG":
        log_format = "panasonic_vlog"
    elif brand == "DJI" or "DLOG" in profile:
        log_format = "dji_dlog_m" if "M" in profile else "dji_dlog"
    elif brand == "FUJIFILM" or "FLOG" in profile:
        log_format = "fuji_flog"
        
    # If dest_dir and clip_id/clip_name are provided, backfill metadata.json
    if body.dest_dir and os.path.exists(body.dest_dir) and (body.clip_id or body.clip_name) and brand and brand != "UNKNOWN":
        try:
            with project_lock(body.dest_dir), metadata_lock:
                meta = load_metadata_safe(body.dest_dir, "metadata.json")
                patched = False
                for c in meta.get("clips", []):
                    if (body.clip_id and c.get("id") == body.clip_id) or (body.clip_name and c.get("name") == body.clip_name):
                        if not c.get("camera_brand") or c.get("camera_brand") in ["", "UNKNOWN", "GENERIC"]:
                            c["camera_brand"] = brand
                            c["log_profile"] = profile
                            if model and not c.get("camera_model"):
                                c["camera_model"] = model
                            patched = True
                        break
                if patched:
                    save_metadata_atomic(body.dest_dir, meta, "metadata.json")
        except Exception as e:
            logger.warning(f"Could not update metadata during detect_format: {e}")
            
    return {
        "ok": True,
        "log_format": log_format,
        "camera_brand": brand,
        "camera_model": model,
        "log_profile": profile
    }

@router.post("/api/color/analyze_still")
async def color_analyze_still(body: AnalyzeStillRequest):
    """
    Analyze a still image for EV exposure distribution.
    Returns zone_breakdown (15-zone palette %) + avg/peak/shadow EV + warnings.
    """
    if not _COLOR_ENGINE_AVAILABLE:
        raise HTTPException(status_code=503, detail="Color Engine module not available")
    try:
        result = analyze_still_image(
            image_path=body.still_path,
            log_format=body.log_format,
            sample_step=max(1, body.sample_step or 4)
        )
        return {"ok": True, "analysis": result}
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ImportError as e:
        raise HTTPException(status_code=503, detail=f"Pillow not installed: {e}")
    except Exception as e:
        logger.error(f"[ColorEngine] analyze_still error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/api/color/refresh_still")
async def color_refresh_still(body: RefreshStillRequest):
    """Re-extract high-res 1920px Full HD still frame from master RAW file."""
    if not os.path.exists(body.video_path):
        raise HTTPException(status_code=404, detail="Master video file not found")
    
    ext = os.path.splitext(body.video_path)[1].lower()
    out_jpg = body.still_path
    os.makedirs(os.path.dirname(out_jpg) if os.path.dirname(out_jpg) else ".", exist_ok=True)
    
    try:
        if ext == '.braw':
            from cli.transcoders.braw_wrapper import extract_single_frame as extract_braw_frame, get_braw_info
            info = get_braw_info(body.video_path)
            mid_frame = info.get('frame_count', 100) // 2
            extract_braw_frame(body.video_path, out_jpg, mid_frame, auto_cst=True)
        elif ext == '.r3d':
            from cli.transcoders.red_wrapper import extract_single_frame as extract_r3d_frame, get_r3d_info
            info = get_r3d_info(body.video_path)
            mid_frame = info.get('frame_count', 100) // 2
            extract_r3d_frame(body.video_path, out_jpg, mid_frame, use_cst=True)
        elif ext in ('.ari', '.arx'):
            from cli.transcoders.arri_wrapper import extract_single_frame as extract_arri_frame
            extract_arri_frame(body.video_path, out_jpg, 0)
        else:
            from cli.ingest import extract_still
            extract_still(body.video_path, out_jpg, time_pos=2.0)
            
        return {"ok": True, "still_path": out_jpg}
    except Exception as e:
        logger.error(f"[ColorEngine] refresh_still failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/api/color/looks")
async def color_get_looks(dest_dir: str):
    """Load all saved CDL looks from session_looks.json for a project."""
    if not _COLOR_ENGINE_AVAILABLE:
        raise HTTPException(status_code=503, detail="Color Engine module not available")
    looks = load_session_looks(dest_dir)
    return {"ok": True, "looks": looks}

@router.post("/api/color/cdl/save")
async def color_cdl_save(body: CDLSaveRequest):
    """Save or update CDL params for a clip to session_looks.json."""
    if not _COLOR_ENGINE_AVAILABLE:
        raise HTTPException(status_code=503, detail="Color Engine module not available")
    try:
        cdl = CDLParams(
            slope       = tuple(body.slope or [1.0, 1.0, 1.0]),
            offset      = tuple(body.offset or [0.0, 0.0, 0.0]),
            power       = tuple(body.power or [1.0, 1.0, 1.0]),
            saturation  = body.saturation if body.saturation is not None else 1.0,
            exposure    = body.exposure if body.exposure is not None else 0.0,
            contrast    = body.contrast if body.contrast is not None else 1.0,
            pivot       = body.pivot if body.pivot is not None else 0.18,
            temperature = body.temperature if body.temperature is not None else 0.0,
            tint        = body.tint if body.tint is not None else 0.0,
            highlights  = body.highlights if body.highlights is not None else 0.0,
            shadows     = body.shadows if body.shadows is not None else 0.0,
            clip_name   = body.clip_name or body.clip_id,
            log_format  = body.log_format or "",
            notes       = body.notes or "",
            custom_lut_name = body.custom_lut_name,
            custom_lut_path = body.custom_lut_path,
            custom_lut_mix  = body.custom_lut_mix if body.custom_lut_mix is not None else 1.0,
        )
        ok = save_session_look(body.dest_dir, body.clip_id, cdl)
        if not ok:
            raise HTTPException(status_code=500, detail="Failed to save session look")

        # Also sync metadata.json
        try:
            meta = load_metadata_safe(body.dest_dir, "metadata.json")
            target_stem = os.path.splitext(body.clip_id)[0]
            target_name = body.clip_name or body.clip_id
            for c in meta.get("clips", []):
                cid = c.get("id") or c.get("name") or ""
                cname = c.get("name") or ""
                cstem = os.path.splitext(cname)[0]
                if cid in (body.clip_id, target_name) or cname in (body.clip_id, target_name) or cstem in (body.clip_id, target_stem):
                    if cdl.is_neutral():
                        c.pop("cdl_data", None)
                        c.pop("cdl_look", None)
                    else:
                        c["cdl_data"] = cdl.to_dict()
            save_metadata_atomic(body.dest_dir, meta, "metadata.json")
        except Exception as err:
            logger.debug(f"[ColorEngine] metadata sync notice: {err}")

        updated_looks = load_session_looks(body.dest_dir)
        return {"ok": True, "clip_id": body.clip_id, "is_neutral": cdl.is_neutral(), "looks": updated_looks}
    except Exception as e:
        logger.error(f"[ColorEngine] cdl_save error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/api/color/batch_apply")
async def color_batch_apply(body: CDLBatchApplyRequest):
    """
    Apply a CDL look + 3D LUT to multiple clips in a project:
    - target_type="scene": all takes in that scene
    - target_type="card": all clips on that card
    - target_type="clip_ids": specific list of clip IDs / filenames
    - target_type="all": entire project
    """
    if not _COLOR_ENGINE_AVAILABLE:
        raise HTTPException(status_code=503, detail="Color Engine module not available")
    try:
        dest_dir = body.dest_dir
        meta = load_metadata_safe(dest_dir, "metadata.json")
        clips = meta.get("clips", [])
        
        target_clips = []
        target_clip_names = []
        for c in clips:
            c_name = c.get("name", "")
            c_id = c.get("id", "")
            c_scene = str(c.get("scene", "")).strip()
            c_card = str(c.get("card", "")).strip()
            
            matched = False
            if body.target_type == "clip_ids" and (c_name in (body.clip_ids or []) or c_id in (body.clip_ids or [])):
                matched = True
            elif body.target_type == "scene" and body.scene and c_scene == str(body.scene).strip():
                matched = True
            elif body.target_type == "card" and body.card and c_card == str(body.card).strip():
                matched = True
            elif body.target_type == "all":
                matched = True
                
            if matched:
                target_clips.append(c)
                target_clip_names.append(c_name or c_id)

        resolved_lut = resolve_lut_file_path(body.custom_lut_path or body.custom_lut_name)

        cdl_dict = {
            "slope": list(body.slope or [1.0, 1.0, 1.0]),
            "offset": list(body.offset or [0.0, 0.0, 0.0]),
            "power": list(body.power or [1.0, 1.0, 1.0]),
            "saturation": body.saturation if body.saturation is not None else 1.0,
            "exposure": body.exposure if body.exposure is not None else 0.0,
            "contrast": body.contrast if body.contrast is not None else 1.0,
            "pivot": body.pivot if body.pivot is not None else 0.18,
            "temperature": body.temperature if body.temperature is not None else 0.0,
            "tint": body.tint if body.tint is not None else 0.0,
            "highlights": body.highlights if body.highlights is not None else 0.0,
            "shadows": body.shadows if body.shadows is not None else 0.0,
            "log_format": body.log_format or "",
            "notes": body.notes or "",
            "custom_lut_name": body.custom_lut_name,
            "custom_lut_path": resolved_lut or body.custom_lut_path,
            "custom_lut_mix": body.custom_lut_mix if body.custom_lut_mix is not None else 1.0,
        }

        # Build batch dictionary keyed by id, name, and stem
        batch_looks = {}
        for c in target_clips:
            c["cdl"] = cdl_dict.copy()
            c_name = c.get("name", "")
            c_id = c.get("id", "")
            stem = os.path.splitext(c_name)[0] if c_name else ""
            
            c_cdl_dict = cdl_dict.copy()
            c_cdl_dict["clip_name"] = c_name or c_id
            
            if c_name:
                batch_looks[c_name] = c_cdl_dict
            if c_id:
                batch_looks[c_id] = c_cdl_dict
            if stem:
                batch_looks[stem] = c_cdl_dict

        # Save to session_looks.json
        save_session_looks_batch(dest_dir, batch_looks)
        
        # Save to metadata.json
        meta_path = os.path.join(dest_dir, "metadata.json")
        try:
            with open(meta_path, "w", encoding="utf-8") as f:
                json.dump(meta, f, indent=2, ensure_ascii=False)
        except Exception as me:
            logger.warning(f"[ColorEngine] Could not update metadata.json in batch_apply: {me}")

        return {
            "ok": True,
            "applied_count": len(target_clips),
            "target_clips": target_clip_names
        }
    except Exception as e:
        logger.error(f"[ColorEngine] batch_apply error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/api/color/match_shot")
async def color_match_shot(body: MatchShotRequest):
    """
    Auto Color Match: compute balanced CDL (slope, offset, power, saturation)
    that aligns the source shot's tonal distribution, black level, and chromatic balance
    to closely match the reference shot with broadcast-safe limits.
    """
    if not _COLOR_ENGINE_AVAILABLE:
        raise HTTPException(status_code=503, detail="Color Engine module not available")
    try:
        import base64
        import io
        import numpy as np
        from PIL import Image
        from cli.exporters import resolve_still

        def clean_media_path(p: str) -> str:
            if not p: return p
            norm = p.replace("\\", "/")
            if ":/" in norm:
                norm = "/" + norm.split(":/")[-1].lstrip("/")
            return norm

        def resolve_match_still(p: str, project_dir: Optional[str] = None) -> str:
            cleaned = clean_media_path(p)
            if os.path.exists(cleaned):
                return cleaned

            proj = project_dir
            if not proj:
                for marker in ["/stills/", "/ingested_raw/", "/proxies/", "/ingested_audio/"]:
                    if marker in cleaned:
                        proj = cleaned.split(marker)[0]
                        break

            res = resolve_still(cleaned, project_dir=proj)
            if res and os.path.exists(res):
                return res

            if proj:
                direct_cand = os.path.join(proj, cleaned.lstrip("/"))
                if os.path.exists(direct_cand):
                    return direct_cand
                res2 = resolve_still(cleaned, project_dir=proj)
                if res2 and os.path.exists(res2):
                    return res2

            return cleaned

        def load_image_from_source(b64_str: Optional[str], file_path: Optional[str], project_dir: Optional[str]) -> np.ndarray:
            if b64_str and "base64," in b64_str:
                raw_b64 = b64_str.split("base64,", 1)[1]
                img_data = base64.b64decode(raw_b64)
                img = Image.open(io.BytesIO(img_data)).convert("RGB")
                return np.array(img, dtype=np.float32) / 255.0

            if not file_path:
                raise ValueError("Neither base64 frame snapshot nor file path was provided")

            resolved = resolve_match_still(file_path, project_dir)
            if not os.path.exists(resolved):
                raise FileNotFoundError(f"Still image not found: {file_path}")

            img = Image.open(resolved).convert("RGB")
            return np.array(img, dtype=np.float32) / 255.0

        src_arr = load_image_from_source(body.source_base64, body.source_still, body.dest_dir)
        ref_arr = load_image_from_source(body.reference_base64, body.reference_still, body.dest_dir)

        # Exclude outer 10% margins to eliminate black letterbox bars, pillarboxes, and edge vignetting
        sh, sw, _ = src_arr.shape
        src_roi = src_arr[int(sh * 0.1):int(sh * 0.9), int(sw * 0.1):int(sw * 0.9)]
        rh, rw, _ = ref_arr.shape
        ref_roi = ref_arr[int(rh * 0.1):int(rh * 0.9), int(rw * 0.1):int(rw * 0.9)]

        # Rec.709 Luminance
        src_y = 0.2126 * src_roi[:,:,0] + 0.7152 * src_roi[:,:,1] + 0.0722 * src_roi[:,:,2]
        ref_y = 0.2126 * ref_roi[:,:,0] + 0.7152 * ref_roi[:,:,1] + 0.0722 * ref_roi[:,:,2]

        src_p02, src_p20, src_p50, src_p80, src_p98 = np.percentile(src_y, [2, 20, 50, 80, 98])
        ref_p02, ref_p20, ref_p50, ref_p80, ref_p98 = np.percentile(ref_y, [2, 20, 50, 80, 98])

        # 1. Shadow / Black Level Alignment (Offset via 2nd percentile, safe subtle range [-0.03, +0.03])
        offset_val = float(np.clip(ref_p02 - src_p02, -0.03, 0.03))
        offset = [round(offset_val, 4)] * 3

        # 2. Dynamic Range & Highlight Gain
        src_dyn = max(0.01, float(src_p98 - src_p02))
        ref_dyn = max(0.01, float(ref_p98 - ref_p02))
        gain = float(np.clip(ref_dyn / src_dyn, 0.85, 1.18))

        # 3. Chromatic Slope & White Balance (Midtones: 20th to 80th percentile)
        src_mask = (src_y >= src_p20) & (src_y <= src_p80)
        ref_mask = (ref_y >= ref_p20) & (ref_y <= ref_p80)

        src_mid_rgb = np.mean(src_roi[src_mask], axis=0) if np.any(src_mask) else np.mean(src_roi, axis=(0, 1))
        ref_mid_rgb = np.mean(ref_roi[ref_mask], axis=0) if np.any(ref_mask) else np.mean(ref_roi, axis=(0, 1))

        src_mid_y = 0.2126 * src_mid_rgb[0] + 0.7152 * src_mid_rgb[1] + 0.0722 * src_mid_rgb[2]
        ref_mid_y = 0.2126 * ref_mid_rgb[0] + 0.7152 * ref_mid_rgb[1] + 0.0722 * ref_mid_rgb[2]

        chroma_src = src_mid_rgb / (src_mid_y + 1e-5)
        chroma_ref = ref_mid_rgb / (ref_mid_y + 1e-5)
        chroma_ratio = chroma_ref / (chroma_src + 1e-5)

        raw_slope = gain * chroma_ratio
        # Normalize luminance scale of slope so it tunes color balance without runaway exposure shift
        luma_slope = 0.2126 * raw_slope[0] + 0.7152 * raw_slope[1] + 0.0722 * raw_slope[2]
        norm_slope = raw_slope * (gain / (luma_slope + 1e-5))
        slope = np.clip(norm_slope, 0.85, 1.18).round(4).tolist()

        # 4. Midtone Gamma / Curvature (Power)
        src_mid_mapped = src_p50 * gain + offset_val
        if src_mid_mapped > 0.01 and ref_p50 > 0.01:
            raw_power = float(np.log(ref_p50) / np.log(src_mid_mapped))
        else:
            raw_power = 1.0
        power_val = float(np.clip(raw_power, 0.90, 1.10))
        power = [round(power_val, 4)] * 3

        # 5. Saturation Alignment (Ratio of chroma deviations from luma)
        src_chroma_spread = float(np.mean(np.sqrt((src_roi[:,:,0] - src_y)**2 + (src_roi[:,:,2] - src_y)**2)))
        ref_chroma_spread = float(np.mean(np.sqrt((ref_roi[:,:,0] - ref_y)**2 + (ref_roi[:,:,2] - ref_y)**2)))
        sat = float(np.clip(ref_chroma_spread / (src_chroma_spread + 1e-5), 0.85, 1.20))

        # 6. Delta-E estimate: Perceptual error proxy between shots
        delta_e = float(np.sqrt(np.sum((ref_mid_rgb - src_mid_rgb) ** 2)) * 100.0)

        # Note: exposure is kept at clean 0.0 to prevent double-scaling with CDL parameters!
        logger.info(f"[MatchShot] balanced slope={slope} offset={offset} power={power} sat={sat:.2f} ΔE={delta_e:.2f}")

        return {
            "ok": True,
            "slope": slope,
            "offset": offset,
            "power": power,
            "exposure": 0.0,
            "saturation": round(sat, 3),
            "delta_e": round(delta_e, 2)
        }
    except Exception as e:
        logger.error(f"[MatchShot] Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/api/color/cdl/export")
async def color_cdl_export(body: CDLExportRequest):
    """Generate and save a .cdl XML file to the project folder."""
    if not _COLOR_ENGINE_AVAILABLE:
        raise HTTPException(status_code=503, detail="Color Engine module not available")
    try:
        cdl = CDLParams(
            slope       = tuple(body.slope or [1.0, 1.0, 1.0]),
            offset      = tuple(body.offset or [0.0, 0.0, 0.0]),
            power       = tuple(body.power or [1.0, 1.0, 1.0]),
            saturation  = body.saturation if body.saturation is not None else 1.0,
            exposure    = body.exposure if body.exposure is not None else 0.0,
            contrast    = body.contrast if body.contrast is not None else 1.0,
            pivot       = body.pivot if body.pivot is not None else 0.18,
            temperature = body.temperature if body.temperature is not None else 0.0,
            tint        = body.tint if body.tint is not None else 0.0,
            highlights  = body.highlights if body.highlights is not None else 0.0,
            shadows     = body.shadows if body.shadows is not None else 0.0,
            clip_name   = body.clip_name or body.clip_id,
            log_format  = body.log_format or "",
            curves      = body.curves,
        )
        safe_name = (body.clip_name or body.clip_id).replace("/", "_").replace(" ", "_")
        dest = body.dest_dir or os.path.expanduser("~/Movies/LoaderFlow_Exports")
        
        custom_fn = ""
        if body.custom_export_name and body.custom_export_name.strip():
            custom_fn = re.sub(r'[^a-zA-Z0-9_\-\.]', '_', body.custom_export_name.strip())
            if not custom_fn.lower().endswith('.cdl'):
                custom_fn += ".cdl"
        out_fn = custom_fn if custom_fn else f"{safe_name}.cdl"
        out_path = os.path.join(dest, "cdl_exports", out_fn)
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        export_cdl_file(cdl, out_path)
        return {"ok": True, "path": out_path, "filename": out_fn}
    except Exception as e:
        logger.error(f"[ColorEngine] cdl_export error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/api/color/lut/export_cube")
async def color_lut_export_cube(body: CDLExportRequest):
    """Generate and save a .cube 3D LUT file (ASC CDL + Color Curves baked) to the project folder and LoaderFlow User_Graded Library."""
    if not _COLOR_ENGINE_AVAILABLE:
        raise HTTPException(status_code=503, detail="Color Engine module not available")
    try:
        size = body.lut_size if body.lut_size in (17, 33, 65) else 33
        
        # Robust resolution of custom base 3D LUT
        resolved_lut_path = resolve_lut_file_path(body.custom_lut_path or body.custom_lut_name)

        cdl = CDLParams(
            slope           = tuple(body.slope or [1.0, 1.0, 1.0]),
            offset          = tuple(body.offset or [0.0, 0.0, 0.0]),
            power           = tuple(body.power or [1.0, 1.0, 1.0]),
            saturation      = body.saturation if body.saturation is not None else 1.0,
            exposure        = body.exposure if body.exposure is not None else 0.0,
            contrast        = body.contrast if body.contrast is not None else 1.0,
            pivot           = body.pivot if body.pivot is not None else 0.18,
            temperature     = body.temperature if body.temperature is not None else 0.0,
            tint            = body.tint if body.tint is not None else 0.0,
            highlights      = body.highlights if body.highlights is not None else 0.0,
            shadows         = body.shadows if body.shadows is not None else 0.0,
            clip_name       = body.clip_name or body.clip_id,
            notes           = body.notes or "",
            log_format      = body.log_format or "",
            custom_lut_name = body.custom_lut_name,
            custom_lut_path = resolved_lut_path,
            custom_lut_mix  = body.custom_lut_mix if body.custom_lut_mix is not None else 1.0,
            curves          = body.curves,
        )
        safe_name = (body.clip_name or body.clip_id).replace("/", "_").replace(" ", "_")
        dest = body.dest_dir or os.path.expanduser("~/Movies/LoaderFlow_Exports")
        
        custom_fn = ""
        if body.custom_export_name and body.custom_export_name.strip():
            custom_fn = re.sub(r'[^a-zA-Z0-9_\-\.]', '_', body.custom_export_name.strip())
            if not custom_fn.lower().endswith('.cube'):
                custom_fn += f"_{size}pt.cube"
        elif body.notes and body.notes.strip():
            clean_notes = re.sub(r'[^a-zA-Z0-9_\-]', '_', body.notes.strip())[:32].strip('_')
            if clean_notes:
                custom_fn = f"{safe_name}_{clean_notes}_{size}pt.cube"
                
        out_fn = custom_fn if custom_fn else f"{safe_name}_{size}pt.cube"
        out_path = os.path.join(dest, "cdl_exports", out_fn)
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        export_cube_file(cdl, out_path, size=size)

        # Also automatically save copy to LoaderFlow User_Graded LUT library
        user_lib_path = ""
        lib_rel_name = ""
        try:
            lib_dir = get_lut_library_dir()
            # If Custom subfolder exists, save into Custom/User_Graded for nested picker compatibility
            custom_dir = os.path.join(lib_dir, "Custom")
            if os.path.exists(custom_dir):
                user_graded_dir = os.path.join(custom_dir, "User_Graded")
                lib_rel_name = f"Custom/User_Graded/{out_fn}"
            else:
                user_graded_dir = os.path.join(lib_dir, "User_Graded")
                lib_rel_name = f"User_Graded/{out_fn}"
                
            os.makedirs(user_graded_dir, exist_ok=True)
            user_lib_path = os.path.join(user_graded_dir, out_fn)
            shutil.copy2(out_path, user_lib_path)
        except Exception as copy_err:
            logger.warning(f"Could not copy LUT to User_Graded library: {copy_err}")

        return {
            "ok": True,
            "path": out_path,
            "filename": out_fn,
            "library_path": user_lib_path,
            "library_name": lib_rel_name or os.path.basename(out_path),
            "lut_size": size
        }
    except Exception as e:
        logger.error(f"[ColorEngine] lut_export_cube error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/api/color/braw/export_sidecar")
async def color_braw_export_sidecar(body: BRAWExportRequest):
    """
    Generate and save a .sidecar file for Blackmagic RAW footage.
    Places the .sidecar file both:
    1. Directly beside the ingested RAW master (for automatic DaVinci Resolve Camera RAW conforming)
    2. In dest_dir/cdl_exports/ for delivery handoff.
    """
    if not _COLOR_ENGINE_AVAILABLE:
        raise HTTPException(status_code=503, detail="Color Engine module not available")
    try:
        cdl = CDLParams(
            slope       = tuple(body.slope or [1.0, 1.0, 1.0]),
            offset      = tuple(body.offset or [0.0, 0.0, 0.0]),
            power       = tuple(body.power or [1.0, 1.0, 1.0]),
            saturation  = body.saturation if body.saturation is not None else 1.0,
            exposure    = body.exposure if body.exposure is not None else 0.0,
            contrast    = body.contrast if body.contrast is not None else 1.0,
            pivot       = body.pivot if body.pivot is not None else 0.18,
            temperature = body.temperature if body.temperature is not None else 0.0,
            tint        = body.tint if body.tint is not None else 0.0,
            highlights  = body.highlights if body.highlights is not None else 0.0,
            shadows     = body.shadows if body.shadows is not None else 0.0,
            clip_name   = body.clip_name or body.clip_id,
            log_format  = body.log_format or "bmd_gen5",
        )
        safe_name = (body.clip_name or body.clip_id).replace("/", "_").replace(" ", "_")
        
        written_paths = []
        
        # 1. Write next to master ingested RAW if path exists
        if body.ingested_path and os.path.exists(body.ingested_path):
            base_raw = os.path.splitext(body.ingested_path)[0]
            raw_sidecar = f"{base_raw}.sidecar"
            export_braw_sidecar_file(cdl, raw_sidecar, iso=body.iso or 800, kelvin=body.kelvin or 5600)
            written_paths.append(raw_sidecar)
            
        # 2. Write to project cdl_exports directory
        out_path = os.path.join(body.dest_dir, "cdl_exports", f"{safe_name}.sidecar")
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        export_braw_sidecar_file(cdl, out_path, iso=body.iso or 800, kelvin=body.kelvin or 5600)
        written_paths.append(out_path)

        return {"ok": True, "path": written_paths[0] if written_paths else out_path, "all_paths": written_paths}
    except Exception as e:
        logger.error(f"[ColorEngine] braw_export_sidecar error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
