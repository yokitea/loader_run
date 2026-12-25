"""The project metadata read endpoint."""

import logging
import os

from fastapi import APIRouter, HTTPException

from api.metadata_io import load_metadata_safe, metadata_lock
from api.project_helpers import cleanup_empty_quarantine
from cli.project_lock import project_lock
from cli.exporters import export_json

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/api/metadata")
def get_metadata(dest_dir: str):
    metadata_path = os.path.join(dest_dir, "metadata.json")
    if not os.path.exists(metadata_path):
        raise HTTPException(status_code=404, detail="metadata.json not found")
    data = load_metadata_safe(dest_dir, "metadata.json")
    
    # Auto-cleanup empty _quarantine if user deleted contents in Finder
    cleanup_empty_quarantine(dest_dir)
        
    # Auto-purge any stale quarantine clips from Shoot List (if user deleted _quarantine in Finder or legacy data)
    patched = False
    if data.get("clips"):
        cleaned_active_clips = []
        for c in data["clips"]:
            ip = str(c.get("ingested_path", "")).replace("\\", "/")
            pp = str(c.get("proxy_path", "")).replace("\\", "/")
            sp = str(c.get("still_path", "")).replace("\\", "/")
            card = str(c.get("card", ""))
            
            # If clip is in _quarantine, remove from active Shoot List
            if "_quarantine" in ip or "_quarantine" in pp or "_quarantine" in sp or card == "_quarantine":
                patched = True
                continue
            cleaned_active_clips.append(c)
        data["clips"] = cleaned_active_clips

    # Sort clips alphabetically by filename to ensure chronological sequence (fixes existing projects too!)
    if data.get("clips"):
        data["clips"].sort(key=lambda c: c.get("name", "").lower())
        
    # Auto-patch missing prefixes for existing clips
    prefix = data.get("project_metadata", {}).get("project_prefix") or data.get("project_metadata", {}).get("project_code")
    if prefix and data.get("clips"):
        for c in data["clips"]:
            current_card = c.get("card", "")
            if not current_card or not current_card.startswith(f"{prefix}_"):
                ipath = str(c.get("ingested_path", "")).replace("\\", "/")
                parts = ipath.split("/")
                for i, part in enumerate(parts):
                    if part in ("ingested_raw", "ingested_audio") and i + 1 < len(parts):
                        extracted = parts[i+1]
                        # Only patch if the extracted one actually has the prefix
                        if extracted.startswith(f"{prefix}_"):
                            c["card"] = extracted
                            patched = True
                        break
                        
    # Ensure every clip has a persistent unique UUID id
    if data.get("clips"):
        for c in data["clips"]:
            if not c.get("id"):
                import uuid
                c["id"] = str(uuid.uuid4())
                patched = True

    # Auto-link missing proxies with STRICT CARD ISOLATION (backward compatibility for old projects)
    if data.get("clips"):
        proxies_dir = os.path.join(dest_dir, "proxies")
        if os.path.exists(proxies_dir):
            proxy_map = {}
            for root_dir, _, files in os.walk(proxies_dir):
                rel_to_proxies = os.path.relpath(root_dir, proxies_dir).replace("\\", "/")
                card_part = rel_to_proxies.split("/")[0] if rel_to_proxies != "." else ""
                for f in files:
                    if f.endswith(".mov") or f.endswith(".mp4"):
                        base = os.path.splitext(f)[0].replace('_Proxy', '').upper()
                        full_p = os.path.join(root_dir, f).replace("\\", "/")
                        if card_part:
                            proxy_map[(card_part, base)] = full_p
                        if base not in proxy_map:
                            proxy_map[base] = full_p
            
            for c in data["clips"]:
                if not c.get("proxy_path"):
                    name_base = os.path.splitext(c.get("name", ""))[0].upper()
                    c_card = c.get("card", "")
                    if (c_card, name_base) in proxy_map:
                        c["proxy_path"] = proxy_map[(c_card, name_base)]
                        patched = True
                    elif name_base in proxy_map and not c_card:
                        c["proxy_path"] = proxy_map[name_base]
                        patched = True

    # Auto-patch absolute paths for cross-platform / cross-drive portability
    def reanchor_path(path_str, clip=None):
        if not path_str: return path_str
        norm = path_str.replace("\\", "/")
        dest_norm = dest_dir.replace("\\", "/")
        
        # If it's already correct and exists, don't touch
        if norm.startswith(dest_norm) and os.path.exists(norm):
            return path_str
            
        known_folders = ["/ingested_raw/", "/ingested_audio/", "/proxies/", "/stills/", "/export_xml/", "/reports/", "/davinci_project/"]
        
        # Helper to find file by basename if folder structure changed
        def find_by_basename(basename, folder_type):
            search_dirs = [os.path.join(dest_dir, "_inbox")]
            card_name = clip.get("card") if clip else None
            ep_name = clip.get("episode_folder") if clip else None
            
            if card_name and ep_name:
                search_dirs.append(os.path.join(dest_dir, "proxies", card_name, ep_name))
                search_dirs.append(os.path.join(dest_dir, "stills", card_name, ep_name))
                search_dirs.append(os.path.join(dest_dir, "ingested_raw", card_name, ep_name))
                # Legacy fallback
                search_dirs.append(os.path.join(dest_dir, "proxies", ep_name, card_name))
                search_dirs.append(os.path.join(dest_dir, "stills", ep_name, card_name))
                search_dirs.append(os.path.join(dest_dir, "ingested_raw", ep_name, card_name))
            elif card_name:
                search_dirs.append(os.path.join(dest_dir, "proxies", card_name))
                search_dirs.append(os.path.join(dest_dir, "stills", card_name))
                search_dirs.append(os.path.join(dest_dir, "ingested_raw", card_name))
            elif ep_name:
                search_dirs.append(os.path.join(dest_dir, "proxies", ep_name))
                search_dirs.append(os.path.join(dest_dir, "stills", ep_name))
                search_dirs.append(os.path.join(dest_dir, "ingested_raw", ep_name))
            else:
                search_dirs.append(dest_dir)
            
            for sdir in search_dirs:
                if not os.path.exists(sdir): continue
                for root, _, files in os.walk(sdir):
                    if folder_type in root.replace("\\", "/"):
                        if basename in files:
                            return os.path.join(root, basename).replace("\\", "/")
            return None

        for f in known_folders:
            if f in norm:
                idx = norm.rfind(f)
                rel_part = norm[idx+1:]
                basename = os.path.basename(rel_part)
                
                # 1. Try with episode folder under category root (proxies/Episode_X/..., stills/Episode_X/...)
                if clip and clip.get("episode_folder"):
                    ep_clean = clip["episode_folder"]
                    cat_name = f.strip("/")
                    cat_ep_path = os.path.join(dest_dir, cat_name, ep_clean, os.path.normpath(rel_part)).replace("\\", "/")
                    if os.path.exists(cat_ep_path):
                        return cat_ep_path
                    ep_path = os.path.join(dest_dir, ep_clean, os.path.normpath(rel_part)).replace("\\", "/")
                    if os.path.exists(ep_path):
                        return ep_path
                        
                # 2. Try _inbox (for ingested/stills)
                if f in ["/ingested_raw/", "/ingested_audio/", "/stills/"]:
                    inbox_path = os.path.join(dest_dir, "_inbox", os.path.normpath(rel_part)).replace("\\", "/")
                    if os.path.exists(inbox_path):
                        return inbox_path
                        
                # 3. Try direct
                direct_path = os.path.join(dest_dir, os.path.normpath(rel_part)).replace("\\", "/")
                if os.path.exists(direct_path):
                    return direct_path
                    
                # 4. Deep search by basename (fixes Scene_1 vs PRCJ_Scene_1 renames)
                found = find_by_basename(basename, f.strip("/"))
                if found:
                    return found
                    
                if direct_path != norm:
                    return direct_path
        return path_str

    if data.get("clips"):
        for c in data["clips"]:
            # Check and patch all path fields
            for field in ["ingested_path", "proxy_path", "still_path", "preview_still_path", "ingest_still_path"]:
                old_p = c.get(field)
                if old_p:
                    new_p = reanchor_path(old_p, c)
                    if new_p != old_p.replace("\\", "/"):
                        c[field] = new_p
                        patched = True
            
            # Check dictionaries
            for dict_field in ["still_paths", "preview_still_paths"]:
                if c.get(dict_field):
                    for k, old_p in list(c[dict_field].items()):
                        new_p = reanchor_path(old_p, c)
                        if new_p != old_p.replace("\\", "/"):
                            c[dict_field][k] = new_p
                            patched = True

    # ─── AUTO-DEDUPLICATE CLIPS (Strict Single-Entry per on-disk file / card) ───
    if data.get("clips"):
        from cli.ingest import extract_quick_thumbnail
        dedup_map = {}
        cleaned_clips = []
        for c in data["clips"]:
            name = c.get("name", "").strip()
            if not name: continue
            
            card = c.get("card", "").strip()
            # If card is not set or is generic/ingested_raw, infer from ingested_path
            if not card or card in ["ingested_raw", "_quarantine"]:
                ip = str(c.get("ingested_path", "")).replace("\\", "/")
                if "/ingested_raw/" in ip:
                    card = ip.split("/ingested_raw/")[1].split("/")[0]
                    c["card"] = card
                elif dest_dir:
                    card = os.path.basename(dest_dir)
                    c["card"] = card
                    
            key = (card.lower(), name.lower())
            
            if key in dedup_map:
                # Merge into existing entry (keep whichever had metadata notes or valid paths)
                existing_entry = dedup_map[key]
                for meta_key in ["scene", "shot", "take", "rating", "notes", "camera", "episode", "shoot_date", "description", "director_notes"]:
                    if not existing_entry.get(meta_key) and c.get(meta_key):
                        existing_entry[meta_key] = c[meta_key]
                if (not existing_entry.get("still_path") or not os.path.exists(existing_entry.get("still_path", ""))) and c.get("still_path") and os.path.exists(c.get("still_path")):
                    existing_entry["still_path"] = c["still_path"]
                    existing_entry["ingest_still_path"] = c.get("ingest_still_path") or c["still_path"]
                if not existing_entry.get("proxy_path") and c.get("proxy_path"):
                    existing_entry["proxy_path"] = c["proxy_path"]
                patched = True
            else:
                dedup_map[key] = c
                cleaned_clips.append(c)
                
        # Auto-heal thumbnails and missing camera metadata for all cleaned clips
        for c in cleaned_clips:
            c_name = c.get("name", "")
            c_card = c.get("card") or os.path.basename(dest_dir)
            stills_card_dir = os.path.join(dest_dir, "stills", c_card)
            base_name_no_ext = os.path.splitext(c_name)[0]
            expected_still = os.path.join(stills_card_dir, f"{base_name_no_ext}_Still.jpg")
            
            # Auto-heal missing camera metadata (brand, model, log profile)
            if not c.get("camera_brand") or c.get("camera_brand") in ["", "UNKNOWN", "GENERIC"]:
                from cli.ingest import detect_camera_details
                vid_cand = c.get("ingested_path") or c.get("original_path") or c.get("path") or ""
                if not vid_cand or not os.path.exists(vid_cand):
                    cand1 = os.path.join(dest_dir, "ingested_raw", c_card, c_name)
                    cand2 = os.path.join(dest_dir, "ingested_raw", c_name)
                    if os.path.exists(cand1): vid_cand = cand1
                    elif os.path.exists(cand2): vid_cand = cand2
                b, lp, cm = detect_camera_details(vid_cand or c_name)
                if b and b != "UNKNOWN":
                    c["camera_brand"] = b
                    c["log_profile"] = lp
                    if cm and not c.get("camera_model"):
                        c["camera_model"] = cm
                    patched = True
            
            curr_still = c.get("still_path") or c.get("ingest_still_path")
            if curr_still and os.path.exists(curr_still) and os.path.getsize(curr_still) > 0:
                c["still_path"] = curr_still
                c["ingest_still_path"] = curr_still
            elif os.path.exists(expected_still) and os.path.getsize(expected_still) > 0:
                c["still_path"] = expected_still
                c["ingest_still_path"] = expected_still
                patched = True
            else:
                # Check _inbox path where ingest parks stills before scene confirmation
                inbox_still = os.path.join(stills_card_dir, "_inbox", f"{base_name_no_ext}_RawThumb.jpg")
                if os.path.exists(inbox_still) and os.path.getsize(inbox_still) > 0:
                    c["still_path"] = inbox_still
                    c["ingest_still_path"] = inbox_still
                    patched = True
                else:
                    vid_path = c.get("ingested_path") or c.get("original_path")
                    if not vid_path or not os.path.exists(vid_path):
                        cand1 = os.path.join(dest_dir, "ingested_raw", c_card, c_name)
                        cand2 = os.path.join(dest_dir, "ingested_raw", c_name)
                        if os.path.exists(cand1):
                            vid_path = cand1
                            c["ingested_path"] = cand1
                            patched = True
                        elif os.path.exists(cand2):
                            vid_path = cand2
                            c["ingested_path"] = cand2
                            patched = True
                    if vid_path and os.path.exists(vid_path):
                        try:
                            os.makedirs(stills_card_dir, exist_ok=True)
                            extract_quick_thumbnail(vid_path, expected_still, c.get("duration_seconds", 0.0), camera_brand=c.get("camera_brand"))
                            if os.path.exists(expected_still) and os.path.getsize(expected_still) > 0:
                                c["still_path"] = expected_still
                                c["ingest_still_path"] = expected_still
                                patched = True
                        except Exception:
                            pass
                        
        if len(cleaned_clips) != len(data["clips"]):
            patched = True
        data["clips"] = cleaned_clips

    if patched:
        try:
            with project_lock(os.path.dirname(metadata_path)), metadata_lock:
                export_json(data.get("clips", []), metadata_path, data.get("project_metadata"), preserve_backend_paths=True)
        except Exception as e:
            print(f"Notice: Failed to auto-persist reanchored metadata: {e}")
    
    reports_dir = os.path.join(dest_dir, "reports")
    if os.path.exists(os.path.join(reports_dir, "HTML", "shoot_list_report.html")) or os.path.exists(os.path.join(reports_dir, "shoot_list_report.html")):
        data["has_reports"] = True
        
    # Inject file modification time for the frontend
    try:
        import time
        mtime = os.path.getmtime(metadata_path)
        if "project_metadata" not in data:
            data["project_metadata"] = {}
        data["project_metadata"]["last_modified"] = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(mtime))
    except Exception:
        pass
    
    return data
