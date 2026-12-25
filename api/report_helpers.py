"""Report data selection, shared by the report endpoints and the delivery export."""

import logging
import os
import subprocess
from typing import Optional
from fastapi import HTTPException
from api.metadata_io import load_metadata_safe
from api.models import GenerateReportRequest

logger = logging.getLogger(__name__)

def _resolve_reports_dir(dest_dir: str, episode_filter: Optional[str] = None, project_type: Optional[str] = None):
    r_dir = os.path.join(dest_dir, "reports")
    os.makedirs(r_dir, exist_ok=True)
    return r_dir

def _get_filtered_report_data(req: GenerateReportRequest):
    metadata_path = os.path.join(req.dest_dir, "metadata.json")
    if not os.path.exists(metadata_path):
        raise HTTPException(status_code=404, detail="metadata.json not found")
        
    data = load_metadata_safe(req.dest_dir, "metadata.json")
        
    clips = data.get("clips", [])
    project_metadata = dict(data.get("project_metadata", {}))
    project_metadata["dest_dir"] = req.dest_dir
    project_metadata["_project_dir"] = req.dest_dir

    for c in clips:
        # Fallback logic mirroring the UI: card -> path -> camera_brand -> Unknown_Card
        if not c.get("card"):
            ingest_path = c.get("ingested_path", "")
            if ingest_path:
                parts = ingest_path.replace("\\", "/").split("/")
                for i, p in enumerate(parts):
                    # Match only ingested_raw or ingested_audio like UI, so we don't accidentally grab 'ingested_raw' as the card name if inside _inbox/
                    if p in ("ingested_raw", "ingested_audio") and i + 1 < len(parts):
                        c["card"] = parts[i+1]
                        break
            
            # If still not found, try camera_brand
            if not c.get("card") or c.get("card") == "PRIVATE":
                brand = c.get("camera_brand")
                c["card"] = brand if brand else "Unknown_Card"

    if req.episode_filter:
        clips = [c for c in clips if str(c.get("episode", "")).strip() == req.episode_filter.strip()]
        project_metadata = dict(project_metadata)
        project_metadata["_report_episode"] = req.episode_filter

    if getattr(req, "scene_filter", None):
        sf_clean = str(req.scene_filter).strip().lower()
        clips = [c for c in clips if str(c.get("scene", "")).strip().lower() == sf_clean]
        project_metadata = dict(project_metadata)
        project_metadata["_report_scene"] = req.scene_filter

    if getattr(req, "card_filter", None):
        cf_clean = str(req.card_filter).strip().lower()
        clips = [c for c in clips if str(c.get("card", "")).strip().lower() == cf_clean]
        project_metadata = dict(project_metadata)
        project_metadata["_report_card"] = req.card_filter

    tanggal_str = None
    target_date = None

    if req.report_type == 'daily':
        if not req.report_date:
            raise HTTPException(status_code=400, detail="report_date is required for daily report")
        from datetime import datetime
        try:
            target_date = datetime.strptime(req.report_date[:10], "%Y-%m-%d").date()
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD.")
            
        from cli.exporters import _format_tanggal_indonesia, _resolve_shooting_date
        tanggal_str = _format_tanggal_indonesia(target_date)
        
        daily_clips = []
        for c in clips:
            sd = _resolve_shooting_date(c, project_metadata)
            clip_date = None
            for fmt in ("%d %B %Y", "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
                try:
                    clip_date = datetime.strptime(sd, fmt).date()
                    break
                except Exception:
                    continue
            if clip_date == target_date:
                daily_clips.append(c)
        clips = daily_clips

    return clips, project_metadata, target_date, tanggal_str
