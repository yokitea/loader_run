"""Project lifecycle and maintenance endpoints."""

import json
import logging
import os
import shutil
import subprocess
import time

from fastapi import APIRouter, HTTPException

from api.metadata_io import load_metadata_safe, save_metadata_atomic
from api.models import (
    CreateEpisodeRequest,
    FolderManageRequest,
    InitProjectRequest,
    ProjectMergeExecuteRequest,
    ProjectMergeInspectRequest,
    ScanRootRequest,
)
from api.project_helpers import (
    build_dir_tree,
    cleanup_empty_quarantine,
    find_triad_assets,
    format_byte_size,
    get_registered_project_info,
    purge_quarantine_triad_assets,
    robust_move,
    safe_delete_or_trash,
)
from api.project_merger import execute_project_merge, inspect_project_for_merge
from cli.exporters import export_json

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/api/project/scan_root")
def scan_project_root(req: ScanRootRequest):
    target_dir = req.target_dir
    if not os.path.isdir(target_dir):
        return {"projects": []}
    
    projects = []
    
    # 1. Check if the root folder itself is a project (Movie)
    root_metadata_path = os.path.join(target_dir, "metadata.json")
    if os.path.isfile(root_metadata_path):
        try:
            data = load_metadata_safe(target_dir, "metadata.json")
            pm = data.get("project_metadata", {})
            projects.append({
                "title": pm.get("project_title", os.path.basename(target_dir)),
                "path": target_dir,
                "type": pm.get("project_type", "movie")
            })
            # If root has metadata, it's a standalone project, return it immediately
            return {"projects": projects}
        except Exception:
            pass
            
    # 2. If root has no metadata, scan immediate subdirectories (Series Episodes)
    try:
        subdirs = [os.path.join(target_dir, d) for d in os.listdir(target_dir) if os.path.isdir(os.path.join(target_dir, d))]
        for d in sorted(subdirs):
            meta_path = os.path.join(d, "metadata.json")
            if os.path.isfile(meta_path):
                try:
                    data = load_metadata_safe(d, "metadata.json")
                    pm = data.get("project_metadata", {})
                    projects.append({
                        "title": pm.get("project_title", os.path.basename(d)),
                        "path": d,
                        "type": pm.get("project_type", "series")
                    })
                except Exception:
                    pass
    except Exception:
        pass
        
    return {"projects": projects}

@router.post("/api/project/init")
def init_project(req: InitProjectRequest):
    try:
        os.makedirs(req.target_dir, exist_ok=True)
        for sub in ["ingested_raw", "ingested_audio", "proxies", "stills", "reports", "davinci_project"]:
            os.makedirs(os.path.join(req.target_dir, sub), exist_ok=True)
        for sub in ["PDF", "CSV", "NLE", "HTML"]:
            os.makedirs(os.path.join(req.target_dir, "reports", sub), exist_ok=True)
            
        meta_path = os.path.join(req.target_dir, "metadata.json")
        if not os.path.exists(meta_path):
            data = {"project_metadata": req.project_metadata, "clips": []}
            save_metadata_atomic(req.target_dir, data, "metadata.json")
        return {"status": "success"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/api/project/create_episode")
def create_episode(req: CreateEpisodeRequest):
    try:
        base_dir = os.path.dirname(req.current_dest_dir)
        project_name = os.path.basename(base_dir) # typically project root
        
        # We assume req.current_dest_dir is like .../MyProject/EPS_01
        # so base_dir is .../MyProject
        # We need to create a new folder like .../MyProject/EPS_{req.episode_number}
        new_dir = os.path.join(base_dir, f"EPS_{req.episode_number}")
        os.makedirs(new_dir, exist_ok=True)
        
        # Copy metadata if exists
        src_meta = os.path.join(req.current_dest_dir, "metadata.json")
        if os.path.exists(src_meta):
            with open(src_meta, 'r') as f:
                src_data = json.load(f)
            
            pm = src_data.get("project_metadata", {}).copy()
            pm["episode"] = req.episode_number
            
            tgt_meta = os.path.join(new_dir, "metadata.json")
            export_json([], tgt_meta, pm, preserve_backend_paths=False)
            
        return {"status": "success", "new_dir": new_dir}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/api/project/tree")
def get_project_tree(dest_dir: str, max_depth: int = 5):
    if not dest_dir or not os.path.exists(dest_dir):
        raise HTTPException(status_code=404, detail="Project destination directory not found")
    cleanup_empty_quarantine(dest_dir)
    registered_cards, registered_clip_paths, registered_clip_keys, registered_basenames = get_registered_project_info(dest_dir)
    tree = build_dir_tree(dest_dir, max_depth=max_depth, registered_cards=registered_cards, registered_clip_paths=registered_clip_paths, registered_clip_keys=registered_clip_keys, registered_basenames=registered_basenames, root_path=dest_dir)
    return {"status": "ok", "tree": tree}

@router.get("/api/project/storage_telemetry")
def get_project_storage_telemetry(dest_dir: str):
    """Calculate project folder storage usage and drive volume capacity."""
    if not dest_dir or not os.path.exists(dest_dir):
        raise HTTPException(status_code=404, detail="Project directory not found")
    
    total_project_bytes = 0
    raw_master_bytes = 0
    proxy_bytes = 0
    audio_bytes = 0
    stills_bytes = 0

    try:
        for root, dirs, files in os.walk(dest_dir):
            rel_root = os.path.relpath(root, dest_dir)
            for f in files:
                if f.startswith("."):
                    continue
                fp = os.path.join(root, f)
                try:
                    sz = os.path.getsize(fp)
                    total_project_bytes += sz
                    if "ingested_raw" in rel_root:
                        raw_master_bytes += sz
                    elif "proxies" in rel_root:
                        proxy_bytes += sz
                    elif "ingested_audio" in rel_root:
                        audio_bytes += sz
                    elif "stills" in rel_root:
                        stills_bytes += sz
                except (OSError, IOError):
                    pass
    except Exception as e:
        logger.warning(f"Error calculating project storage size: {e}")

    disk_total = 0
    disk_used = 0
    disk_free = 0
    try:
        usage = shutil.disk_usage(dest_dir)
        disk_total = usage.total
        disk_used = usage.used
        disk_free = usage.free
    except Exception as e:
        logger.warning(f"Error getting disk usage for {dest_dir}: {e}")

    return {
        "ok": True,
        "project_total_bytes": total_project_bytes,
        "project_total_formatted": format_byte_size(total_project_bytes),
        "raw_master_bytes": raw_master_bytes,
        "raw_master_formatted": format_byte_size(raw_master_bytes),
        "proxy_bytes": proxy_bytes,
        "proxy_formatted": format_byte_size(proxy_bytes),
        "audio_bytes": audio_bytes,
        "audio_formatted": format_byte_size(audio_bytes),
        "stills_bytes": stills_bytes,
        "stills_formatted": format_byte_size(stills_bytes),
        "disk_total_bytes": disk_total,
        "disk_total_formatted": format_byte_size(disk_total),
        "disk_free_bytes": disk_free,
        "disk_free_formatted": format_byte_size(disk_free),
        "disk_used_bytes": disk_used,
        "disk_used_formatted": format_byte_size(disk_used),
        "disk_free_percent": round((disk_free / disk_total * 100), 1) if disk_total > 0 else 0
    }

@router.post("/api/project/merge/inspect")
def api_inspect_project_merge(req: ProjectMergeInspectRequest):
    """Inspect another project folder (e.g. on second SSD) to preview what cards/clips will be consolidated."""
    res = inspect_project_for_merge(req.target_dest_dir, req.source_project_dir)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", "Project inspection failed"))
    return res

@router.post("/api/project/merge/execute")
def api_execute_project_merge(req: ProjectMergeExecuteRequest):
    """Execute 1-click consolidation of cards, proxies, stills, audio, and metadata into active project."""
    res = execute_project_merge(
        target_dir=req.target_dest_dir,
        source_dir=req.source_project_dir,
        include_raw=req.include_raw if req.include_raw is not None else True,
        include_proxies=req.include_proxies if req.include_proxies is not None else True,
        include_stills=req.include_stills if req.include_stills is not None else True,
        include_audio=req.include_audio if req.include_audio is not None else True,
        copy_mode=req.copy_mode or "copy"
    )
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", "Project consolidation failed"))
    return res

@router.post("/api/project/quarantine_folder")
def quarantine_folder(req: FolderManageRequest):
    if not req.folder_path or not os.path.exists(req.folder_path):
        raise HTTPException(status_code=404, detail="Folder not found")
        
    dest_dir = req.dest_dir or os.path.dirname(os.path.dirname(req.folder_path))
    quarantine_dir = os.path.join(dest_dir, "_quarantine")
    os.makedirs(quarantine_dir, exist_ok=True)
    
    triad = find_triad_assets(dest_dir, req.folder_path)
    primary_new_path = ""
    errors = []
    
    try:
        for p in triad["all_paths"]:
            if not os.path.exists(p):
                continue
            if os.path.normpath(p).startswith(os.path.normpath(quarantine_dir)):
                continue
                
            try:
                rel = os.path.relpath(p, dest_dir)
            except Exception:
                rel = os.path.basename(p)
            
            target_quar = os.path.join(quarantine_dir, rel)
            
            try:
                robust_move(p, target_quar)
                if os.path.normpath(p) == os.path.normpath(os.path.abspath(req.folder_path)):
                    primary_new_path = target_quar
            except Exception as move_err:
                errors.append(f"{os.path.basename(p)}: {move_err}")
                
        # Auto-prune empty canonical folders
        try:
            from cli.utils import prune_empty_directories
            prune_empty_directories(os.path.join(dest_dir, "ingested_raw"))
            prune_empty_directories(os.path.join(dest_dir, "proxies"))
            prune_empty_directories(os.path.join(dest_dir, "stills"))
            prune_empty_directories(os.path.join(dest_dir, "ingested_audio"))
        except Exception:
            pass

        if errors and not primary_new_path:
            raise HTTPException(status_code=500, detail="Move failed: " + "; ".join(errors))
            
        return {
            "status": "ok",
            "new_path": primary_new_path or os.path.join(quarantine_dir, os.path.basename(req.folder_path)),
            "warnings": errors if errors else None
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/api/project/restore_quarantine")
def restore_quarantine(req: FolderManageRequest):
    return reingest_folder(req)

@router.post("/api/project/delete_folder")
def delete_folder(req: FolderManageRequest):
    if not req.folder_path or not os.path.exists(req.folder_path):
        raise HTTPException(status_code=404, detail="Folder not found")
        
    dest_dir = req.dest_dir or os.path.dirname(os.path.dirname(req.folder_path))
    
    triad = find_triad_assets(dest_dir, req.folder_path)
    card_name = triad["card_name"]
    clean_stem = triad["clean_stem"]
    
    try:
        for target_p in triad["all_paths"]:
            safe_delete_or_trash(target_p, req.permanent)
            
        # Ensure the primary target is deleted even if not in triad all_paths
        if os.path.exists(req.folder_path):
            safe_delete_or_trash(req.folder_path, req.permanent)
                        
        # Clean up metadata.json
        meta_file = os.path.join(dest_dir, "metadata.json")
        if os.path.exists(meta_file):
            try:
                data = load_metadata_safe(dest_dir, "metadata.json")
                orig_len = len(data.get("clips", []))
                if triad["is_dir"] and card_name:
                    data["clips"] = [c for c in data.get("clips", []) if c.get("card") != card_name and not (c.get("ingested_path") and card_name in c.get("ingested_path"))]
                elif clean_stem:
                    data["clips"] = [c for c in data.get("clips", []) if clean_stem.lower() not in os.path.splitext(c.get("name", ""))[0].lower()]
                if len(data.get("clips", [])) != orig_len:
                    save_metadata_atomic(dest_dir, data, "metadata.json")
            except Exception:
                pass

        # Auto-cleanup empty parent directories in canonical folders and delete empty _quarantine immediately
        try:
            from cli.utils import prune_empty_directories
            prune_empty_directories(os.path.join(dest_dir, "ingested_raw"))
            prune_empty_directories(os.path.join(dest_dir, "proxies"))
            prune_empty_directories(os.path.join(dest_dir, "stills"))
            prune_empty_directories(os.path.join(dest_dir, "ingested_audio"))
            prune_empty_directories(dest_dir, protected_names={"ingested_raw", "ingested_audio", "proxies", "stills", "reports", "davinci_project", "export_xml"})
            cleanup_empty_quarantine(dest_dir)
        except Exception:
            pass
            
        return {"status": "ok", "deleted": req.folder_path, "associated_deleted_count": len(triad["all_paths"])}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/api/project/reingest_folder")
@router.post("/api/project/reindex_folder")
def reingest_folder(req: FolderManageRequest):
    """
    Re-Ingest (Bukan sekadar Re-Index):
    1. Memastikan foldering kanonikal di ingested_raw/[CARD]/
    2. Menghapus (purge) sisa proxy/still lama di _quarantine/ agar bersih
    3. Full metadata probe (ffprobe: fps, resolution, duration, timecode, brand, profile)
    4. Generate fresh Still Thumbnail langsung dari file RAW master
    5. Pendaftaran bersih ke Shoot List (metadata.json) dengan status proxy pending
    6. Menghapus folder _quarantine jika sudah kosong
    """
    if not req.folder_path or not os.path.exists(req.folder_path):
        raise HTTPException(status_code=404, detail="Folder not found")
        
    dest_dir = req.dest_dir
    meta_file = os.path.join(dest_dir, "metadata.json")
    if not os.path.exists(meta_file):
        raise HTTPException(status_code=404, detail="metadata.json not found in project")
        
    with open(meta_file, "r", encoding="utf-8") as f:
        meta_data = json.load(f)
        
    existing_clips = meta_data.get("clips", [])
    video_exts = ('.mp4', '.mov', '.braw', '.mxf', '.r3d', '.ari', '.arx', '.crm')
    from api.config_manager import get_ffprobe_path
    from cli.ingest import detect_camera_info, extract_quick_thumbnail
    
    scan_target = req.folder_path
    if not os.path.exists(scan_target):
        raise HTTPException(status_code=404, detail="Target not found")
        
    files_to_process = []
    if os.path.isfile(scan_target):
        if scan_target.lower().endswith(video_exts) and not os.path.basename(scan_target).startswith('.'):
            # Extract card name from path or req
            triad = find_triad_assets(dest_dir, scan_target)
            c_name = req.target_card_name or triad.get("card_name") or "Card_01"
            if c_name in ["_inbox", "_quarantine", "ingested_raw", "proxies", "stills"]:
                c_name = "Card_01"
            files_to_process.append((scan_target, os.path.basename(scan_target), c_name))
        else:
            # If a still or proxy file was selected, find the matching RAW
            triad = find_triad_assets(dest_dir, scan_target)
            c_name = req.target_card_name or triad.get("card_name") or "Card_01"
            if c_name in ["_inbox", "_quarantine", "ingested_raw", "proxies", "stills"]:
                c_name = "Card_01"
            # Search for RAW file in ingested_raw or _quarantine
            for search_root in [os.path.join(dest_dir, "ingested_raw"), os.path.join(dest_dir, "_quarantine")]:
                if os.path.exists(search_root):
                    for root, _, files in os.walk(search_root):
                        for file in files:
                            if file.lower().endswith(video_exts) and not file.startswith('.'):
                                if not triad["clean_stem"] or triad["clean_stem"].lower() in file.lower():
                                    files_to_process.append((os.path.join(root, file), file, c_name))
    else:
        # Directory selected
        card_dir_name = os.path.basename(scan_target)
        c_name = req.target_card_name or (card_dir_name if card_dir_name not in ["_quarantine", "ingested_raw", "proxies", "stills", "_inbox"] else "Card_01")
        
        # Scan inside scan_target for video files
        for root, _, files in os.walk(scan_target):
            parent_dir = os.path.basename(root)
            eff_card = req.target_card_name or (parent_dir if parent_dir not in ["_quarantine", "ingested_raw", "proxies", "stills", "_inbox"] else c_name)
            for file in files:
                if file.lower().endswith(video_exts) and not file.startswith('.'):
                    files_to_process.append((os.path.join(root, file), file, eff_card))
                    
        # If no video files found in scan_target, search corresponding card in ingested_raw or _quarantine
        if not files_to_process:
            for fallback_root in [os.path.join(dest_dir, "ingested_raw", c_name), os.path.join(dest_dir, "_quarantine")]:
                if os.path.exists(fallback_root):
                    for root, _, files in os.walk(fallback_root):
                        for file in files:
                            if file.lower().endswith(video_exts) and not file.startswith('.'):
                                files_to_process.append((os.path.join(root, file), file, c_name))
                    
    added_count = 0
    updated_count = 0
    
    for file_path, file_name, c_name in files_to_process:
        # Extract clean stem
        raw_stem = os.path.splitext(file_name)[0]
        clean_stem = raw_stem
        for suffix in ["_Proxy_Thumb", "_Proxy", "_Still_LUT1", "_Still_LUT2", "_Still_Log", "_Still", "_LUT1", "_LUT2", "_Log", "_RawThumb", "_Preview", "_Thumb"]:
            if clean_stem.endswith(suffix):
                clean_stem = clean_stem[:-len(suffix)]
                break
                
        # 1. Ensure Canonical Foldering in ingested_raw/<CARD>/
        canonical_raw_dir = os.path.join(dest_dir, "ingested_raw", c_name)
        os.makedirs(canonical_raw_dir, exist_ok=True)
        canonical_raw_file = os.path.join(canonical_raw_dir, file_name)
        if os.path.abspath(file_path) != os.path.abspath(canonical_raw_file):
            robust_move(file_path, canonical_raw_file)
            file_path = canonical_raw_file
            
        # 2. Purge any stale proxies, stills, or audio leftover in _quarantine/ for this clip
        purge_quarantine_triad_assets(dest_dir, clean_stem)
            
        norm_fp = os.path.normpath(file_path)
        file_size_bytes = os.path.getsize(file_path) if os.path.exists(file_path) else 0
        brand, profile = detect_camera_info(file_path)
        
        duration_sec = 0.0
        fps = 25.0
        resolution = "1920x1080"
        timecode = "00:00:00:00"
        
        try:
            ffprobe = get_ffprobe_path()
            r = subprocess.run([ffprobe, "-v", "error", "-show_format", "-show_streams", "-of", "json", file_path], capture_output=True, text=True, timeout=5)
            if r.stdout:
                probe_data = json.loads(r.stdout)
                duration_sec = float(probe_data.get("format", {}).get("duration", 0))
                for s in probe_data.get("streams", []):
                    if s.get("codec_type") == "video":
                        resolution = f"{s.get('width', 1920)}x{s.get('height', 1080)}"
                        r_fps = s.get("r_frame_rate", "25/1")
                        if "/" in r_fps:
                            num, den = r_fps.split("/")
                            fps = float(num) / float(den) if float(den) > 0 else 25.0
                        break
        except Exception:
            pass
            
        base_name_no_ext = os.path.splitext(file_name)[0]
        
        # 3. Extract FRESH Still Thumbnail directly from RAW Master
        stills_card_dir = os.path.join(dest_dir, "stills", c_name)
        os.makedirs(stills_card_dir, exist_ok=True)
        still_target = os.path.join(stills_card_dir, f"{base_name_no_ext}_Still.jpg")
        try:
            extract_quick_thumbnail(file_path, still_target, duration_sec, camera_brand=brand)
        except Exception as e:
            logger.warning(f"Could not generate quick still for {file_name}: {e}")
            
        still_path_val = still_target if os.path.exists(still_target) else ""
        
        # 4. Proxy status set to pending for fresh generation
        proxy_path_val = None
        proxy_status_val = "pending"
        still_paths_dict = {}
        
        # 5. Inherit Card Date if clip date is not set
        card_date = ""
        for c in existing_clips:
            if c.get("card") == c_name and c.get("date"):
                card_date = c.get("date")
                break
            
        # De-duplication match in existing_clips:
        matched_clip = None
        for c in existing_clips:
            c_ingested = os.path.normpath(c.get("ingested_path", ""))
            if c_ingested == norm_fp:
                matched_clip = c
                break
            if c.get("name") == file_name and c.get("card") == c_name:
                matched_clip = c
                break
            if c.get("name") == file_name and not os.path.exists(c.get("ingested_path", "")):
                matched_clip = c
                break
                
        if matched_clip:
            # Update existing clip in-place
            matched_clip["ingested_path"] = file_path
            matched_clip["card"] = c_name
            matched_clip["size_bytes"] = file_size_bytes
            matched_clip["size_mb"] = round(file_size_bytes / 1024 / 1024, 1)
            matched_clip["duration_seconds"] = round(duration_sec, 2)
            matched_clip["fps"] = round(fps, 3)
            matched_clip["resolution"] = resolution
            if req.camera and req.camera.strip():
                matched_clip["camera"] = req.camera.strip()
            if req.episode and req.episode.strip():
                matched_clip["episode"] = req.episode.strip()
            if card_date and not matched_clip.get("date"):
                matched_clip["date"] = card_date
            matched_clip["still_path"] = still_path_val
            matched_clip["ingest_still_path"] = still_path_val
            matched_clip["still_paths"] = {}
            matched_clip["proxy_path"] = None
            matched_clip["proxy_status"] = "pending"
            matched_clip["status"] = "ready"
            updated_count += 1
        else:
            # Add new clip
            new_clip_obj = {
                "name": file_name,
                "card": c_name,
                "ingested_path": file_path,
                "still_path": still_path_val,
                "ingest_still_path": still_path_val,
                "still_paths": {},
                "proxy_path": None,
                "proxy_status": "pending",
                "size_bytes": file_size_bytes,
                "size_mb": round(file_size_bytes / 1024 / 1024, 1),
                "duration_seconds": round(duration_sec, 2),
                "fps": round(fps, 3),
                "resolution": resolution,
                "timecode": timecode,
                "camera_brand": brand,
                "log_profile": profile,
                "camera": req.camera.strip() if req.camera and req.camera.strip() else "",
                "episode": req.episode.strip() if req.episode and req.episode.strip() else "",
                "date": card_date,
                "scene": "",
                "shot": "",
                "take": "",
                "rating": "OK",
                "status": "ready"
            }
            existing_clips.append(new_clip_obj)
            added_count += 1
            
    # Clean up duplicate entries in existing_clips (keep only unique (name, card, size_bytes))
    seen_unique = set()
    cleaned_clips = []
    for c in existing_clips:
        key = (c.get("name"), c.get("card"), c.get("size_bytes"))
        if key not in seen_unique:
            seen_unique.add(key)
            cleaned_clips.append(c)
            
    meta_data["clips"] = cleaned_clips
    save_metadata_atomic(dest_dir, meta_data, "metadata.json")
    
    # Auto-delete empty _quarantine folder immediately
    cleanup_empty_quarantine(dest_dir)
    
    return {
        "status": "ok",
        "added_clips_count": added_count,
        "updated_clips_count": updated_count,
        "total_clips": len(cleaned_clips)
    }

@router.post("/api/project/regenerate_stills")
def regenerate_stills(req: FolderManageRequest):
    """Regenerates missing thumbnails and cleans duplicates across the entire project."""
    dest_dir = req.dest_dir
    meta_file = os.path.join(dest_dir, "metadata.json")
    if not os.path.exists(meta_file):
        raise HTTPException(status_code=404, detail="metadata.json not found")
        
    with open(meta_file, "r", encoding="utf-8") as f:
        meta_data = json.load(f)
        
    from cli.ingest import extract_quick_thumbnail
    seen_unique = set()
    cleaned_clips = []
    fixed_stills_count = 0
    
    for c in meta_data.get("clips", []):
        key = (c.get("name"), c.get("card"), c.get("size_bytes"))
        if key in seen_unique:
            continue
        seen_unique.add(key)
        
        c_still = c.get("still_path") or c.get("ingest_still_path")
        c_video = c.get("ingested_path") or c.get("original_path")
        
        if (not c_still or not os.path.exists(c_still)) and c_video and os.path.exists(c_video):
            c_card = c.get("card") or os.path.basename(dest_dir)
            stills_card_dir = os.path.join(dest_dir, "stills", c_card)
            os.makedirs(stills_card_dir, exist_ok=True)
            base_name_no_ext = os.path.splitext(c.get("name", "clip"))[0]
            still_target = os.path.join(stills_card_dir, f"{base_name_no_ext}_Still.jpg")
            
            try:
                extract_quick_thumbnail(c_video, still_target, c.get("duration_seconds", 0.0), camera_brand=c.get("camera_brand"))
                if os.path.exists(still_target) and os.path.getsize(still_target) > 0:
                    c["still_path"] = still_target
                    c["ingest_still_path"] = still_target
                    fixed_stills_count += 1
            except Exception as e:
                logger.warning(f"Error regenerating still for {c.get('name')}: {e}")
                
        cleaned_clips.append(c)
        
    meta_data["clips"] = cleaned_clips
    if not save_metadata_atomic(dest_dir, meta_data, "metadata.json"):
        logger.warning("[Project] regenerate_stills: metadata.json write reported failure")
    return {"ok": True, "fixed_stills_count": fixed_stills_count}

@router.post("/api/project/repair_structure")
def api_repair_project_structure(req: FolderManageRequest):
    """Automatically scans for loose media files in project root or orphan stills in parent dir and restores them."""
    from tools.repair_project_structure import repair_project_structure
    res = repair_project_structure(req.dest_dir)
    if res.get("status") == "error":
        raise HTTPException(status_code=400, detail=res.get("message"))
    return res
