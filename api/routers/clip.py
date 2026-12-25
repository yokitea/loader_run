"""Clip inspection, marks, thumbnail and deletion endpoints."""

import logging
import os
import shutil
import subprocess
import time

from fastapi import APIRouter, HTTPException

from api.metadata_io import load_metadata_safe, metadata_lock, save_metadata_atomic
from api.models import DeleteClipRequest, SetThumbnailFrameRequest, UpdateMarksRequest
from api.paths import get_lut_library_dir, resolve_dest_path, resolve_lut_file_path
from api.project_helpers import cleanup_empty_quarantine, find_triad_assets, robust_move
from typing import Optional

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/api/clip/set_thumbnail_frame")
async def clip_set_thumbnail_frame(body: SetThumbnailFrameRequest):
    """
    Overwrites the thumbnail still frame for a clip with the exact frame at target_time
    either extracted via FFmpeg (preferred for pristine resolution & accurate frame)
    or using the supplied base64 image (from WebGL canvas fallback).
    """
    dest_dir = body.dest_dir
    meta = load_metadata_safe(dest_dir, "metadata.json")
    clips = meta.get("clips", [])
    
    target_time = body.time_pos if body.time_pos is not None else (body.time if body.time is not None else 0.0)
    
    target_clip = None
    target_stem = os.path.splitext(body.clip_id)[0]
    for c in clips:
        cid = c.get("id") or ""
        cname = c.get("name") or ""
        cstem = os.path.splitext(cname)[0]
        if cid == body.clip_id or cname == body.clip_id or cstem == target_stem or c.get("ingested_path") == body.clip_id:
            target_clip = c
            break
            
    if not target_clip:
        raise HTTPException(status_code=404, detail="Clip not found in project")
        
    # Determine target still paths to overwrite (LUT 1 / proxy thumbnail / still_path ONLY).
    # CRITICAL: NEVER overwrite ingest_still_path, log_still, or still_paths["log"]!
    target_still_paths = set()
    for sf in ["still_path", "proxy_still_path", "preview_still_path", "lut1_still"]:
        p = target_clip.get(sf)
        if p:
            abs_p = resolve_dest_path(p, dest_dir)
            target_still_paths.add(abs_p)
            
    if isinstance(target_clip.get("still_paths"), dict):
        p = target_clip["still_paths"].get("lut1")
        if p:
            abs_p = resolve_dest_path(p, dest_dir)
            target_still_paths.add(abs_p)
            
    if isinstance(target_clip.get("preview_still_paths"), dict):
        p = target_clip["preview_still_paths"].get("lut1")
        if p:
            abs_p = resolve_dest_path(p, dest_dir)
            target_still_paths.add(abs_p)
            
    # Strictly protect RAW/Log stills from ever being overwritten
    protected_paths = set()
    for prot_key in ["ingest_still_path", "log_still"]:
        prot_val = target_clip.get(prot_key)
        if prot_val:
            protected_paths.add(resolve_dest_path(prot_val, dest_dir))
    if isinstance(target_clip.get("still_paths"), dict) and target_clip["still_paths"].get("log"):
        protected_paths.add(resolve_dest_path(target_clip["still_paths"]["log"], dest_dir))

    target_still_paths = {
        p for p in target_still_paths
        if p not in protected_paths
        and not any(x in os.path.basename(p) for x in ["_RawThumb.", "_Log.", "_Still_Log."])
    }
        
    # Also add default canonical still path if none exists
    if not target_still_paths:
        card = target_clip.get("card") or "Card_01"
        cname = os.path.splitext(target_clip.get("name", "clip"))[0]
        default_still = os.path.join(dest_dir, "stills", card, f"{cname}_Proxy_Thumb.jpg")
        target_still_paths.add(default_still)
        target_clip["still_path"] = default_still
        target_clip["proxy_still_path"] = default_still
        
    # Save image data
    image_written = False
    video_src = target_clip.get("proxy_path") or target_clip.get("proxy_path_symlink") or target_clip.get("ingested_path") or target_clip.get("path")
    abs_v = resolve_dest_path(video_src, dest_dir) if video_src else None
    
    if abs_v and os.path.exists(abs_v):
        try:
            from cli.ingest import get_ffmpeg_path
            from api.decklink_manager import _sanitize_lut_for_ffmpeg
            
            # Check for CDL / LUT on clip to burn into thumbnail
            cdl_data = target_clip.get("cdl_data") or target_clip.get("cdl") or {}
            custom_lut_path = cdl_data.get("custom_lut_path")
            custom_lut_name = cdl_data.get("custom_lut_name")
            
            filters = ["scale=1920:-1"]
            
            lut_to_apply = None
            if custom_lut_path and os.path.exists(custom_lut_path):
                lut_to_apply = custom_lut_path
            elif custom_lut_name:
                lut_cand = resolve_lut_file_path(custom_lut_name)
                if lut_cand and os.path.exists(lut_cand):
                    lut_to_apply = lut_cand
                    
            if lut_to_apply:
                clean_lut = _sanitize_lut_for_ffmpeg(lut_to_apply)
                if clean_lut and os.path.exists(clean_lut):
                    clean_lut_esc = clean_lut.replace('\\', '/').replace(':', '\\:')
                    filters.append(f"lut3d='{clean_lut_esc}'")
                    
            vf_str = ",".join(filters)
            ffmpeg_bin = get_ffmpeg_path()
            
            for sp in target_still_paths:
                os.makedirs(os.path.dirname(sp), exist_ok=True)
                cmd = [
                    ffmpeg_bin,
                    "-y",
                    "-ss", f"{target_time:.3f}",
                    "-i", abs_v,
                    "-vframes", "1",
                    "-vf", vf_str,
                    "-q:v", "2",
                    sp
                ]
                res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if res.returncode == 0 and os.path.exists(sp) and os.path.getsize(sp) > 0:
                    image_written = True
        except Exception as e:
            logger.warning(f"[Thumbnail] FFmpeg extraction failed: {e}")

    # Fallback to base64 only if video extraction was not possible (e.g. still-only media, or FFmpeg failed)
    if not image_written and body.image_base64:
        try:
            import base64
            b64_str = body.image_base64
            if "," in b64_str:
                b64_str = b64_str.split(",", 1)[1]
            img_bytes = base64.b64decode(b64_str)
            for sp in target_still_paths:
                os.makedirs(os.path.dirname(sp), exist_ok=True)
                with open(sp, "wb") as f:
                    f.write(img_bytes)
            image_written = True
        except Exception as e:
            logger.warning(f"[Thumbnail] Failed writing base64 image: {e}")

    # Update metadata
    target_clip["thumbnail_time"] = target_time
    import datetime
    target_clip["thumbnail_updated_at"] = datetime.datetime.now().isoformat()
    
    # Ensure still_paths dictionary has lut1 entry
    if not isinstance(target_clip.get("still_paths"), dict):
        target_clip["still_paths"] = {}
    primary_still = list(target_still_paths)[0] if target_still_paths else target_clip.get("still_path")
    if primary_still:
        target_clip["still_paths"]["lut1"] = primary_still
        target_clip["still_path"] = primary_still
        target_clip["proxy_still_path"] = primary_still
        
    save_metadata_atomic(dest_dir, meta, "metadata.json")
    
    # Auto-regenerate reports and gallery if reports directory exists
    reports_dir = os.path.join(dest_dir, "reports")
    html_reports_dir = os.path.join(reports_dir, "HTML")
    if os.path.exists(reports_dir):
        try:
            from cli.exporters import export_gallery_report
            os.makedirs(html_reports_dir, exist_ok=True)
            export_gallery_report(clips, os.path.join(html_reports_dir, "gallery_report.html"), meta.get("project_metadata"))
            export_gallery_report(clips, os.path.join(reports_dir, "gallery_report.html"), meta.get("project_metadata"))
        except Exception as e:
            logger.debug(f"[Thumbnail] gallery regeneration notice: {e}")
    
    return {
        "ok": True,
        "clip_id": body.clip_id,
        "time_pos": target_time,
        "thumbnail_path": primary_still,
        "thumbnail_updated_at": target_clip["thumbnail_updated_at"],
        "updated_paths": list(target_still_paths)
    }

@router.post("/api/clip/update_marks")
async def clip_update_marks(body: UpdateMarksRequest):
    """
    Persists mark_in and mark_out points (and their timecodes) to metadata.json.
    """
    dest_dir = body.dest_dir
    meta = load_metadata_safe(dest_dir, "metadata.json")
    clips = meta.get("clips", [])
    
    target_clip = None
    bid = str(body.clip_id).strip()
    for c in clips:
        cid = str(c.get("id") or "").strip()
        cname = str(c.get("name") or "").strip()
        cing = str(c.get("ingested_path") or "").strip()
        corig = str(c.get("original_path") or "").strip()
        if (cid and cid == bid) or (cname and cname == bid) or (cing and cing == bid) or (corig and corig == bid):
            target_clip = c
            break
        # Match without extension or by filename
        if (cname and os.path.splitext(cname)[0] == bid) or (os.path.basename(cing) == bid) or (os.path.basename(corig) == bid):
            target_clip = c
            break
            
    if not target_clip:
        raise HTTPException(status_code=404, detail="Clip not found in project")
        
    target_clip["mark_in"] = body.mark_in
    target_clip["mark_out"] = body.mark_out
    target_clip["mark_in_tc"] = body.mark_in_tc
    target_clip["mark_out_tc"] = body.mark_out_tc
    
    save_metadata_atomic(dest_dir, meta, "metadata.json")
    
    return {
        "ok": True,
        "clip_id": body.clip_id,
        "mark_in": body.mark_in,
        "mark_out": body.mark_out,
        "mark_in_tc": body.mark_in_tc,
        "mark_out_tc": body.mark_out_tc
    }

@router.get("/api/clip/raw_metadata")
def get_clip_raw_metadata(path: str, dest_dir: Optional[str] = None, clip_name: Optional[str] = None):
    """Returns raw metadata for any footage file. Uses native SDK wrappers for BRAW/R3D, ffprobe for everything else."""
    target_path = path
    # If path not found directly, resolve using dest_dir or search
    if not target_path or not os.path.exists(target_path):
        resolved = None
        base = clip_name or (os.path.basename(path) if path else "")
        if dest_dir and os.path.exists(dest_dir):
            # 1. Check relative path under dest_dir
            if path:
                cand = os.path.join(dest_dir, path.lstrip("/\\"))
                if os.path.exists(cand):
                    resolved = cand
            
            # 2. Check metadata.json in dest_dir for clip
            if not resolved:
                try:
                    data = load_metadata_safe(dest_dir, "metadata.json")
                    for c in data.get("clips", []):
                        if (clip_name and c.get("name") == clip_name) or (path and (c.get("ingested_path") == path or c.get("original_path") == path or c.get("path") == path or os.path.basename(c.get("ingested_path", "")) == base or os.path.basename(c.get("name", "")) == base)):
                            for cand in [c.get("ingested_path"), c.get("path"), c.get("proxy_path"), c.get("original_path")]:
                                if cand and os.path.exists(cand):
                                    resolved = cand
                                    break
                            if resolved:
                                break
                except Exception:
                    pass
            
            # 3. Walk dest_dir for the file with matching basename
            if not resolved and base:
                for root, _, files in os.walk(dest_dir):
                    if base in files:
                        resolved = os.path.join(root, base)
                        break
        
        if resolved and os.path.exists(resolved):
            target_path = resolved
        else:
            # Fallback to cached clip data from metadata.json if file is unmounted
            if dest_dir and os.path.exists(dest_dir) and base:
                try:
                    data = load_metadata_safe(dest_dir, "metadata.json")
                    for c in data.get("clips", []):
                        if (clip_name and c.get("name") == clip_name) or os.path.basename(c.get("name", "")) == base:
                            return {
                                "file_path": c.get("ingested_path") or c.get("path") or path,
                                "file_name": c.get("name") or base,
                                "file_size_mb": round((c.get("file_size_bytes") or 0) / 1024 / 1024, 1),
                                "duration_seconds": c.get("duration_seconds", 0),
                                "container": c.get("container") or os.path.splitext(base)[1].upper().lstrip("."),
                                "bitrate_mbps": c.get("bitrate_mbps", 0),
                                "camera_brand": c.get("camera_brand", "Unknown"),
                                "log_profile": c.get("log_profile", "Rec.709"),
                                "camera_company": c.get("camera_brand", ""),
                                "camera_model": c.get("camera_model", ""),
                                "timecode": c.get("start_tc") or c.get("timecode", ""),
                                "video_codec": c.get("video_codec") or c.get("codec", ""),
                                "resolution": c.get("resolution", "Unknown"),
                                "fps": str(c.get("fps", "")),
                                "color_space": c.get("color_space", ""),
                                "color_primaries": c.get("color_primaries", ""),
                                "color_transfer": c.get("color_transfer", ""),
                                "pixel_format": c.get("pixel_format", ""),
                                "video_bitrate": "",
                                "audio_codec": c.get("audio_codec", ""),
                                "sample_rate": str(c.get("sample_rate", "")),
                                "channels": str(c.get("channels", "")),
                                "raw_format_tags": {"offline_notice": "File physically unmounted; displaying verified metadata from project database."},
                            }
                except Exception:
                    pass
            raise HTTPException(status_code=404, detail="File not found")

    path = target_path
    import subprocess, json as _json
    from api.config_manager import get_ffprobe_path
    from cli.ingest import detect_camera_info

    def safe_float(v, fallback=0.0):
        try: return float(v)
        except: return fallback

    ext = os.path.splitext(path)[1].lower()
    file_size_bytes = os.path.getsize(path)
    file_size_mb = round(file_size_bytes / 1024 / 1024, 1)
    file_name = os.path.basename(path)

    # ─── BRAW: use native BRAW SDK wrapper ───────────────────────────────────
    if ext == '.braw':
        try:
            from cli.transcoders.braw_wrapper import get_braw_info
            info = get_braw_info(path)
            duration_sec = info['frame_count'] / info['framerate'] if info.get('framerate') else 0

            # Also try ffprobe for MOV-style tags inside BRAW
            ffprobe = get_ffprobe_path()
            raw = {}
            try:
                r = subprocess.run([ffprobe, "-v", "error", "-show_format", "-of", "json", path], capture_output=True, text=True, timeout=5)
                raw = _json.loads(r.stdout) if r.stdout else {}
            except Exception:
                pass
            fmt_tags = raw.get("format", {}).get("tags", {})

            return {
                "file_path": path,
                "file_name": file_name,
                "file_size_mb": file_size_mb,
                "duration_seconds": round(duration_sec, 3),
                "container": "BRAW (Blackmagic RAW)",
                "bitrate_mbps": 0,
                "camera_brand": "BLACKMAGIC",
                "log_profile": "BMDFILM",
                "camera_company": "Blackmagic Design",
                "camera_model": fmt_tags.get("com.blackmagic-design.camera.cameraType", ""),
                "timecode": info.get("start_tc", ""),
                "video_codec": "Blackmagic RAW",
                "resolution": f"{info['width']}x{info['height']}",
                "fps": str(round(info['framerate'], 3)),
                "color_space": "Blackmagic Film",
                "color_primaries": "",
                "color_transfer": "",
                "pixel_format": "",
                "video_bitrate": "",
                "audio_codec": "",
                "sample_rate": "",
                "channels": "",
                "raw_format_tags": {k: v for k, v in fmt_tags.items() if v},
            }
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"BRAW SDK error: {e}")

    # ─── R3D: use native RED SDK wrapper ──────────────────────────────────────
    if ext == '.r3d':
        try:
            from cli.transcoders.red_wrapper import get_r3d_info
            info = get_r3d_info(path)
            fps = info.get('framerate', 24)
            duration_sec = info['frame_count'] / fps if fps else 0
            return {
                "file_path": path,
                "file_name": file_name,
                "file_size_mb": file_size_mb,
                "duration_seconds": round(duration_sec, 3),
                "container": "R3D (RED RAW)",
                "bitrate_mbps": 0,
                "camera_brand": "RED",
                "log_profile": "LOG3G10",
                "camera_company": "RED Digital Cinema",
                "camera_model": info.get("camera_model", ""),
                "timecode": info.get("start_tc", ""),
                "video_codec": "REDCODE RAW",
                "resolution": f"{info['width']}x{info['height']}",
                "fps": str(round(fps, 3)),
                "color_space": "REDWideGamutRGB",
                "color_primaries": "",
                "color_transfer": "Log3G10",
                "pixel_format": "",
                "video_bitrate": "",
                "audio_codec": "",
                "sample_rate": "",
                "channels": "",
                "raw_format_tags": {},
            }
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"RED SDK error: {e}")

    # ─── All other formats (MXF, MOV, MP4…): use ffprobe ─────────────────────
    ffprobe = get_ffprobe_path()
    cmd = [ffprobe, "-v", "error", "-show_format", "-show_streams", "-of", "json", path]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        raw = _json.loads(result.stdout)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"ffprobe failed: {e}")

    fmt = raw.get("format", {})
    fmt_tags = fmt.get("tags", {})

    video_stream = None
    audio_stream = None
    for s in raw.get("streams", []):
        if s.get("codec_type") == "video" and video_stream is None:
            video_stream = s
        elif s.get("codec_type") == "audio" and audio_stream is None:
            audio_stream = s

    bitrate_mbps = round(safe_float(fmt.get("bit_rate", 0)) / 1_000_000, 2)
    duration_sec = safe_float(fmt.get("duration", 0))

    # Camera info — combine ffprobe tags with detect_camera_info
    company = fmt_tags.get("company_name") or fmt_tags.get("com.apple.proapps.manufacturer", "")
    product = fmt_tags.get("product_name") or fmt_tags.get("com.blackmagic-design.camera.cameraType", "")
    camera_brand, log_profile = detect_camera_info(path, raw)

    # Video stream info
    v_codec = v_resolution = v_fps = v_color_space = v_color_primaries = v_color_transfer = v_pix_fmt = v_bitrate = ""
    if video_stream:
        v_codec = video_stream.get("tags", {}).get("encoder") or video_stream.get("codec_name", "") or video_stream.get("codec_tag_string", "")
        w = video_stream.get("width", 0)
        h = video_stream.get("height", 0)
        v_resolution = f"{w}x{h}" if w and h else "Unknown"
        rfr = video_stream.get("r_frame_rate", "0/0")
        try:
            num, den = rfr.split("/")
            v_fps = str(round(int(num)/int(den), 3)) if int(den) > 0 else rfr
        except:
            v_fps = rfr
        v_color_space = video_stream.get("color_space", "")
        v_color_primaries = video_stream.get("color_primaries", "")
        v_color_transfer = video_stream.get("color_transfer", "")
        v_pix_fmt = video_stream.get("pix_fmt", "")
        vbr = safe_float(video_stream.get("bit_rate", 0))
        v_bitrate = f"{round(vbr/1_000_000, 2)} Mbps" if vbr > 0 else ""

    # Audio stream info
    a_codec = a_sample_rate = a_channels = ""
    if audio_stream:
        a_codec = audio_stream.get("codec_name", "")
        a_sample_rate = audio_stream.get("sample_rate", "")
        a_channels = str(audio_stream.get("channels", ""))

    # Timecode
    timecode = fmt_tags.get("timecode", "")
    if not timecode:
        for s in raw.get("streams", []):
            tc = s.get("tags", {}).get("timecode")
            if tc:
                timecode = tc
                break

    # Shooting metadata (Blackmagic, RED, ARRI, Sony, Canon)
    iso = str(fmt_tags.get("com.blackmagic-design.camera.iso") or fmt_tags.get("iso", ""))
    shutter = str(fmt_tags.get("com.blackmagic-design.camera.shutterAngle") or fmt_tags.get("shutter", "") or fmt_tags.get("shutter_speed", ""))
    aperture = str(fmt_tags.get("com.blackmagic-design.camera.aperture") or fmt_tags.get("aperture", ""))
    wb = str(fmt_tags.get("com.blackmagic-design.camera.whiteBalanceKelvin") or fmt_tags.get("white_balance", ""))
    wb_tint = str(fmt_tags.get("com.blackmagic-design.camera.whiteBalanceTint", ""))
    if wb and wb_tint:
        wb = f"{wb}K (Tint {wb_tint})"
    elif wb and not wb.endswith("K"):
        wb = f"{wb}K"
    lens = str(fmt_tags.get("com.blackmagic-design.camera.lensType") or fmt_tags.get("lens", "") or fmt_tags.get("lens_model", ""))
    focal_length = str(fmt_tags.get("com.blackmagic-design.camera.lensFocalLength") or fmt_tags.get("focal_length", ""))
    if lens and focal_length and focal_length not in lens:
        lens = f"{lens} ({focal_length})"
    elif not lens and focal_length:
        lens = focal_length
    color_science = str(fmt_tags.get("com.blackmagic-design.camera.colorScience") or fmt_tags.get("color_science", ""))

    # Build enriched raw_format_tags — include Apple ProApps camera data
    enriched_tags = {k: v for k, v in fmt_tags.items() if v}

    return {
        "file_path": path,
        "file_name": file_name,
        "file_size_mb": file_size_mb,
        "duration_seconds": round(duration_sec, 3),
        "container": fmt.get("format_name", ""),
        "bitrate_mbps": bitrate_mbps,
        "camera_brand": camera_brand,
        "log_profile": log_profile,
        "camera_company": company,
        "camera_model": product,
        "timecode": timecode,
        "iso": iso,
        "shutter": shutter,
        "aperture": aperture,
        "white_balance": wb,
        "lens": lens,
        "color_science": color_science,
        "video_codec": v_codec,
        "resolution": v_resolution,
        "fps": v_fps,
        "color_space": v_color_space,
        "color_primaries": v_color_primaries,
        "color_transfer": v_color_transfer,
        "pixel_format": v_pix_fmt,
        "video_bitrate": v_bitrate,
        "audio_codec": a_codec,
        "sample_rate": a_sample_rate,
        "channels": a_channels,
        "raw_format_tags": enriched_tags,
    }

@router.post("/api/clip/delete")
def delete_clip(req: DeleteClipRequest):
    metadata_path = os.path.join(req.dest_dir, "metadata.json")
    if not os.path.exists(metadata_path):
        raise HTTPException(status_code=404, detail="metadata.json not found")

    data = load_metadata_safe(req.dest_dir, "metadata.json")
    clips = data.get("clips", [])
    original_length = len(clips)
    
    # Match specifically by ID first, then by (card, name), NEVER delete all clips of same name across cards!
    def is_clip_target(c):
        if c.get("id") and req.clip_id and c["id"] == req.clip_id:
            return True
        if req.clip_id and c.get("ingested_path") and req.clip_id == c["ingested_path"]:
            return True
        if getattr(req, "card", None) and c.get("card") == req.card and (c.get("name") == req.clip_id or os.path.basename(c.get("name", "")) == req.clip_id):
            return True
        if not c.get("id") and (c.get("name") == req.clip_id or os.path.basename(c.get("name", "")) == req.clip_id):
            return True
        return False
        
    target_clips = [c for c in clips if is_clip_target(c)]
    remaining_clips = [c for c in clips if not is_clip_target(c)]
    
    if not target_clips:
        raise HTTPException(status_code=404, detail="Clip not found")
        
    quarantine_dir = os.path.join(req.dest_dir, "_quarantine")
    os.makedirs(quarantine_dir, exist_ok=True)

    moved_paths = []
    failed_paths = []

    # Directly move all associated assets (RAW, proxy, still, audio) to _quarantine
    for c in target_clips:
        paths_to_quarantine = []
        raw_p = c.get("ingested_path")
        if raw_p:
            if not os.path.isabs(raw_p):
                raw_p = os.path.join(req.dest_dir, raw_p)
            paths_to_quarantine.append(raw_p)
            # Find sibling triad files (proxy, stills, audio)
            triad = find_triad_assets(req.dest_dir, raw_p)
            for tp in triad.get("all_paths", []):
                if tp not in paths_to_quarantine:
                    paths_to_quarantine.append(tp)
        else:
            # Fallback check proxy and still
            if c.get("proxy_path"):
                pp = c["proxy_path"]
                paths_to_quarantine.append(pp if os.path.isabs(pp) else os.path.join(req.dest_dir, pp))

        # --- Explicit sweep: ALL still fields from metadata (catches orphan stills not found by triad scan) ---
        _still_scalar_fields = [
            "still_path", "proxy_still_path", "ingest_still_path",
            "preview_still_path", "log_still", "lut1_still", "lut2_still"
        ]
        _still_dict_fields = ["still_paths", "preview_still_paths", "stills"]
        for _sf in _still_scalar_fields:
            _sp = c.get(_sf)
            if _sp:
                _sp = _sp if os.path.isabs(_sp) else os.path.join(req.dest_dir, _sp)
                if _sp not in paths_to_quarantine:
                    paths_to_quarantine.append(_sp)
        for _sdf in _still_dict_fields:
            _sd = c.get(_sdf)
            if isinstance(_sd, dict):
                for _sdv in _sd.values():
                    if _sdv:
                        _sdv = _sdv if os.path.isabs(_sdv) else os.path.join(req.dest_dir, _sdv)
                        if _sdv not in paths_to_quarantine:
                            paths_to_quarantine.append(_sdv)
                
        card_name = c.get("card") or c.get("card_name") or "Card_01"
        
        for p in paths_to_quarantine:
            if not os.path.exists(p) or p.startswith(quarantine_dir):
                continue
            try:
                rel = os.path.relpath(p, req.dest_dir)
            except Exception:
                rel = os.path.join(card_name, os.path.basename(p))
                
            target_quar = os.path.join(quarantine_dir, rel)
            try:
                robust_move(p, target_quar)
                moved_paths.append(p)
            except Exception as move_err:
                logger.warning("delete_clip: quarantine move failed %s -> %s: %s", p, target_quar, move_err)
                failed_paths.append(p)

    # Prune empty directories
    try:
        from cli.utils import prune_empty_directories
        prune_empty_directories(os.path.join(req.dest_dir, "ingested_raw"))
        prune_empty_directories(os.path.join(req.dest_dir, "proxies"))
        prune_empty_directories(os.path.join(req.dest_dir, "stills"))
        prune_empty_directories(os.path.join(req.dest_dir, "ingested_audio"))
        prune_empty_directories(req.dest_dir, protected_names={"ingested_raw", "ingested_audio", "proxies", "stills", "reports", "davinci_project", "export_xml"})
        cleanup_empty_quarantine(req.dest_dir)
    except Exception:
        pass
        
    data["clips"] = remaining_clips
    try:
        saved = save_metadata_atomic(req.dest_dir, data, "metadata.json")
    except BlockingIOError as lock_err:
        logger.warning("delete_clip: metadata.json locked, cannot persist: %s", lock_err)
        saved = False
    if not saved:
        raise HTTPException(
            status_code=500,
            detail="Media was moved to _quarantine but metadata.json could not be persisted; project state may be inconsistent."
        )

    result = {
        "status": "success",
        "message": "Clip deleted and moved to _quarantine/ with all associated media files."
    }
    if failed_paths:
        result["warning"] = (
            f"{len(failed_paths)} file(s) could not be moved to _quarantine and were left in place: "
            + ", ".join(os.path.basename(p) for p in failed_paths[:5])
        )
    return result
