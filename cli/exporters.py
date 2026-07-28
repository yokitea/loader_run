import os
import json
import xml.etree.ElementTree as ET
from xml.dom import minidom
from cli.ingest import get_tc_fps, tc_to_frames, frames_to_tc

def export_json(clips_data, output_path, project_metadata=None, preserve_backend_paths=True):
    """Saves the clips metadata list to a JSON file."""
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    existing_clips = []
    data = {}
    
    if os.path.exists(output_path):
        try:
            with open(output_path, "r") as f:
                old_data = json.load(f)
                existing_clips = old_data.get("clips", [])
                data = old_data
        except Exception:
            pass
            
    # Use ID as primary key. Fallback to card + name for old legacy projects without IDs.
    existing_names = {c.get("id") or f"{c.get('card', 'Unknown')}_{c['name']}": i for i, c in enumerate(existing_clips)}
    
    for new_clip in clips_data:
        clip_key = new_clip.get("id") or f"{new_clip.get('card', 'Unknown')}_{new_clip['name']}"
        if clip_key in existing_names:
            idx = existing_names[clip_key]
            old_clip = existing_clips[idx]
            
            # Preserve user tags and proxy paths
            preserved_keys = ["card", "scene", "shot", "take", "rating", "notes"]
            if preserve_backend_paths:
                preserved_keys += ["proxy_path", "still_path", "still_paths", "ingested_path"]
            
            if new_clip.get("moved_to"):
                preserved_keys = ["card", "scene", "shot", "take", "rating", "notes"]
                
            preserved_data = {k: old_clip[k] for k in preserved_keys if k in old_clip and old_clip[k]}
            
            old_clip.update(new_clip)
            
            # Restore preserved data
            for k, v in preserved_data.items():
                if v: # Only restore if it was truthy
                    old_clip[k] = v
        else:
            existing_clips.append(new_clip)
            
    data["clips"] = existing_clips
    
    if project_metadata is not None:
        data["project_metadata"] = project_metadata
        
    with open(output_path, "w") as f:
        json.dump(data, f, indent=4)
    print(f"Exported JSON metadata to: {output_path}")

def export_edl(clips_data, output_path):
    """Generates a CMX 3600 EDL (Edit Decision List) for OK/good takes."""
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    
    # Filter only OK takes
    ok_clips = [c for c in clips_data if c.get("rating") == "OK"]
    if not ok_clips:
        # Fallback to all clips if no OK rating
        ok_clips = clips_data
        
    lines = [
        "TITLE: LOADERFLOW_ROUGH_CUT",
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
        lines.append(f"* FROM CLIP: {clip['name']}")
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

def export_fcpxml(clips_data, output_path, ok_only=False, audio_clips_data=None):
    """Generates an FCPXML v1.9 for Final Cut Pro and DaVinci Resolve."""
    import math
    import urllib.parse
    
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
        fps_base = get_tc_fps(target_clips[0].get("fps", 24.0))
        
    frame_dur_val = "1001/24000s" if abs(fps_base - 23.976) < 0.1 else f"1/{int(math.ceil(fps_base))}s"
    
    format_res = ET.SubElement(resources, "format", id="r1", name=f"FFVideoFormat1080p{int(fps_base)}", frameDuration=frame_dur_val, width="1920", height="1080")
    
    for idx, clip in enumerate(target_clips):
        asset_id = f"r{idx+2}"
        
        file_path = clip.get("transcoded_path")
        if not file_path and clip.get("folder_location"):
             file_path = os.path.join(clip["folder_location"], clip["name"])
             
        file_url = ""
        if file_path:
            # Ensure proper URL encoding for file path
            file_url = "file://localhost" + urllib.parse.quote(file_path)
            
        dur_sec = clip.get("duration_seconds", 0.0)
        # Using 30000/1001 base for safety across framerates
        asset_node = ET.SubElement(resources, "asset", id=asset_id, name=clip["name"], src=file_url, hasVideo="1", hasAudio="1")

    if audio_clips_data:
        for idx, a_clip in enumerate(audio_clips_data):
            asset_id = f"aud_r{idx+1}"
            a_file_path = a_clip.get("original_path") or a_clip.get("ingested_path")
            a_url = "file://localhost" + urllib.parse.quote(a_file_path) if a_file_path else ""
            ET.SubElement(resources, "asset", id=asset_id, name=a_clip["name"], src=a_url, hasAudio="1")

    library = ET.SubElement(root, "library")
    event = ET.SubElement(library, "event", name="LoaderFlow Ingest")
    project = ET.SubElement(event, "project", name="Rough Cut (OK Takes)" if ok_only else "Rough Cut (All Clips)")
    sequence = ET.SubElement(project, "sequence", format="r1", tcStart="0s", tcFormat="NDF")
    spine = ET.SubElement(sequence, "spine")
    
    for idx, clip in enumerate(target_clips):
        asset_id = f"r{idx+2}"
        dur_sec = clip.get("duration_seconds", 0.0)
        
        # Calculate offset in the spine (accumulative)
        # FCPXML spine places them back to back automatically, we just need duration
        dur_str = f"{int(dur_sec * 30000)}/30000s"
        
        overlaps = get_overlapping_audio(clip, audio_clips_data, fps_base)
        
        if overlaps:
            sync_clip = ET.SubElement(spine, "sync-clip", name=f"{clip['name']} Sync")
            v_start_frames = tc_to_frames(clip.get("start_tc", "00:00:00:00"), fps_base)
            v_start_str = f"{int(v_start_frames * 30000 / fps_base)}/30000s"
            ET.SubElement(sync_clip, "asset-clip", ref=asset_id, name=clip["name"], start=v_start_str, duration=dur_str, offset="0s")
            
            for i, ov in enumerate(overlaps):
                a_asset_id = f"aud_r{audio_clips_data.index(ov['clip'])+1}"
                a_start_sec = ov["start_frames"] / fps_base
                a_start_str = f"{int(a_start_sec * 30000)}/30000s"
                
                a_dur_sec = ov["dur_frames"] / fps_base
                a_dur_str = f"{int(a_dur_sec * 30000)}/30000s"
                
                off_sec = ov["offset_frames"] / fps_base
                off_str = f"{int(off_sec * 30000)}/30000s"
                
                ET.SubElement(sync_clip, "asset-clip", ref=a_asset_id, name=ov['clip']["name"], lane=str(-1 - i), start=a_start_str, duration=a_dur_str, offset=off_str)
        else:
            ET.SubElement(spine, "asset-clip", ref=asset_id, name=clip["name"], duration=dur_str)

    xmlstr = minidom.parseString(ET.tostring(root)).toprettyxml(indent="  ")
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(xmlstr)
    print(f"Exported FCPXML to: {output_path}")


def export_html_report(clips_data, output_path, project_metadata=None):
    """Generates a premium HTML Shoot List Report with still thumbnails and metadata."""
    if project_metadata is None: project_metadata = {}
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    
    html = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>LoaderFlow - Shoot List Report</title>
    <style>
        body {
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            background-color: #121214;
            color: #e1e1e6;
            margin: 0;
            padding: 24px;
        }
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
            <div class="meta-summary">Shoot List Report</div>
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
        if project_metadata.get("project_title"): project_details_html += f'<div>TITLE:<strong>{project_metadata["project_title"]}</strong></div>'
        if project_metadata.get("director"): project_details_html += f'<div>DIR:<strong>{project_metadata["director"]}</strong></div>'
        if project_metadata.get("dop"): project_details_html += f'<div>DOP:<strong>{project_metadata["dop"]}</strong></div>'
        if project_metadata.get("loader"): project_details_html += f'<div>LOADER:<strong>{project_metadata["loader"]}</strong></div>'
        if project_metadata.get("shoot_date"): project_details_html += f'<div>DATE:<strong>{project_metadata["shoot_date"]}</strong></div>'
        if project_metadata.get("location"): project_details_html += f'<div>LOC:<strong>{project_metadata["location"]}</strong></div>'
        project_details_html += '</div>'
        
    html = html.replace("{total_clips}", str(len(clips_data))).replace("{gen_date}", now_str).replace("{project_details_html}", project_details_html)
    
    # Group clips by card
    grouped_clips = {}
    for clip in clips_data:
        card = clip.get("card") or "Unknown_Card"
        if card not in grouped_clips:
            grouped_clips[card] = []
        grouped_clips[card].append(clip)
        
    for card, card_clips in grouped_clips.items():
        html += f"<div style='margin-top: 40px; margin-bottom: 16px; padding-bottom: 8px; border-bottom: 2px solid #29292e;'><h2 style='margin: 0; color: #04d361; font-size: 24px;'>Card: {card}</h2></div>\n"
        
        for clip in card_clips:
            still_rel_path = ""
            if clip.get("still_path"):
                # Make path relative to report file for portability
                still_rel_path = os.path.relpath(clip['still_path'], os.path.dirname(output_path)).replace("\\", "/")
                
            badge_class = clip.get("rating", "").lower() or "none"
            card_class = clip.get("rating", "") or "NONE"
            
            still_html = f"<img src='{still_rel_path}' alt='Still'>" if still_rel_path and os.path.exists(clip["still_path"]) else "<span class='no-image'>No Still Grab</span>"
            
            notes_html = f"<div class='meta-notes'><span>Notes</span>{clip['notes']}</div>" if clip.get("notes") else ""
            
            ot_tag_html = "<span style='color: #ff4d4d; font-size: 12px; margin-left: 8px;'>[OVER TIME]</span>" if clip.get("is_ot") else ""
            
            html += f"""
            <div class="clip-card {card_class}">
                <div class="thumbnail-container">
                    {still_html}
                </div>
                <div class="clip-info">
                    <div class="clip-info-header">
                        <div class="clip-name">{clip['name']}{ot_tag_html}</div>
                        <span class="rating-badge {badge_class}">{clip.get('rating') or 'UNRATED'}</span>
                    </div>
                    <div class="meta-field">
                        <span>Scene / Take</span>
                        SCENE: <strong>{clip.get('scene') or '-'}</strong> | TAKE: <strong>{clip.get('take') or '-'}</strong>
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

def export_pdf_report(clips_data, output_path, project_metadata=None):
    """Generates a PDF DIT Report using fpdf2."""
    try:
        from fpdf import FPDF
    except ImportError:
        print("fpdf2 not installed, skipping PDF generation.")
        return

    if project_metadata is None: project_metadata = {}
    d = os.path.dirname(output_path)
    if d: os.makedirs(d, exist_ok=True)
    
    class DITReport(FPDF):
        def header(self):
            self.set_font("helvetica", "B", 18)
            self.cell(0, 10, "LoaderFlow DIT Report", align="L", ln=True)
            self.line(10, 20, 200, 20)
            self.ln(5)
            
        def footer(self):
            self.set_y(-15)
            self.set_font("helvetica", "I", 8)
            self.cell(0, 10, f"Page {self.page_no()}", align="C")

    pdf = DITReport()
    pdf.set_auto_page_break(auto=True, margin=15)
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
        pdf.cell(20, 6, "Location:", ln=False)
        pdf.set_font("helvetica", "", 10)
        pdf.cell(70, 6, str(project_metadata.get('location', '-')), ln=False)
        
        pdf.set_font("helvetica", "B", 10)
        pdf.cell(20, 6, "Loader:", ln=False)
        pdf.set_font("helvetica", "", 10)
        pdf.cell(70, 6, str(project_metadata.get('loader', '-')), ln=True)
        
        pdf.set_font("helvetica", "B", 10)
        pdf.cell(20, 6, "DIT Vault:", ln=False)
        pdf.set_font("helvetica", "B", 10)
        vaccine = project_metadata.get('vaccine_status', 'Unsecured')
        if vaccine == "Secured":
            pdf.set_text_color(4, 211, 97) # Green
            pdf.cell(70, 6, "Secured", ln=True)
        else:
            pdf.set_text_color(211, 47, 47) # Red
            pdf.cell(70, 6, "Unsecured", ln=True)
        pdf.set_text_color(0, 0, 0)
        
        pdf.ln(5)
    
    from datetime import datetime, timedelta
    
    grouped_clips = {}
    for clip in clips_data:
        card = clip.get("card") or "Unknown_Card"
        raw_path = clip.get("path")
        
        # Calculate Shooting Date with OT Logic (Manual)
        shooting_date = project_metadata.get('shoot_date', 'Unknown Date')
        is_ot = clip.get("is_ot", False)
        clip_time_str = ""
        
        if raw_path and os.path.exists(raw_path):
            mtime = os.path.getmtime(raw_path)
            dt = datetime.fromtimestamp(mtime)
            clip_time_str = dt.strftime("%H:%M")
            
            if is_ot:
                shoot_dt = dt - timedelta(days=1)
                shooting_date = shoot_dt.strftime("%d %B %Y")
            else:
                shooting_date = dt.strftime("%d %B %Y")
                
        clip["_shooting_date"] = shooting_date
        clip["_is_ot"] = is_ot
        clip["_time_str"] = clip_time_str
        
        group_key = f"{card}____{shooting_date}"
        
        if group_key not in grouped_clips:
            grouped_clips[group_key] = {"card": card, "date": shooting_date, "clips": []}
        grouped_clips[group_key]["clips"].append(clip)
        
    for g_key, group_data in grouped_clips.items():
        card = group_data["card"]
        s_date = group_data["date"]
        card_clips = group_data["clips"]
        
        pdf.set_font("helvetica", "B", 14)
        pdf.set_text_color(4, 211, 97)
        pdf.cell(0, 10, f"Card: {card}   |   Shooting Date: {s_date}", ln=True, border='B')
        pdf.set_text_color(0, 0, 0)
        pdf.ln(5)
        
        for clip in card_clips:
            if pdf.get_y() > 240:
                pdf.add_page()
                
            start_y = pdf.get_y()
            
            # Thumbnail
            still_abs_path = ""
            if clip.get("still_path") and os.path.exists(clip["still_path"]):
                still_abs_path = os.path.abspath(clip["still_path"])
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
            
            ot_tag = " [Over Time]" if clip.get("_is_ot") else ""
            time_str = f" ({clip.get('_time_str')})" if clip.get("_time_str") else ""
            clip_title = f"{clip['name']}{time_str}{ot_tag} (Rating: {clip.get('rating') or 'UNRATED'})"
            
            if clip.get("_is_ot"):
                pdf.set_text_color(211, 47, 47) # Red for OT
            pdf.cell(0, 6, clip_title, ln=True)
            pdf.set_text_color(0, 0, 0)
            
            pdf.set_x(75)
            pdf.set_font("helvetica", "B", 9)
            pdf.cell(15, 5, "Scene:")
            pdf.set_font("helvetica", "", 9)
            pdf.cell(45, 5, str(clip.get('scene', '-')))
            pdf.set_font("helvetica", "B", 9)
            pdf.cell(15, 5, "Take:")
            pdf.set_font("helvetica", "", 9)
            pdf.cell(45, 5, str(clip.get('take', '-')), ln=True)
            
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

def export_ale(clips_data, output_path, project_metadata=None):
    """Generates an Avid Log Exchange (ALE) file for metadata handoff."""
    if project_metadata is None: project_metadata = {}
    d = os.path.dirname(output_path)
    if d: os.makedirs(d, exist_ok=True)
    
    fps = "24"
    if clips_data:
        fps = str(int(round(clips_data[0].get("fps", 24))))

    lines = []
    lines.append("Heading")
    lines.append("FIELD_DELIM\tTABS")
    lines.append(f"PROJECT\t{project_metadata.get('project_title', 'LoaderFlow')}")
    lines.append("VIDEO_FORMAT\t1080")
    lines.append("AUDIO_FORMAT\t48kHz")
    lines.append(f"FPS\t{fps}")
    lines.append("")
    lines.append("Column")
    
    columns = ["Name", "Tracks", "Start", "End", "FPS", "Resolution", "Scene", "Take", "Rating", "LUT", "Notes"]
    lines.append("\t".join(columns))
    lines.append("")
    lines.append("Data")
    
    for clip in clips_data:
        name = os.path.splitext(clip['name'])[0]
        tracks = "V"
        start = clip.get('start_tc', '00:00:00:00')
        end = clip.get('end_tc', '00:00:00:00')
        cfps = str(round(clip.get('fps', 24), 3))
        res = clip.get('resolution', '')
        scene = str(clip.get('scene', ''))
        take = str(clip.get('take', ''))
        rating = str(clip.get('rating', ''))
        lut = "LoaderFlow_LUT" if clip.get('rating') == 'OK' else ""  # Example mapping
        notes = str(clip.get('notes', '')).replace('\n', ' ').replace('\t', ' ')
        
        row = [name, tracks, start, end, cfps, res, scene, take, rating, lut, notes]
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
            import os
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
        if project_metadata.get("loader"): project_details_html += f'<div>LOADER:<strong>{project_metadata["loader"]}</strong></div>'
        if project_metadata.get("shoot_date"): project_details_html += f'<div>DATE:<strong>{project_metadata["shoot_date"]}</strong></div>'
        if project_metadata.get("location"): project_details_html += f'<div>LOC:<strong>{project_metadata["location"]}</strong></div>'
        project_details_html += '</div>'

    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    import time
    cache_buster = int(time.time())
    
    import copy
    report_clips = copy.deepcopy(clips_data)
    for c in report_clips:
        c['stills'] = {}
        if c.get("still_paths"):
            for k, v in c['still_paths'].items():
                if v:
                    rel_p = os.path.relpath(v, os.path.dirname(output_path)).replace("\\", "/")
                    c['stills'][k] = f"{rel_p}?t={cache_buster}"
        elif c.get("still_path"):
             rel_p = os.path.relpath(c['still_path'], os.path.dirname(output_path)).replace("\\", "/")
             c['stills']['lut1'] = f"{rel_p}?t={cache_buster}"
             
        if c.get("proxy_path") and os.path.exists(c["proxy_path"]):
             c['proxy_rel'] = os.path.relpath(c['proxy_path'], os.path.dirname(output_path)).replace("\\", "/")
                    
    clips_json = json.dumps(report_clips)
    
    html = '''<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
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
        body {
            background-color: var(--bg-dark);
            color: var(--text-main);
            font-family: 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
            margin: 0;
            display: flex;
            flex-direction: column;
            height: 100vh;
        }
        
        .header {
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            padding: 20px 40px;
            background-color: var(--panel-bg);
            border-bottom: 1px solid var(--border-color);
        }
        .header-title-container h1 {
            margin: 0;
            font-size: 24px;
            color: var(--text-main);
            font-weight: 600;
        }
        .header-title-container h1 span { color: var(--accent-gold); }
        
        .project-details {
            display: flex;
            flex-wrap: wrap;
            gap: 12px 24px;
            margin-top: 12px;
            font-size: 13px;
            color: var(--text-muted);
            text-transform: uppercase;
            letter-spacing: 0.05em;
        }
        .project-details strong { color: var(--text-main); margin-left: 6px; }
        
        .meta-tags {
            display: flex;
            flex-direction: column;
            align-items: flex-end;
            gap: 8px;
            color: var(--text-muted);
            font-size: 13px;
            text-transform: uppercase;
            letter-spacing: 0.05em;
        }
        .meta-tags span strong { color: var(--text-main); }
        
        .main-stage {
            flex-grow: 1;
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            padding: 20px;
            overflow: hidden;
        }
        
        .view-controls {
            margin-bottom: 15px;
            display: flex;
            gap: 10px;
            background: var(--panel-bg);
            padding: 6px;
            border-radius: 8px;
            border: 1px solid var(--border-color);
        }
        
        .view-btn {
            background: transparent;
            border: none;
            color: var(--text-muted);
            padding: 6px 16px;
            border-radius: 4px;
            cursor: pointer;
            font-weight: 600;
            font-size: 13px;
            transition: all 0.2s;
        }
        .view-btn:hover { color: var(--text-main); }
        .view-btn.active {
            background: #323238;
            color: var(--text-main);
        }
        .view-btn.active-split {
            background: var(--accent-gold);
            color: var(--bg-dark);
        }
        
        .image-container {
            width: 100%;
            max-width: 1400px;
            height: 65vh;
            display: flex;
            justify-content: center;
            align-items: center;
            background: #000;
            border-radius: 12px;
            border: 1px solid var(--border-color);
            overflow: hidden;
            box-shadow: 0 25px 50px -12px rgba(0, 0, 0, 0.5);
            position: relative;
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
            background: #000;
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
            width: 30px;
            height: 30px;
            background: var(--accent-gold);
            color: var(--bg-dark);
            border-radius: 50%;
            display: flex;
            justify-content: center;
            align-items: center;
            font-size: 18px;
            font-weight: bold;
            box-shadow: 0 2px 6px rgba(0,0,0,0.3);
        }
        
        .no-image {
            color: var(--text-muted);
            font-size: 18px;
            display: none;
        }
        
        .active-meta {
            margin-top: 15px;
            display: flex;
            gap: 20px;
            color: var(--text-muted);
            font-size: 14px;
            background: var(--panel-bg);
            padding: 10px 20px;
            border-radius: 20px;
            border: 1px solid var(--border-color);
        }
        .active-meta strong { color: var(--accent-gold); }
        
        .thumbnail-strip {
            height: 120px;
            background-color: var(--panel-bg);
            border-top: 1px solid var(--border-color);
            display: flex;
            gap: 10px;
            padding: 10px 20px;
            overflow-x: auto;
            align-items: center;
        }
        
        .thumbnail {
            flex: 0 0 auto;
            width: 177px;
            height: 100px;
            border-radius: 8px;
            overflow: hidden;
            border: 2px solid transparent;
            cursor: pointer;
            opacity: 0.6;
            transition: all 0.2s;
            background: #000;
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
            transform: scale(1.05);
        }
        
        .thumbnail .clip-label {
            position: absolute;
            bottom: 0;
            left: 0;
            right: 0;
            background: rgba(0,0,0,0.7);
            color: white;
            font-size: 10px;
            padding: 4px;
            text-align: center;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }
        
        ::-webkit-scrollbar { width: 8px; height: 8px; }
        ::-webkit-scrollbar-track { background: var(--bg-dark); }
        ::-webkit-scrollbar-thumb { background: #3f3f46; border-radius: 4px; }
        ::-webkit-scrollbar-thumb:hover { background: #52525b; }
        
        /* CSS Fullscreen mode to avoid macOS native fullscreen blacking out other monitors */
        body.css-fullscreen .header,
        body.css-fullscreen .thumbnail-strip,
        body.css-fullscreen .active-meta {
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
            background: #000;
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
        <div class="view-controls" id="view-controls" style="display: none;">
            <button class="view-btn active" data-view="lut1">LUT 1</button>
            <button class="view-btn" data-view="log">Log</button>
            <button class="view-btn" data-view="lut2">LUT 2</button>
            <button class="view-btn" data-view="split">Compare (Split)</button>
            <button class="view-btn" data-view="play" style="color: var(--accent-gold);">▶ Play Proxy</button>
            <button class="view-btn" id="btn-external" style="background: #202024; border: 1px solid var(--border-color); color: var(--text-main); font-weight: bold; margin-left: 10px;" title="Open on External Monitor">🖥️ External View</button>
            <button class="view-btn" id="btn-fullscreen" style="background: var(--accent-gold); color: var(--bg-dark); font-weight: bold; margin-left: 10px;">⛶ Fullscreen</button>
        </div>
        
        <div class="image-container" id="img-container">
            <video id="video-proxy" class="video-layer" controls></video>
            <img id="img-log" class="image-layer" src="" alt="Log">
            <img id="img-lut1" class="image-layer active" src="" alt="LUT 1">
            <img id="img-lut2" class="image-layer" src="" alt="LUT 2">
            
            <div class="split-container" id="split-container">
                <!-- Background Image (LUT 2 or Log) -->
                <img class="split-image" id="split-bg" src="">
                <!-- Foreground Image (LUT 1) -->
                <div class="split-overlay" id="split-overlay">
                    <img id="split-fg" src="">
                </div>
                <div class="slider-handle" id="slider-handle"></div>
            </div>
            
            <div id="no-image-text" class="no-image">No Image Available</div>
        </div>
        
        <div class="active-meta">
            <span id="meta-name">Clip: <strong>-</strong></span>
            <span id="meta-scene-take">Scene/Take: <strong>- / -</strong></span>
            <span id="meta-res">Source Res: <strong>-</strong></span>
            <span id="meta-proxy-res" style="color: var(--accent-gold); margin-left: 10px;">Proxy Res: <strong>-</strong></span>
        </div>
    </div>
    
    <div class="thumbnail-strip" id="thumb-strip">
    </div>

    <script>
        const clips = {clips_json};
        
        const viewControls = document.getElementById('view-controls');
        const viewBtns = document.querySelectorAll('.view-btn:not(#btn-fullscreen):not(#btn-external)');
        const btnFullscreen = document.getElementById('btn-fullscreen');
        const btnExternal = document.getElementById('btn-external');
        let externalWindow = null;
        
        btnExternal.onclick = async () => {
            if(externalWindow && !externalWindow.closed) {
                externalWindow.focus();
                return;
            }
            
            // Open synchronously to bypass popup blockers
            const features = `width=1920,height=1080,menubar=no,toolbar=no,location=no,status=no`;
            externalWindow = window.open('', 'LoaderFlowExternalView', features);
            
            if(!externalWindow) {
                alert("Please allow popups to use External View.");
                return;
            }
            
            // Now that the window is opened, we can safely await
            if ('getScreenDetails' in window) {
                try {
                    const screenDetails = await window.getScreenDetails();
                    const currentScreen = screenDetails.currentScreen;
                    const externalScreen = screenDetails.screens.find(s => s !== currentScreen) || screenDetails.screens[0];
                    
                    if (externalScreen) {
                        externalWindow.moveTo(externalScreen.availLeft, externalScreen.availTop);
                        externalWindow.resizeTo(externalScreen.width, externalScreen.height);
                    }
                } catch (e) {
                    console.log("Window Management API permission denied:", e);
                }
            }
            
            const extDoc = externalWindow.document;
            extDoc.write(`
                <!DOCTYPE html>
                <html>
                <head>
                    <title>External View</title>
                    <style>
                        body { margin: 0; background: #000; overflow: hidden; display: flex; align-items: center; justify-content: center; height: 100vh; }
                        .image-layer { width: 100%; height: 100%; object-fit: contain; position: absolute; top:0; left:0; display: none; }
                        .image-layer.active { display: block; }
                        .split-container { width: 100%; height: 100%; position: absolute; top:0; left:0; display: none; }
                        .split-container.active { display: block; }
                        .split-image { width: 100%; height: 100%; object-fit: contain; position: absolute; top:0; left:0; }
                        .split-overlay { position: absolute; top:0; left:0; width: 50%; height: 100%; overflow: hidden; }
                        .split-overlay img { width: 100vw; height: 100vh; object-fit: contain; position: absolute; top:0; left:0; }
                        .slider-handle { position: absolute; top: 0; bottom: 0; width: 4px; background: #fba84a; left: 50%; transform: translateX(-50%); z-index: 10; }
                        .no-image { color: #a8a8b3; font-size: 24px; font-family: sans-serif; display: none; z-index: 20;}
                    </style>
                </head>
                <body>
                    <img id="ext-log" class="image-layer" src="">
                    <img id="ext-lut1" class="image-layer active" src="">
                    <img id="ext-lut2" class="image-layer" src="">
                    <div class="split-container" id="ext-split-container">
                        <img class="split-image" id="ext-split-bg" src="">
                        <div class="split-overlay" id="ext-split-overlay">
                            <img id="ext-split-fg" src="">
                        </div>
                        <div class="slider-handle" id="ext-slider-handle"></div>
                    </div>
                    <div id="ext-no-image" class="no-image">No Image Available</div>
                    <script>
                        window.addEventListener('resize', () => {
                            if(document.getElementById('ext-split-container').classList.contains('active')) {
                                const w = window.innerWidth + 'px';
                                const h = window.innerHeight + 'px';
                                document.getElementById('ext-split-fg').style.width = w;
                                document.getElementById('ext-split-fg').style.height = h;
                                document.getElementById('ext-split-bg').style.width = w;
                                document.getElementById('ext-split-bg').style.height = h;
                            }
                        });
                        // Remove double click native fullscreen to avoid mac black screen issue
                    <\/script>
                </body>
                </html>
            `);
            extDoc.close();
            
            setTimeout(syncExternal, 100);
        };
        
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
            
            if(currentClip.stills.log) doc.getElementById('ext-log').src = getAbsUrl(currentClip.stills.log);
            if(currentClip.stills.lut1) doc.getElementById('ext-lut1').src = getAbsUrl(currentClip.stills.lut1);
            if(currentClip.stills.lut2) doc.getElementById('ext-lut2').src = getAbsUrl(currentClip.stills.lut2);
            
            if (currentView === 'split') {
                if(currentClip.stills.lut1 && currentClip.stills.lut2) {
                    doc.getElementById('ext-split-fg').src = getAbsUrl(currentClip.stills.lut1);
                    doc.getElementById('ext-split-bg').src = getAbsUrl(currentClip.stills.lut2);
                } else if(currentClip.stills.lut1 && currentClip.stills.log) {
                    doc.getElementById('ext-split-fg').src = getAbsUrl(currentClip.stills.lut1);
                    doc.getElementById('ext-split-bg').src = getAbsUrl(currentClip.stills.log);
                } else {
                    doc.getElementById('ext-split-fg').src = getAbsUrl(currentClip.stills.lut1 || currentClip.stills.log);
                    doc.getElementById('ext-split-bg').src = getAbsUrl(currentClip.stills.lut1 || currentClip.stills.log);
                }
            }
            
            doc.getElementById('ext-log').className = imgLog.className;
            doc.getElementById('ext-lut1').className = imgLut1.className;
            doc.getElementById('ext-lut2').className = imgLut2.className;
            doc.getElementById('ext-split-container').className = splitContainer.className;
            
            if(currentView === 'split') {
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
            document.body.classList.toggle('css-fullscreen');
            if (currentView === 'split') {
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
        let currentView = 'lut1';
        let isDragging = false;
        
        function updateView() {
            if(!currentClip) return;
            
            imgLog.classList.remove('active');
            imgLut1.classList.remove('active');
            imgLut2.classList.remove('active');
            videoProxy.classList.remove('active');
            splitContainer.classList.remove('active');
            
            // Auto pause video if switching views
            if (currentView !== 'play' && !videoProxy.paused) {
                videoProxy.pause();
            }
            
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
            document.querySelector('[data-view="play"]').style.display = currentClip.proxy_rel ? 'block' : 'none';
            
            // Determine fallback if current view is not available for this clip
            if(!currentClip.stills[currentView] && currentView !== 'split' && currentView !== 'play') {
                if(currentClip.stills.lut1) currentView = 'lut1';
                else if(currentClip.stills.log) currentView = 'log';
                else if(currentClip.stills.lut2) currentView = 'lut2';
                
                viewBtns.forEach(btn => {
                    if(btn.dataset.view === currentView) btn.classList.add('active');
                    else btn.classList.remove('active');
                });
            }
            
            // Check play availability separately
            if (currentView === 'play' && !currentClip.proxy_rel) {
                if(currentClip.stills.lut1) currentView = 'lut1';
                else if(currentClip.stills.log) currentView = 'log';
                else if(currentClip.stills.lut2) currentView = 'lut2';
                
                viewBtns.forEach(btn => {
                    if(btn.dataset.view === currentView) btn.classList.add('active');
                    else btn.classList.remove('active');
                });
            }
            
            if(currentView === 'log') {
                imgLog.src = currentClip.stills.log;
                imgLog.classList.add('active');
            } else if(currentView === 'lut1') {
                imgLut1.src = currentClip.stills.lut1;
                imgLut1.classList.add('active');
            } else if(currentView === 'lut2') {
                imgLut2.src = currentClip.stills.lut2;
                imgLut2.classList.add('active');
            } else if(currentView === 'play' && currentClip.proxy_rel) {
                if (videoProxy.src !== getAbsUrl(currentClip.proxy_rel)) {
                    videoProxy.src = currentClip.proxy_rel;
                }
                videoProxy.classList.add('active');
                videoProxy.play().catch(e => console.log('Autoplay prevented', e));
            } else if(currentView === 'split') {
                splitContainer.classList.add('active');
                // Compare LUT1 with LUT2 if available, else LUT1 with Log
                if(currentClip.stills.lut1 && currentClip.stills.lut2) {
                    splitFg.src = currentClip.stills.lut1;
                    splitBg.src = currentClip.stills.lut2;
                } else if(currentClip.stills.lut1 && currentClip.stills.log) {
                    splitFg.src = currentClip.stills.lut1;
                    splitBg.src = currentClip.stills.log;
                } else {
                    // Fallback
                    splitFg.src = currentClip.stills.lut1 || currentClip.stills.log;
                    splitBg.src = currentClip.stills.lut1 || currentClip.stills.log;
                }
                
                // Hack for object-positioning in overlay
                splitFg.style.width = imgContainer.clientWidth + 'px';
            }
            
            syncExternal();
        }
        
        // Window resize handler to keep split screen aligned
        window.addEventListener('resize', () => {
            if(currentView === 'split') {
                splitFg.style.width = imgContainer.clientWidth + 'px';
            }
        });
        
        viewBtns.forEach(btn => {
            btn.onclick = () => {
                viewBtns.forEach(b => b.classList.remove('active'));
                btn.classList.add('active');
                currentView = btn.dataset.view;
                updateView();
            };
        });
        
        function setActiveClip(index) {
            currentClip = clips[index];
            
            document.querySelectorAll('.thumbnail').forEach((el, i) => {
                if(i === index) el.classList.add('active');
                else el.classList.remove('active');
            });
            
            metaName.innerHTML = `Clip: <strong>${currentClip.name}</strong>`;
            metaSceneTake.innerHTML = `Scene/Take: <strong>${currentClip.scene || '-'} / ${currentClip.take || '-'}</strong>`;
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
        
        clips.forEach((clip, index) => {
            const thumb = document.createElement('div');
            thumb.className = 'thumbnail';
            thumb.onclick = () => setActiveClip(index);
            
            let thumbPath = '';
            if(clip.stills && clip.stills.lut1) thumbPath = clip.stills.lut1;
            else if(clip.stills && clip.stills.log) thumbPath = clip.stills.log;
            
            if(thumbPath) {
                const img = document.createElement('img');
                img.src = thumbPath;
                thumb.appendChild(img);
            } else {
                thumb.innerHTML = '<span style="color:#7c7c8a; font-size:10px;">No Image</span>';
            }
            
            const label = document.createElement('div');
            label.className = 'clip-label';
            label.innerText = clip.name;
            thumb.appendChild(label);
            
            thumbStrip.appendChild(thumb);
        });
        
        // Split Slider Logic
        function onDrag(e) {
            if(!isDragging) return;
            const rect = imgContainer.getBoundingClientRect();
            let x = (e.clientX || e.touches[0].clientX) - rect.left;
            x = Math.max(0, Math.min(x, rect.width));
            const percentage = (x / rect.width) * 100;
            
            sliderHandle.style.left = `${percentage}%`;
            splitOverlay.style.width = `${percentage}%`;
            
            syncExternal();
        }
        
        sliderHandle.addEventListener('mousedown', () => isDragging = true);
        sliderHandle.addEventListener('touchstart', () => isDragging = true, {passive: true});
        window.addEventListener('mouseup', () => isDragging = false);
        window.addEventListener('touchend', () => isDragging = false);
        window.addEventListener('mousemove', onDrag);
        window.addEventListener('touchmove', onDrag, {passive: true});
        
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
