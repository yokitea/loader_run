"""Project catalog scan and clip moves."""

from fastapi import APIRouter
import os
import shutil
from fastapi import HTTPException
from api.metadata_io import load_metadata_safe
from api.models import MoveClipRequest
import logging
from cli.project_lock import project_lock
from cli.exporters import export_json
import shutil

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
