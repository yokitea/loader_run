
def format_card_name(card_name, clips_in_card=None):
    if not card_name:
        return "Unknown Card"
    cam = None
    if clips_in_card and len(clips_in_card) > 0:
        for c in clips_in_card:
            if c.get("camera"):
                cam = str(c.get("camera")).strip()
                break
    if cam:
        cam_clean = cam if cam.upper().startswith("CAM") else f"CAM {cam}"
        if cam_clean.upper() not in card_name.upper():
            return f"{card_name} - {cam_clean}"
    return card_name

import os
import re
from html import escape as html_escape
import json
import xml.etree.ElementTree as ET
from xml.dom import minidom
from cli.ingest import get_tc_fps, tc_to_frames, frames_to_tc

def natural_keys(text):
    """Sort strings with embedded numbers naturally (e.g. Card 2 before Card 10)."""
    return [int(c) if c.isdigit() else str(c).lower() for c in re.split(r'(\d+)', str(text or ''))]

def _resolve_shooting_date_sort(clip, project_metadata=None):
    """Returns a normalized ISO YYYY-MM-DD date string for reliable natural/chronological sorting."""
    from datetime import datetime, timedelta
    global_date = (project_metadata or {}).get('shoot_date', '')
    per_clip    = clip.get('shoot_date', '')
    is_ot       = clip.get('is_ot', False)
    
    date_candidate = per_clip or global_date
    if date_candidate:
        for fmt in ("%Y-%m-%d", "%d %B %Y", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
            try:
                dt = datetime.strptime(str(date_candidate).strip(), fmt)
                if is_ot and per_clip:
                    dt = dt - timedelta(days=1)
                return dt.strftime("%Y-%m-%d")
            except Exception:
                continue
        return str(date_candidate)
        
    raw_path = clip.get('path') or clip.get('ingested_path') or clip.get('original_path')
    if raw_path and os.path.exists(raw_path):
        try:
            dt = datetime.fromtimestamp(os.path.getmtime(raw_path))
            if is_ot:
                dt = dt - timedelta(days=1)
            return dt.strftime("%Y-%m-%d")
        except Exception:
            pass
    return '9999-99-99'

def get_global_by_card_sort_key(clip, project_metadata=None):
    """1. Global By Card Sort: Date -> Card -> Cam Label -> File Name -> Episode -> Scene -> Shot -> Take"""
    if project_metadata is None: project_metadata = {}
    is_series = project_metadata.get("project_type") == "series"
    
    shoot_date_sort = _resolve_shooting_date_sort(clip, project_metadata)
    card = str(clip.get("card") or clip.get("camera_brand") or "").strip()
    cam_label = str(clip.get("cam_label") or clip.get("camera_label") or clip.get("camera") or "").strip()
    file_name = str(clip.get("name") or "").strip()
    ep = str(clip.get("episode") or "").strip() if is_series else ""
    scene = str(clip.get("scene") or "").strip()
    shot = str(clip.get("shot") or "").strip()
    take = str(clip.get("take") or "").strip()
    
    return (
        natural_keys(shoot_date_sort),
        natural_keys(card),
        natural_keys(cam_label),
        natural_keys(file_name),
        natural_keys(ep),
        natural_keys(scene),
        natural_keys(shot),
        natural_keys(take)
    )

def get_editor_by_scene_sort_key(clip, project_metadata=None):
    """2. Editor By Scene Sort: Episode -> Scene -> Shot -> Take -> Card -> Cam Label -> File Name"""
    if project_metadata is None: project_metadata = {}
    is_series = project_metadata.get("project_type") == "series"
    
    ep = str(clip.get("episode") or "").strip() if is_series else ""
    scene = str(clip.get("scene") or "").strip()
    shot = str(clip.get("shot") or "").strip()
    take = str(clip.get("take") or "").strip()
    card = str(clip.get("card") or clip.get("camera_brand") or "").strip()
    cam_label = str(clip.get("cam_label") or clip.get("camera_label") or clip.get("camera") or "").strip()
    file_name = str(clip.get("name") or "").strip()
    
    return (
        natural_keys(ep),
        natural_keys(scene),
        natural_keys(shot),
        natural_keys(take),
        natural_keys(card),
        natural_keys(cam_label),
        natural_keys(file_name)
    )

def get_daily_by_date_sort_key(clip, project_metadata=None):
    """3. Daily Report By Date Sort: Date -> Card -> Cam Label -> File Name -> Episode -> Scene -> Shot -> Take"""
    return get_global_by_card_sort_key(clip, project_metadata)

def resolve_still(p, project_dir=None, card=None, episode=None):
    """Helper to prioritize existing still files, otherwise fallback to other extensions and search project_dir/stills.
    STRICT CARD ISOLATION: When card is known, NEVER search other cards' folders to avoid cross-card thumbnail collision!
    """
    if not p: return None
    if os.path.exists(p): return p
    
    # 1. Check direct path joined with project_dir
    if project_dir:
        cleaned_p = p.replace("\\", "/").lstrip("/")
        direct_cand = os.path.join(project_dir, cleaned_p)
        if os.path.exists(direct_cand):
            return direct_cand
    
    b, e = os.path.splitext(p)
    
    def check_exts(base):
        for ext in ('.png', '.PNG', '.jpg', '.JPG', '.jpeg', '.JPEG', '.webp', '.WEBP'):
            if os.path.exists(base + ext): return base + ext
        return None

    # Try original path with different extensions
    res = check_exts(b)
    if res: return res
    
    # Try project_dir joined path with different extensions
    if project_dir:
        cleaned_b = b.replace("\\", "/").lstrip("/")
        res_proj = check_exts(os.path.join(project_dir, cleaned_b))
        if res_proj: return res_proj
    
    # Fallback to search in project_dir/stills
    if project_dir:
        stills_dir = os.path.join(project_dir, "stills")
        if os.path.exists(stills_dir):
            card_cand = card
            norm_p = p.replace("\\", "/")
            if not card_cand and "/stills/" in norm_p:
                after_stills = norm_p.split("/stills/")[1]
                parts = after_stills.split("/")
                if len(parts) > 1 and parts[0] != "Episode":
                    card_cand = parts[0]
            
            search_roots = []
            if card_cand:
                c_dir = os.path.join(stills_dir, card_cand)
                if os.path.exists(c_dir):
                    search_roots.append(c_dir)
                else:
                    # Legacy fallback: stills/Episode_X/Card_Y
                    for root_check, dirs_check, _ in os.walk(stills_dir):
                        if card_cand in dirs_check:
                            search_roots.append(os.path.join(root_check, card_cand))
            else:
                search_roots.append(stills_dir)
            
            fn = os.path.basename(p)
            for search_base in search_roots:
                for root, _, files in os.walk(search_base):
                    if fn in files:
                        return os.path.join(root, fn)
                raw_base = fn.split('_Still_')[0].split('_RawThumb')[0].split('_Proxy_Still_')[0].split('_Proxy')[0]
                if raw_base:
                    for root, _, files in os.walk(search_base):
                        for f in files:
                            if raw_base in f and f.lower().endswith(('.jpg', '.png', '.jpeg')):
                                if 'LUT1' in fn and 'LUT1' in f:
                                    return os.path.join(root, f)
                                elif 'LUT2' in fn and 'LUT2' in f:
                                    return os.path.join(root, f)
                                elif 'Log' in fn and ('Log' in f or 'RawThumb' in f):
                                    return os.path.join(root, f)
                                elif 'RawThumb' in fn and 'RawThumb' in f:
                                    return os.path.join(root, f)
                    # Generic fallback within this specific card only
                    for root, _, files in os.walk(search_base):
                        for f in files:
                            if raw_base in f and f.lower().endswith(('.jpg', '.png', '.jpeg')):
                                return os.path.join(root, f)
    return None

def get_best_still(clip, project_dir=None):
    """Resolve the best available thumbnail for a clip, trying all sources in priority order.
    STRICT CARD ISOLATION: Isolates search to clip's card so identical clip names across cards never clash!
    """
    card = clip.get("card")
    ep = clip.get("episode") or clip.get("episode_folder")
    sp = clip.get("still_paths") or clip.get("preview_still_paths") or {}
    candidates = [
        clip.get("proxy_still_path"),
        clip.get("still_path"),
        sp.get("lut1"),
        sp.get("lut2"),
        sp.get("log"),
        clip.get("preview_still_path"),
        clip.get("ingest_still_path"),
    ]
    for candidate in candidates:
        if candidate:
            resolved = resolve_still(candidate, project_dir, card=card, episode=ep)
            if resolved and os.path.exists(resolved):
                return resolved
    return None

def resolve_clip_display_name(clip):
    """Resolve the best display name for a clip, prioritizing renamed proxy name."""
    if clip.get("renamed_to"):
        return clip["renamed_to"]
    proxy_path = clip.get("proxy_path") or clip.get("proxy_filename")
    if proxy_path:
        base = os.path.splitext(os.path.basename(str(proxy_path)))[0]
        if base.endswith("_Proxy"):
            base = base[:-6]
        orig_base = os.path.splitext(clip.get("name", ""))[0]
        if base and base != orig_base:
            return base
    return clip.get("name", "")

def export_json(clips_data, output_path, project_metadata=None, preserve_backend_paths=True, overwrite=False):
    """Saves the clips metadata list to a JSON file."""
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    existing_clips = []
    data = {}
    
    if os.path.exists(output_path):
        try:
            with open(output_path, "r") as f:
                old_data = json.load(f)
                if not overwrite:
                    existing_clips = old_data.get("clips", [])
                data = old_data
        except Exception:
            pass
            
    # Strict Deduplication: Match by (card.lower(), name.lower()) OR id OR ingested_path
    def get_clip_lookup_keys(clip_obj):
        keys = []
        name = str(clip_obj.get("name", "")).strip().lower()
        card = str(clip_obj.get("card", "Unknown")).strip().lower()
        if name and card:
            keys.append(f"cn:{card}_{name}")
        if clip_obj.get("id"):
            keys.append(f"id:{clip_obj['id']}")
        ip = str(clip_obj.get("ingested_path", "")).strip()
        if ip:
            keys.append(f"ip:{os.path.normpath(ip).lower()}")
        return keys

    existing_lookup = {}
    for i, c in enumerate(existing_clips):
        for k in get_clip_lookup_keys(c):
            if k not in existing_lookup:
                existing_lookup[k] = i
                
    for new_clip in clips_data:
        matched_idx = None
        for k in get_clip_lookup_keys(new_clip):
            if k in existing_lookup:
                matched_idx = existing_lookup[k]
                break
                
        if matched_idx is not None:
            old_clip = existing_clips[matched_idx]
            preserved_keys = ["card", "scene", "shot", "take", "rating", "notes", "clip_id", "original_clip_name", "proxy_clip_name", "metadata"]
            if preserve_backend_paths:
                preserved_keys += ["proxy_path", "still_path", "still_paths", "ingested_path", "ingest_still_path"]
            if new_clip.get("moved_to"):
                preserved_keys = ["card", "scene", "shot", "take", "rating", "notes", "clip_id", "original_clip_name", "proxy_clip_name", "metadata"]
                
            for pk in preserved_keys:
                if pk in old_clip and (pk not in new_clip or new_clip[pk] is None):
                    new_clip[pk] = old_clip[pk]
            old_clip.update(new_clip)
        else:
            existing_clips.append(new_clip)
            new_idx = len(existing_clips) - 1
            for k in get_clip_lookup_keys(new_clip):
                existing_lookup[k] = new_idx
                
    # Final pass: Guarantee strictly 1 entry per (card.lower(), name.lower())
    deduped_final = []
    seen_cards_names = set()
    for c in existing_clips:
        c_name = str(c.get("name", "")).strip().lower()
        c_card = str(c.get("card", "Unknown")).strip().lower()
        if not c_name: continue
        unique_key = (c_card, c_name)
        if unique_key not in seen_cards_names:
            seen_cards_names.add(unique_key)
            deduped_final.append(c)
            
    existing_clips = deduped_final
            
    # Ensure standard schema across all clips for NLE & SpeedFlow interoperability
    for c in existing_clips:
        if not c.get("clip_id"):
            c["clip_id"] = c.get("id") or f"{c.get('card', 'Unknown')}_{c.get('name', '')}"
        if not c.get("original_clip_name") and c.get("name"):
            c["original_clip_name"] = c.get("name", "")
        if c.get("proxy_path") and not c.get("proxy_clip_name"):
            c["proxy_clip_name"] = os.path.basename(c["proxy_path"])
        if "metadata" not in c or not isinstance(c["metadata"], dict):
            c["metadata"] = {
                "scene": c.get("scene", ""),
                "shot": c.get("shot", ""),
                "take": c.get("take", ""),
                "episode": c.get("episode", ""),
                "rating": c.get("rating", ""),
                "notes": c.get("notes", "")
            }
            
    # Sort clips alphabetically by filename to keep the JSON on disk clean and chronological
    existing_clips.sort(key=lambda c: str(c.get("name", "")).lower())
    data["clips"] = existing_clips
    
    if project_metadata is not None:
        data["project_metadata"] = project_metadata
        
    # Atomic write: backup existing, write to temp file with fsync, then rename
    if os.path.exists(output_path):
        try:
            import shutil
            shutil.copy2(output_path, output_path + ".bak")
        except Exception:
            pass

    tmp_path = output_path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
        f.flush()
        try:
            os.fsync(f.fileno())
        except Exception:
            pass
    os.replace(tmp_path, output_path)
    print(f"Exported JSON metadata to: {output_path}")

def export_edl(clips_data, output_path, ok_only=False, project_metadata=None):
    """Generates a CMX 3600 EDL (Edit Decision List) for OK/good takes."""
    if project_metadata is None: project_metadata = {}
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    
    # Filter only OK takes if ok_only is True
    if ok_only:
        ok_clips = [c for c in clips_data if c.get("rating") == "OK"]
        if not ok_clips:
            ok_clips = clips_data
    else:
        ok_clips = clips_data
        
    title = str(project_metadata.get("project_title", "LOADERFLOW_ROUGH_CUT")).upper().replace(" ", "_")
    lines = [
        f"TITLE: {title}",
        "FCM: NON-DROP FRAME",
        ""
    ]
    
    timeline_frames = 0
    fps_base = 24 # Default to 24 fps for timeline
    
    for idx, clip in enumerate(ok_clips):
        fps = clip.get("fps", 24.0)
        fps_b = get_tc_fps(fps)
        if idx == 0:
            fps_base = fps_b
            
        start_tc = clip.get("start_tc", "00:00:00:00")
        end_tc = clip.get("end_tc", "00:00:00:00")
        duration_sec = clip.get("duration_seconds", 0.0)
        duration_frames = int(round(duration_sec * fps_b))
        
        # Calculate timeline record in/out
        # Record starts at 01:00:00:00 (standard EDL timeline start)
        rec_start_frames = tc_to_frames("01:00:00:00", fps_base) + timeline_frames
        rec_end_frames = rec_start_frames + duration_frames
        
        rec_start_tc = frames_to_tc(rec_start_frames, fps_base)
        rec_end_tc = frames_to_tc(rec_end_frames, fps_base)
        
        # Truncate clip name for EDL reel ID (8 chars max, alphanumeric)
        reel_id = os.path.splitext(clip["name"])[0][:8].upper()
        # Ensure it has no special characters
        reel_id = "".join(c for c in reel_id if c.isalnum())
        if not reel_id:
            reel_id = f"AX{idx+1:03d}"
            
        # Format CMX 3600 line
        # 001  REELID   V     C        10:14:05:00 10:14:08:00 01:00:00:00 01:00:03:00
        line_num = f"{idx + 1:03d}"
        lines.append(f"{line_num}  {reel_id:<8} V     C        {start_tc} {end_tc} {rec_start_tc} {rec_end_tc}")
        lines.append(f"* FROM CLIP NAME: {clip['name']}")
        if clip.get("scene") or clip.get("take"):
            lines.append(f"* SCENE: {clip.get('scene', '-')} TAKE: {clip.get('take', '-')}")
        lines.append("")
        
        timeline_frames += duration_frames
        
    with open(output_path, "w") as f:
        f.write("\n".join(lines))
    print(f"Exported EDL to: {output_path}")

def get_overlapping_audio(video_clip, audio_clips_data, fps_base):
    if not audio_clips_data: return []
    v_start = tc_to_frames(video_clip.get("start_tc", "00:00:00:00"), fps_base)
    v_dur = int(video_clip.get("duration_seconds", 0) * fps_base)
    v_end = v_start + v_dur
    
    overlaps = []
    for a in audio_clips_data:
        a_start = tc_to_frames(a.get("start_tc", "00:00:00:00"), fps_base)
        a_dur = int(a.get("duration_seconds", 0) * fps_base)
        a_end = a_start + a_dur
        
        if v_start < a_end and a_start < v_end:
            overlaps.append({
                "clip": a,
                "offset_frames": a_start - v_start,
                "start_frames": a_start,
                "dur_frames": a_dur
            })
    return overlaps


def export_html_editor_report(clips_data, output_path, project_metadata=None):
    if project_metadata is None: project_metadata = {}
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    
    html = """<!DOCTYPE html>
<html lang="en" style="background-color: #121214; color-scheme: dark;">
<head>
    <meta charset="UTF-8">
    <meta name="color-scheme" content="dark">
    <title>LoaderFlow - Editor Scene Report</title>
    <style>
        html { background-color: #121214; color-scheme: dark; }
        body { font-family: 'Inter', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background-color: #121214; color: #e1e1e6; margin: 0; padding: 16px; }
        ::-webkit-scrollbar { width: 10px; height: 10px; }
        ::-webkit-scrollbar-track { background: #121214; }
        ::-webkit-scrollbar-thumb { background: #323238; border-radius: 5px; }
        ::-webkit-scrollbar-thumb:hover { background: #4a4a52; }
        .header { display: flex; justify-content: space-between; align-items: flex-start; border-bottom: 2px solid #29292e; padding-bottom: 16px; margin-bottom: 24px; }
        h1 { margin: 0; font-size: 28px; color: #04d361; font-weight: 700; }
        .meta-summary { font-size: 14px; color: #a8a8b3; margin-top: 4px; }
        .project-details { display: grid; grid-template-columns: 1fr 1fr; gap: 8px 32px; margin-top: 16px; font-size: 14px; color: #a8a8b3; }
        .project-details strong { color: #e1e1e6; margin-left: 8px; }
        .clip-card { background: #202024; border: 1px solid #29292e; border-radius: 8px; margin-bottom: 20px; padding: 16px; display: flex; gap: 20px; }
        .clip-card.OK { border-left: 6px solid #04d361; }
        .clip-card.ALT { border-left: 6px solid #fba84a; }
        .clip-card.NG { border-left: 6px solid #f75a68; }
        .thumbnail-container { width: 280px; height: 158px; background: #121214; border-radius: 6px; overflow: hidden; display: flex; align-items: center; justify-content: center; border: 1px solid #29292e; }
        .thumbnail-container img { width: 100%; height: auto; object-fit: cover; }
        .no-image { color: #7c7c8a; font-size: 12px; }
        .clip-info { flex: 1; display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
        .clip-info-header { grid-column: 1 / -1; display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #29292e; padding-bottom: 8px; }
        .clip-name { font-size: 18px; font-weight: 600; color: #ffffff; }
        .rating-badge { padding: 4px 10px; border-radius: 4px; font-size: 12px; font-weight: 700; background: #323238; color: #a8a8b3; }
        .rating-badge.ok { background: rgba(4, 211, 97, 0.2); color: #04d361; border: 1px solid #04d361; }
        .rating-badge.alt { background: rgba(251, 168, 74, 0.2); color: #fba84a; border: 1px solid #fba84a; }
        .rating-badge.ng { background: rgba(247, 90, 104, 0.2); color: #f75a68; border: 1px solid #f75a68; }
        .meta-field { font-size: 13px; color: #e1e1e6; }
        .meta-field span { display: block; color: #7c7c8a; font-size: 11px; text-transform: uppercase; letter-spacing: 0.5px; margin-bottom: 4px; }
        .meta-notes { grid-column: 1 / -1; background: #121214; padding: 12px; border-radius: 6px; font-size: 14px; color: #e1e1e6; margin-top: 6px; }
        .meta-notes span { display: inline-block; color: #7c7c8a; font-size: 11px; text-transform: uppercase; letter-spacing: 0.5px; margin-right: 12px; min-width: 60px; }
    </style>
</head>
<body>
    <div class="header">
        <div>
            <h1>LoaderFlow</h1>
            <div class="meta-summary">{report_sub}</div>
            {project_details_html}
        </div>
        <div class="meta-summary" style="text-align: right;">
            <div>Total Clips: <strong>{total_clips}</strong></div>
            <div>Generated: <strong>{gen_date}</strong></div>
        </div>
    </div>
    
    <div class="clips-container">
"""
    import datetime
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    report_sub = "Editor Scene Report"
    ep = project_metadata.get("_report_episode") if project_metadata else None
    sc = project_metadata.get("_report_scene") if project_metadata else None
    if ep and sc:
        report_sub = f"Editor Scene Report — Episode {ep} · Scene {sc}"
    elif sc:
        report_sub = f"Editor Scene Report — Scene {sc}"
    elif ep:
        report_sub = f"Editor Scene Report — Episode {ep}"
    
    project_details_html = ""
    if project_metadata and any(project_metadata.values()):
        project_details_html = '<div class="project-details">'
        if project_metadata.get("project_title"): project_details_html += f'<div>TITLE:<strong>{html_escape(str(project_metadata["project_title"]))}</strong></div>'
        if project_metadata.get("director"): project_details_html += f'<div>DIR:<strong>{html_escape(str(project_metadata["director"]))}</strong></div>'
        if project_metadata.get("dop"): project_details_html += f'<div>DOP:<strong>{html_escape(str(project_metadata["dop"]))}</strong></div>'
        if project_metadata.get("ph_studio"): project_details_html += f'<div>PH / STUDIO:<strong>{html_escape(str(project_metadata["ph_studio"]))}</strong></div>'
        if project_metadata.get("editor"): project_details_html += f'<div>EDITOR:<strong>{html_escape(str(project_metadata["editor"]))}</strong></div>'
        if project_metadata.get("loader"): project_details_html += f'<div>LOADER:<strong>{html_escape(str(project_metadata["loader"]))}</strong></div>'
        project_details_html += '</div>'
        
    html = html.replace("{total_clips}", str(len(clips_data))).replace("{gen_date}", now_str).replace("{project_details_html}", project_details_html).replace("{report_sub}", report_sub)
    
    # Group clips by scene or episode/scene
    grouped_clips = {}
    is_series = project_metadata.get("project_type") == "series"
    for clip in clips_data:
        scene = clip.get("scene") or "Unsorted"
        ep = clip.get("episode") or ""
        group_key = (ep, scene)
        if group_key not in grouped_clips:
            grouped_clips[group_key] = []
        grouped_clips[group_key].append(clip)
        
    # Sort scenes naturally: Episode -> Scene
    sorted_group_keys = sorted(grouped_clips.keys(), key=lambda k: (natural_keys(k[0]), natural_keys(k[1])))
    project_dir = os.path.dirname(os.path.dirname(output_path))
        
    for (ep, scene) in sorted_group_keys:
        scene_clips = grouped_clips[(ep, scene)]
        # Sort by Shot -> Take -> Card -> Cam Label -> File Name
        scene_clips.sort(key=lambda x: get_editor_by_scene_sort_key(x, project_metadata))
        
        scene_title = f"Episode {ep} / SCENE: {scene}" if is_series and ep else f"SCENE: {scene}"
        html += f"<div style='margin-top: 40px; margin-bottom: 16px; padding-bottom: 8px; border-bottom: 2px solid #29292e;'><h2 style='margin: 0; color: #04d361; font-size: 24px; display: flex; align-items: baseline;'>{scene_title}</h2></div>\n"
        
        for clip in scene_clips:
            episode_tag = f"<span style='color: #04d361; font-size: 14px; margin-right: 8px;'>[Eps {clip.get('episode')}]</span>" if is_series and clip.get("episode") else ""
            best_still = get_best_still(clip, project_dir)
                
            still_rel_path = ""
            if best_still and os.path.exists(best_still):
                still_rel_path = os.path.relpath(best_still, os.path.dirname(output_path)).replace("\\", "/")
                
            badge_class = str(clip.get("rating") or "").lower() or "none"
            card_class = clip.get("rating", "") or "NONE"
            
            still_html = f"<img src='{still_rel_path}' alt='Still'>" if still_rel_path else "<span class='no-image'>No Still Grab</span>"
            
            notes_html = f"<div class='meta-notes'><span>Notes</span>{html_escape(str(clip['notes']))}</div>" if clip.get("notes") else ""
            ot_tag_html = "<span style='color: #ff4d4d; font-size: 12px; margin-left: 8px;'>[OVER TIME]</span>" if clip.get("is_ot") else ""
            isolate_tag_html = "<span style='color: #38bdf8; font-size: 12px; margin-left: 8px;'>[ISOLATED]</span>" if clip.get("isolate_shot") else ""
            card_display = format_card_name(clip.get("card") or "-", [clip])
            
            html += f"""
            <div class="clip-card {card_class}">
                <div class="thumbnail-container">
                    {still_html}
                </div>
                <div class="clip-info">
                    <div class="clip-info-header">
                        <div class="clip-name">{resolve_clip_display_name(clip)}{ot_tag_html}{isolate_tag_html}</div>
                        <span class="rating-badge {badge_class}">{clip.get('rating') or 'UNRATED'}</span>
                    </div>
                    <div class="meta-field">
                        <span>Card</span>
                        <strong>{card_display}</strong>
                    </div>
                    <div class="meta-field">
                        <span>Scene / Shot / Take</span>
                        SCENE: <strong>{clip.get('scene') or '-'}</strong> | SHOT: <strong>{clip.get('shot') or '-'}</strong> | TAKE: <strong>{clip.get('take') or '-'}</strong>
                    </div>
                    <div class="meta-field">
                        <span>Location</span>
                        <strong>{clip.get('int_ext') or '-'}</strong> | <strong>{clip.get('location') or '-'}</strong>
                    </div>
                    <div class="meta-field">
                        <span>Timecode Range</span>
                        {clip.get('start_tc')} &rarr; {clip.get('end_tc')}
                    </div>
                    <div class="meta-field">
                        <span>Resolution</span>
                        {clip.get('resolution')}
                    </div>
                    {notes_html}
                </div>
            </div>
            """
        
    html += """
    </div>
</body>
</html>
"""
    
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html)
        
    return True


def get_fcpxml_format_info(fps):
    """Returns compliant Apple FCPXML format name and frame duration string."""
    if abs(fps - 23.976) < 0.05 or abs(fps - 23.98) < 0.05:
        return "FFVideoFormat1080p2398", "1001/24000s"
    elif abs(fps - 24.0) < 0.05:
        return "FFVideoFormat1080p24", "1000/24000s"
    elif abs(fps - 25.0) < 0.05:
        return "FFVideoFormat1080p25", "1000/25000s"
    elif abs(fps - 29.97) < 0.05:
        return "FFVideoFormat1080p2997", "1001/30000s"
    elif abs(fps - 30.0) < 0.05:
        return "FFVideoFormat1080p30", "1000/30000s"
    elif abs(fps - 50.0) < 0.05:
        return "FFVideoFormat1080p50", "1000/50000s"
    elif abs(fps - 59.94) < 0.05:
        return "FFVideoFormat1080p5994", "1001/60000s"
    elif abs(fps - 60.0) < 0.05:
        return "FFVideoFormat1080p60", "1000/60000s"
    else:
        int_fps = int(round(fps)) if fps > 0 else 24
        return f"FFVideoFormat1080p{int_fps}", f"1/{int_fps}s"

def frames_to_fcpxml_time(frames, fps):
    """Converts exact frame count to FCPXML rational time string."""
    if frames == 0 or frames == 0.0:
        return "0s"
    f_int = int(round(frames))
    if f_int == 0:
        return "0s"
    if abs(fps - 23.976) < 0.05 or abs(fps - 23.98) < 0.05:
        return f"{f_int * 1001}/24000s"
    elif abs(fps - 29.97) < 0.05:
        return f"{f_int * 1001}/30000s"
    elif abs(fps - 59.94) < 0.05:
        return f"{f_int * 1001}/60000s"
    else:
        int_fps = int(round(fps)) if fps > 0 else 24
        return f"{f_int}/{int_fps}s"

def sec_to_timeline_time(sec, timeline_fps):
    """Converts seconds into an exact rational time string on the sequence timeline frame boundary."""
    if sec == 0 or sec == 0.0:
        return "0s"
    if abs(timeline_fps - 23.976) < 0.05 or abs(timeline_fps - 23.98) < 0.05:
        frames = int(round(sec * 24000.0 / 1001.0))
        return f"{frames * 1001}/24000s" if frames != 0 else "0s"
    elif abs(timeline_fps - 29.97) < 0.05:
        frames = int(round(sec * 30000.0 / 1001.0))
        return f"{frames * 1001}/30000s" if frames != 0 else "0s"
    elif abs(timeline_fps - 59.94) < 0.05:
        frames = int(round(sec * 60000.0 / 1001.0))
        return f"{frames * 1001}/60000s" if frames != 0 else "0s"
    else:
        int_fps = int(round(timeline_fps)) if timeline_fps > 0 else 24
        frames = int(round(sec * int_fps))
        return f"{frames}/{int_fps}s" if frames != 0 else "0s"

def export_fcpxml(clips_data, output_path, ok_only=False, audio_clips_data=None):
    """Generates an FCPXML v1.9 compliant with Final Cut Pro 10.8+ and DaVinci Resolve."""
    import math
    from pathlib import Path
    
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    
    target_clips = clips_data
    if ok_only:
        target_clips = [c for c in clips_data if c.get("rating") == "OK"]
        if not target_clips:
            target_clips = clips_data # Fallback
            
    root = ET.Element("fcpxml", version="1.9")
    resources = ET.SubElement(root, "resources")
    
    fps_base = 24.0
    if target_clips:
        fps_base = float(target_clips[0].get("fps", 24.0))
        
    format_map = {}
    timeline_fmt_name, timeline_frame_dur = get_fcpxml_format_info(fps_base)
    ET.SubElement(resources, "format", id="r1", name=timeline_fmt_name, frameDuration=timeline_frame_dur, width="1920", height="1080")
    format_map[round(fps_base, 3)] = "r1"

    for idx, clip in enumerate(target_clips):
        asset_id = f"r{idx+2}"
        
        file_path = clip.get("proxy_path") or clip.get("transcoded_path") or clip.get("ingested_path")
        if not file_path and clip.get("folder_location"):
             file_path = os.path.join(clip["folder_location"], clip["name"])
        if not file_path and clip.get("original_path"):
             file_path = clip.get("original_path")
             
        file_url = ""
        if file_path:
            try:
                file_url = Path(os.path.abspath(file_path)).as_uri()
            except Exception:
                file_url = "file://" + file_path
            
        clip_fps = float(clip.get("fps") or fps_base)
        clip_fps_rounded = round(clip_fps, 3)
        if clip_fps_rounded not in format_map:
            fmt_id = f"r_fmt_{len(format_map) + 1}"
            f_name, f_dur = get_fcpxml_format_info(clip_fps)
            ET.SubElement(resources, "format", id=fmt_id, name=f_name, frameDuration=f_dur, width="1920", height="1080")
            format_map[clip_fps_rounded] = fmt_id
            
        asset_fmt_id = format_map[clip_fps_rounded]
        clip_fps_b = get_tc_fps(clip_fps)
        start_tc = clip.get("start_tc") or "00:00:00:00"
        asset_start_frames = tc_to_frames(start_tc, clip_fps_b)
        asset_start_str = frames_to_fcpxml_time(asset_start_frames, clip_fps)
        
        dur_sec = float(clip.get("duration_seconds") or 0.0)
        dur_frames = int(round(dur_sec * clip_fps))
        dur_str = frames_to_fcpxml_time(dur_frames, clip_fps)
        
        # CRITICAL: asset name MUST remain the original RAW name (clip["name"]) so that offline-to-online conforming in Resolve works perfectly!
        # Note: In FCPXML 1.9+, start MUST match the embedded timecode of the media file so FCP links the edit range correctly.
        asset_node = ET.SubElement(
            resources, "asset",
            id=asset_id,
            name=clip["name"],
            start=asset_start_str,
            duration=dur_str,
            hasVideo="1",
            format=asset_fmt_id,
            hasAudio="1"
        )
        ET.SubElement(asset_node, "media-rep", kind="original-media", src=file_url)

    if audio_clips_data:
        for idx, a_clip in enumerate(audio_clips_data):
            asset_id = f"aud_r{idx+1}"
            a_file_path = a_clip.get("original_path") or a_clip.get("ingested_path")
            a_url = ""
            if a_file_path:
                try:
                    a_url = Path(os.path.abspath(a_file_path)).as_uri()
                except Exception:
                    a_url = "file://" + a_file_path
                    
            a_start_tc = a_clip.get("start_tc") or "00:00:00:00"
            a_fps_b = get_tc_fps(fps_base)
            a_start_frames = tc_to_frames(a_start_tc, a_fps_b)
            a_start_str = frames_to_fcpxml_time(a_start_frames, fps_base)
            
            a_dur_sec = float(a_clip.get("duration_seconds") or 0.0)
            a_dur_frames = int(round(a_dur_sec * fps_base))
            a_dur_str = frames_to_fcpxml_time(a_dur_frames, fps_base)
            
            a_asset_node = ET.SubElement(
                resources, "asset",
                id=asset_id,
                name=a_clip["name"],
                start=a_start_str,
                duration=a_dur_str,
                hasAudio="1"
            )
            ET.SubElement(a_asset_node, "media-rep", kind="original-media", src=a_url)

    total_seq_sec = sum(float(c.get("duration_seconds") or 0.0) for c in target_clips)
    total_seq_dur_str = sec_to_timeline_time(total_seq_sec, fps_base)

    library = ET.SubElement(root, "library")
    event = ET.SubElement(library, "event", name="LoaderFlow Ingest")
    project = ET.SubElement(event, "project", name="Rough Cut (OK Takes)" if ok_only else "Rough Cut (All Clips)")
    sequence = ET.SubElement(project, "sequence", format="r1", duration=total_seq_dur_str, tcStart="0s", tcFormat="NDF")
    spine = ET.SubElement(sequence, "spine")
    
    cumulative_offset_sec = 0.0
    for idx, clip in enumerate(target_clips):
        asset_id = f"r{idx+2}"
        clip_fps = float(clip.get("fps") or fps_base)
        clip_fps_b = get_tc_fps(clip_fps)
        start_tc = clip.get("start_tc") or "00:00:00:00"
        asset_start_frames = tc_to_frames(start_tc, clip_fps_b)
        dur_sec = float(clip.get("duration_seconds", 0.0) or 0.0)
        
        # Subclip Conforming (SpeedFlow / NLE Mark In/Out)
        mark_in_val = clip.get("mark_in")
        mark_out_val = clip.get("mark_out")
        in_sec = float(mark_in_val) if mark_in_val is not None else 0.0
        out_sec = float(mark_out_val) if mark_out_val is not None else dur_sec
        if out_sec <= in_sec or out_sec > dur_sec:
            in_sec = 0.0
            out_sec = dur_sec
            
        effective_dur_sec = max(0.04, out_sec - in_sec) if out_sec > in_sec else dur_sec
        
        in_frames = int(round(in_sec * clip_fps))
        clip_start_frames = asset_start_frames + in_frames
        clip_start_str = frames_to_fcpxml_time(clip_start_frames, clip_fps)
        
        # Timeline edit duration and offset must align to sequence fps_base!
        clip_dur_str = sec_to_timeline_time(effective_dur_sec, fps_base)
        curr_offset_str = sec_to_timeline_time(cumulative_offset_sec, fps_base)
        
        overlaps = get_overlapping_audio(clip, audio_clips_data, fps_base)
        
        if overlaps:
            sync_clip = ET.SubElement(spine, "sync-clip", name=f"{clip['name']} Sync", offset=curr_offset_str, duration=clip_dur_str)
            ET.SubElement(sync_clip, "asset-clip", ref=asset_id, name=clip["name"], offset="0s", start=clip_start_str, duration=clip_dur_str)
            
            for i, ov in enumerate(overlaps):
                a_asset_id = f"aud_r{audio_clips_data.index(ov['clip'])+1}"
                a_clip_obj = ov["clip"]
                a_start_tc = a_clip_obj.get("start_tc") or "00:00:00:00"
                a_start_frames = tc_to_frames(a_start_tc, get_tc_fps(fps_base))
                
                a_dur_sec = ov["dur_frames"] / fps_base
                a_dur_str = sec_to_timeline_time(a_dur_sec, fps_base)
                
                off_sec = ov["offset_frames"] / fps_base
                off_str = sec_to_timeline_time(off_sec, fps_base)
                
                a_clip_start_frames = a_start_frames + in_frames
                a_clip_start_str = frames_to_fcpxml_time(a_clip_start_frames, fps_base)
                
                ET.SubElement(sync_clip, "asset-clip", ref=a_asset_id, name=ov['clip']["name"], lane=str(-1 - i), offset=off_str, start=a_clip_start_str, duration=a_dur_str)
        else:
            ET.SubElement(spine, "asset-clip", ref=asset_id, name=clip["name"], offset=curr_offset_str, start=clip_start_str, duration=clip_dur_str)
            
        cumulative_offset_sec += effective_dur_sec

    xmlstr = minidom.parseString(ET.tostring(root)).toprettyxml(indent="  ")
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(xmlstr)
    print(f"Exported FCPXML to: {output_path}")

def export_premiere_xml(clips_data, output_path, ok_only=False, audio_clips_data=None):
    """
    Generates a standardized Apple FCP7 XML (xmeml v5) compliant with
    Adobe Premiere Pro and DaVinci Resolve.
    """
    import math
    import urllib.parse
    from cli.transcoder import get_audio_channel_and_duration
    
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    
    target_clips = clips_data
    if ok_only:
        target_clips = [c for c in clips_data if c.get("rating") == "OK"]
        if not target_clips:
            target_clips = clips_data
            
    fps_base = 24.0
    if target_clips:
        fps_base = get_tc_fps(target_clips[0].get("fps", 24.0))
        
    timebase = int(math.ceil(fps_base))
    ntsc = "TRUE" if abs(fps_base - round(fps_base)) > 0.01 else "FALSE"
    
    # Calculate audio track count across clips (dynamically probing media files if needed)
    max_audio_channels = 2
    for clip in target_clips:
        num_ch = clip.get("audio_channels") or clip.get("channels")
        if not num_ch:
            file_path = clip.get("proxy_path") or clip.get("transcoded_path") or clip.get("ingested_path")
            if not file_path and clip.get("folder_location"):
                file_path = os.path.join(clip["folder_location"], clip["name"])
            if not file_path and clip.get("original_path"):
                file_path = clip.get("original_path")
            if file_path and os.path.exists(file_path):
                try:
                    num_ch, _ = get_audio_channel_and_duration(file_path)
                    clip["audio_channels"] = num_ch
                except Exception:
                    num_ch = 2
        if isinstance(num_ch, int) and num_ch > max_audio_channels:
            max_audio_channels = num_ch
            
    # Calculate total sequence duration
    total_seq_frames = sum(int(c.get("duration_seconds", 0.0) * fps_base) for c in target_clips)
    
    root = ET.Element("xmeml", version="5")
    sequence = ET.SubElement(root, "sequence", id="sequence-1")
    ET.SubElement(sequence, "name").text = "Rough Cut (OK Takes)" if ok_only else "Rough Cut (All Clips)"
    ET.SubElement(sequence, "duration").text = str(total_seq_frames)
    
    rate = ET.SubElement(sequence, "rate")
    ET.SubElement(rate, "timebase").text = str(timebase)
    ET.SubElement(rate, "ntsc").text = ntsc
    
    media = ET.SubElement(sequence, "media")
    video = ET.SubElement(media, "video")
    
    format_tag = ET.SubElement(video, "format")
    sample_char = ET.SubElement(format_tag, "samplecharacteristics")
    ET.SubElement(sample_char, "width").text = "1920"
    ET.SubElement(sample_char, "height").text = "1080"
    ET.SubElement(sample_char, "pixelaspectratio").text = "square"
    sc_rate = ET.SubElement(sample_char, "rate")
    ET.SubElement(sc_rate, "timebase").text = str(timebase)
    ET.SubElement(sc_rate, "ntsc").text = ntsc
    
    v_track = ET.SubElement(video, "track")
    
    audio_elem = ET.SubElement(media, "audio")
    a_format = ET.SubElement(audio_elem, "format")
    a_sample_char = ET.SubElement(a_format, "samplecharacteristics")
    ET.SubElement(a_sample_char, "depth").text = "16"
    ET.SubElement(a_sample_char, "samplerate").text = "48000"
    
    a_tracks = [ET.SubElement(audio_elem, "track") for _ in range(max_audio_channels)]
    
    current_start = 0
    
    for idx_zero, clip in enumerate(target_clips):
        idx = idx_zero + 1  # Standard 1-based index for XML clipitems
        
        file_path = clip.get("proxy_path") or clip.get("transcoded_path") or clip.get("ingested_path")
        if not file_path and clip.get("folder_location"):
             file_path = os.path.join(clip["folder_location"], clip["name"])
        if not file_path and clip.get("original_path"):
             file_path = clip.get("original_path")
             
        file_url = ""
        if file_path:
            norm_path = os.path.abspath(file_path).replace("\\", "/")
            file_url = "file://localhost" + urllib.parse.quote(norm_path, safe="/:")
            
        dur_sec = clip.get("duration_seconds", 0.0)
        dur_frames = int(dur_sec * fps_base)
        if dur_frames <= 0:
            dur_frames = 1
            
        start_tc = clip.get("start_tc") or clip.get("timecode") or "00:00:00:00"
        tc_frame_val = tc_to_frames(start_tc, fps_base)
        
        clip_ch = clip.get("audio_channels") or clip.get("channels")
        if not clip_ch and file_path and os.path.exists(file_path):
            try:
                clip_ch, _ = get_audio_channel_and_duration(file_path)
                clip["audio_channels"] = clip_ch
            except Exception:
                clip_ch = 2
        if not isinstance(clip_ch, int) or clip_ch <= 0:
            clip_ch = 2
        
        v_clip_id = f"clipitem-{idx}"
        file_id = f"file-{idx}"
        
        clipitem = ET.SubElement(v_track, "clipitem", id=v_clip_id)
        ET.SubElement(clipitem, "name").text = clip["name"]
        ET.SubElement(clipitem, "duration").text = str(dur_frames)
        
        rate_tag = ET.SubElement(clipitem, "rate")
        ET.SubElement(rate_tag, "timebase").text = str(timebase)
        ET.SubElement(rate_tag, "ntsc").text = ntsc
        
        # Subclip Conforming (SpeedFlow / Premiere Mark In/Out)
        mark_in_val = clip.get("mark_in")
        mark_out_val = clip.get("mark_out")
        in_frames = int(float(mark_in_val) * fps_base) if mark_in_val is not None else 0
        out_frames = int(float(mark_out_val) * fps_base) if mark_out_val is not None else dur_frames
        if out_frames <= in_frames or out_frames > dur_frames:
            in_frames = 0
            out_frames = dur_frames
        effective_dur_frames = max(1, out_frames - in_frames)
        
        # Timeline positions
        ET.SubElement(clipitem, "start").text = str(current_start)
        ET.SubElement(clipitem, "end").text = str(current_start + effective_dur_frames)
        
        # Source file positions
        ET.SubElement(clipitem, "in").text = str(in_frames)
        ET.SubElement(clipitem, "out").text = str(out_frames)
        
        # Full Complete File Definition
        file_node = ET.SubElement(clipitem, "file", id=file_id)
        ET.SubElement(file_node, "name").text = clip["name"]
        ET.SubElement(file_node, "pathurl").text = file_url
        
        f_rate = ET.SubElement(file_node, "rate")
        ET.SubElement(f_rate, "timebase").text = str(timebase)
        ET.SubElement(f_rate, "ntsc").text = ntsc
        ET.SubElement(file_node, "duration").text = str(dur_frames)
        
        tc_node = ET.SubElement(file_node, "timecode")
        tc_r = ET.SubElement(tc_node, "rate")
        ET.SubElement(tc_r, "timebase").text = str(timebase)
        ET.SubElement(tc_r, "ntsc").text = ntsc
        ET.SubElement(tc_node, "string").text = start_tc
        ET.SubElement(tc_node, "frame").text = str(tc_frame_val)
        ET.SubElement(tc_node, "displayformat").text = "NDF"
        
        f_media = ET.SubElement(file_node, "media")
        f_v = ET.SubElement(f_media, "video")
        f_v_sc = ET.SubElement(f_v, "samplecharacteristics")
        ET.SubElement(f_v_sc, "width").text = "1920"
        ET.SubElement(f_v_sc, "height").text = "1080"
        
        f_a = ET.SubElement(f_media, "audio")
        f_a_sc = ET.SubElement(f_a, "samplecharacteristics")
        ET.SubElement(f_a_sc, "depth").text = "16"
        ET.SubElement(f_a_sc, "samplerate").text = "48000"
        ET.SubElement(f_a, "channelcount").text = str(clip_ch)
        
        # Link video clipitem to itself
        link_v = ET.SubElement(clipitem, "link")
        ET.SubElement(link_v, "linkclipref").text = v_clip_id
        ET.SubElement(link_v, "mediatype").text = "video"
        ET.SubElement(link_v, "trackindex").text = "1"
        ET.SubElement(link_v, "clipindex").text = str(idx)
        
        # Audio clipitems and link elements for each channel
        for ch_idx in range(clip_ch):
            a_clip_id = f"clipitem-audio-{idx}-{ch_idx+1}"
            
            # Add link inside video clipitem
            link_a = ET.SubElement(clipitem, "link")
            ET.SubElement(link_a, "linkclipref").text = a_clip_id
            ET.SubElement(link_a, "mediatype").text = "audio"
            ET.SubElement(link_a, "trackindex").text = str(ch_idx + 1)
            ET.SubElement(link_a, "clipindex").text = str(idx)
            ET.SubElement(link_a, "groupindex").text = "1"
            
            # Create audio clipitem in corresponding audio track
            a_clipitem = ET.SubElement(a_tracks[ch_idx], "clipitem", id=a_clip_id)
            ET.SubElement(a_clipitem, "name").text = clip["name"]
            ET.SubElement(a_clipitem, "duration").text = str(dur_frames)
            
            a_rate_tag = ET.SubElement(a_clipitem, "rate")
            ET.SubElement(a_rate_tag, "timebase").text = str(timebase)
            ET.SubElement(a_rate_tag, "ntsc").text = ntsc
            
            ET.SubElement(a_clipitem, "start").text = str(current_start)
            ET.SubElement(a_clipitem, "end").text = str(current_start + effective_dur_frames)
            ET.SubElement(a_clipitem, "in").text = str(in_frames)
            ET.SubElement(a_clipitem, "out").text = str(out_frames)
            
            # Reference file by id
            ET.SubElement(a_clipitem, "file", id=file_id)
            
            # Sourcetrack channel mapping
            st = ET.SubElement(a_clipitem, "sourcetrack")
            ET.SubElement(st, "mediatype").text = "audio"
            ET.SubElement(st, "trackindex").text = str(ch_idx + 1)
            
            # Link back to video clipitem
            a_link_v = ET.SubElement(a_clipitem, "link")
            ET.SubElement(a_link_v, "linkclipref").text = v_clip_id
            ET.SubElement(a_link_v, "mediatype").text = "video"
            ET.SubElement(a_link_v, "trackindex").text = "1"
            ET.SubElement(a_link_v, "clipindex").text = str(idx)
        
        current_start += effective_dur_frames

    xmlstr = minidom.parseString(ET.tostring(root)).toprettyxml(indent="  ")
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(xmlstr)
    print(f"Exported Premiere XML to: {output_path}")


def export_csv(clips_data, output_path, project_metadata=None):
    """
    Generates a standardized CSV report containing full clip and shooting metadata.
    """
    import csv
    if project_metadata is None: project_metadata = {}
    d = os.path.dirname(output_path)
    if d: os.makedirs(d, exist_ok=True)
    
    headers = [
        "Card", "Clip Name", "Proxy Name", "Rating", "Episode",
        "Scene", "Shot", "Take", "Int/Ext", "Location",
        "Start TC", "End TC", "Mark In", "Mark Out", "Duration", "FPS", "Resolution",
        "Audio Sync", "Camera", "Date", "Notes", "Source Path", "Proxy Path"
    ]
    
    with open(output_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        sorted_clips = sorted(clips_data, key=lambda c: get_global_by_card_sort_key(c, project_metadata))
        for c in sorted_clips:
            writer.writerow([
                c.get("card") or c.get("camera_brand") or "",
                c.get("name") or "",
                resolve_clip_display_name(c) or c.get("proxy_filename") or "",
                c.get("rating") or "NONE",
                c.get("episode") or "",
                c.get("scene") or "",
                c.get("shot") or "",
                c.get("take") or "",
                c.get("int_ext") or "",
                c.get("location") or "",
                c.get("start_tc") or "",
                c.get("end_tc") or "",
                c.get("mark_in_tc") or (f"{c.get('mark_in'):.2f}s" if c.get("mark_in") is not None else ""),
                c.get("mark_out_tc") or (f"{c.get('mark_out'):.2f}s" if c.get("mark_out") is not None else ""),
                f"{c.get('duration_seconds', 0):.2f}s" if c.get("duration_seconds") else "",
                f"{c.get('fps', 0):.3f}" if c.get("fps") else "",
                c.get("resolution") or "",
                c.get("sync_audio_name") or ("Yes" if c.get("sync_audio_path") else "No"),
                c.get("camera") or c.get("camera_brand") or "",
                c.get("shoot_date") or project_metadata.get("shoot_date") or "",
                c.get("notes") or "",
                c.get("path") or "",
                c.get("proxy_path") or ""
            ])
    print(f"Exported CSV Report to: {output_path}")


def export_html_report(clips_data, output_path, project_metadata=None, report_title="Shoot List Report", date_str=""): 
    """Generates a premium HTML Shoot List Report with still thumbnails and metadata."""
    if project_metadata is None: project_metadata = {}
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    
    html = """<!DOCTYPE html>
<html lang="en" style="background-color: #121214; color-scheme: dark;">
<head>
    <meta charset="UTF-8">
    <meta name="color-scheme" content="dark">
    <title>LoaderFlow - Shoot List Report</title>
    <style>
        html { background-color: #121214; color-scheme: dark; }
        body {
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            background-color: #121214;
            color: #e1e1e6;
            margin: 0;
            padding: 16px;
        }
        ::-webkit-scrollbar { width: 10px; height: 10px; }
        ::-webkit-scrollbar-track { background: #121214; }
        ::-webkit-scrollbar-thumb { background: #323238; border-radius: 5px; }
        ::-webkit-scrollbar-thumb:hover { background: #4a4a52; }
        ::-webkit-scrollbar-corner { background: transparent; }
        .header {
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            border-bottom: 2px solid #29292e;
            padding-bottom: 16px;
            margin-bottom: 24px;
        }
        h1 {
            margin: 0;
            font-size: 28px;
            color: #04d361;
            font-weight: 700;
        }
        .meta-summary {
            font-size: 14px;
            color: #a8a8b3;
            margin-top: 4px;
        }
        .project-details {
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 8px 32px;
            margin-top: 16px;
            font-size: 14px;
            color: #a8a8b3;
        }
        .project-details strong {
            color: #e1e1e6;
            margin-left: 8px;
        }
        .clip-card {
            background: #202024;
            border: 1px solid #29292e;
            border-radius: 8px;
            margin-bottom: 20px;
            padding: 16px;
            display: flex;
            gap: 20px;
        }
        .clip-card.OK { border-left: 6px solid #04d361; }
        .clip-card.ALT { border-left: 6px solid #fba84a; }
        .clip-card.NG { border-left: 6px solid #f75a68; }
        
        .thumbnail-container {
            width: 280px;
            height: 158px;
            background: #121214;
            border-radius: 6px;
            overflow: hidden;
            display: flex;
            align-items: center;
            justify-content: center;
            border: 1px solid #29292e;
        }
        .thumbnail-container img {
            width: 100%;
            height: auto;
            object-fit: cover;
        }
        .no-image {
            color: #7c7c8a;
            font-size: 12px;
        }
        .clip-info {
            flex: 1;
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 16px;
        }
        .clip-info-header {
            grid-column: 1 / -1;
            display: flex;
            justify-content: space-between;
            align-items: center;
            border-bottom: 1px solid #29292e;
            padding-bottom: 8px;
        }
        .clip-name {
            font-size: 18px;
            font-weight: 600;
            color: #ffffff;
        }
        .rating-badge {
            padding: 4px 10px;
            border-radius: 4px;
            font-size: 12px;
            font-weight: 700;
            background: #323238;
            color: #a8a8b3;
        }
        .rating-badge.ok { background: rgba(4, 211, 97, 0.2); color: #04d361; border: 1px solid #04d361; }
        .rating-badge.alt { background: rgba(251, 168, 74, 0.2); color: #fba84a; border: 1px solid #fba84a; }
        .rating-badge.ng { background: rgba(247, 90, 104, 0.2); color: #f75a68; border: 1px solid #f75a68; }
        .meta-field {
            font-size: 13px;
            color: #e1e1e6;
        }
        .meta-field span {
            display: block;
            color: #7c7c8a;
            font-size: 11px;
            text-transform: uppercase;
            letter-spacing: 0.5px;
            margin-bottom: 4px;
        }
        .meta-notes {
            grid-column: 1 / -1;
            background: #121214;
            padding: 12px;
            border-radius: 6px;
            font-size: 14px;
            color: #e1e1e6;
            margin-top: 6px;
        }
        .meta-notes span {
            display: inline-block;
            color: #7c7c8a;
            font-size: 11px;
            text-transform: uppercase;
            letter-spacing: 0.5px;
            margin-right: 12px;
            min-width: 60px;
        }
    </style>
</head>
<body>
    <div class="header">
        <div>
            <h1>LoaderFlow</h1>
            <div class="meta-summary">{report_title} {date_str}</div>
            {project_details_html}
        </div>
        <div class="meta-summary" style="text-align: right;">
            <div>Total Clips: <strong>{total_clips}</strong></div>
            <div>Generated: <strong>{gen_date}</strong></div>
        </div>
    </div>
    
    <div class="clips-container">
"""
    import datetime
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    project_details_html = ""
    if project_metadata and any(project_metadata.values()):
        project_details_html = '<div class="project-details">'
        if project_metadata.get("project_title"): project_details_html += f'<div>TITLE:<strong>{html_escape(str(project_metadata["project_title"]))}</strong></div>'
        if project_metadata.get("director"): project_details_html += f'<div>DIR:<strong>{html_escape(str(project_metadata["director"]))}</strong></div>'
        if project_metadata.get("dop"): project_details_html += f'<div>DOP:<strong>{html_escape(str(project_metadata["dop"]))}</strong></div>'
        if project_metadata.get("ph_studio"): project_details_html += f'<div>PH / STUDIO:<strong>{html_escape(str(project_metadata["ph_studio"]))}</strong></div>'
        if project_metadata.get("editor"): project_details_html += f'<div>EDITOR:<strong>{html_escape(str(project_metadata["editor"]))}</strong></div>'
        if project_metadata.get("loader"): project_details_html += f'<div>LOADER:<strong>{html_escape(str(project_metadata["loader"]))}</strong></div>'
        if project_metadata.get("shoot_date"): project_details_html += f'<div>DATE:<strong>{html_escape(str(project_metadata["shoot_date"]))}</strong></div>'
        project_details_html += '</div>'
        
    html = html.replace("{total_clips}", str(len(clips_data))).replace("{gen_date}", now_str).replace("{project_details_html}", project_details_html).replace("{report_title}", report_title).replace("{date_str}", str(date_str))
    
    from datetime import datetime, timedelta
    
    # Group clips by card (or date+card for daily)
    is_daily = "Harian" in report_title or "Daily" in report_title
    grouped_clips = {}
    for clip in clips_data:
        card = clip.get("card") or "Unknown_Card"
        raw_path = clip.get("path")
        
        global_date = project_metadata.get('shoot_date', 'Unknown Date')
        per_clip_date = clip.get('shoot_date', '')
        
        shooting_date = per_clip_date or global_date
        shooting_date_sort = shooting_date # Default fallback for sorting
        is_ot = clip.get("is_ot", False)
        
        if not per_clip_date and raw_path and os.path.exists(raw_path):
            mtime = os.path.getmtime(raw_path)
            dt = datetime.fromtimestamp(mtime)
            
            if is_ot:
                shoot_dt = dt - timedelta(days=1)
                shooting_date = shoot_dt.strftime("%d %B %Y")
                shooting_date_sort = shoot_dt.strftime("%Y-%m-%d")
            else:
                shooting_date = dt.strftime("%d %B %Y")
                shooting_date_sort = dt.strftime("%Y-%m-%d")
                
        # Group by (Date, Card)
        group_key = (shooting_date_sort, card, shooting_date)
        
        if group_key not in grouped_clips:
            grouped_clips[group_key] = {"card": card, "date": shooting_date, "clips": []}
        grouped_clips[group_key]["clips"].append(clip)
        
    project_dir = os.path.dirname(os.path.dirname(output_path))
    sorted_group_keys = sorted(grouped_clips.keys(), key=lambda k: (natural_keys(k[0]), natural_keys(k[1])))
    for g_key in sorted_group_keys:
        group_data = grouped_clips[g_key]
        card = group_data["card"]
        card_shoot_date = group_data["date"]
        card_clips = group_data["clips"]
        # Global & Daily Sort: Date -> Card -> Cam Label -> File Name -> Episode -> Scene -> Shot -> Take
        card_clips.sort(key=lambda x: get_global_by_card_sort_key(x, project_metadata))
        
        card_display = format_card_name(card, card_clips)
        date_html = f"<div style='margin-top: 40px; margin-bottom: 16px; padding-bottom: 8px; border-bottom: 2px solid #29292e;'><h2 style='margin: 0; color: #04d361; font-size: 24px; display: flex; align-items: baseline;'>Card: {card_display} <span style='color: #a8a8b3; font-size: 16px; margin-left: 12px; font-weight: normal;'>{card_shoot_date}</span></h2></div>\n" if card_shoot_date else f"<div style='margin-top: 40px; margin-bottom: 16px; padding-bottom: 8px; border-bottom: 2px solid #29292e;'><h2 style='margin: 0; color: #04d361; font-size: 24px; display: flex; align-items: baseline;'>Card: {card_display}</h2></div>\n"
        html += date_html
        is_series = project_metadata.get("project_type") == "series"
        for clip in card_clips:
            best_still = get_best_still(clip, project_dir)
                
            still_rel_path = ""
            if best_still and os.path.exists(best_still):
                still_rel_path = os.path.relpath(best_still, os.path.dirname(output_path)).replace("\\", "/")
                
            badge_class = str(clip.get("rating") or "").lower() or "none"
            card_class = clip.get("rating", "") or "NONE"
            
            still_html = f"<img src='{still_rel_path}' alt='Still'>" if still_rel_path else "<span class='no-image'>No Still Grab</span>"
            
            notes_html = f"<div class='meta-notes'><span>Notes</span>{html_escape(str(clip['notes']))}</div>" if clip.get("notes") else ""
            
            ot_tag_html = "<span style='color: #ff4d4d; font-size: 12px; margin-left: 8px;'>[OVER TIME]</span>" if clip.get("is_ot") else ""
            
            episode_tag_html = f"<span style='color: #04d361; font-size: 14px; margin-right: 8px;'>[Eps {clip.get('episode')}]</span> " if is_series and clip.get("episode") else ""
            html += f"""
            <div class="clip-card {card_class}">
                <div class="thumbnail-container">
                    {still_html}
                </div>
                <div class="clip-info">
                    <div class="clip-info-header">
                        <div class="clip-name">{episode_tag_html}{resolve_clip_display_name(clip)}{ot_tag_html}</div>
                        <span class="rating-badge {badge_class}">{clip.get('rating') or 'UNRATED'}</span>
                    </div>
                    <div class="meta-field">
                        <span>Scene / Shot / Take</span>
                        SCENE: <strong>{clip.get('scene') or '-'}</strong> | SHOT: <strong>{clip.get('shot') or '-'}</strong> | TAKE: <strong>{clip.get('take') or '-'}</strong>
                    </div>
                    <div class="meta-field">
                        <span>Location</span>
                        <strong>{clip.get('int_ext') or '-'}</strong> | <strong>{clip.get('location') or '-'}</strong>
                    </div>
                    <div class="meta-field">
                        <span>Timecode Range</span>
                        {clip.get('start_tc')} &rarr; {clip.get('end_tc')}
                    </div>
                    <div class="meta-field">
                        <span>Duration & FPS</span>
                        {clip.get('duration_seconds', 0):.2f}s @ {clip.get('fps', 0):.3f} fps
                    </div>
                    <div class="meta-field">
                        <span>Resolution</span>
                        {clip.get('resolution')}
                    </div>
                    {notes_html}
                </div>
            </div>
            """
        
    html += """
    </div>
</body>
</html>
"""
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Exported HTML Shoot List Report to: {output_path}")

def _clean_fpdf_text(s):
    if s is None:
        return ""
    text = str(s)
    text = text.replace("—", " - ").replace("–", "-").replace("“", '"').replace("”", '"').replace("’", "'").replace("‘", "'").replace("•", "*")
    return text.encode("latin-1", "replace").decode("latin-1")

def draw_executive_pdf_cover(pdf, project_metadata, report_subtitle, hero_still_path, clips_data, target_date_str=None):
    """
    Renders an Executive Minimalist Cover Page in FPDF:
    - Clean Studio Minimalist white aesthetic
    - Film/Project Title
    - Report Subtitle Type
    - Centered Large 16:9 Hero Thumbnail Frame
    - 2-Column Production Credits (Producer, Director, DoP, Editor, DIT)
    - Bottom Telemetry Badge (Clips, Duration, Checksum Seal)
    """
    if project_metadata is None:
        project_metadata = {}
        
    total_seconds = 0.0
    for c in clips_data:
        try:
            dur = float(c.get("duration", 0) or c.get("duration_seconds", 0))
            total_seconds += dur
        except Exception:
            pass
            
    hours = int(total_seconds // 3600)
    minutes = int((total_seconds % 3600) // 60)
    secs = int(total_seconds % 60)
    duration_str = f"{hours:02d}:{minutes:02d}:{secs:02d}"
    
    project_title = _clean_fpdf_text(
        project_metadata.get("project_title") or 
        project_metadata.get("title") or 
        project_metadata.get("project_code") or 
        "LOADERFLOW PRODUCTION"
    ).upper()
    
    # 1. Top Modern Bar & Header
    pdf.set_draw_color(15, 23, 42)
    pdf.set_line_width(1.5)
    pdf.line(20, 20, 190, 20)
    
    pdf.set_y(26)
    pdf.set_font("helvetica", "B", 22)
    pdf.set_text_color(15, 23, 42)
    pdf.cell(0, 10, project_title, align="C", ln=True)
    
    pdf.set_font("helvetica", "B", 10)
    pdf.set_text_color(100, 116, 139) # Slate 500
    pdf.cell(0, 6, _clean_fpdf_text(report_subtitle).upper(), align="C", ln=True)
    pdf.set_text_color(0, 0, 0)
    
    # 2. Hero Still Frame (16:9 box centered: x=25, y=48, w=160, h=90)
    project_dir = project_metadata.get("dest_dir") or project_metadata.get("_project_dir")
    if not project_dir and clips_data:
        for c in clips_data:
            for field in ("still_path", "proxy_still_path", "ingest_still_path", "proxy_path", "ingested_path"):
                val = c.get(field)
                if val and isinstance(val, str):
                    val_fwd = val.replace("\\", "/")
                    for marker in ("/stills/", "/proxies/", "/ingested_raw/", "/ingested_audio/"):
                        if marker in val_fwd:
                            cand_dir = val_fwd.split(marker)[0]
                            if os.path.exists(cand_dir):
                                project_dir = cand_dir
                                break
                if project_dir:
                    break
            if project_dir:
                break

    still_drawn = False
    
    resolved_hero = None
    if hero_still_path:
        if os.path.exists(hero_still_path):
            resolved_hero = hero_still_path
        elif project_dir:
            cleaned_h = hero_still_path.replace("\\", "/").lstrip("/")
            cand_direct = os.path.join(project_dir, cleaned_h)
            if os.path.exists(cand_direct):
                resolved_hero = cand_direct
            else:
                resolved_hero = resolve_still(hero_still_path, project_dir=project_dir)
        else:
            resolved_hero = resolve_still(hero_still_path, project_dir=project_dir)
            
    if resolved_hero and os.path.exists(resolved_hero):
        try:
            pdf.image(resolved_hero, x=25, y=48, w=160, h=90)
            pdf.set_draw_color(203, 213, 225)
            pdf.set_line_width(0.3)
            pdf.rect(25, 48, 160, 90)
            still_drawn = True
        except Exception as e:
            print(f"[Cover] Could not draw hero image {resolved_hero}: {e}")
            
    if not still_drawn and not hero_still_path:
        # Fallback to first available clip still in clips_data ONLY if user did not pick a custom hero still
        for c in clips_data:
            best_cand = get_best_still(c, project_dir=project_dir)
            if best_cand and os.path.exists(best_cand):
                try:
                    pdf.image(best_cand, x=25, y=48, w=160, h=90)
                    pdf.set_draw_color(203, 213, 225)
                    pdf.set_line_width(0.3)
                    pdf.rect(25, 48, 160, 90)
                    still_drawn = True
                    break
                except Exception:
                    pass
                    
    if not still_drawn:
        pdf.set_fill_color(241, 245, 249)
        pdf.set_draw_color(203, 213, 225)
        pdf.set_line_width(0.3)
        pdf.rect(25, 48, 160, 90, 'FD')
        pdf.set_xy(25, 88)
        pdf.set_font("helvetica", "B", 12)
        pdf.set_text_color(148, 163, 184)
        pdf.cell(160, 10, "[ LOADERFLOW CINEMA REPORT ]", align="C")
        pdf.set_text_color(0, 0, 0)
        
    # 3. Production Credits (2 Columns)
    pdf.set_y(146)
    col_w = 78
    x_left = 25
    x_right = 107
    
    # Header label for credits
    pdf.set_x(25)
    pdf.set_font("helvetica", "B", 11)
    pdf.set_text_color(30, 41, 59)
    pdf.cell(160, 7, "PRODUCTION CREDITS & METADATA", ln=True)
    pdf.set_draw_color(226, 232, 240)
    pdf.line(25, pdf.get_y(), 185, pdf.get_y())
    pdf.ln(3)
    
    start_y = pdf.get_y()
    
    def draw_credit_item(x, y, label, val):
        pdf.set_xy(x, y)
        pdf.set_font("helvetica", "B", 8)
        pdf.set_text_color(100, 116, 139)
        pdf.cell(col_w, 4, _clean_fpdf_text(label).upper(), ln=True)
        pdf.set_x(x)
        pdf.set_font("helvetica", "B", 10)
        pdf.set_text_color(15, 23, 42)
        clean_val = _clean_fpdf_text(val or "-")
        pdf.cell(col_w, 6, clean_val, ln=True)
        return pdf.get_y() + 2

    y1 = draw_credit_item(x_left, start_y, "Production Studio / PH", project_metadata.get("ph_studio"))
    y2 = draw_credit_item(x_left, y1, "Director", project_metadata.get("director"))
    draw_credit_item(x_left, y2, "Director of Photography", project_metadata.get("dop"))
    
    # Right Column
    y3 = draw_credit_item(x_right, start_y, "Lead Editor", project_metadata.get("editor"))
    y4 = draw_credit_item(x_right, y3, "Digital Imaging Technician (DIT)", project_metadata.get("loader"))
    draw_credit_item(x_right, y4, "Shoot / Report Date", target_date_str or project_metadata.get("shoot_date"))
    
    # 4. Telemetry Bottom Badge
    pdf.set_xy(25, 242)
    pdf.set_fill_color(248, 250, 252)
    pdf.set_draw_color(226, 232, 240)
    pdf.set_line_width(0.3)
    pdf.rect(25, 242, 160, 22, 'FD')
    
    pdf.set_xy(25, 245)
    pdf.set_font("helvetica", "B", 8)
    pdf.set_text_color(100, 116, 139)
    pdf.cell(53, 4, "TOTAL CLIPS", align="C")
    pdf.cell(54, 4, "TOTAL RUNTIME", align="C")
    pdf.cell(53, 4, "VERIFICATION STATUS", align="C", ln=True)
    
    pdf.set_xy(25, 251)
    pdf.set_font("helvetica", "B", 11)
    pdf.set_text_color(15, 23, 42)
    pdf.cell(53, 7, f"{len(clips_data)} Clips", align="C")
    pdf.cell(54, 7, duration_str, align="C")
    pdf.set_text_color(16, 185, 129) # Emerald Green
    pdf.cell(53, 7, "SEALED & VERIFIED", align="C", ln=True)
    pdf.set_text_color(0, 0, 0)

def export_pdf_report(clips_data, output_path, project_metadata=None, include_cover=False, cover_still_path=None):
    """Generates a PDF DIT Report using fpdf2."""
    try:
        from fpdf import FPDF
    except ImportError:
        print("fpdf2 not installed, skipping PDF generation.")
        return

    if project_metadata is None: project_metadata = {}
    d = os.path.dirname(output_path)
    if d: os.makedirs(d, exist_ok=True)
    
    has_cover = bool(include_cover or project_metadata.get("include_cover"))
    cover_still = cover_still_path or project_metadata.get("cover_still_path")
    
    class DITReport(FPDF):
        def header(self):
            if has_cover and self.page_no() == 1:
                return
            self.set_font("helvetica", "B", 18)
            report_title = "LoaderFlow DIT Report (Global)"
            ep = project_metadata.get("_report_episode") if project_metadata else None
            card = project_metadata.get("_report_card") if project_metadata else None
            if ep and card:
                report_title = f"LoaderFlow DIT Report (Card: {card} - Episode {ep})"
            elif card:
                report_title = f"LoaderFlow DIT Report (Card: {card})"
            elif ep:
                report_title = f"LoaderFlow DIT Report (Global - Episode {ep})"
            self.cell(0, 10, report_title, align="L", ln=True)
            self.line(10, 20, 200, 20)
            self.ln(5)
            
        def footer(self):
            if has_cover and self.page_no() == 1:
                return
            self.set_y(-15)
            self.set_font("helvetica", "I", 8)
            self.cell(0, 10, f"Page {self.page_no()}", align="C")

    pdf = DITReport()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    
    if has_cover:
        sub_title = "DIT PRODUCTION SHOOT REPORT"
        ep = project_metadata.get("_report_episode") if project_metadata else None
        card = project_metadata.get("_report_card") if project_metadata else None
        if ep and card:
            sub_title = f"DIT PRODUCTION SHOOT REPORT — CARD: {card} · EPISODE {ep}"
        elif card:
            sub_title = f"DIT PRODUCTION SHOOT REPORT — CARD: {card}"
        elif ep:
            sub_title = f"DIT PRODUCTION SHOOT REPORT — EPISODE {ep}"
        draw_executive_pdf_cover(pdf, project_metadata, sub_title, cover_still, clips_data)
        pdf.add_page()
    
    if project_metadata:
        pdf.set_font("helvetica", "B", 10)
        
        pdf.cell(20, 6, "Project:", ln=False)
        pdf.set_font("helvetica", "", 10)
        pdf.cell(70, 6, str(project_metadata.get('project_title', '-')), ln=False)
        
        pdf.set_font("helvetica", "B", 10)
        pdf.cell(20, 6, "Director:", ln=False)
        pdf.set_font("helvetica", "", 10)
        pdf.cell(70, 6, str(project_metadata.get('director', '-')), ln=True)
        
        pdf.set_font("helvetica", "B", 10)
        pdf.cell(20, 6, "Date:", ln=False)
        pdf.set_font("helvetica", "", 10)
        pdf.cell(70, 6, str(project_metadata.get('shoot_date', '-')), ln=False)
        
        pdf.set_font("helvetica", "B", 10)
        pdf.cell(20, 6, "DoP:", ln=False)
        pdf.set_font("helvetica", "", 10)
        pdf.cell(70, 6, str(project_metadata.get('dop', '-')), ln=True)
        
        pdf.set_font("helvetica", "B", 10)
        pdf.cell(20, 6, "PH/Studio:", ln=False)
        pdf.set_font("helvetica", "", 10)
        pdf.cell(70, 6, str(project_metadata.get('ph_studio', '-')), ln=False)
        
        pdf.set_font("helvetica", "B", 10)
        pdf.cell(20, 6, "Editor:", ln=False)
        pdf.set_font("helvetica", "", 10)
        pdf.cell(70, 6, str(project_metadata.get('editor', '-')), ln=True)
        
        pdf.set_font("helvetica", "B", 10)
        pdf.cell(20, 6, "Loader:", ln=False)
        pdf.set_font("helvetica", "", 10)
        pdf.cell(70, 6, str(project_metadata.get('loader', '-')), ln=True)
        
        pdf.ln(5)
    
    from datetime import datetime, timedelta
    
    grouped_clips = {}
    for clip in clips_data:
        card = clip.get("card") or "Unknown_Card"
        raw_path = clip.get("path")
        
        # Calculate Shooting Date — Priority:
        # 1. Per-clip shoot_date set by user in Shoot List
        # 2. File modification time (if source file still accessible)
        # 3. Global project_metadata shoot_date
        global_date = project_metadata.get('shoot_date', 'Unknown Date')
        per_clip_date = clip.get('shoot_date', '')
        
        shooting_date = per_clip_date or global_date
        shooting_date_sort = shooting_date # Default fallback for sorting
        is_ot = clip.get("is_ot", False)
        clip_time_str = ""
        
        if not per_clip_date and raw_path and os.path.exists(raw_path):
            mtime = os.path.getmtime(raw_path)
            dt = datetime.fromtimestamp(mtime)
            clip_time_str = dt.strftime("%H:%M")
            
            if is_ot:
                shoot_dt = dt - timedelta(days=1)
                shooting_date = shoot_dt.strftime("%d %B %Y")
                shooting_date_sort = shoot_dt.strftime("%Y-%m-%d")
            else:
                shooting_date = dt.strftime("%d %B %Y")
                shooting_date_sort = dt.strftime("%Y-%m-%d")
                
        clip["_shooting_date"] = shooting_date
        clip["_is_ot"] = is_ot
        clip["_time_str"] = clip_time_str
        
        # Group by (Date, Card)
        group_key = (shooting_date_sort, card, shooting_date)
        
        if group_key not in grouped_clips:
            grouped_clips[group_key] = {"card": card, "date": shooting_date, "clips": []}
        grouped_clips[group_key]["clips"].append(clip)
        
    sorted_group_keys = sorted(grouped_clips.keys(), key=lambda k: (natural_keys(k[0]), natural_keys(k[1])))
    for g_key in sorted_group_keys:
        group_data = grouped_clips[g_key]
        card = group_data["card"]
        s_date = group_data["date"]
        card_clips = group_data["clips"]
        # Global By Card Sort: Date -> Card -> Cam Label -> File Name -> Episode -> Scene -> Shot -> Take
        card_clips.sort(key=lambda x: get_global_by_card_sort_key(x, project_metadata))
        
        card_display = format_card_name(card, card_clips)
        
        # Anti-Orphan Header Guard: Ensure Header + First Clip fit together on current page
        if pdf.get_y() > 210:
            pdf.add_page()
            
        pdf.set_font("helvetica", "B", 14)
        pdf.set_text_color(4, 211, 97)
        pdf.cell(0, 10, f"Card: {card_display}   |   Shooting Date: {s_date}", ln=True, border='B')
        pdf.set_text_color(0, 0, 0)
        pdf.ln(5)
        
        for clip in card_clips:
            if pdf.get_y() > 225:
                pdf.add_page()
                
            start_y = pdf.get_y()
            
            # Thumbnail
            still_abs_path = ""
            project_dir = os.path.dirname(os.path.dirname(output_path))
            best_still = get_best_still(clip, project_dir)
                
            if best_still and os.path.exists(best_still):
                still_abs_path = os.path.abspath(best_still)
                try:
                    pdf.image(still_abs_path, x=10, y=start_y, w=60)
                except Exception:
                    pass
            else:
                pdf.set_xy(10, start_y)
                pdf.set_font("helvetica", "I", 10)
                pdf.cell(60, 30, "No Image", border=1, align="C")
                
            # Clip Info
            pdf.set_xy(75, start_y)
            pdf.set_font("helvetica", "B", 10)
            
            time_str = f" ({clip.get('_time_str')})" if clip.get('_time_str') else ""
            is_series = project_metadata.get("project_type") == "series"
            episode_tag = f"[Eps {clip.get('episode')}] " if is_series and clip.get("episode") else ""
            clip_title = f"{episode_tag}{resolve_clip_display_name(clip)}{time_str} (Rating: {clip.get('rating') or 'UNRATED'})"
            if clip.get("_is_ot"):
                clip_title += " [OVER TIME]"
                pdf.set_text_color(211, 47, 47) # Red for OT
            if clip.get("isolate_shot"):
                clip_title += " [ISOLATED]"
                if not clip.get("_is_ot"):
                    pdf.set_text_color(56, 189, 248) # Blue for Isolated
            
            old_m = pdf.l_margin
            pdf.set_left_margin(75)
            pdf.multi_cell(0, 5, clip_title)
            pdf.set_left_margin(old_m)
            current_y = pdf.get_y()
            pdf.set_text_color(0, 0, 0)
            
            pdf.set_xy(75, current_y)
            pdf.set_font("helvetica", "B", 9)
            pdf.cell(15, 5, "Scene:")
            pdf.set_font("helvetica", "", 9)
            pdf.cell(45, 5, str(clip.get('scene', '-')))
            pdf.set_font("helvetica", "B", 9)
            pdf.cell(18, 5, "Shot/Take:")
            pdf.set_font("helvetica", "", 9)
            shot_take_val = f"{clip.get('shot', '-')}/{clip.get('take', '-')}"
            pdf.cell(37, 5, shot_take_val, ln=True)
            
            pdf.set_x(75)
            pdf.set_font("helvetica", "B", 9)
            pdf.cell(15, 5, "INT/EXT:")
            pdf.set_font("helvetica", "", 9)
            pdf.cell(45, 5, str(clip.get('int_ext', '-')))
            pdf.set_font("helvetica", "B", 9)
            pdf.cell(15, 5, "Loc:")
            pdf.set_font("helvetica", "", 9)
            pdf.cell(45, 5, str(clip.get('location', '-')), ln=True)
            
            pdf.set_x(75)
            pdf.set_font("helvetica", "B", 9)
            pdf.cell(20, 5, "Start TC:")
            pdf.set_font("helvetica", "", 9)
            pdf.cell(40, 5, str(clip.get('start_tc', '-')))
            pdf.set_font("helvetica", "B", 9)
            pdf.cell(20, 5, "End TC:")
            pdf.set_font("helvetica", "", 9)
            pdf.cell(40, 5, str(clip.get('end_tc', '-')), ln=True)
            
            pdf.set_x(75)
            pdf.set_font("helvetica", "B", 9)
            pdf.cell(15, 5, "Dur:")
            pdf.set_font("helvetica", "", 9)
            pdf.cell(45, 5, f"{float(clip.get('duration_seconds') or 0):.1f}s")
            pdf.set_font("helvetica", "B", 9)
            pdf.cell(15, 5, "Fmt:")
            pdf.set_font("helvetica", "", 9)
            pdf.cell(45, 5, f"{clip.get('resolution', '-')} @ {float(clip.get('fps') or 0):.2f}fps", ln=True)
            
            pdf.set_x(75)
            pdf.set_font("helvetica", "B", 9)
            pdf.cell(15, 5, "Notes:")
            pdf.set_font("helvetica", "", 9)
            
            # Temporary left margin for the notes text so it wraps nicely
            old_l_margin = pdf.l_margin
            pdf.set_left_margin(90)
            pdf.set_y(pdf.get_y()) # Force X to update to new left margin
            pdf.multi_cell(0, 5, str(clip.get('notes', '-') or '-'))
            pdf.set_left_margin(old_l_margin)
            
            end_y = max(pdf.get_y(), start_y + 35)
            pdf.set_y(end_y + 5)
            
    try:
        pdf.output(output_path)
        print(f"Exported PDF Report to: {output_path}")
        return True
    except Exception as e:
        print(f"Error generating PDF: {e}")
        raise e

# ---------------------------------------------------------------------------
# Helper: Convert date string to Indonesian long-form date
# ---------------------------------------------------------------------------
def _format_tanggal_indonesia(date_obj):
    """Returns e.g. 'MINGGU, 02 AGUSTUS 2026'"""
    HARI = ['SENIN', 'SELASA', 'RABU', 'KAMIS', 'JUMAT', 'SABTU', 'MINGGU']
    BULAN = ['JANUARI','FEBRUARI','MARET','APRIL','MEI','JUNI',
             'JULI','AGUSTUS','SEPTEMBER','OKTOBER','NOVEMBER','DESEMBER']
    nama_hari  = HARI[date_obj.weekday()]
    nama_bulan = BULAN[date_obj.month - 1]
    return f"{nama_hari}, {date_obj.day:02d} {nama_bulan} {date_obj.year}"


def _resolve_shooting_date(clip, project_metadata):
    """Returns a date string for a clip using the same logic as export_pdf_report."""
    from datetime import datetime, timedelta
    global_date = (project_metadata or {}).get('shoot_date', '')
    per_clip    = clip.get('shoot_date', '')
    is_ot       = clip.get('is_ot', False)
    if per_clip:
        return per_clip
    raw_path = clip.get('path') or clip.get('ingested_path') or clip.get('original_path')
    if raw_path and os.path.exists(raw_path):
        dt = datetime.fromtimestamp(os.path.getmtime(raw_path))
        if is_ot:
            dt = dt - timedelta(days=1)
        return dt.strftime("%d %B %Y")
    return global_date or 'Unknown Date'


def _pdf_header_info(pdf, project_metadata, extra_title_line=None):
    """Renders consistent project header block onto a DITReport PDF."""
    pm = project_metadata or {}
    if pm:
        pdf.set_font("helvetica", "B", 10)
        pdf.cell(20, 6, "Project:", ln=False)
        pdf.set_font("helvetica", "", 10)
        pdf.cell(70, 6, str(pm.get('project_title', '-')), ln=False)
        pdf.set_font("helvetica", "B", 10)
        pdf.cell(20, 6, "Director:", ln=False)
        pdf.set_font("helvetica", "", 10)
        pdf.cell(70, 6, str(pm.get('director', '-')), ln=True)

        pdf.set_font("helvetica", "B", 10)
        pdf.cell(20, 6, "DoP:", ln=False)
        pdf.set_font("helvetica", "", 10)
        pdf.cell(70, 6, str(pm.get('dop', '-')), ln=False)
        pdf.set_font("helvetica", "B", 10)
        pdf.cell(20, 6, "PH/Studio:", ln=False)
        pdf.set_font("helvetica", "", 10)
        pdf.cell(70, 6, str(pm.get('ph_studio', '-')), ln=True)

        pdf.set_font("helvetica", "B", 10)
        pdf.cell(20, 6, "Editor:", ln=False)
        pdf.set_font("helvetica", "", 10)
        pdf.cell(70, 6, str(pm.get('editor', '-')), ln=False)
        pdf.set_font("helvetica", "B", 10)
        pdf.cell(20, 6, "Loader:", ln=False)
        pdf.set_font("helvetica", "", 10)
        pdf.cell(70, 6, str(pm.get('loader', '-')), ln=True)

        proj_dirs = pm.get('project_dirs', [])
        if proj_dirs:
            audio_dir = os.path.join(proj_dirs[0], 'ingested_audio')
            if os.path.isdir(audio_dir):
                pdf.set_font("helvetica", "B", 10)
                pdf.cell(30, 6, "External Audio:", ln=False)
                pdf.set_font("helvetica", "", 10)
                pdf.cell(0, 6, str(audio_dir), ln=True)

    if extra_title_line:
        pdf.ln(2)
        pdf.set_font("helvetica", "B", 14)
        pdf.set_text_color(4, 211, 97)
        pdf.cell(0, 8, extra_title_line, ln=True)
        pdf.set_text_color(0, 0, 0)
    pdf.ln(3)


def _pdf_clip_row(pdf, clip, show_path=False, project_dir=None):
    """Renders one clip entry on the PDF. Re-used by both new report types."""
    # Atomic Clip Card Guard: ensure entire clip card (including paths and notes) fits on one page without splitting
    threshold = 215 if show_path else 225
    if pdf.get_y() > threshold:
        pdf.add_page()

    start_y = pdf.get_y()

    # Thumbnail
    still_abs = ""
    sp = clip.get("still_path") or (clip.get("still_paths") or {}).get("lut1") or \
         (clip.get("still_paths") or {}).get("log")
    
    best_still = resolve_still(sp, project_dir)
    if not best_still or not os.path.exists(best_still):
        best_still = resolve_still(clip.get("preview_still_path"), project_dir)
        
    if best_still and os.path.exists(best_still):
        still_abs = os.path.abspath(best_still)
        try:
            pdf.image(still_abs, x=10, y=start_y, w=60)
        except Exception:
            pass
    else:
        pdf.set_xy(10, start_y)
        pdf.set_font("helvetica", "I", 10)
        pdf.cell(60, 30, "No Image", border=1, align="C")

    # Clip Info
    pdf.set_xy(75, start_y)
    pdf.set_font("helvetica", "B", 10)
    ot_tag     = " [OT]" if clip.get("is_ot") else ""
    episode_tag = f"[Eps {clip.get('episode')}] " if clip.get("episode") else ""
    clip_title = f"{episode_tag}{resolve_clip_display_name(clip)}{ot_tag}  (Rating: {clip.get('rating') or 'UNRATED'})"
    if clip.get("is_ot"):
        pdf.set_text_color(211, 47, 47)
    
    old_m = pdf.l_margin
    pdf.set_left_margin(75)
    pdf.multi_cell(0, 5, clip_title)
    pdf.set_left_margin(old_m)
    current_y = pdf.get_y()
    pdf.set_text_color(0, 0, 0)

    # Row 1: Scene / Shot/Take
    pdf.set_xy(75, current_y)
    pdf.set_font("helvetica", "B", 9); pdf.cell(18, 5, "Scene:")
    pdf.set_font("helvetica", "",  9); pdf.cell(42, 5, str(clip.get('scene', '-')))
    pdf.set_font("helvetica", "B", 9); pdf.cell(20, 5, "Shot/Take:")
    shot_take_val = f"{clip.get('shot', '-')}/{clip.get('take', '-')}"
    pdf.set_font("helvetica", "",  9); pdf.cell(28, 5, shot_take_val, ln=True)

    # Row 2: INT/EXT / Loc
    pdf.set_x(75)
    pdf.set_font("helvetica", "B", 9); pdf.cell(18, 5, "INT/EXT:")
    pdf.set_font("helvetica", "",  9); pdf.cell(42, 5, str(clip.get('int_ext', '-')))
    pdf.set_font("helvetica", "B", 9); pdf.cell(18, 5, "Loc:")
    pdf.set_font("helvetica", "",  9); pdf.cell(30, 5, str(clip.get('location', '-')), ln=True)

    # Row 3: TC / Format
    pdf.set_x(75)
    pdf.set_font("helvetica", "B", 9); pdf.cell(18, 5, "Start TC:")
    pdf.set_font("helvetica", "",  9); pdf.cell(42, 5, str(clip.get('start_tc', '-')))
    pdf.set_font("helvetica", "B", 9); pdf.cell(18, 5, "Dur:")
    pdf.set_font("helvetica", "",  9); pdf.cell(30, 5, f"{float(clip.get('duration_seconds') or 0):.1f}s", ln=True)

    # Row 4: Resolution / FPS
    pdf.set_x(75)
    pdf.set_font("helvetica", "B", 9); pdf.cell(18, 5, "Format:")
    pdf.set_font("helvetica", "",  9); pdf.cell(42, 5, f"{clip.get('resolution','-')} @ {float(clip.get('fps') or 0):.2f}fps")
    pdf.set_font("helvetica", "B", 9); pdf.cell(18, 5, "Card:")
    card_display = format_card_name(str(clip.get('card', '-')), [clip])
    pdf.set_font("helvetica", "",  9); pdf.cell(40, 5, card_display, ln=True)

    if show_path:
        # Ingest path
        ingest = clip.get('ingested_path', '')
        if ingest:
            ingest_dir = os.path.dirname(ingest)
            pdf.set_x(75)
            pdf.set_font("helvetica", "B", 8); pdf.cell(22, 5, "Ingest Path:")
            pdf.set_font("helvetica", "",  7)
            old_m = pdf.l_margin
            pdf.set_left_margin(97)
            pdf.set_y(pdf.get_y())
            pdf.multi_cell(0, 4, ingest_dir)
            pdf.set_left_margin(old_m)

        # Proxy path
        proxy = clip.get('proxy_path', '')
        if proxy and os.path.exists(proxy):
            proxy_dir = os.path.dirname(proxy)
            pdf.set_x(75)
            pdf.set_font("helvetica", "B", 8); pdf.cell(22, 5, "Proxy Path:")
            pdf.set_font("helvetica", "",  7)
            old_m = pdf.l_margin
            pdf.set_left_margin(97)
            pdf.set_y(pdf.get_y())
            pdf.multi_cell(0, 4, proxy_dir)
            pdf.set_left_margin(old_m)

        # Audio path (if explicitly synced)
        sync_aud = clip.get('sync_audio_path', '')
        if sync_aud and os.path.exists(sync_aud):
            pdf.set_x(75)
            pdf.set_font("helvetica", "B", 8); pdf.cell(22, 5, "Audio Path:")
            pdf.set_font("helvetica", "",  7)
            old_m = pdf.l_margin
            pdf.set_left_margin(97)
            pdf.set_y(pdf.get_y())
            pdf.multi_cell(0, 4, sync_aud)
            pdf.set_left_margin(old_m)

    # Notes
    pdf.set_x(75)
    pdf.set_font("helvetica", "B", 9); pdf.cell(18, 5, "Notes:")
    pdf.set_font("helvetica", "", 9)
    old_m = pdf.l_margin
    pdf.set_left_margin(93)
    pdf.set_y(pdf.get_y())
    pdf.multi_cell(0, 5, str(clip.get('notes', '-') or '-'))
    pdf.set_left_margin(old_m)

    end_y = max(pdf.get_y(), start_y + 35)
    pdf.set_y(end_y + 4)


# ---------------------------------------------------------------------------
# LAPORAN 2: PDF Harian
# ---------------------------------------------------------------------------
def export_pdf_daily_report(clips_data, output_path, project_metadata=None, target_date=None, include_cover=False, cover_still_path=None):
    """
    Generates a daily DIT Report PDF.
    - target_date: datetime.date object or ISO string (YYYY-MM-DD) for the day to report.
    - Only clips whose shooting date matches target_date are included.
    - Date is displayed as: NAMA_HARI, DD BULAN YYYY (Indonesian, all caps).
    """
    try:
        from fpdf import FPDF
    except ImportError:
        print("fpdf2 not installed, skipping daily PDF generation.")
        return

    from datetime import datetime, date as date_cls

    if project_metadata is None:
        project_metadata = {}

    # Resolve target_date to a date object
    if target_date is None:
        target_date = date_cls.today()
    elif isinstance(target_date, str):
        target_date = datetime.strptime(target_date[:10], "%Y-%m-%d").date()

    d = os.path.dirname(output_path)
    if d:
        os.makedirs(d, exist_ok=True)

    has_cover = bool(include_cover or project_metadata.get("include_cover"))
    cover_still = cover_still_path or project_metadata.get("cover_still_path")

    class DITDailyReport(FPDF):
        def header(self):
            if has_cover and self.page_no() == 1:
                return
            self.set_font("helvetica", "B", 18)
            report_title = "LoaderFlow - DAILY DIT REPORT"
            if project_metadata and project_metadata.get("_report_episode"):
                report_title = f"LoaderFlow - DAILY DIT REPORT (Episode {project_metadata['_report_episode']})"
            self.cell(0, 10, report_title, align="L", ln=True)
            self.line(10, 20, 200, 20)
            self.ln(5)
        def footer(self):
            if has_cover and self.page_no() == 1:
                return
            self.set_y(-15)
            self.set_font("helvetica", "I", 8)
            self.cell(0, 10, f"Hal {self.page_no()}", align="C")

    pdf = DITDailyReport()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    tanggal_str = _format_tanggal_indonesia(target_date)

    # Filter clips for this date
    matched = []
    for clip in clips_data:
        sd = _resolve_shooting_date(clip, project_metadata)
        clip_date = None
        for fmt in ("%d %B %Y", "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
            try:
                clip_date = datetime.strptime(sd, fmt).date()
                break
            except Exception:
                continue
        if clip_date == target_date:
            matched.append(clip)

    if has_cover:
        daily_title = f"DIT DAILY PRODUCTION REPORT — {tanggal_str}"
        if project_metadata and project_metadata.get("_report_episode"):
            daily_title = f"DIT DAILY PRODUCTION REPORT — EPISODE {project_metadata['_report_episode']} ({tanggal_str})"
        draw_executive_pdf_cover(pdf, project_metadata, daily_title, cover_still, matched, target_date_str=tanggal_str)
        pdf.add_page()

    report_episode = project_metadata.get("_report_episode", "")
    if report_episode:
        extra_line = f"REPORT DATE:  {tanggal_str}    |    EPISODE: {report_episode}"
    else:
        extra_line = f"REPORT DATE:  {tanggal_str}"
    _pdf_header_info(pdf, project_metadata,
                     extra_title_line=extra_line)

    if not matched:
        pdf.set_font("helvetica", "I", 11)
        pdf.cell(0, 10, f"No clips recorded on date {tanggal_str}.", ln=True)
    else:
        # Group by card
        grouped = {}
        for clip in matched:
            card = clip.get("card") or "Unknown_Card"
            grouped.setdefault(card, []).append(clip)

        for card, card_clips in sorted(grouped.items()):
            card_display = format_card_name(card, card_clips)
            
            # Anti-Orphan Header Guard: Ensure Header + First Clip fit together on current page
            if pdf.get_y() > 210:
                pdf.add_page()
                
            pdf.set_font("helvetica", "B", 13)
            pdf.set_text_color(4, 211, 97)
            pdf.cell(0, 9, f"Card: {card_display} - Total {len(card_clips)} clip(s)", ln=True, border='B')
            pdf.set_text_color(0, 0, 0)
            pdf.ln(3)
            project_dir = os.path.dirname(os.path.dirname(output_path))
            # Daily Sort: Date -> Card -> Cam Label -> File Name -> Episode -> Scene -> Shot -> Take
            card_clips.sort(key=lambda x: get_daily_by_date_sort_key(x, project_metadata))
            
            for clip in card_clips:
                _pdf_clip_row(pdf, clip, show_path=False, project_dir=project_dir)

    try:
        pdf.output(output_path)
        print(f"Exported Daily PDF Report to: {output_path}")
        return True
    except Exception as e:
        print(f"Error generating daily PDF: {e}")
        raise e


# ---------------------------------------------------------------------------
# LAPORAN 3: PDF Editor (per Scene)
# ---------------------------------------------------------------------------
def export_pdf_editor_report(clips_data, output_path, project_metadata=None, include_cover=False, cover_still_path=None):
    """
    Generates an Editor-oriented PDF Report grouped by Scene.
    Each clip entry includes ingested_path, proxy_path, and stills_path
    so the editor can locate any file directly from the PDF.
    """
    try:
        from fpdf import FPDF
    except ImportError:
        print("fpdf2 not installed, skipping editor PDF generation.")
        return

    if project_metadata is None:
        project_metadata = {}

    d = os.path.dirname(output_path)
    if d:
        os.makedirs(d, exist_ok=True)

    has_cover = bool(include_cover or project_metadata.get("include_cover"))
    cover_still = cover_still_path or project_metadata.get("cover_still_path")

    class DITEditorReport(FPDF):
        def header(self):
            if has_cover and self.page_no() == 1:
                return
            self.set_font("helvetica", "B", 18)
            report_title = "LoaderFlow - EDITOR SCENE REPORT (Per Scene)"
            ep = project_metadata.get("_report_episode") if project_metadata else None
            sc = project_metadata.get("_report_scene") if project_metadata else None
            if ep and sc:
                report_title = f"LoaderFlow - EDITOR SCENE REPORT (Ep {ep} · Scene {sc})"
            elif sc:
                report_title = f"LoaderFlow - EDITOR SCENE REPORT (Scene {sc})"
            elif ep:
                report_title = f"LoaderFlow - EDITOR SCENE REPORT (Scene - Episode {ep})"
            self.cell(0, 10, report_title, align="L", ln=True)
            self.line(10, 20, 200, 20)
            self.ln(5)
        def footer(self):
            if has_cover and self.page_no() == 1:
                return
            self.set_y(-15)
            self.set_font("helvetica", "I", 8)
            self.cell(0, 10, f"Hal {self.page_no()}", align="C")

    pdf = DITEditorReport()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    if has_cover:
        sub_title = "EDITOR SCENE CONTINUITY REPORT"
        ep = project_metadata.get("_report_episode") if project_metadata else None
        sc = project_metadata.get("_report_scene") if project_metadata else None
        if ep and sc:
            sub_title = f"EDITOR SCENE CONTINUITY REPORT — EPISODE {ep} · SCENE {sc}"
        elif sc:
            sub_title = f"EDITOR SCENE CONTINUITY REPORT — SCENE {sc}"
        elif ep:
            sub_title = f"EDITOR SCENE CONTINUITY REPORT — EPISODE {ep}"
        draw_executive_pdf_cover(pdf, project_metadata, sub_title, cover_still, clips_data)
        pdf.add_page()

    sc_filter = project_metadata.get("_report_scene") if project_metadata else None
    extra_line = f"Clips for Scene {sc_filter}" if sc_filter else "Clips grouped by SCENE"
    _pdf_header_info(pdf, project_metadata,
                     extra_title_line=extra_line)

    # Group by episode and scene — preserve scene numbering order
    grouped = {}
    is_series = project_metadata.get("project_type") == "series"
    for clip in clips_data:
        scene = str(clip.get("scene", "")).strip() or "No Scene"
        episode = str(clip.get("episode", "")).strip() if is_series else ""
        group_key = (episode, scene)
        grouped.setdefault(group_key, []).append(clip)

    for (episode, scene), scene_clips in sorted(grouped.items(), key=lambda x: (natural_keys(x[0][0]), natural_keys(x[0][1]))):
        # Anti-Orphan Header Guard: Ensure Scene Header + first clip card (with file paths) fit together without orphan headers
        if pdf.get_y() > 200:
            pdf.add_page()

        pdf.set_font("helvetica", "B", 14)
        pdf.set_text_color(4, 211, 97)
        title_text = f"Episode {episode} / SCENE {scene} - {len(scene_clips)} clip(s)" if episode else f"SCENE {scene} - {len(scene_clips)} clip(s)"
        pdf.cell(0, 9,
                 title_text,
                 ln=True, border='B')
        pdf.set_text_color(0, 0, 0)
        pdf.ln(3)

        project_dir = os.path.dirname(os.path.dirname(output_path))
        
        # Sort by Shot -> Take -> Card -> Cam Label -> File Name
        scene_clips.sort(key=lambda x: get_editor_by_scene_sort_key(x, project_metadata))

        for clip in scene_clips:
            _pdf_clip_row(pdf, clip, show_path=True, project_dir=project_dir)

    try:
        pdf.output(output_path)
        print(f"Exported Editor PDF Report to: {output_path}")
        return True
    except Exception as e:
        print(f"Error generating editor PDF: {e}")
        raise e


def export_ale(clips_data, output_path, project_metadata=None):
    """Generates an official Avid Log Exchange (ALE) file for metadata handoff."""
    if project_metadata is None: project_metadata = {}
    d = os.path.dirname(output_path)
    if d: os.makedirs(d, exist_ok=True)
    
    fps = "24"
    if clips_data:
        fps = str(int(round(clips_data[0].get("fps", 24))))

    lines = []
    lines.append("Heading")
    lines.append("FIELD_DELIM\tTABS")
    lines.append("VIDEO_FORMAT\t1080")
    lines.append("FILM_FORMAT\t35mm")
    lines.append("AUDIO_FORMAT\t48kHz")
    lines.append(f"FPS\t{fps}")
    lines.append(f"PROJECT\t{project_metadata.get('project_title', 'LoaderFlow')}")
    lines.append("")
    lines.append("Column")
    
    columns = [
        "Name", "Tracks", "Start", "End", "Duration", "FPS", 
        "Tape", "Reel", "Camera", "Camera Model", "Resolution", 
        "Scene", "Shot", "Take", "Rating", "LUT", "Look", 
        "Audio Channels", "Comments", "Notes"
    ]
    lines.append("\t".join(columns))
    lines.append("")
    lines.append("Data")
    
    for clip in clips_data:
        name = os.path.splitext(clip['name'])[0]
        tracks = "VA1A2" if clip.get("audio_channels", 0) >= 2 else ("VA1" if clip.get("audio_channels", 0) == 1 else "V")
        start = clip.get('start_tc', '00:00:00:00')
        end = clip.get('end_tc', '00:00:00:00')
        dur = clip.get('duration', clip.get('duration_str', ''))
        cfps = str(round(clip.get('fps', 24), 3))
        tape = str(clip.get('card', clip.get('reel', name[:8]))).upper()
        reel = str(clip.get('reel', clip.get('card', ''))).upper()
        cam = str(clip.get('camera_label', clip.get('cam_label', clip.get('camera', '')))).upper()
        cam_model = str(clip.get('camera_model', clip.get('camera_brand', '')))
        res = str(clip.get('resolution', ''))
        scene = str(clip.get('scene', ''))
        shot = str(clip.get('shot', ''))
        take = str(clip.get('take', ''))
        rating = str(clip.get('rating', ''))
        lut = str(clip.get('lut', clip.get('look_lut', '')))
        look = str(clip.get('look_name', ''))
        audio_ch = str(clip.get('audio_channels', ''))
        comments = str(clip.get('comments', '')).replace('\n', ' ').replace('\t', ' ')
        notes = str(clip.get('notes', '')).replace('\n', ' ').replace('\t', ' ')
        
        row = [
            name, tracks, start, end, dur, cfps,
            tape, reel, cam, cam_model, res,
            scene, shot, take, rating, lut, look,
            audio_ch, comments, notes
        ]
        lines.append("\t".join(row))
        
    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"Exported ALE to: {output_path}")


def export_aaf(clips_data, output_path, ok_only=False):
    """Generates an AAF file using pyaaf2 for Avid Media Composer."""
    try:
        import aaf2
    except ImportError:
        print("pyaaf2 is not installed. Skipping AAF export.")
        return

    target_clips = clips_data
    if ok_only:
        target_clips = [c for c in clips_data if c.get("rating") == "OK"]
        if not target_clips:
            target_clips = clips_data # Fallback

    if not target_clips:
        return

    fps = target_clips[0].get("fps", 24)
    if abs(fps - 23.976) < 0.1:
        edit_rate = "24000/1001"
    elif abs(fps - 29.97) < 0.1:
        edit_rate = "30000/1001"
    else:
        edit_rate = str(int(round(fps)))

    with aaf2.open(output_path, 'w') as f:
        # Create a Sequence (Timeline)
        comp_mob = f.create.CompositionMob("LoaderFlow Timeline")
        f.content.mobs.append(comp_mob)
        seq = f.create.Sequence(media_kind="picture")
        timeline_slot = comp_mob.create_picture_slot(edit_rate)
        timeline_slot.segment = seq
        
        for clip in target_clips:
            name = os.path.splitext(clip['name'])[0]
            file_path = clip.get("transcoded_path")
            if not file_path and clip.get("folder_location"):
                file_path = os.path.join(clip["folder_location"], name + ".mov")
            
            if file_path and not file_path.startswith("file://"):
                file_url = "file://" + file_path
            else:
                file_url = file_path or ""
                
            length = int(clip.get("duration_seconds", 0) * fps)
            if length == 0:
                length = 100 # safe fallback
                
            # SourceMob
            source_mob = f.create.SourceMob(f"{name} Source")
            f.content.mobs.append(source_mob)
            
            loc = f.create.NetworkLocator()
            loc['URLString'].value = file_url
            desc = f.create.CDCIDescriptor()
            desc.locator.append(loc)
            
            # Required CDCIDescriptor fields
            desc['ComponentWidth'].value = 8
            desc['HorizontalSubsampling'].value = 2
            desc['StoredHeight'].value = 1080
            desc['StoredWidth'].value = 1920
            desc['FrameLayout'].value = 'FullFrame'
            desc['VideoLineMap'].value = [0, 0]
            desc['ImageAspectRatio'].value = "16/9"
            desc['SampleRate'].value = edit_rate
            desc['Length'].value = length
            
            source_mob.descriptor = desc
            source_slot = source_mob.create_picture_slot(edit_rate)
            
            # MasterMob
            master_mob = f.create.MasterMob(name)
            f.content.mobs.append(master_mob)
            master_slot = master_mob.create_picture_slot(edit_rate)
            
            # Link MasterMob to SourceMob
            master_clip = source_mob.create_source_clip(slot_id=source_slot.slot_id, length=length)
            master_slot.segment.components.append(master_clip)
            
            # Link Sequence to MasterMob
            seq_clip = master_mob.create_source_clip(slot_id=master_slot.slot_id, length=length)
            seq.components.append(seq_clip)

    print(f"Exported AAF to: {output_path}")


def export_otio(clips_data, output_path, ok_only=False, audio_clips_data=None, fps=24.0, project_metadata=None):
    """
    Generates an OpenTimelineIO (.otio) interchange timeline file.
    Standardized schema: ASWF / Pixar OpenTimelineIO JSON format.
    """
    import json
    import os
    if project_metadata is None:
        project_metadata = {}
        
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    
    target_clips = clips_data
    if ok_only:
        target_clips = [c for c in clips_data if c.get("rating") == "OK"]
        if not target_clips:
            target_clips = clips_data
            
    if not target_clips:
        target_clips = []
        
    timeline_fps = float(fps)
    if target_clips and target_clips[0].get("fps"):
        try:
            timeline_fps = float(target_clips[0]["fps"])
        except (ValueError, TypeError):
            timeline_fps = 24.0
            
    video_children = []
    
    for idx, c in enumerate(target_clips):
        clip_name = c.get("name", f"Clip_{idx+1}")
        stem = os.path.splitext(clip_name)[0]
        clip_fps = float(c.get("fps") or timeline_fps)
        dur_sec = float(c.get("duration_seconds", 0.0) or 0.0)
        
        mark_in_val = c.get("mark_in")
        mark_out_val = c.get("mark_out")
        in_sec = float(mark_in_val) if mark_in_val is not None else 0.0
        out_sec = float(mark_out_val) if mark_out_val is not None else dur_sec
        if out_sec <= in_sec or out_sec > dur_sec or out_sec <= 0:
            in_sec = 0.0
            out_sec = dur_sec
            
        effective_dur_sec = max(0.04, out_sec - in_sec) if out_sec > in_sec else max(0.04, dur_sec)
        
        in_frames = int(round(in_sec * clip_fps))
        dur_frames = int(round(effective_dur_sec * clip_fps))
        avail_frames = int(round((dur_sec or effective_dur_sec) * clip_fps))
        
        proxy_path = c.get("proxy_path") or ""
        ingested_path = c.get("ingested_path") or c.get("path") or ""
        target_media_path = proxy_path if (proxy_path and os.path.exists(proxy_path)) else ingested_path
        
        if target_media_path and not target_media_path.startswith("file://"):
            media_url = "file://" + os.path.abspath(target_media_path).replace("\\", "/")
        else:
            media_url = target_media_path or ""
            
        markers = []
        # Clapper Marker
        clapper_t = c.get("mark_in_clapper")
        if clapper_t is not None:
            markers.append({
                "OTIO_SCHEMA": "Marker.1",
                "name": "Clapper Slate",
                "color": "CYAN",
                "marked_range": {
                    "OTIO_SCHEMA": "TimeRange.1",
                    "start_time": {
                        "OTIO_SCHEMA": "RationalTime.1",
                        "rate": clip_fps,
                        "value": int(round(float(clapper_t) * clip_fps))
                    },
                    "duration": {
                        "OTIO_SCHEMA": "RationalTime.1",
                        "rate": clip_fps,
                        "value": 1
                    }
                }
            })
            
        # Poster Marker
        poster_t = c.get("thumbnail_time")
        if poster_t is not None:
            markers.append({
                "OTIO_SCHEMA": "Marker.1",
                "name": "Poster Thumbnail",
                "color": "YELLOW",
                "marked_range": {
                    "OTIO_SCHEMA": "TimeRange.1",
                    "start_time": {
                        "OTIO_SCHEMA": "RationalTime.1",
                        "rate": clip_fps,
                        "value": int(round(float(poster_t) * clip_fps))
                    },
                    "duration": {
                        "OTIO_SCHEMA": "RationalTime.1",
                        "rate": clip_fps,
                        "value": 1
                    }
                }
            })
            
        otio_clip = {
            "OTIO_SCHEMA": "Clip.1",
            "name": clip_name,
            "source_range": {
                "OTIO_SCHEMA": "TimeRange.1",
                "start_time": {
                    "OTIO_SCHEMA": "RationalTime.1",
                    "rate": clip_fps,
                    "value": in_frames
                },
                "duration": {
                    "OTIO_SCHEMA": "RationalTime.1",
                    "rate": clip_fps,
                    "value": dur_frames
                }
            },
            "media_reference": {
                "OTIO_SCHEMA": "ExternalReference.1",
                "name": stem,
                "target_url": media_url,
                "available_range": {
                    "OTIO_SCHEMA": "TimeRange.1",
                    "start_time": {
                        "OTIO_SCHEMA": "RationalTime.1",
                        "rate": clip_fps,
                        "value": 0
                    },
                    "duration": {
                        "OTIO_SCHEMA": "RationalTime.1",
                        "rate": clip_fps,
                        "value": avail_frames
                    }
                }
            },
            "markers": markers,
            "metadata": {
                "LoaderFlow": {
                    "card": c.get("card", ""),
                    "camera": c.get("camera") or c.get("cam_label", ""),
                    "scene": c.get("scene", ""),
                    "shot": c.get("shot", ""),
                    "take": c.get("take", ""),
                    "rating": c.get("rating", ""),
                    "start_tc": c.get("start_tc", ""),
                    "end_tc": c.get("end_tc", ""),
                    "notes": c.get("notes", ""),
                    "raw_path": ingested_path,
                    "proxy_path": proxy_path,
                    "sync_audio_path": c.get("sync_audio_path", "")
                },
                "ASC_CDL": {
                    "slope": c.get("cdl_slope", [1.0, 1.0, 1.0]),
                    "offset": c.get("cdl_offset", [0.0, 0.0, 0.0]),
                    "power": c.get("cdl_power", [1.0, 1.0, 1.0]),
                    "saturation": c.get("cdl_sat", 1.0)
                }
            }
        }
        video_children.append(otio_clip)
        
    otio_doc = {
        "OTIO_SCHEMA": "Timeline.1",
        "name": project_metadata.get("project_title", "LoaderFlow_Timeline"),
        "global_start_time": {
            "OTIO_SCHEMA": "RationalTime.1",
            "rate": timeline_fps,
            "value": int(round(3600 * timeline_fps))
        },
        "metadata": {
            "LoaderFlow": {
                "project_title": project_metadata.get("project_title", "LoaderFlow Project"),
                "project_type": project_metadata.get("project_type", "series"),
                "director": project_metadata.get("director", ""),
                "dop": project_metadata.get("dop", ""),
                "editor": project_metadata.get("editor", ""),
                "shoot_date": project_metadata.get("shoot_date", ""),
                "exported_by": "LoaderFlow Studio"
            }
        },
        "tracks": {
            "OTIO_SCHEMA": "Stack.1",
            "name": "tracks",
            "children": [
                {
                    "OTIO_SCHEMA": "Track.1",
                    "name": "V1 - Video Track",
                    "kind": "Video",
                    "children": video_children
                }
            ]
        }
    }
    
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(otio_doc, f, indent=2, ensure_ascii=False)
        
    print(f"Exported OpenTimelineIO to: {output_path}")
    return output_path


def extract_speedflow_3frame_stills(clips_data, dest_dir, progress_callback=None):
    """
    Extracts 3 key frames per clip (Clapperboard, In-Point, Out-Point)
    and saves them in stills/speedflow_bridge/[CARD]/ for instant rough cut assembly in SpeedFlow.
    """
    import subprocess
    import os
    from cli.ingest import get_ffmpeg_path
    
    ffmpeg_bin = get_ffmpeg_path()
    total_clips = len(clips_data)
    results = {}
    
    for idx, c in enumerate(clips_data):
        if progress_callback:
            progress_callback(idx, total_clips, f"Extracting 3-frame stills for {c.get('name', 'clip')}...")
            
        clip_name = c.get("name", "")
        stem = os.path.splitext(clip_name)[0]
        card = c.get("card") or c.get("camera_brand") or "Card_01"
        dur_sec = float(c.get("duration_seconds", 0.0) or 0.0)
        
        # Locate valid media source (prefer proxy for speed, fallback to ingested_raw)
        media_src = c.get("proxy_path")
        if not media_src or not os.path.exists(media_src):
            media_src = c.get("ingested_path") or c.get("path")
            
        if not media_src or not os.path.exists(media_src):
            continue
            
        # Target still output folder
        sf_stills_dir = os.path.join(dest_dir, "stills", "speedflow_bridge", card)
        os.makedirs(sf_stills_dir, exist_ok=True)
        
        clapper_path = os.path.join(sf_stills_dir, f"{stem}_clapper.jpg")
        in_path = os.path.join(sf_stills_dir, f"{stem}_in.jpg")
        out_path = os.path.join(sf_stills_dir, f"{stem}_out.jpg")
        
        # Frame 1: Clapperboard (detik 2.0 / 3.0 / mark_in_clapper)
        clapper_time = c.get("mark_in_clapper")
        if clapper_time is None or float(clapper_time) <= 0:
            clapper_time = min(2.5, dur_sec * 0.1) if dur_sec > 2.0 else 0.0
        else:
            clapper_time = float(clapper_time)
            
        # Frame 2: In-point
        in_time = c.get("mark_in")
        if in_time is None:
            in_time = min(5.0, dur_sec * 0.2) if dur_sec > 5.0 else 0.0
        else:
            in_time = float(in_time)
            
        # Frame 3: Out-point
        out_time = c.get("mark_out")
        if out_time is None:
            out_time = max(0.0, dur_sec * 0.85) if dur_sec > 1.0 else dur_sec
        else:
            out_time = float(out_time)
            
        points = [
            ("clapper", clapper_time, clapper_path),
            ("in", in_time, in_path),
            ("out", out_time, out_path)
        ]
        
        clip_stills = {}
        for tag, seek_t, target_file in points:
            try:
                cmd = [
                    ffmpeg_bin, "-y",
                    "-ss", f"{seek_t:.3f}",
                    "-i", media_src,
                    "-vframes", "1",
                    "-vf", "scale=640:-1",
                    "-q:v", "2",
                    target_file
                ]
                subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
                if os.path.exists(target_file) and os.path.getsize(target_file) > 0:
                    clip_stills[tag] = os.path.relpath(target_file, dest_dir).replace("\\", "/")
            except Exception as e:
                pass
                
        if clip_stills:
            c["speedflow_stills"] = clip_stills
            results[stem] = clip_stills
            
    return results


def normalise_episode_folder(value):
    """`5`, `Eps_5`, `episode_5` -> `Episode_5`, the folder SpeedFlow reads.

    Mirrors `vf_metadata::document::normalize_episode` on the SpeedFlow side; the
    two have to agree or the timeline lands in a folder the other app never opens.
    """
    import re
    text = str(value or "").strip()
    if not text:
        return ""
    match = re.search(r'(\d+[A-Za-z]*)', text)
    return f"Episode_{match.group(1)}" if match else text


def _speedflow_source_range(clip, fps):
    """The marks in source frames, out inclusive.

    The same rule as `rough_cut.rs::clip_source_range`: `mark_in`/`mark_out` are
    **seconds** in LoaderFlow's document, and SpeedFlow's `.sfproj` stores frames.
    Getting this wrong is a clip that starts a second late, which looks like bad
    sync rather than a unit error.
    """
    def first_number(*keys):
        for key in keys:
            value = clip.get(key)
            if value is None:
                continue
            try:
                return float(value)
            except (TypeError, ValueError):
                continue
        return None

    duration_sec = first_number("duration_seconds")
    if duration_sec is None:
        duration_ms = first_number("duration_ms")
        duration_sec = (duration_ms / 1000.0) if duration_ms is not None else 0.0

    mark_in_sec = first_number("mark_in")
    if mark_in_sec is None:
        mark_in_ms = first_number("mark_in_ms")
        mark_in_sec = (mark_in_ms / 1000.0) if mark_in_ms is not None else None
    if mark_in_sec is None:
        mark_in_sec = first_number("in_point")
    mark_in_sec = max(0.0, mark_in_sec or 0.0)

    mark_out_sec = first_number("mark_out")
    if mark_out_sec is None:
        mark_out_ms = first_number("mark_out_ms")
        mark_out_sec = (mark_out_ms / 1000.0) if mark_out_ms is not None else None
    if mark_out_sec is None:
        mark_out_sec = first_number("out_point") or 0.0

    if mark_out_sec > mark_in_sec:
        effective_out = mark_out_sec
    elif duration_sec > mark_in_sec:
        effective_out = duration_sec
    else:
        effective_out = mark_in_sec + 1.0

    source_in = int(round(mark_in_sec * fps))
    source_out = max(int(round(effective_out * fps)) - 1, source_in)
    return source_in, source_out


def export_speedflow_timeline(clips_data, output_path, project_metadata=None, timeline_fps=None):
    """Write SpeedFlow's own `.sfproj` timeline, in the schema its loader reads.

    This is the file that makes the bridge real. `export_speedflow_manifest` is
    LoaderFlow's richer hand-off document (stills, colour, camera facts); SpeedFlow
    does not parse it as a project, and naming a manifest `timeline.sfproj` only
    made the mismatch harder to see. This writes the actual timeline format --
    per-clip frames, not seconds -- and `api/main.py` puts it where
    `SpeedFlowApp::sf_timeline_path` looks: `<project>/speedflow/timeline.sfproj`
    (or `speedflow/episodes/<Episode_N>/` for a series).

    Returns the path written.
    """
    import json
    import os
    if project_metadata is None:
        project_metadata = {}

    entries = []
    start_frame = 0
    for c in clips_data:
        try:
            fps = float(c.get("fps") or timeline_fps or 25.0)
        except (TypeError, ValueError):
            fps = float(timeline_fps or 25.0)
        if fps <= 0:
            fps = 25.0
        source_in, source_out = _speedflow_source_range(c, fps)
        duration = max(1, source_out - source_in + 1)
        playback = c.get("proxy_path") or c.get("path") or c.get("ingested_path") or ""
        scene = str(c.get("scene") or "")
        episode = str(c.get("episode") or "")
        entries.append({
            "name": c.get("name", ""),
            "path": playback,
            "raw_path": c.get("ingested_path") or c.get("path") or playback,
            "proxy_path": c.get("proxy_path") or playback,
            "card": c.get("card"),
            "scene": scene or None,
            "episode": episode or None,
            "clip_id": c.get("clip_id") or c.get("id"),
            "start": start_frame,
            "fps": fps,
            "mark_in": source_in,
            "mark_out": source_out,
            "duration": duration,
            "speed": 1.0,
            "reverse": False,
            "transition_type": 0,
            "transition_frames": 0,
            "fade_kind": 0,
            "fade_in_frames": 0,
            "fade_out_frames": 0,
            "master_clip_id": "",
            "subclip_index": 0,
            "original_scene": scene,
            "editorial_scene": scene,
        })
        start_frame += duration

    # Scene spans along the ruler, from consecutive clips that carry the same scene.
    spans = []
    for e in entries:
        scene = e["scene"] or ""
        if not scene:
            continue
        end = e["start"] + e["duration"] - 1
        if spans and spans[-1]["scene_number"] == scene:
            spans[-1]["end_frame"] = end
        else:
            spans.append({
                "scene_number": scene,
                "scene_name": f"Scene {scene}",
                "start_frame": e["start"],
                "end_frame": end,
            })

    episodes = {e["episode"] for e in entries if e["episode"]}
    top_fps = float(timeline_fps or (entries[0]["fps"] if entries else 25.0))
    doc = {
        "application": "SpeedFlow",
        "schema": "1.0",
        "project": project_metadata.get("project_title", "LoaderFlow Project"),
        "episode": next(iter(episodes)) if len(episodes) == 1 else None,
        "fps": top_fps,
        "total_clips": len(entries),
        "clips": entries,
        "graphics": [],
        "scene_spans": spans,
    }
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2, ensure_ascii=False)
    return output_path


def export_speedflow_manifest(clips_data, output_path, project_metadata=None):
    """
    Generates a speedflow_manifest.json and companion .sfproj bundle
    for 1-click seamless rough cut assembly in SpeedFlow.
    """
    import json
    import os
    if project_metadata is None: project_metadata = {}
    
    dest_dir = os.path.dirname(os.path.abspath(output_path))
    os.makedirs(dest_dir, exist_ok=True)
    
    speedflow_clips = []
    for c in clips_data:
        clip_name = c.get("name", "")
        stem = os.path.splitext(clip_name)[0]
        dur_sec = float(c.get("duration_seconds", 0.0) or 0.0)
        
        # 3-Point Still references
        stills = c.get("speedflow_stills", {})
        
        sf_clip = {
            "clip_id": c.get("clip_id") or f"{c.get('card', 'Unknown')}_{clip_name}",
            "name": clip_name,
            "card": c.get("card", ""),
            "camera": c.get("camera") or c.get("cam_label", ""),
            "camera_model": c.get("camera_model", ""),
            "scene": c.get("scene", ""),
            "shot": c.get("shot", ""),
            "take": c.get("take", ""),
            "episode": c.get("episode", ""),
            "rating": c.get("rating", "NONE"),
            "start_tc": c.get("start_tc", "00:00:00:00"),
            "end_tc": c.get("end_tc", "00:00:00:00"),
            "duration_seconds": dur_sec,
            "fps": float(c.get("fps") or 24.0),
            "resolution": c.get("resolution", "1920x1080"),
            "mark_in": c.get("mark_in"),
            "mark_out": c.get("mark_out"),
            "mark_in_tc": c.get("mark_in_tc"),
            "mark_out_tc": c.get("mark_out_tc"),
            "mark_in_clapper": c.get("mark_in_clapper"),
            "thumbnail_time": c.get("thumbnail_time"),
            "raw_path": c.get("ingested_path") or c.get("path") or "",
            "proxy_path": c.get("proxy_path") or "",
            "sync_audio_path": c.get("sync_audio_path") or "",
            "sync_offset": c.get("sync_offset", 0.0),
            "stills": {
                "poster": c.get("still_path") or c.get("proxy_still_path") or "",
                "clapper": stills.get("clapper", ""),
                "in": stills.get("in", ""),
                "out": stills.get("out", "")
            },
            "color_grade": {
                "slope": c.get("cdl_slope", [1.0, 1.0, 1.0]),
                "offset": c.get("cdl_offset", [0.0, 0.0, 0.0]),
                "power": c.get("cdl_power", [1.0, 1.0, 1.0]),
                "saturation": c.get("cdl_sat", 1.0),
                "lut": c.get("lut", "")
            },
            "notes": c.get("notes", "")
        }
        speedflow_clips.append(sf_clip)
        
    manifest_data = {
        "application": "SpeedFlow",
        "speedflow_schema": "2.0",
        "exported_by": "LoaderFlow Studio",
        "project_metadata": {
            "project_title": project_metadata.get("project_title", "LoaderFlow Project"),
            "project_type": project_metadata.get("project_type", "series"),
            "director": project_metadata.get("director", ""),
            "dop": project_metadata.get("dop", ""),
            "editor": project_metadata.get("editor", ""),
            "ph_studio": project_metadata.get("ph_studio", ""),
            "shoot_date": project_metadata.get("shoot_date", ""),
            "location": project_metadata.get("location", ""),
            "total_clips": len(speedflow_clips)
        },
        "clips": speedflow_clips
    }
    
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(manifest_data, f, indent=2, ensure_ascii=False)
        
    # Also write timeline.sfproj if output is speedflow_manifest.json
    if output_path.endswith("speedflow_manifest.json"):
        sfproj_path = os.path.join(dest_dir, "timeline.sfproj")
        with open(sfproj_path, "w", encoding="utf-8") as f:
            json.dump(manifest_data, f, indent=2, ensure_ascii=False)
            
    print(f"Exported SpeedFlow Manifest to: {output_path}")
    return output_path


def export_gallery_report(clips_data, output_path, project_metadata=None):

    if project_metadata is None: project_metadata = {}
    
    import json
    import os
    import datetime
    
    project_details_html = ""
    if project_metadata and any(project_metadata.values()):
        project_details_html = '<div class="project-details">'
        if project_metadata.get("project_title"): project_details_html += f'<div>PROJECT:<strong>{project_metadata["project_title"]}</strong></div>'
        if project_metadata.get("director"): project_details_html += f'<div>DIR:<strong>{project_metadata["director"]}</strong></div>'
        if project_metadata.get("dop"): project_details_html += f'<div>DOP:<strong>{project_metadata["dop"]}</strong></div>'
        if project_metadata.get("ph_studio"): project_details_html += f'<div>PH / STUDIO:<strong>{project_metadata["ph_studio"]}</strong></div>'
        if project_metadata.get("editor"): project_details_html += f'<div>EDITOR:<strong>{project_metadata["editor"]}</strong></div>'
        if project_metadata.get("loader"): project_details_html += f'<div>LOADER:<strong>{project_metadata["loader"]}</strong></div>'
        if project_metadata.get("shoot_date"): project_details_html += f'<div>DATE:<strong>{project_metadata["shoot_date"]}</strong></div>'
        if project_metadata.get("location"): project_details_html += f'<div>LOC:<strong>{project_metadata["location"]}</strong></div>'
        project_details_html += '</div>'

    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    import copy
    report_clips = copy.deepcopy(clips_data)
    
    # Sort clips: Date -> Card -> Cam Label -> File Name -> Episode -> Scene -> Shot -> Take
    report_clips.sort(key=lambda c: get_global_by_card_sort_key(c, project_metadata))
    
    project_dir = os.path.dirname(os.path.dirname(os.path.abspath(output_path)))
    
    for c in report_clips:
        c['stills'] = {}
        c['abs_stills'] = {}
        card = c.get('card', '')
        scene = c.get('scene', '')
        base = os.path.splitext(c.get('name', ''))[0]

        cand_dirs = [
            os.path.join(project_dir, "stills", card, scene) if project_dir and card and scene else None,
            os.path.join(project_dir, "stills", card) if project_dir and card else None,
            os.path.join(project_dir, "stills", card, "_inbox") if project_dir and card else None,
            os.path.join(project_dir, "stills") if project_dir else None
        ]
        valid_cand_dirs = list(filter(None, cand_dirs))

        # 1. Determine pure RAW Log still
        log_cand = None
        for d in valid_cand_dirs:
            for fname in [f"{base}_Log.jpg", f"{base}_RawThumb.jpg", f"{base}_raw.jpg"]:
                p = os.path.join(d, fname)
                if os.path.exists(p):
                    log_cand = p
                    break
            if log_cand:
                break
        if not log_cand:
            for k_cand in [
                (c.get("still_paths") or {}).get("log"),
                (c.get("preview_still_paths") or {}).get("log"),
                c.get("ingest_still_path"),
                c.get("log_still")
            ]:
                if k_cand:
                    resolved = resolve_still(k_cand, project_dir=project_dir, card=card, episode=c.get('episode'))
                    if resolved and os.path.exists(resolved) and not any(resolved.endswith(x) for x in ["_LUT1.jpg", "_LUT2.jpg", "_Thumb.jpg"]):
                        log_cand = resolved
                        break

        # 2. Determine LUT 1 / Graded still
        lut1_cand = None
        for d in valid_cand_dirs:
            for fname in [f"{base}_LUT1.jpg", f"{base}_Thumb.jpg"]:
                p = os.path.join(d, fname)
                if os.path.exists(p):
                    lut1_cand = p
                    break
            if lut1_cand:
                break
        if not lut1_cand:
            for k_cand in [
                (c.get("still_paths") or {}).get("lut1"),
                (c.get("preview_still_paths") or {}).get("lut1"),
                c.get("proxy_still_path"),
                c.get("still_path"),
                c.get("preview_still_path")
            ]:
                if k_cand:
                    resolved = resolve_still(k_cand, project_dir=project_dir, card=card, episode=c.get('episode'))
                    if resolved and os.path.exists(resolved) and not any(resolved.endswith(x) for x in ["_Log.jpg", "_RawThumb.jpg"]):
                        lut1_cand = resolved
                        break

        # 3. Determine LUT 2 still
        lut2_cand = None
        for d in valid_cand_dirs:
            p = os.path.join(d, f"{base}_LUT2.jpg")
            if os.path.exists(p):
                lut2_cand = p
                break
        if not lut2_cand:
            for k_cand in [
                (c.get("still_paths") or {}).get("lut2"),
                (c.get("preview_still_paths") or {}).get("lut2"),
                c.get("lut2_still")
            ]:
                if k_cand:
                    resolved = resolve_still(k_cand, project_dir=project_dir, card=card, episode=c.get('episode'))
                    if resolved and os.path.exists(resolved):
                        lut2_cand = resolved
                        break

        # Check for swap if lut1 and log ended up inverted
        if lut1_cand and log_cand and lut1_cand != log_cand:
            lut1_is_raw = any(lut1_cand.endswith(x) for x in ["_Log.jpg", "_RawThumb.jpg", "_raw.jpg"])
            log_is_lut = any(log_cand.endswith(x) for x in ["_LUT1.jpg", "_Thumb.jpg"])
            if lut1_is_raw or log_is_lut:
                lut1_cand, log_cand = log_cand, lut1_cand

        # Fallback if only one still exists
        if not lut1_cand and log_cand:
            lut1_cand = log_cand
        if not log_cand and lut1_cand:
            log_cand = lut1_cand

        # Assign to c['stills'] and c['abs_stills']
        if lut1_cand and os.path.exists(lut1_cand):
            c['stills']['lut1'] = os.path.relpath(lut1_cand, os.path.dirname(output_path)).replace("\\", "/")
            c['abs_stills']['lut1'] = os.path.abspath(lut1_cand)
        if log_cand and os.path.exists(log_cand):
            c['stills']['log'] = os.path.relpath(log_cand, os.path.dirname(output_path)).replace("\\", "/")
            c['abs_stills']['log'] = os.path.abspath(log_cand)
        if lut2_cand and os.path.exists(lut2_cand):
            c['stills']['lut2'] = os.path.relpath(lut2_cand, os.path.dirname(output_path)).replace("\\", "/")
            c['abs_stills']['lut2'] = os.path.abspath(lut2_cand)
             
        if not c.get('lut1_name'):
            if c.get('lut_name'):
                c['lut1_name'] = c['lut_name']
            elif c.get('lut'):
                c['lut1_name'] = os.path.splitext(os.path.basename(c['lut']))[0]
            elif c.get('still_paths', {}).get('lut1') or c.get('preview_still_paths', {}).get('lut1'):
                c['lut1_name'] = 'LUT 1'
                
        if not c.get('lut2_name'):
            if c.get('lut2'):
                c['lut2_name'] = os.path.splitext(os.path.basename(c['lut2']))[0]
            elif c.get('still_paths', {}).get('lut2') or c.get('preview_still_paths', {}).get('lut2'):
                c['lut2_name'] = 'LUT 2'
                
        if c.get("proxy_path") and os.path.exists(c["proxy_path"]):
             c['proxy_rel'] = os.path.relpath(c['proxy_path'], os.path.dirname(output_path)).replace("\\", "/")
             c['abs_proxy_path'] = os.path.abspath(c["proxy_path"])
        elif c.get("ingested_proxy_path") and os.path.exists(c["ingested_proxy_path"]):
             c['proxy_rel'] = os.path.relpath(c['ingested_proxy_path'], os.path.dirname(output_path)).replace("\\", "/")
             c['abs_proxy_path'] = os.path.abspath(c["ingested_proxy_path"])
        c['display_name'] = resolve_clip_display_name(c)
                    
    clips_json = json.dumps(report_clips)
    
    html = '''<!DOCTYPE html>
<html lang="en" style="background-color: #121214; color-scheme: dark;">
<head>
    <meta charset="UTF-8">
    <meta name="color-scheme" content="dark">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>LoaderFlow Gallery Report</title>
    <style>
        :root {
            --bg-dark: #121214;
            --panel-bg: #202024;
            --border-color: #323238;
            --text-main: #e1e1e6;
            --text-muted: #a8a8b3;
            --accent-gold: #fba84a;
        }
        html { background-color: #121214; color-scheme: dark; }
        body {
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            background-color: var(--bg-dark);
            color: var(--text-main);
            margin: 0;
            display: flex;
            flex-direction: column;
            height: 100vh;
            max-height: 100vh;
            overflow: hidden;
            box-sizing: border-box;
        }
        ::-webkit-scrollbar { width: 8px; height: 8px; }
        ::-webkit-scrollbar-track { background: var(--bg-dark); }
        ::-webkit-scrollbar-thumb { background: var(--border-color); border-radius: 4px; }
        ::-webkit-scrollbar-thumb:hover { background: #4a4a52; }
        ::-webkit-scrollbar-corner { background: transparent; }
        .header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 8px 24px;
            background-color: var(--panel-bg);
            border-bottom: 1px solid var(--border-color);
            flex-shrink: 0;
        }
        .header-title-container h1 {
            margin: 0;
            font-size: 16px;
            color: var(--text-main);
            font-weight: 600;
        }
        .header-title-container h1 span { color: var(--accent-gold); }
        
        .project-details {
            display: flex;
            flex-wrap: wrap;
            gap: 6px 14px;
            margin-top: 4px;
            font-size: 11px;
            color: var(--text-muted);
            text-transform: uppercase;
            letter-spacing: 0.05em;
        }
        .project-details strong { color: var(--text-main); margin-left: 4px; }
        
        .meta-tags {
            display: flex;
            flex-direction: column;
            align-items: flex-end;
            gap: 2px;
            color: var(--text-muted);
            font-size: 11px;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            flex-shrink: 0;
        }
        .meta-tags span strong { color: var(--text-main); }
        
        .main-stage {
            flex: 1;
            min-height: 0;
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            padding: 6px 16px 4px 16px;
            overflow: hidden;
            position: relative;
            box-sizing: border-box;
        }
        
        .view-controls {
            position: absolute;
            top: 10px;
            left: 50%;
            transform: translateX(-50%);
            z-index: 100;
            display: flex;
            flex-direction: row;
            flex-wrap: nowrap;
            white-space: nowrap;
            align-items: center;
            gap: 4px;
            background: rgba(18, 18, 20, 0.88);
            backdrop-filter: blur(10px);
            padding: 3px 6px;
            border-radius: 6px;
            border: 1px solid rgba(255, 255, 255, 0.12);
            box-shadow: 0 4px 15px rgba(0, 0, 0, 0.5);
            max-width: 96%;
        }
        
        .view-btn {
            background: transparent;
            border: none;
            color: var(--text-muted);
            padding: 4px 8px;
            border-radius: 4px;
            cursor: pointer;
            font-weight: 600;
            font-size: 11.5px;
            transition: all 0.15s ease;
            white-space: nowrap;
            flex-shrink: 0;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            line-height: 1.2;
        }
        .view-btn:hover { color: var(--text-main); }
        .view-btn.active {
            background: #323238;
            color: var(--text-main);
        }
        .view-btn.active-split {
            background: var(--accent-gold) !important;
            color: var(--bg-dark) !important;
        }
        .split-opt {
            padding: 2px 6px;
            font-size: 10.5px;
            border: 1px solid transparent;
            white-space: nowrap;
            flex-shrink: 0;
        }
        .split-opt.active {
            color: var(--accent-gold);
            border-color: var(--accent-gold);
            background: transparent;
        }
        .split-preset-btn {
            background: #202024;
            border: 1px solid var(--border-color);
            color: var(--text-muted);
            padding: 2px 7px;
            font-size: 11px;
            font-weight: 700;
            border-radius: 3px;
            cursor: pointer;
            transition: all 0.15s ease;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            min-width: 32px;
        }
        .split-preset-btn:hover {
            background: #27272a;
            color: var(--text-main);
            border-color: #52525b;
        }
        .split-preset-btn.active {
            background: var(--accent-gold);
            color: var(--bg-dark);
            border-color: var(--accent-gold);
        }
        
        .image-container {
            width: 100%;
            max-width: 1400px;
            flex: 1;
            min-height: 0;
            height: 100%;
            display: flex;
            justify-content: center;
            align-items: center;
            background: var(--bg-dark);
            border-radius: 8px;
            border: 1px solid var(--border-color);
            overflow: hidden;
            box-shadow: 0 10px 25px rgba(0, 0, 0, 0.5);
            position: relative;
            box-sizing: border-box;
        }
        
        .image-layer {
            position: absolute;
            top: 0;
            left: 0;
            width: 100%;
            height: 100%;
            object-fit: contain;
            display: none;
        }
        .image-layer.active { display: block; }
        
        .video-layer {
            position: absolute;
            top: 0;
            left: 0;
            width: 100%;
            height: 100%;
            object-fit: contain;
            display: none;
            background: var(--bg-dark);
        }
        .video-layer.active { display: block; }
        
        .split-container {
            position: absolute;
            top: 0;
            left: 0;
            width: 100%;
            height: 100%;
            display: none;
        }
        .split-container.active { display: block; }
        
        .split-image {
            position: absolute;
            top: 0;
            left: 0;
            width: 100%;
            height: 100%;
            object-fit: contain;
        }
        .split-overlay {
            position: absolute;
            top: 0;
            left: 0;
            width: 50%;
            height: 100%;
            overflow: hidden;
        }
        .split-overlay img {
            position: absolute;
            top: 0;
            left: 0;
            width: 100%;
            height: 100%;
            object-fit: contain;
        }
        
        .slider-handle {
            position: absolute;
            top: 0;
            bottom: 0;
            width: 4px;
            background: var(--accent-gold);
            left: 50%;
            transform: translateX(-50%);
            cursor: ew-resize;
            z-index: 10;
        }
        
        .slider-handle::after {
            content: '↕';
            position: absolute;
            top: 50%;
            left: 50%;
            transform: translate(-50%, -50%) rotate(90deg);
            width: 26px;
            height: 26px;
            background: var(--accent-gold);
            color: var(--bg-dark);
            border-radius: 50%;
            display: flex;
            justify-content: center;
            align-items: center;
            font-size: 15px;
            font-weight: bold;
            box-shadow: 0 2px 6px rgba(0,0,0,0.3);
        }
        
        .split-label {
            position: absolute;
            bottom: 14px;
            padding: 4px 10px;
            background: rgba(0, 0, 0, 0.75);
            color: var(--text-main);
            font-size: 12px;
            font-weight: bold;
            border-radius: 4px;
            z-index: 100;
            pointer-events: none;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            display: none;
            border: 1px solid rgba(255, 255, 255, 0.1);
        }
        .split-label.is-log {
            background: rgba(0, 40, 40, 0.85);
            border: 1px solid rgba(0, 220, 180, 0.45);
            color: #00e5c0;
            text-transform: none;
        }
        .split-label-left {
            left: 14px;
            text-align: left;
        }
        .split-label-right {
            right: 14px;
            text-align: right;
        }
        
        .no-image {
            color: var(--text-muted);
            font-size: 16px;
            display: none;
        }
        
        .active-meta {
            margin-top: 4px;
            display: flex;
            gap: 12px;
            color: var(--text-muted);
            font-size: 11.5px;
            background: var(--panel-bg);
            padding: 3px 14px;
            border-radius: 16px;
            border: 1px solid var(--border-color);
            flex-shrink: 0;
        }
        .active-meta strong { color: var(--accent-gold); }
        
        .thumbnail-strip {
            height: 82px;
            min-height: 82px;
            background-color: var(--panel-bg);
            border-top: 1px solid var(--border-color);
            display: flex;
            gap: 8px;
            padding: 5px 16px;
            overflow-x: auto;
            overflow-y: hidden;
            align-items: center;
            flex-shrink: 0;
            box-sizing: border-box;
        }
        
        .thumbnail {
            flex: 0 0 auto;
            width: 125px;
            height: 70px;
            border-radius: 6px;
            overflow: hidden;
            border: 2px solid transparent;
            cursor: pointer;
            opacity: 0.6;
            transition: all 0.15s;
            background: var(--bg-dark);
            display: flex;
            justify-content: center;
            align-items: center;
            position: relative;
        }
        .thumbnail img {
            width: 100%;
            height: 100%;
            object-fit: cover;
        }
        
        .thumbnail:hover { opacity: 0.8; }
        
        .thumbnail.active {
            opacity: 1;
            border-color: var(--accent-gold);
            transform: scale(1.04);
        }
        
        .thumbnail .clip-label {
            position: absolute;
            bottom: 0;
            left: 0;
            right: 0;
            background: rgba(0,0,0,0.7);
            color: white;
            font-size: 9.5px;
            padding: 2px 4px;
            text-align: center;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }
        
        ::-webkit-scrollbar { width: 6px; height: 6px; }
        ::-webkit-scrollbar-track { background: var(--bg-dark); }
        ::-webkit-scrollbar-thumb { background: #3f3f46; border-radius: 3px; }
        ::-webkit-scrollbar-thumb:hover { background: #52525b; }
        
        /* CSS Fullscreen mode to avoid macOS native fullscreen blacking out other monitors */
        body.css-fullscreen .header,
        body.css-fullscreen .thumbnail-strip,
        body.css-fullscreen .active-meta,
        body.css-fullscreen .gallery-filters {
            display: none !important;
        }
        body.css-fullscreen .main-stage {
            padding: 0;
            margin: 0;
            position: absolute;
            top: 0;
            left: 0;
            right: 0;
            bottom: 0;
            z-index: 100;
            background: var(--bg-dark);
        }
        body.css-fullscreen .image-container {
            height: 100vh;
            max-width: none;
            border: none;
            border-radius: 0;
            box-shadow: none;
        }
        body.css-fullscreen .view-controls {
            position: absolute;
            top: 20px;
            z-index: 110;
            opacity: 0.2;
            transition: opacity 0.3s;
        }
        body.css-fullscreen .view-controls:hover {
            opacity: 1;
        }
    </style>
</head>
<body>
    <div class="header">
        <div class="header-title-container">
            <h1>LoaderFlow <span>Camera Test Catalog</span></h1>
            {project_details_html}
        </div>
        <div class="meta-tags">
            <span>Total Clips: <strong>{total_clips}</strong></span>
            <span>Generated: <strong>{gen_date}</strong></span>
        </div>
    </div>
    
    <div class="main-stage">
        
        <div class="image-container" id="img-container">
            <div class="view-controls" id="view-controls" style="display: none;">
                <button class="view-btn active" data-view="lut1">LUT 1</button>
                <button class="view-btn" data-view="log">Log</button>
                <button class="view-btn" data-view="lut2">LUT 2</button>
                
                <button class="view-btn" data-view="split" style="margin-left: 4px;">Compare (Split)</button>
                <div id="split-presets" style="display: none; align-items: center; gap: 3px; margin-left: 3px;">
                    <button type="button" class="split-preset-btn" data-pct="25" onclick="window.setSplitPreset(25)" title="25% Split Point">25%</button>
                    <button type="button" class="split-preset-btn active" data-pct="50" onclick="window.setSplitPreset(50)" title="50% Center Split Point">50%</button>
                    <button type="button" class="split-preset-btn" data-pct="75" onclick="window.setSplitPreset(75)" title="75% Split Point">75%</button>
                </div>
                
                <button class="view-btn" id="btn-play-proxy" data-view="proxy" style="color: var(--accent-gold); margin-left: 4px; display: none;">▶ Play Proxy</button>
                <button class="view-btn" id="btn-fullscreen" style="background: #202024; border: 1px solid var(--border-color); color: var(--text-main); font-weight: bold; margin-left: 4px;">⛶ Fullscreen</button>
                <button class="view-btn" id="btn-decklink" title="Toggle Hardware SDI Output (Blackmagic DeckLink / UltraStudio)" style="background: #202024; border: 1px solid var(--border-color); color: var(--text-main); font-weight: bold; margin-left: 4px; display: none; align-items: center; gap: 4px;">🎬 DeckLink SDI</button>
            </div>
            
            <img id="img-log" class="image-layer" src="" alt="Log">
            <img id="img-lut1" class="image-layer active" src="" alt="LUT 1">
            <img id="img-lut2" class="image-layer" src="" alt="LUT 2">
            <video id="video-proxy" class="video-layer" controls></video>
            
            <div class="split-container" id="split-container">
                <!-- Background Image (LUT 2 or Log) -->
                <img class="split-image" id="split-bg" src="">
                <!-- Foreground Image (LUT 1) -->
                <div class="split-overlay" id="split-overlay">
                    <img id="split-fg" src="">
                </div>
                <div class="slider-handle" id="slider-handle"></div>
                <div id="split-label-left" class="split-label split-label-left"></div>
                <div id="split-label-right" class="split-label split-label-right"></div>
            </div>
            
            <div id="single-view-label" class="split-label split-label-left" style="display: none;"></div>
            
            <div id="no-image-text" class="no-image">No Image Available</div>
        </div>
        
        <div class="active-meta">
            <span id="meta-card" style="display: none; margin-right: 15px;">Card: <strong style="color: var(--accent-gold);">-</strong></span>
            <span id="meta-name">Clip: <strong>-</strong></span>
            <span id="meta-scene-take">SCENE: <strong>-</strong> | SHOT: <strong>-</strong> | TAKE: <strong>-</strong></span>
            <span id="meta-res">Source Res: <strong>-</strong></span>
            <span id="meta-proxy-res" style="color: var(--accent-gold); margin-left: 10px;">Proxy Res: <strong>-</strong></span>
        </div>
    </div>
    
    <style>
      .input-field {
         background: #09090b; color: #a8a8b3; border: 1px solid #3f3f46; 
         padding: 0 6px; border-radius: 4px; appearance: none; -webkit-appearance: none; 
         font-size: 11px; height: 26px; outline: none; width: 100%; box-sizing: border-box;
      }
      .card-pill {
         padding: 2px 10px; border-radius: 14px; font-size: 11px; font-weight: bold; cursor: pointer;
         transition: all 0.15s ease; border: 1px solid #3f3f46; background: #27272a; color: #e4e4e7;
      }
      .card-pill.active {
         background: #E86A25; color: #ffffff; border: 1px solid #E86A25;
      }
    </style>
    <div class="gallery-filters" id="gallery-filters" style="background: #18181b; border-top: 1px solid #27272a; border-bottom: 1px solid #27272a; padding: 6px 16px; display: flex; flex-direction: column; gap: 6px; flex-shrink: 0;">
        <div id="missing-stills-banner" style="display:none; background: rgba(251,168,74,0.12); border: 1px solid #fba84a; border-radius: 6px; padding: 4px 10px; color: #fba84a; font-size: 11px; font-weight: 600;">
            ⚠️ Some clips do not have thumbnails yet — run <strong>Transcode</strong> in LoaderFlow to populate previews.
        </div>
        <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(110px, 1fr)); gap: 6px; align-items: center;">
            <select id="filter-date" class="input-field"><option value="ALL">All Dates...</option></select>
            <select id="filter-episode" class="input-field"><option value="ALL">All Episodes...</option></select>
            <select id="filter-location" class="input-field"><option value="ALL">All Locations...</option></select>
            <input type="text" id="filter-scene" class="input-field" placeholder="Scene (Prefix)...">
            <input type="text" id="filter-shot" class="input-field" placeholder="Shot...">
            <input type="text" id="filter-take" class="input-field" placeholder="Take...">
            <select id="filter-rating" class="input-field">
                <option value="ALL">All Ratings...</option>
                <option value="OK">⭐ OK (Good Take)</option>
                <option value="NG">❌ NG (No Good)</option>
                <option value="ALT">🔄 ALT (Alternative)</option>
            </select>
            <select id="filter-intext" class="input-field">
                <option value="ALL">All INT/EXT...</option>
                <option value="INT">INT</option>
                <option value="EXT">EXT</option>
                <option value="INT/EXT">INT/EXT</option>
            </select>
            <input type="text" id="filter-search" class="input-field" placeholder="🔍 Global Search (Name, Notes...)">
        </div>
        <div style="display: flex; gap: 6px; flex-wrap: wrap; align-items: center; border-top: 1px solid #27272a; padding-top: 4px;">
            <span style="font-size: 11px; color: #a1a1aa; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; margin-right: 4px;" id="card-count-label">CARDS (0):</span>
            <button class="card-pill active" id="btn-all-cards" onclick="setCardFilter('ALL')">ALL CLIPS</button>
            <div id="dynamic-card-pills" style="display: flex; gap: 6px; flex-wrap: wrap;"></div>
        </div>
    </div>
    
    <div class="thumbnail-strip" id="thumb-strip">
    </div>

    <script>
        const clips = {clips_json};
        
        const isCleanMode = new URLSearchParams(window.location.search).get('clean') === '1';
        
        const viewControls = document.getElementById('view-controls');
        const viewBtns = document.querySelectorAll('.view-btn:not(#btn-fullscreen):not(#btn-decklink)');
        const btnFullscreen = document.getElementById('btn-fullscreen');
        const btnDecklink = document.getElementById('btn-decklink');
        let externalWindow = null;

        const API_BASE = (window.location.origin.includes(':8000') || window.location.origin.includes(':5173')) ? window.location.origin.replace(':5173', ':8000') : 'http://127.0.0.1:8000';
        let isStudioEdition = false;
        let isDeckLinkActive = false;

        // Auto-detect Studio Edition to show DeckLink button
        fetch(API_BASE + '/api/system/edition')
            .then(r => r.json())
            .then(data => {
                if (data && data.is_studio) {
                    isStudioEdition = true;
                    if (btnDecklink) btnDecklink.style.display = 'inline-flex';
                }
            })
            .catch(() => {});

        let lastDeckLinkPos = 50;
        let deckLinkDragTimer = null;

        function syncDeckLink(forceSplitPos = null) {
            if (!isDeckLinkActive || !currentClip) return;
            
            if (activeViews.includes('proxy')) {
                const vidPath = currentClip.abs_proxy_path || currentClip.proxy_path || currentClip.ingested_proxy_path;
                if (!vidPath) return;
                const currentTime = videoProxy ? (videoProxy.currentTime || 0) : 0;
                fetch(API_BASE + '/api/decklink/start', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        video_path: vidPath,
                        start_time: currentTime,
                        is_paused: videoProxy ? videoProxy.paused : true,
                        view_mode: 'lut1'
                    })
                }).catch(e => console.warn('[DeckLink] Start proxy error:', e));
            } else if (activeViews.length === 2) {
                // Split Screen Comparison mode
                const orderMap = { 'lut1': 1, 'log': 2, 'lut2': 3 };
                const sortedViews = [...activeViews].sort((a, b) => (orderMap[a] || 99) - (orderMap[b] || 99));
                const leftView = sortedViews[0];
                const rightView = sortedViews[1];
                
                const leftPath = currentClip.abs_stills ? currentClip.abs_stills[leftView] : (currentClip.stills ? currentClip.stills[leftView] : null);
                const rightPath = currentClip.abs_stills ? currentClip.abs_stills[rightView] : (currentClip.stills ? currentClip.stills[rightView] : null);
                
                if (!leftPath || !rightPath) return;

                let splitPos = 50.0;
                if (forceSplitPos !== null) {
                    splitPos = forceSplitPos;
                } else if (sliderHandle && sliderHandle.style.left) {
                    splitPos = parseFloat(sliderHandle.style.left) || 50.0;
                }
                lastDeckLinkPos = splitPos;

                fetch(API_BASE + '/api/decklink/start', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        still_path: null,
                        video_path: null,
                        split_mode: true,
                        split_left_path: leftPath,
                        split_right_path: rightPath,
                        split_pos: splitPos,
                        is_paused: true,
                        start_time: 0.0,
                        view_mode: 'lut1'
                    })
                }).catch(e => console.warn('[DeckLink] Split still error:', e));
            } else {
                let stillPath = null;
                const orderMap = { 'lut1': 1, 'log': 2, 'lut2': 3 };
                const sortedViews = [...activeViews].sort((a, b) => (orderMap[a] || 99) - (orderMap[b] || 99));
                const primaryView = sortedViews[0] || 'lut1';
                
                if (currentClip.abs_stills && currentClip.abs_stills[primaryView]) {
                    stillPath = currentClip.abs_stills[primaryView];
                } else if (currentClip.stills && currentClip.stills[primaryView]) {
                    stillPath = currentClip.stills[primaryView];
                } else if (currentClip.abs_stills) {
                    stillPath = currentClip.abs_stills.lut1 || currentClip.abs_stills.log || currentClip.abs_stills.lut2;
                }
                
                if (!stillPath) return;
                
                fetch(API_BASE + '/api/decklink/start', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        still_path: stillPath,
                        video_path: null,
                        split_mode: false,
                        is_paused: true,
                        start_time: 0.0,
                        view_mode: primaryView === 'log' ? 'log' : 'lut1'
                    })
                }).catch(e => console.warn('[DeckLink] Still output error:', e));
            }
        }

        if (btnDecklink) {
            btnDecklink.onclick = () => {
                isDeckLinkActive = !isDeckLinkActive;
                if (isDeckLinkActive) {
                    btnDecklink.style.background = '#065f46';
                    btnDecklink.style.borderColor = '#10b981';
                    btnDecklink.style.color = '#34d399';
                    btnDecklink.innerHTML = '🎬 DeckLink SDI (Live)';
                    syncDeckLink();
                } else {
                    btnDecklink.style.background = '#202024';
                    btnDecklink.style.borderColor = 'var(--border-color)';
                    btnDecklink.style.color = 'var(--text-main)';
                    btnDecklink.innerHTML = '🎬 DeckLink SDI';
                    fetch(API_BASE + '/api/decklink/stop', { method: 'POST' }).catch(() => {});
                }
            };
        }
        
        if (isCleanMode) {
            document.querySelector('.header').style.display = 'none';
            document.querySelector('.gallery-filters').style.display = 'none';
            document.querySelector('.thumbnail-strip').style.display = 'none';
            document.querySelector('.active-meta').style.display = 'none';
            viewControls.style.display = 'none';
            document.querySelector('.main-stage').style.height = '100vh';
            document.body.style.background = '#000000';
            
            // Hide the view-controls inside img-container just in case
            const style = document.createElement('style');
            style.innerHTML = '.view-controls { display: none !important; }';
            document.head.appendChild(style);

            // Allow closing via ESC or double click
            window.addEventListener('keydown', (e) => {
                if (e.key === 'Escape' && window.appShell && window.appShell.close_gallery_external) {
                    window.appShell.close_gallery_external();
                }
            });
            document.body.addEventListener('dblclick', () => {
                if (window.appShell && window.appShell.close_gallery_external) {
                    window.appShell.close_gallery_external();
                }
            });
        }
        
        function getAbsUrl(relPath) {
            if(!relPath) return '';
            const a = document.createElement('a');
            a.href = relPath;
            return a.href;
        }
        
        function syncExternal() {
            if(!externalWindow || externalWindow.closed) return;
            const doc = externalWindow.document;
            if(!doc.getElementById('ext-log')) return;
            
            if(!currentClip || !currentClip.stills || Object.keys(currentClip.stills).length === 0) {
                doc.getElementById('ext-no-image').style.display = 'block';
                doc.getElementById('ext-log').className = 'image-layer';
                doc.getElementById('ext-lut1').className = 'image-layer';
                doc.getElementById('ext-lut2').className = 'image-layer';
                doc.getElementById('ext-split-container').className = 'split-container';
                return;
            }
            
            doc.getElementById('ext-no-image').style.display = 'none';
            
            doc.getElementById('ext-log').src = getAbsUrl(currentClip.stills.log);
            if(currentClip.stills.lut1) doc.getElementById('ext-lut1').src = getAbsUrl(currentClip.stills.lut1);
            if(currentClip.stills.lut2) doc.getElementById('ext-lut2').src = getAbsUrl(currentClip.stills.lut2);
            
            if (activeViews.length === 2) {
                const orderMap = { 'lut1': 1, 'log': 2, 'lut2': 3 };
                const sortedViews = [...activeViews].sort((a, b) => orderMap[a] - orderMap[b]);
                const leftView = sortedViews[0];
                const rightView = sortedViews[1];
                doc.getElementById('ext-split-fg').src = getAbsUrl(currentClip.stills[leftView]);
                doc.getElementById('ext-split-bg').src = getAbsUrl(currentClip.stills[rightView]);
            }
            
            doc.getElementById('ext-log').className = imgLog.className;
            doc.getElementById('ext-lut1').className = imgLut1.className;
            doc.getElementById('ext-lut2').className = imgLut2.className;
            doc.getElementById('ext-split-container').className = splitContainer.className;
            
            if(activeViews.length === 2) {
                doc.getElementById('ext-split-overlay').style.width = splitOverlay.style.width;
                doc.getElementById('ext-slider-handle').style.left = sliderHandle.style.left;
                
                const w = externalWindow.innerWidth + 'px';
                const h = externalWindow.innerHeight + 'px';
                doc.getElementById('ext-split-fg').style.width = w;
                doc.getElementById('ext-split-fg').style.height = h;
                doc.getElementById('ext-split-bg').style.width = w;
                doc.getElementById('ext-split-bg').style.height = h;
            }
        }
        
        btnFullscreen.onclick = () => {
            const isFull = document.body.classList.toggle('css-fullscreen');
            if (isFull) btnFullscreen.classList.add('active-split');
            else btnFullscreen.classList.remove('active-split');
            
            if (activeViews.length === 2) {
                setTimeout(() => {
                    splitFg.style.width = imgContainer.clientWidth + 'px';
                    syncExternal();
                }, 50);
            }
        };
        
        const imgLog = document.getElementById('img-log');
        const imgLut1 = document.getElementById('img-lut1');
        const imgLut2 = document.getElementById('img-lut2');
        const videoProxy = document.getElementById('video-proxy');

        const btnPlayProxy = document.getElementById('btn-play-proxy');
        const splitContainer = document.getElementById('split-container');
        const splitBg = document.getElementById('split-bg');
        const splitFg = document.getElementById('split-fg');
        const splitOverlay = document.getElementById('split-overlay');
        const sliderHandle = document.getElementById('slider-handle');
        const imgContainer = document.getElementById('img-container');
        
        const noImageText = document.getElementById('no-image-text');
        const metaName = document.getElementById('meta-name');
        const metaSceneTake = document.getElementById('meta-scene-take');
        const metaRes = document.getElementById('meta-res');
        const thumbStrip = document.getElementById('thumb-strip');
        
        let currentClip = null;
        let activeViews = ['lut1'];
        let splitModeActive = false;
        let isDragging = false;
        
        viewBtns.forEach(btn => {
            btn.onclick = () => {
                const view = btn.dataset.view;
                
                if (view === 'split') {
                    splitModeActive = !splitModeActive;
                    if (splitModeActive) {
                        activeViews = ['lut1', 'log'];
                        if (currentClip && currentClip.stills) {
                            if (!currentClip.stills.lut1) activeViews[0] = 'log';
                            if (!currentClip.stills.log) activeViews[1] = 'lut2';
                        }
                    } else {
                        activeViews = ['lut1'];
                        if (currentClip && currentClip.stills && !currentClip.stills.lut1) activeViews = ['log'];
                    }
                } else {
                    if (splitModeActive) {
                        if (!activeViews.includes(view)) {
                            activeViews.push(view);
                            if (activeViews.length > 2) activeViews.shift();
                        }
                    } else {
                        activeViews = [view];
                    }
                }
                updateView();
            };
        });
        
        function updateView() {
            if(!currentClip) return;
            
            imgLog.classList.remove('active');
            imgLut1.classList.remove('active');
            imgLut2.classList.remove('active');
            videoProxy.classList.remove('active');
            videoProxy.pause();
            splitContainer.classList.remove('active');
            
            if(!currentClip.stills || Object.keys(currentClip.stills).length === 0) {
                noImageText.style.display = 'block';
                viewControls.style.display = 'none';
                return;
            }
            
            noImageText.style.display = 'none';
            viewControls.style.display = 'flex';
            
            // Check availability for buttons
            document.querySelector('[data-view="log"]').style.display = currentClip.stills.log ? 'block' : 'none';
            document.querySelector('[data-view="lut1"]').style.display = currentClip.stills.lut1 ? 'block' : 'none';
            document.querySelector('[data-view="lut2"]').style.display = currentClip.stills.lut2 ? 'block' : 'none';
            btnPlayProxy.style.display = currentClip.proxy_rel ? 'block' : 'none';
            
            const numStills = ['log', 'lut1', 'lut2'].filter(v => currentClip.stills[v]).length;
            const splitBtn = document.querySelector('[data-view="split"]');
            if (splitBtn) splitBtn.style.display = (numStills >= 2) ? 'block' : 'none';
            
            activeViews = activeViews.filter(v => currentClip.stills[v] || (v === 'proxy' && currentClip.proxy_rel));
            
            if (splitModeActive && activeViews.length < 2) {
                ['lut1', 'log', 'lut2'].forEach(v => {
                    if (activeViews.length < 2 && currentClip.stills[v] && !activeViews.includes(v)) {
                        activeViews.push(v);
                    }
                });
                if (activeViews.length < 2) splitModeActive = false;
            }
            
            if (!splitModeActive && activeViews.length === 0) {
                if(currentClip.stills.log) activeViews = ['log'];
                else if(currentClip.stills.lut1) activeViews = ['lut1'];
                else if(currentClip.stills.lut2) activeViews = ['lut2'];
            }
            
            viewBtns.forEach(btn => {
                const view = btn.dataset.view;
                btn.classList.remove('active');
                btn.classList.remove('active-split');
                
                if (view === 'split') {
                    if (splitModeActive) btn.classList.add('active-split');
                } else if(activeViews.includes(view)) {
                    if (splitModeActive) btn.classList.add('active-split');
                    else btn.classList.add('active');
                }
            });
            
            const btnLut1 = document.querySelector('[data-view="lut1"]');
            const btnLog = document.querySelector('[data-view="log"]');
            const btnLut2 = document.querySelector('[data-view="lut2"]');
            if (btnLut1) btnLut1.title = currentClip.lut1_name || 'LUT 1';
            if (btnLut2) btnLut2.title = currentClip.lut2_name || 'LUT 2';
            if (btnLog) {
                const brand = (currentClip.camera_brand || currentClip.camera || '').toLowerCase();
                const card = (currentClip.card || '').toLowerCase();
                const clipName = (currentClip.name || '').toLowerCase();
                if (brand.includes('red') || card.includes('r3d') || clipName.endsWith('.r3d'))
                    btnLog.title = 'Log [2]: RWG / Log3G10 \u2014 Pure RAW Log, No Color Compensation';
                else if (brand.includes('arri') || brand.includes('alexa') || card.includes('arri') || clipName.includes('arri') || clipName.includes('alexa'))
                    btnLog.title = 'Log [2]: LogC4 / LogC3 \u2014 Pure RAW Log, No Color Compensation';
                else if (brand.includes('blackmagic') || brand.includes('braw') || card.includes('braw') || clipName.endsWith('.braw'))
                    btnLog.title = 'Log [2]: BMDFilm / BRAW Log \u2014 Pure RAW Log, No Color Compensation';
                else if (brand.includes('sony') || card.includes('sony'))
                    btnLog.title = 'Log [2]: S-Log3 / S-Log \u2014 Pure Camera Log, No Color Compensation';
                else if (brand.includes('canon') || card.includes('canon'))
                    btnLog.title = 'Log [2]: C-Log / C-Log3 \u2014 Pure Camera Log, No Color Compensation';
                else if (brand.includes('panasonic') || card.includes('lumix') || card.includes('panasonic'))
                    btnLog.title = 'Log [2]: V-Log \u2014 Pure Camera Log, No Color Compensation';
                else if (brand.includes('dji') || card.includes('dji') || clipName.startsWith('dji_'))
                    btnLog.title = 'Log [2]: D-Log / D-Log M \u2014 Pure Camera Log, No Color Compensation';
                else if (brand.includes('fuji') || card.includes('fuji'))
                    btnLog.title = 'Log [2]: F-Log / F-Log2 \u2014 Pure Camera Log, No Color Compensation';
                else if (brand.includes('nikon') || card.includes('nikon'))
                    btnLog.title = 'Log [2]: N-Log \u2014 Pure Camera Log, No Color Compensation';
                else
                    btnLog.title = 'Log [2]: Pure RAW Log \u2014 No Color Compensation';
            }
            
            const getName = (viewType) => {
                if (viewType === 'lut1') return currentClip.lut1_name || 'LUT 1';
                if (viewType === 'lut2') return currentClip.lut2_name || 'LUT 2';
                const brand = (currentClip.camera_brand || currentClip.camera || '').toLowerCase();
                const card = (currentClip.card || '').toLowerCase();
                const clipName = (currentClip.name || '').toLowerCase();
                if (brand.includes('red') || card.includes('r3d') || clipName.endsWith('.r3d'))
                    return 'RWG/Log3G10 \u2013 No Color Comp';
                if (brand.includes('arri') || brand.includes('alexa') || card.includes('arri') || clipName.includes('arri') || clipName.includes('alexa'))
                    return 'LogC4/LogC3 \u2013 No Color Comp';
                if (brand.includes('blackmagic') || brand.includes('braw') || card.includes('braw') || clipName.endsWith('.braw'))
                    return 'BMDFilm / Log \u2013 No Color Comp';
                if (brand.includes('sony') || card.includes('sony'))
                    return 'S-Log3 / S-Log \u2013 No Color Comp';
                if (brand.includes('canon') || card.includes('canon'))
                    return 'C-Log / C-Log3 \u2013 No Color Comp';
                if (brand.includes('panasonic') || card.includes('lumix') || card.includes('panasonic'))
                    return 'V-Log \u2013 No Color Comp';
                if (brand.includes('dji') || card.includes('dji') || clipName.startsWith('dji_'))
                    return 'D-Log / D-Log M \u2013 No Color Comp';
                if (brand.includes('fuji') || card.includes('fuji'))
                    return 'F-Log / F-Log2 \u2013 No Color Comp';
                if (brand.includes('nikon') || card.includes('nikon'))
                    return 'N-Log \u2013 No Color Comp';
                return 'LOG \u2013 No Color Comp';
            };
            
            const singleLabel = document.getElementById('single-view-label');
            if(activeViews.length === 1) {
                const view = activeViews[0];
                if(view === 'log') {
                    imgLog.src = currentClip.stills.log;
                    imgLog.classList.add('active');
                } else if(view === 'lut1') {
                    imgLut1.src = currentClip.stills.lut1;
                    imgLut1.classList.add('active');
                } else if(view === 'lut2') {
                    imgLut2.src = currentClip.stills.lut2;
                    imgLut2.classList.add('active');
                } else if(view === 'proxy') {
                    if (videoProxy.src !== getAbsUrl(currentClip.proxy_rel)) {
                        videoProxy.src = currentClip.proxy_rel;
                    }
                    videoProxy.classList.add('active');
                    videoProxy.play().catch(e => console.log('Autoplay prevented', e));
                }
                if (singleLabel && view !== 'proxy') {
                    singleLabel.textContent = getName(view);
                    if (view === 'log') singleLabel.classList.add('is-log');
                    else singleLabel.classList.remove('is-log');
                    singleLabel.style.display = 'block';
                } else if (singleLabel) {
                    singleLabel.style.display = 'none';
                }
            } else if(activeViews.length === 2) {
                if (singleLabel) singleLabel.style.display = 'none';
                splitContainer.classList.add('active');
                const orderMap = { 'lut1': 1, 'log': 2, 'lut2': 3 };
                const sortedViews = [...activeViews].sort((a, b) => orderMap[a] - orderMap[b]);
                const leftView = sortedViews[0];
                const rightView = sortedViews[1];
                splitFg.src = currentClip.stills[leftView];
                splitBg.src = currentClip.stills[rightView];
                splitFg.style.width = imgContainer.clientWidth + 'px';
                
                const lblLeft = document.getElementById('split-label-left');
                const lblRight = document.getElementById('split-label-right');
                if (lblLeft && lblRight) {
                    lblLeft.textContent = getName(leftView);
                    if (leftView === 'log') lblLeft.classList.add('is-log');
                    else lblLeft.classList.remove('is-log');
                    
                    lblRight.textContent = getName(rightView);
                    if (rightView === 'log') lblRight.classList.add('is-log');
                    else lblRight.classList.remove('is-log');
                    
                    lblLeft.style.display = 'block';
                    lblRight.style.display = 'block';
                }
            }
            
            const splitPresets = document.getElementById('split-presets');
            if (splitPresets) {
                splitPresets.style.display = (splitModeActive && activeViews.length === 2) ? 'inline-flex' : 'none';
            }
            
            syncExternal();
            syncDeckLink();
        }
        
        if (videoProxy) {
            videoProxy.addEventListener('play', () => {
                if (!isDeckLinkActive || !currentClip) return;
                const vidPath = currentClip.abs_proxy_path || currentClip.proxy_path || currentClip.ingested_proxy_path;
                if (vidPath) {
                    fetch(API_BASE + '/api/decklink/play', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ video_path: vidPath, time: videoProxy.currentTime })
                    }).catch(() => {});
                }
            });

            videoProxy.addEventListener('pause', () => {
                if (!isDeckLinkActive) return;
                fetch(API_BASE + '/api/decklink/pause', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ time: videoProxy.currentTime })
                }).catch(() => {});
            });

            videoProxy.addEventListener('seeked', () => {
                if (!isDeckLinkActive) return;
                fetch(API_BASE + '/api/decklink/seek', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ time: videoProxy.currentTime })
                }).catch(() => {});
            });
        }

        window.addEventListener('beforeunload', () => {
            if (isDeckLinkActive) {
                navigator.sendBeacon ? navigator.sendBeacon(API_BASE + '/api/decklink/stop') : fetch(API_BASE + '/api/decklink/stop', { method: 'POST', keepalive: true }).catch(() => {});
            }
        });
        
        // Window resize handler to keep split screen aligned
        window.addEventListener('resize', () => {
            if(activeViews.length === 2) {
                splitFg.style.width = imgContainer.clientWidth + 'px';
            }
        });
        

        
        function setActiveClip(index) {
            currentClip = clips[index];
            
            document.querySelectorAll('.thumbnail').forEach((el) => {
                el.classList.remove('active');
            });
            // We can't use index to match elements anymore since they are filtered.
            // But we can re-render to update the active class, or simply find the active thumbnail by checking DOM.
            // Alternatively, just call renderThumbnails() to re-apply the active class cleanly.
            // But for performance, it's easier to just re-render thumbnails.
            renderThumbnails();
            
            const metaCard = document.getElementById('meta-card');
            if(currentClip.card) {
                metaCard.style.display = 'inline';
                const camStr = currentClip.camera ? ` - CAM ${currentClip.camera.replace(/^CAM\\s*/i, '')}` : '';
                metaCard.innerHTML = `Card: <strong style="color: var(--accent-gold);">${currentClip.card}${camStr}</strong>`;
            } else {
                metaCard.style.display = 'none';
            }
            
            let episodeTag = currentClip.episode ? ` <span style="color: #04d361; font-size: 13px;">[Eps ${currentClip.episode}]</span>` : '';
            const clipNameStr = currentClip.display_name || currentClip.renamed_to || currentClip.name;
            metaName.innerHTML = `Clip: <strong>${clipNameStr}</strong>${episodeTag}`;
            metaSceneTake.innerHTML = `SCENE: <strong>${currentClip.scene || '-'}</strong> | SHOT: <strong>${currentClip.shot || '-'}</strong> | TAKE: <strong>${currentClip.take || '-'}</strong>`;
            metaRes.innerHTML = `Source Res: <strong>${currentClip.resolution} (${currentClip.fps} fps)</strong>`;
            
            const metaProxyRes = document.getElementById('meta-proxy-res');
            if (metaProxyRes) {
                if (currentClip.proxy_resolution) {
                    metaProxyRes.style.display = 'inline';
                    metaProxyRes.innerHTML = `Proxy Res: <strong>${currentClip.proxy_resolution}</strong>`;
                } else {
                    metaProxyRes.style.display = 'none';
                }
            }
            
            updateView();
        }
        
        const filterDate = document.getElementById('filter-date');
        const filterLocation = document.getElementById('filter-location');
        const filterScene = document.getElementById('filter-scene');
        const filterShot = document.getElementById('filter-shot');
        const filterTake = document.getElementById('filter-take');
        const filterRating = document.getElementById('filter-rating');
        const filterIntExt = document.getElementById('filter-intext');
        const filterSearch = document.getElementById('filter-search');
        
        const cardCountLabel = document.getElementById('card-count-label');
        const btnAllCards = document.getElementById('btn-all-cards');
        const dynamicCardPills = document.getElementById('dynamic-card-pills');
        
        let activeCardFilter = 'ALL';
        
        function getClipDate(c) {
            return c.shoot_date || 'Unknown Date';
        }

        const allDates = [...new Set(clips.map(getClipDate))].sort();
        allDates.forEach(d => {
            const opt = document.createElement('option');
            opt.value = d;
            opt.innerText = d;
            filterDate.appendChild(opt);
        });
        
        const filterEpisode = document.getElementById('filter-episode');
        const allEpisodes = [...new Set(clips.map(c => c.episode).filter(Boolean))].sort();
        allEpisodes.forEach(ep => {
            const opt = document.createElement('option');
            opt.value = ep;
            opt.innerText = `📺 Episode ${ep}`;
            filterEpisode.appendChild(opt);
        });
        // Hide episode filter if no episode data
        if (allEpisodes.length === 0) {
            filterEpisode.style.display = 'none';
        }
        
        // Missing stills warning
        const missingStillsBanner = document.getElementById('missing-stills-banner');
        const clipsWithoutStills = clips.filter(c => !c.stills || Object.keys(c.stills).length === 0).length;
        if (clips.length > 0 && clipsWithoutStills / clips.length > 0.5) {
            missingStillsBanner.style.display = 'block';
            missingStillsBanner.innerHTML = `⚠️ <strong>${clipsWithoutStills} of ${clips.length} clip(s)</strong> missing thumbnail — run <strong>Transcode</strong> in LoaderFlow to populate previews.`;
        }
        
        const allLocations = [...new Set(clips.map(c => c.location).filter(Boolean))].sort();
        allLocations.forEach(l => {
            const opt = document.createElement('option');
            opt.value = l;
            opt.innerText = l;
            filterLocation.appendChild(opt);
        });
        
        window.setCardFilter = function(cardName) {
            activeCardFilter = cardName;
            renderThumbnails();
        }
        
        function updateCardsPills() {
            const dVal = filterDate.value;
            const epVal = filterEpisode ? filterEpisode.value : 'ALL';
            let filteredClips = clips;
            if (dVal !== 'ALL') filteredClips = filteredClips.filter(c => getClipDate(c) === dVal);
            if (epVal !== 'ALL') filteredClips = filteredClips.filter(c => String(c.episode || '') === String(epVal));
            
            const allCards = [...new Set(filteredClips.map(c => c.card || c.camera_brand || 'Unknown Card'))].sort();
            
            cardCountLabel.innerText = `CARDS (${allCards.length}):`;
            btnAllCards.innerText = `ALL CLIPS (${filteredClips.length})`;
            btnAllCards.className = activeCardFilter === 'ALL' ? 'card-pill active' : 'card-pill';
            
            dynamicCardPills.innerHTML = '';
            
            let cardFound = false;
            
            allCards.forEach(c => {
                if (c === activeCardFilter) cardFound = true;
                const cardClips = filteredClips.filter(clip => (clip.card || clip.camera_brand || 'Unknown Card') === c);
                const count = cardClips.length;
                const camStr = cardClips[0]?.camera ? ` - CAM ${cardClips[0].camera.replace(/^CAM\\s*/i, '')}` : '';
                const btn = document.createElement('button');
                btn.className = activeCardFilter === c ? 'card-pill active' : 'card-pill';
                btn.innerText = `📂 ${c}${camStr} (${count} Clips)`;
                btn.onclick = () => window.setCardFilter(c);
                dynamicCardPills.appendChild(btn);
            });
            
            if (!cardFound && activeCardFilter !== 'ALL') {
                activeCardFilter = 'ALL';
                btnAllCards.className = 'card-pill active';
            }
        }

        function renderThumbnails() {
            thumbStrip.innerHTML = '';
            
            const dVal = filterDate.value;
            const epVal = filterEpisode ? filterEpisode.value : 'ALL';
            const lVal = filterLocation.value;
            const scVal = filterScene.value.toLowerCase().trim();
            const shVal = filterShot.value.toLowerCase().trim();
            const tkVal = filterTake.value.toLowerCase().trim();
            const rVal = filterRating.value;
            const iVal = filterIntExt.value;
            const sVal = filterSearch.value.toLowerCase().trim();
            
            updateCardsPills();
            
            let firstVisibleIndex = -1;
            let currentVisible = false;

            clips.forEach((clip, index) => {
                if (dVal !== 'ALL' && getClipDate(clip) !== dVal) return;
                if (epVal !== 'ALL' && String(clip.episode || '') !== String(epVal)) return;
                
                const cardName = clip.card || clip.camera_brand || 'Unknown Card';
                if (activeCardFilter !== 'ALL' && cardName !== activeCardFilter) return;
                
                if (lVal !== 'ALL' && clip.location !== lVal) return;
                if (rVal !== 'ALL' && clip.rating !== rVal) return;
                if (iVal !== 'ALL' && clip.int_ext !== iVal) return;
                
                if (scVal && (!clip.scene || !String(clip.scene).toLowerCase().startsWith(scVal))) return;
                if (shVal && (!clip.shot || !String(clip.shot).toLowerCase().includes(shVal))) return;
                if (tkVal && (!clip.take || !String(clip.take).toLowerCase().includes(tkVal))) return;
                
                if (sVal) {
                    const matchName = clip.name && clip.name.toLowerCase().includes(sVal);
                    const matchNotes = clip.notes && clip.notes.toLowerCase().includes(sVal);
                    const matchCard = cardName.toLowerCase().includes(sVal);
                    const matchLoc = clip.location && clip.location.toLowerCase().includes(sVal);
                    if (!matchName && !matchNotes && !matchCard && !matchLoc) return;
                }
                
                if (firstVisibleIndex === -1) firstVisibleIndex = index;
                if (currentClip === clip) currentVisible = true;
                
                const thumb = document.createElement('div');
                thumb.className = 'thumbnail';
                if (currentClip === clip) thumb.classList.add('active');
                thumb.onclick = () => setActiveClip(index);
                
                let thumbPath = '';
                if(clip.stills && clip.stills.lut1) thumbPath = clip.stills.lut1;
                else if(clip.stills && clip.stills.log) thumbPath = clip.stills.log;
                else if(clip.stills && clip.stills.lut2) thumbPath = clip.stills.lut2;
                
                if(thumbPath) {
                    const img = document.createElement('img');
                    img.src = thumbPath;
                    thumb.appendChild(img);
                } else {
                    thumb.innerHTML = '<span style="color:#7c7c8a; font-size:10px;">No Image</span>';
                }
                
                const label = document.createElement('div');
                label.className = 'clip-label';
                label.innerText = clip.display_name || clip.renamed_to || clip.name;
                thumb.appendChild(label);
                
                thumbStrip.appendChild(thumb);
            });

            // If current clip is not visible under new filter, select the first visible clip
            if (!currentVisible && firstVisibleIndex !== -1) {
                setActiveClip(firstVisibleIndex);
            }
        }

        window.setEpisodeFilter = function(ep) {
            if (filterEpisode) {
                filterEpisode.value = (ep && ep !== 'ALL') ? ep : 'ALL';
                activeCardFilter = 'ALL';
                renderThumbnails();
            }
        };

        // Listen for postMessage from parent LoaderFlow window
        window.addEventListener('message', function(event) {
            if (event.data && event.data.type === 'SET_GALLERY_EPISODE') {
                window.setEpisodeFilter(event.data.episode);
            }
        });

        // Initialize from URL params if present
        try {
            const urlParams = new URLSearchParams(window.location.search);
            const initialEp = urlParams.get('ep') || window.location.hash.replace('#ep=', '');
            if (initialEp && filterEpisode) {
                filterEpisode.value = initialEp;
            }
        } catch (e) {}
        
        filterDate.addEventListener('change', () => {
            activeCardFilter = 'ALL';
            renderThumbnails();
        });
        if (filterEpisode) filterEpisode.addEventListener('change', () => {
            activeCardFilter = 'ALL';
            renderThumbnails();
        });
        filterLocation.addEventListener('change', renderThumbnails);
        filterScene.addEventListener('input', renderThumbnails);
        filterShot.addEventListener('input', renderThumbnails);
        filterTake.addEventListener('input', renderThumbnails);
        filterRating.addEventListener('change', renderThumbnails);
        filterIntExt.addEventListener('change', renderThumbnails);
        filterSearch.addEventListener('input', renderThumbnails);
        
        renderThumbnails();
        
        // Split Preset Click
        function setSplitPreset(pct) {
            sliderHandle.style.left = `${pct}%`;
            splitOverlay.style.width = `${pct}%`;
            if (activeViews.length === 2 && imgContainer) {
                splitFg.style.width = imgContainer.clientWidth + 'px';
            }
            document.querySelectorAll('.split-preset-btn').forEach(btn => {
                if (parseInt(btn.dataset.pct, 10) === pct) {
                    btn.classList.add('active');
                } else {
                    btn.classList.remove('active');
                }
            });
            syncExternal();
            syncDeckLink(pct);
        }
        window.setSplitPreset = setSplitPreset;

        function handleSplitClickOrDrag(e) {
            const rect = imgContainer.getBoundingClientRect();
            let clientX = e.clientX;
            if (e.touches && e.touches.length > 0) clientX = e.touches[0].clientX;
            else if (e.changedTouches && e.changedTouches.length > 0) clientX = e.changedTouches[0].clientX;
            if (clientX === undefined) return 50;
            
            let x = clientX - rect.left;
            x = Math.max(0, Math.min(x, rect.width));
            const percentage = Math.round((x / rect.width) * 100);
            
            sliderHandle.style.left = `${percentage}%`;
            splitOverlay.style.width = `${percentage}%`;
            if (activeViews.length === 2 && imgContainer) {
                splitFg.style.width = imgContainer.clientWidth + 'px';
            }
            document.querySelectorAll('.split-preset-btn').forEach(btn => {
                if (parseInt(btn.dataset.pct, 10) === percentage) {
                    btn.classList.add('active');
                } else {
                    btn.classList.remove('active');
                }
            });
            syncExternal();
            return percentage;
        }

        // Direct click or tap anywhere on image container to jump split divider point
        imgContainer.addEventListener('click', (e) => {
            if (activeViews.length === 2 && splitModeActive) {
                if (e.target.closest('.view-controls') || e.target.closest('.view-btn') || e.target.closest('#split-presets') || e.target.closest('.split-preset-btn')) return;
                const pct = handleSplitClickOrDrag(e);
                syncDeckLink(pct);
            }
        });

        // Split Slider Drag Logic — 60fps on screen, syncs DeckLink on release
        function onDrag(e) {
            if (!isDragging) return;
            handleSplitClickOrDrag(e);
        }
        
        sliderHandle.addEventListener('mousedown', (e) => {
            isDragging = true;
            e.stopPropagation();
        });
        sliderHandle.addEventListener('touchstart', (e) => {
            isDragging = true;
            e.stopPropagation();
        }, {passive: true});

        window.addEventListener('mouseup', (e) => {
            if (isDragging) {
                isDragging = false;
                const pct = handleSplitClickOrDrag(e);
                syncDeckLink(pct);
            }
        });
        window.addEventListener('touchend', (e) => {
            if (isDragging) {
                isDragging = false;
                const pct = handleSplitClickOrDrag(e);
                syncDeckLink(pct);
            }
        });
        window.addEventListener('mousemove', onDrag);
        window.addEventListener('touchmove', onDrag, {passive: true});
        
        // Keyboard-First Navigation (Arrows, 1, 2, 3, S, F, Space)
        window.addEventListener('keydown', (e) => {
            if (['INPUT', 'SELECT', 'TEXTAREA'].includes(document.activeElement?.tagName)) return;
            
            const visibleThumbs = Array.from(document.querySelectorAll('.thumbnail'));
            const activeIdx = visibleThumbs.findIndex(el => el.classList.contains('active'));
            
            if (e.key === 'ArrowLeft' || e.key === 'a' || e.key === 'A' || e.key === 'j' || e.key === 'J') {
                e.preventDefault();
                if (activeIdx > 0) visibleThumbs[activeIdx - 1].click();
                else if (activeIdx === 0 && visibleThumbs.length > 1) visibleThumbs[visibleThumbs.length - 1].click();
            } else if (e.key === 'ArrowRight' || e.key === 'd' || e.key === 'D' || e.key === 'l' || e.key === 'L') {
                e.preventDefault();
                if (activeIdx !== -1 && activeIdx < visibleThumbs.length - 1) visibleThumbs[activeIdx + 1].click();
                else if (activeIdx === visibleThumbs.length - 1 && visibleThumbs.length > 1) visibleThumbs[0].click();
            } else if (e.key === '1') {
                e.preventDefault();
                const btn = document.querySelector('[data-view="lut1"]');
                if (btn && btn.style.display !== 'none') btn.click();
            } else if (e.key === '2') {
                e.preventDefault();
                const btn = document.querySelector('[data-view="log"]');
                if (btn && btn.style.display !== 'none') btn.click();
            } else if (e.key === '3') {
                e.preventDefault();
                const btn = document.querySelector('[data-view="lut2"]');
                if (btn && btn.style.display !== 'none') btn.click();
            } else if (e.key === 's' || e.key === 'S' || e.key === 'c' || e.key === 'C') {
                e.preventDefault();
                const splitBtn = document.querySelector('[data-view="split"]');
                if (splitBtn && splitBtn.style.display !== 'none') splitBtn.click();
            } else if (e.key === 'f' || e.key === 'F') {
                e.preventDefault();
                if (btnFullscreen) btnFullscreen.click();
            } else if (e.key === ' ' || e.code === 'Space') {
                e.preventDefault();
                if (btnPlayProxy && btnPlayProxy.style.display !== 'none') btnPlayProxy.click();
            }
        });
        
        if(clips.length > 0) setActiveClip(0);
    </script>
</body>
</html>
'''
    import datetime
    import os
    import json
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    html = html.replace("{total_clips}", str(len(clips_data)))
    html = html.replace("{gen_date}", now_str)
    html = html.replace("{clips_json}", clips_json)
    html = html.replace("{project_details_html}", project_details_html)
    
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Exported HTML Gallery Report to: {output_path}")
