"""The SpeedFlow bridge: hand a cut over, or open the sister app on the project."""

import logging
import os
import subprocess
import sys

from fastapi import APIRouter, HTTPException

from api.metadata_io import load_metadata_safe, save_metadata_atomic
from api.models import SpeedflowExportRequest
from cli.exporters import (
    export_speedflow_manifest,
    export_speedflow_timeline,
    extract_speedflow_3frame_stills,
    normalise_episode_folder,
)

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/api/speedflow/export")
def run_speedflow_export(req: SpeedflowExportRequest):
    metadata_path = os.path.join(req.dest_dir, "metadata.json")
    if not os.path.exists(metadata_path):
        raise HTTPException(status_code=404, detail="metadata.json not found")
        
    data = load_metadata_safe(req.dest_dir, "metadata.json")
    clips = data.get("clips", [])
    if not clips:
        raise HTTPException(status_code=400, detail="No clips found in project")
        
    if req.extract_stills:
        try:
            extract_speedflow_3frame_stills(clips, req.dest_dir)
            save_metadata_atomic(req.dest_dir, data, "metadata.json")
        except Exception as e:
            logger.warning(f"SpeedFlow 3-frame still extraction notice: {e}")
            
    sf_manifest_path = os.path.join(req.dest_dir, "speedflow_manifest.json")
    nle_dir = os.path.join(req.dest_dir, "reports", "NLE")
    os.makedirs(nle_dir, exist_ok=True)
    
    export_speedflow_manifest(clips, sf_manifest_path, data.get("project_metadata", {}))
    export_speedflow_manifest(clips, os.path.join(nle_dir, "speedflow_manifest.json"), data.get("project_metadata", {}))

    # **The timeline itself, in the schema SpeedFlow's loader reads.** A manifest
    # named `timeline.sfproj` was never a project: SF parses per-clip frames from
    # `speedflow/timeline.sfproj` (or `speedflow/episodes/<Episode_N>/`), and that
    # is what this writes. Both copies exist because a movie project reads the
    # root one and a series project reads the episode one.
    sf_root = os.path.join(req.dest_dir, "speedflow")
    sfproj_path = export_speedflow_timeline(
        clips, os.path.join(sf_root, "timeline.sfproj"), data.get("project_metadata", {})
    )
    by_episode = {}
    for c in clips:
        folder = normalise_episode_folder(c.get("episode"))
        if folder:
            by_episode.setdefault(folder, []).append(c)
    for folder, ep_clips in by_episode.items():
        export_speedflow_timeline(
            ep_clips,
            os.path.join(sf_root, "episodes", folder, "timeline.sfproj"),
            data.get("project_metadata", {}),
        )
    
    return {
        "ok": True,
        "manifest_path": sf_manifest_path,
        "sfproj_path": sfproj_path,
        "total_clips": len(clips)
    }

@router.post("/api/speedflow/launch")
def run_speedflow_launch(req: SpeedflowExportRequest):
    import subprocess
    import sys
    
    res = run_speedflow_export(req)
    sfproj_path = res.get("sfproj_path") or os.path.join(req.dest_dir, "speedflow", "timeline.sfproj")
    
    if sys.platform.startswith("darwin"):
        speedflow_apps = [
            "/Applications/SpeedFlow.app",
            os.path.expanduser("~/Applications/SpeedFlow.app")
        ]
        app_path = next((p for p in speedflow_apps if os.path.exists(p)), None)
        env = os.environ.copy()
        env.pop("DYLD_LIBRARY_PATH", None)
        env.pop("LD_LIBRARY_PATH", None)
        if app_path:
            # **The folder, not the file.** SpeedFlow treats a directory with a
            # metadata.json as a project; a `.sfproj` path is handed to the media
            # loader, which correctly refuses it.
            subprocess.run(["open", "-a", app_path, req.dest_dir], env=env)
            return {"ok": True, "status": "launched", "app": app_path}
        else:
            subprocess.run(["open", "-R", sfproj_path], env=env)
            return {"ok": True, "status": "revealed", "message": "SpeedFlow project revealed in Finder"}
    elif sys.platform.startswith("win"):
        try:
            os.startfile(sfproj_path)
            return {"ok": True, "status": "launched"}
        except Exception:
            return {"ok": True, "status": "revealed"}
    else:
        subprocess.run(["xdg-open", sfproj_path])
        return {"ok": True, "status": "launched"}
