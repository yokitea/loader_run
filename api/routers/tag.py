"""The shoot-list metadata write endpoint (scene/shot/take/rating and notes)."""

import logging
import os

from fastapi import APIRouter, HTTPException

from api.metadata_io import load_metadata_safe, metadata_lock, save_metadata_atomic
from api.models import TagRequest
from cli.project_lock import project_lock

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/api/tag")
def update_tag(req: TagRequest):
    metadata_path = os.path.join(req.dest_dir, "metadata.json")
    if not os.path.exists(metadata_path):
        raise HTTPException(status_code=404, detail="metadata.json not found")
    
    data = load_metadata_safe(req.dest_dir, "metadata.json")
    clips = data.get("clips", [])
    found = False
    
    for c in clips:
        # Check id match first, fallback to ingested_path or (card + name), NEVER match name alone across cards!
        matched = False
        if c.get("id") and req.clip_id and c["id"] == req.clip_id:
            matched = True
        elif req.clip_id and c.get("ingested_path") and req.clip_id == c["ingested_path"]:
            matched = True
        elif req.clip_id and req.card and c.get("card") == req.card and (c.get("name") == req.clip_id or os.path.basename(c.get("name", "")) == req.clip_id):
            matched = True
        elif req.clip_id and (c.get("name") == req.clip_id or os.path.basename(c.get("name", "")) == req.clip_id) and not c.get("id"):
            matched = True
            
        if matched:
            if req.card is not None: c["card"] = req.card
            if req.scene is not None: c["scene"] = req.scene
            if req.shot is not None: c["shot"] = req.shot
            if req.isolate_shot is not None: c["isolate_shot"] = req.isolate_shot
            if req.take is not None: c["take"] = req.take
            if req.rating is not None: c["rating"] = req.rating.upper()
            if req.notes is not None: c["notes"] = req.notes
            if req.is_ot is not None: c["is_ot"] = req.is_ot
            if req.int_ext is not None: c["int_ext"] = req.int_ext
            if req.location is not None: c["location"] = req.location
            if req.shoot_date is not None: c["shoot_date"] = req.shoot_date
            
            c["clip_id"] = c.get("id") or f"{c.get('card', 'Unknown')}_{c.get('name', '')}"
            c["original_clip_name"] = c.get("name", "")
            if c.get("proxy_path"):
                c["proxy_clip_name"] = os.path.basename(c["proxy_path"])
            c["metadata"] = {
                "scene": c.get("scene", ""),
                "shot": c.get("shot", ""),
                "take": c.get("take", ""),
                "episode": c.get("episode", ""),
                "rating": c.get("rating", ""),
                "notes": c.get("notes", "")
            }
            
            # Episode tag update: update metadata
            if req.episode is not None:
                new_episode = req.episode.strip()
                c["episode"] = new_episode
                if new_episode:
                    ep_clean = new_episode
                    if ep_clean.startswith("Episode_"):
                        c["episode_folder"] = ep_clean
                    elif ep_clean.startswith("Eps_"):
                        c["episode_folder"] = f"Episode_{ep_clean[4:]}"
                    else:
                        c["episode_folder"] = f"Episode_{ep_clean}"
                else:
                    c["episode_folder"] = None

            
            found = True
            break
            
    if not found:
        raise HTTPException(status_code=404, detail="Clip not found")
        
    save_metadata_atomic(req.dest_dir, data, "metadata.json")
    return {"status": "success"}
