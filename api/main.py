import os
import sys
import json
import asyncio
from fastapi import FastAPI, HTTPException, BackgroundTasks, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from typing import Optional, List, Dict
import threading
import time

def get_base_path():
    if getattr(sys, 'frozen', False):
        return sys._MEIPASS
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Add project root to path
sys.path.append(get_base_path())

from cli.utils import add_ffmpeg_to_path, generate_proxy_filename, clean_ffmpeg_lut
from cli.ingest import scan_and_ingest
from cli.transcoder import transcode_video, grab_still_from_proxy
from cli.exporters import export_json, export_edl, export_html_report, export_fcpxml, export_pdf_report, export_ale
import shutil

app = FastAPI(title="LoaderFlow API")

try:
    from api.config_manager import router as config_router
    app.include_router(config_router)
except ImportError as e:
    print(f"Warning: Failed to import config_manager router: {e}")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Ensure FFmpeg is available
add_ffmpeg_to_path()

def init_lut_directories():
    base_dir = os.path.expanduser("~/Movies/LoaderFlow_LUTs")
    brands = {
        "ARRI": "Expected filenames must contain 'logc' or 'logc3' or 'logc4'.\nExample: ARRI_LogC3_to_Rec709.cube",
        "BLACKMAGIC": "Expected filenames must contain 'film'.\nExample: Blackmagic_Film_to_Video.cube",
        "RED": "Expected filenames must contain 'log3g10'.\nExample: RED_Log3G10_to_Rec709.cube",
        "SONY": "Expected filenames must contain 'slog3' AND 'sgamut3cine' (or 'sgamut3').\nExample: Sony_SLog3_SGamut3.Cine_to_Rec709.cube",
        "Custom": "For any other custom LUTs."
    }
    os.makedirs(base_dir, exist_ok=True)
    for brand, readme_text in brands.items():
        brand_dir = os.path.join(base_dir, brand)
        os.makedirs(brand_dir, exist_ok=True)
        readme_path = os.path.join(brand_dir, "README.txt")
        if not os.path.exists(readme_path):
            with open(readme_path, "w") as f:
                f.write(f"LoaderFlow - Auto-CST LUT for {brand} Cameras\n")
                f.write("=" * 50 + "\n")
                f.write(readme_text + "\n")

init_lut_directories()

def find_auto_cst_lut(camera_brand: str, log_profile: str) -> Optional[str]:
    base_dir = os.path.expanduser("~/Movies/LoaderFlow_LUTs")
    if not camera_brand or not log_profile:
        return None
    
    brand = camera_brand.upper()
    log = log_profile.upper()
    
    if "ARRI" in brand: target_dir = os.path.join(base_dir, "ARRI")
    elif "BLACKMAGIC" in brand or "BRAW" in brand: target_dir = os.path.join(base_dir, "BLACKMAGIC")
    elif "RED" in brand or "R3D" in brand: target_dir = os.path.join(base_dir, "RED")
    elif "SONY" in brand: target_dir = os.path.join(base_dir, "SONY")
    
    if not target_dir or not os.path.exists(target_dir):
        return None
        
    # Support standard FFmpeg lut3d extensions
    allowed_exts = (".cube", ".dat", ".3dl")
    luts = [f for f in os.listdir(target_dir) if f.lower().endswith(allowed_exts)]
    for lut in luts:
        lut_lower = lut.lower()
        if "SONY" in brand and "SLOG3" in log:
            if "slog3" in lut_lower and ("sgamut3cine" in lut_lower or "sgamut3.cine" in lut_lower or "sgamut3" in lut_lower):
                return os.path.join(target_dir, lut)
        elif "ARRI" in brand and ("LOGC3" in log or "LOGC" in log):
            if "logc3" in lut_lower or "logc" in lut_lower or "arrilogc" in lut_lower:
                return os.path.join(target_dir, lut)
        elif "BLACKMAGIC" in brand or "BRAW" in brand:
            if "film" in lut_lower or "video" in lut_lower or "gen5" in lut_lower or "gen4" in lut_lower:
                return os.path.join(target_dir, lut)
        elif "RED" in brand or "R3D" in brand:
            if "log3g10" in lut_lower or "redlog" in lut_lower or "r3d" in lut_lower:
                return os.path.join(target_dir, lut)
                
    return None

# Models
class PathRequest(BaseModel):
    path: str

class IngestRequest(BaseModel):
    src_dir: str
    dest_dirs: List[str]
    project_title: Optional[str] = None
    project_type: Optional[str] = "movie"
    episode: Optional[str] = None
    project_code: Optional[str] = None
    director: Optional[str] = None
    dop: Optional[str] = None
    loader: Optional[str] = None
    shoot_date: Optional[str] = None
    location: Optional[str] = None
    ingest_type: Optional[str] = "camera"
    card_name: Optional[str] = None

class TranscodeRequest(BaseModel):
    dest_dir: str
    lut: Optional[str] = None
    lut2: Optional[str] = None
    engine: str = "ffmpeg"
    project_type: Optional[str] = "movie"
    project_title: Optional[str] = None
    director: Optional[str] = None
    dop: Optional[str] = None
    loader: Optional[str] = None
    shoot_date: Optional[str] = None
    location: Optional[str] = None
    rename_proxy: Optional[bool] = False
    quality: Optional[str] = "proxy"
    resolution: Optional[str] = "same"
    thermal_safe: Optional[bool] = True
    proxy_structure: Optional[str] = "flat"
    stills_structure: Optional[str] = "flat"
    skip_existing: Optional[bool] = True
    selected_cards: Optional[list[str]] = []
    card_lut_map: Optional[dict] = {}

class FcpExportRequest(BaseModel):
    dest_dir: str
    project_prefix: Optional[str] = None
    project_title: Optional[str] = None
    director: Optional[str] = None
    dop: Optional[str] = None
    loader: Optional[str] = None
    shoot_date: Optional[str] = None
    location: Optional[str] = None
    clips: Optional[list] = None

class ExportFCPRequest(BaseModel):
    dest_dir: str
    target_dir: str

class TagRequest(BaseModel):
    dest_dir: str
    clip_id: str
    target_card: Optional[str] = None
    card: Optional[str] = None
    scene: Optional[str] = None
    shot: Optional[str] = None
    isolate_shot: Optional[bool] = None
    take: Optional[str] = None
    rating: Optional[str] = None
    notes: Optional[str] = None
    is_ot: Optional[bool] = None

class MoveClipRequest(BaseModel):
    source_dir: str
    target_dir: str
    clip_ids: list[str]

class InitProjectRequest(BaseModel):
    target_dir: str
    project_metadata: dict

class CreateEpisodeRequest(BaseModel):
    current_dest_dir: str
    episode_number: str

class PreviewStillsRequest(BaseModel):
    dest_dir: str
    lut: Optional[str] = None
    lut2: Optional[str] = None
    project_type: str = "movie"
    stills_structure: str = "by_card"
    selected_cards: list[str] = []
    card_lut_map: Optional[dict] = None
    skip_existing: bool = False

# Global state for progress
job_progress = {}

@app.get("/api/fs/list")
def list_fs(path: str = ""):
    if not path:
        if sys.platform.startswith("win"):
            # Default to drives on Windows
            import string
            from ctypes import windll
            drives = []
            bitmask = windll.kernel32.GetLogicalDrives()
            for letter in string.ascii_uppercase:
                if bitmask & 1:
                    drives.append(f"{letter}:\\")
                bitmask >>= 1
            return {"current_path": "", "items": [{"name": d, "path": d, "is_dir": True} for d in drives]}
        else:
            # macOS / Linux default entry points
            items = []
            home = os.path.expanduser("~")
            if os.path.exists(home):
                items.append({"name": "Home Folder", "path": home.replace('\\', '/'), "is_dir": True})
            if os.path.exists("/"):
                items.append({"name": "Root (/) ", "path": "/", "is_dir": True})
            if sys.platform.startswith("darwin") and os.path.exists("/Volumes"):
                items.append({"name": "Volumes (External Drives)", "path": "/Volumes", "is_dir": True})
            return {"current_path": "", "items": items}
    
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="Path not found")
        
    try:
        items = []
        for entry in os.scandir(path):
            is_dir = entry.is_dir()
            items.append({
                "name": entry.name,
                "path": entry.path.replace('\\', '/'),
                "is_dir": is_dir
            })
        
        # Sort directories first
        items.sort(key=lambda x: (not x["is_dir"], x["name"].lower()))
        
        parent = os.path.dirname(path) if path.strip('/\\') != "" else ""
        return {"current_path": path.replace('\\', '/'), "parent_path": parent.replace('\\', '/'), "items": items}
    except Exception as e:
        raise HTTPException(status_code=403, detail=str(e))

@app.get("/api/luts")
def list_luts():
    luts = []
    lut_dir = os.path.expanduser("~/Movies/LoaderFlow_LUTs")
    if os.path.exists(lut_dir):
        for root, _, files in os.walk(lut_dir):
            for file in files:
                if file.lower().endswith(".cube"):
                    full_path = os.path.join(root, file)
                    rel_path = os.path.relpath(full_path, lut_dir)
                    luts.append({
                        "name": rel_path,
                        "path": full_path
                    })
    return {"luts": sorted(luts, key=lambda x: x["name"])}

@app.websocket("/ws/progress")
async def websocket_progress(websocket: WebSocket):
    await websocket.accept()
    try:
        while True:
            data = await websocket.receive_json()
            job_id = data.get("job_id")
            if job_id:
                while True:
                    state = job_progress.get(job_id)
                    if state:
                        await websocket.send_json(state)
                        if state.get("status") in ["completed", "error"] or state.get("overall_status") in ["completed", "error"]:
                            break
                    await asyncio.sleep(0.5)
    except WebSocketDisconnect:
        pass

def run_ingest(job_id: str, src_dir: str, dest_dirs: List[str], ingest_type: str = "camera", card_name: str = None, project_metadata: dict = None):
    # Initialize per-destination progress
    progress_dict = {}
    for d in dest_dirs:
        progress_dict[d] = {"status": "running", "progress": 0, "description": "Starting ingest..."}
        
    job_progress[job_id] = {"overall_status": "running", "destinations": progress_dict}

    try:
        def progress_cb(dest, filename, current, total, phase, sub_progress=0):
            percent_per_file = 100 / (total if total > 0 else 1)
            base_percent = (current - 1) * percent_per_file
            
            if phase in ["copying", "verifying", "hashing"]:
                # sub_progress maps 0-100 to 0-90% of the file's allocation
                p = base_percent + ((sub_progress / 100.0) * 0.9 * percent_per_file)
                if phase == "copying":
                    desc = f"Copying {filename} ({current}/{total})"
                elif phase == "hashing":
                    desc = f"Hashing {filename} ({current}/{total})"
                else:
                    desc = f"Verifying {filename} ({current}/{total})"
            else: # analyzing
                p = base_percent + percent_per_file
                desc = f"Analyzing {filename} ({current}/{total})"
            
            job_progress[job_id]["destinations"][dest] = {"status": "running", "progress": p, "description": desc}

        # Determine ingested_raw_dirs
        stills_dir = os.path.join(dest_dirs[0], "stills")
        
        base_folder = "ingested_audio" if ingest_type == "sound" else "ingested_raw"
        ingested_raw_dirs = []
        prefix = project_metadata.get("project_prefix") or project_metadata.get("project_code", "") if project_metadata else ""
        for d in dest_dirs:
            p = os.path.join(d, base_folder)
            if card_name:
                c_name = f"{prefix}_{card_name}" if prefix and not card_name.startswith(prefix) else card_name
                p = os.path.join(p, c_name.replace(" ", "_"))
            ingested_raw_dirs.append(p)
        
        clips = scan_and_ingest(src_dir, ingested_raw_dirs, progress_cb, stills_dir=stills_dir, ingest_type=ingest_type, card_name=card_name.replace(" ", "_") if card_name else None)
        
        if clips:
            metadata_name = "audio_metadata.json" if ingest_type == "sound" else "metadata.json"
            for d in dest_dirs:
                # We need to find the base project dir to save metadata. 
                # If we used card_name, the metadata should ideally be in the project root, not inside card_name folder.
                target_dir = os.path.dirname(os.path.dirname(ingested_raw_dirs[dest_dirs.index(d)])) if card_name else os.path.dirname(ingested_raw_dirs[dest_dirs.index(d)])
                metadata_path = os.path.join(target_dir, metadata_name)
                export_json(clips, metadata_path, project_metadata)
                
                # Generate Reports
                reports_dir = os.path.join(target_dir, "reports")
                os.makedirs(reports_dir, exist_ok=True)
                
                pdf_report_path = os.path.join(reports_dir, f"LoaderFlow_DIT_Report_{ingest_type}.pdf")
                export_pdf_report(clips, pdf_report_path, project_metadata)
                
                ale_report_path = os.path.join(reports_dir, f"LoaderFlow_Metadata_{ingest_type}.ale")
                export_ale(clips, ale_report_path, project_metadata)
                
                job_progress[job_id]["destinations"][d] = {"status": "completed", "progress": 100, "description": f"{ingest_type.capitalize()} Ingestion complete!", "clips_count": len(clips)}
            job_progress[job_id]["overall_status"] = "completed"
            job_progress[job_id]["clips_count"] = len(clips)
        else:
            job_progress[job_id]["overall_status"] = "error"
            for d in dest_dirs:
                job_progress[job_id]["destinations"][d] = {"status": "error", "progress": 0, "description": f"No {ingest_type} clips found."}
    except Exception as e:
        job_progress[job_id]["overall_status"] = "error"
        for d in dest_dirs:
            job_progress[job_id]["destinations"][d] = {"status": "error", "progress": 0, "description": str(e)}


class PreviewRequest(BaseModel):
    clip_path: str
    mode: str = "fullscreen"

@app.post("/api/preview")
def preview_clip(req: PreviewRequest):
    if not os.path.exists(req.clip_path):
        raise HTTPException(status_code=404, detail="File not found")
        
    import subprocess
    import sys
    if req.mode == "decklink":
        raise HTTPException(status_code=501, detail="Decklink preview is pending hardware installation.")
    else:
        try:
            try:
                subprocess.run(["ffplay", "-version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
                has_ffplay = True
            except (subprocess.CalledProcessError, FileNotFoundError):
                has_ffplay = False
                
            if has_ffplay:
                subprocess.Popen(["ffplay", "-fs", "-autoexit", req.clip_path])
            else:
                if sys.platform.startswith("darwin"):
                    env = os.environ.copy()
                    env.pop("DYLD_LIBRARY_PATH", None)
                    env.pop("LD_LIBRARY_PATH", None)
                    subprocess.Popen(["open", "-a", "QuickTime Player", req.clip_path], env=env)
                    def full_screen_applescript():
                        import time
                        time.sleep(1.5)
                        env = os.environ.copy()
                        env.pop("DYLD_LIBRARY_PATH", None)
                        env.pop("LD_LIBRARY_PATH", None)
                        subprocess.run(["osascript", "-e", 'tell application "QuickTime Player" to present document 1'], env=env)
                        subprocess.run(["osascript", "-e", 'tell application "QuickTime Player" to play document 1'], env=env)
                    import threading
                    threading.Thread(target=full_screen_applescript).start()
                elif sys.platform.startswith("win"):
                    os.startfile(req.clip_path)
                else:
                    subprocess.Popen(["xdg-open", req.clip_path])
            return {"status": "success"}
        except Exception as e:
            raise HTTPException(status_code=500, detail="Error: " + str(e))


@app.post("/api/exit")
def exit_app():
    import threading
    def shutdown():
        import time
        time.sleep(0.5)
        os._exit(0)
    threading.Thread(target=shutdown).start()
    return {"status": "success", "message": "Shutting down"}

@app.post("/api/ingest")
async def start_ingest(req: IngestRequest, background_tasks: BackgroundTasks):
    import uuid
    if not req.project_title:
        raise HTTPException(status_code=400, detail="Project Title is required")
        
    safe_project_title = req.project_title.replace(" ", "_")
    if not req.dest_dirs or len(req.dest_dirs) == 0:
        raise HTTPException(status_code=400, detail="At least one Destination Directory is required")

    project_dirs = []
    
    for dest_dir in req.dest_dirs:
        project_dir = dest_dir
        
        if req.project_type == "series" and req.episode:
            ep_code = req.project_code or "PROJ"
            episode_folder_name = f"{ep_code}_Eps{req.episode.replace(' ', '_')}"
            
            if os.path.basename(dest_dir) == episode_folder_name and os.path.basename(os.path.dirname(dest_dir)) == safe_project_title:
                pass
            else:
                project_dir = os.path.join(dest_dir, safe_project_title, episode_folder_name)
        else:
            if os.path.basename(dest_dir) == safe_project_title:
                pass
            else:
                project_dir = os.path.join(dest_dir, safe_project_title)
        
        os.makedirs(project_dir, exist_ok=True)
        os.makedirs(os.path.join(project_dir, "ingested_raw"), exist_ok=True)
        os.makedirs(os.path.join(project_dir, "ingested_audio"), exist_ok=True)
        os.makedirs(os.path.join(project_dir, "proxies"), exist_ok=True)
        os.makedirs(os.path.join(project_dir, "final_transcode"), exist_ok=True)
        os.makedirs(os.path.join(project_dir, "stills"), exist_ok=True)
        os.makedirs(os.path.join(project_dir, "export_xml"), exist_ok=True)
        os.makedirs(os.path.join(project_dir, "reports"), exist_ok=True)
        os.makedirs(os.path.join(project_dir, "davinci_project"), exist_ok=True)
        
        project_dirs.append(project_dir)
    
    job_id = str(uuid.uuid4())
    
    # Check for DIT Vault vaccine status
    vaccine_status = "Unsecured"
    for d in project_dirs:
        curr = d
        while curr and curr != '/':
            # Also check for .vaccine as DIT Vault sometimes uses .vaccine parity files, but primarily .ditvault_metadata
            if os.path.exists(os.path.join(curr, '.ditvault_metadata')) or os.path.exists(os.path.join(curr, '.vaccine')):
                vaccine_status = "Secured"
                break
            curr = os.path.dirname(curr)
        if vaccine_status == "Secured":
            break

    pm = {
        "project_title": req.project_title or "",
        "project_type": req.project_type or "movie",
        "episode": req.episode or "",
        "project_code": req.project_code or "",
        "director": req.director or "",
        "dop": req.dop or "",
        "loader": req.loader or "",
        "shoot_date": req.shoot_date or "",
        "location": req.location or "",
        "project_dirs": project_dirs,
        "card_name": req.card_name,
        "vaccine_status": vaccine_status
    }
    background_tasks.add_task(run_ingest, job_id, req.src_dir, project_dirs, req.ingest_type, req.card_name, pm)
    # Return the first project_dir as the main reference for the UI
    return {"job_id": job_id, "project_dir": project_dirs[0], "project_dirs": project_dirs}

@app.get("/api/status/{job_id}")
def get_job_status(job_id: str):
    state = job_progress.get(job_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return state

@app.get("/api/metadata")
def get_metadata(dest_dir: str):
    metadata_path = os.path.join(dest_dir, "metadata.json")
    if not os.path.exists(metadata_path):
        raise HTTPException(status_code=404, detail="metadata.json not found")
    with open(metadata_path, "r") as f:
        data = json.load(f)
    
    reports_dir = os.path.join(dest_dir, "reports")
    if os.path.exists(os.path.join(reports_dir, "shoot_list_report.html")):
        data["has_reports"] = True
    
    return data

@app.get("/api/database/scan")
def scan_database(project_root: str):
    if not os.path.exists(project_root):
        raise HTTPException(status_code=400, detail="Invalid project root directory")
        
    all_clips = []
    
    # Recursively find all metadata.json
    for root_dir, dirs, files in os.walk(project_root):
        if "metadata.json" in files:
            metadata_path = os.path.join(root_dir, "metadata.json")
            try:
                with open(metadata_path, "r") as f:
                    data = json.load(f)
                    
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
                    clip["shoot_date"] = shoot_date
                    clip["project_title"] = project_title
                    clip["location"] = location
                    clip["director"] = director
                    clip["dop"] = dop
                    clip["episode"] = episode
                    
                    # Convert paths to be relative or accessible via API if needed
                    # but they are absolute already, so frontend can use /api/file
                    
                    all_clips.append(clip)
            except Exception as e:
                print(f"Failed to read metadata at {metadata_path}: {e}")
                
    return {"clips": all_clips}

@app.post("/api/tag")
def update_tag(req: TagRequest):
    metadata_path = os.path.join(req.dest_dir, "metadata.json")
    if not os.path.exists(metadata_path):
        raise HTTPException(status_code=404, detail="metadata.json not found")
        
    with open(metadata_path, "r") as f:
        data = json.load(f)
        
    clips = data.get("clips", [])
    found = False
    
    for c in clips:
        # Check id match (fallback to name for old projects)
        if c.get("id") == req.clip_id or c["name"] == req.clip_id or os.path.basename(c["name"]) == req.clip_id:
            if req.card is not None: c["card"] = req.card
            if req.scene is not None: c["scene"] = req.scene
            if req.shot is not None: c["shot"] = req.shot
            if req.isolate_shot is not None: c["isolate_shot"] = req.isolate_shot
            if req.take is not None: c["take"] = req.take
            if req.rating is not None: c["rating"] = req.rating.upper()
            if req.notes is not None: c["notes"] = req.notes
            if req.is_ot is not None: c["is_ot"] = req.is_ot
            found = True
            break
            
    if not found:
        raise HTTPException(status_code=404, detail="Clip not found")
        
    export_json(clips, metadata_path)
    return {"status": "success"}

@app.post("/api/clips/move")
def move_clips(req: MoveClipRequest):
    src_meta_path = os.path.join(req.source_dir, "metadata.json")
    if not os.path.exists(src_meta_path):
        raise HTTPException(status_code=404, detail="Source metadata not found")
        
    with open(src_meta_path, 'r') as f:
        src_data = json.load(f)
        
    tgt_meta_path = os.path.join(req.target_dir, "metadata.json")
    tgt_data = {}
    if os.path.exists(tgt_meta_path):
        with open(tgt_meta_path, 'r') as f:
            tgt_data = json.load(f)
    else:
        # Create minimal metadata
        tgt_data = {
            "project_metadata": src_data.get("project_metadata", {}).copy(),
            "clips": []
        }
        # Update episode number in target if needed, but the frontend passes it for series so let's just keep it
        os.makedirs(req.target_dir, exist_ok=True)
        
    src_clips = src_data.get("clips", [])
    tgt_clips = tgt_data.get("clips", [])
    
    clips_to_move = []
    remaining_clips = []
    
    from cli.ingest import generate_mhl
    
    for c in src_clips:
        # Check by id first, fallback to name for old projects
        if c.get("id") in req.clip_ids or c["name"] in req.clip_ids or (c.get("card", "") + "|" + c["name"]) in req.clip_ids:
            try:
                import copy
                src_placeholder = copy.deepcopy(c)
                
                # Move ingested_path
                if c.get("ingested_path") and os.path.exists(c["ingested_path"]):
                    rel_path = os.path.relpath(c["ingested_path"], req.source_dir)
                    new_path = os.path.join(req.target_dir, rel_path)
                    os.makedirs(os.path.dirname(new_path), exist_ok=True)
                    shutil.move(c["ingested_path"], new_path)
                    c["ingested_path"] = new_path
                
                # Move proxy_path
                if c.get("proxy_path") and os.path.exists(c["proxy_path"]):
                    rel_path = os.path.relpath(c["proxy_path"], req.source_dir)
                    new_path = os.path.join(req.target_dir, rel_path)
                    os.makedirs(os.path.dirname(new_path), exist_ok=True)
                    shutil.move(c["proxy_path"], new_path)
                    c["proxy_path"] = new_path
                    
                # Move still_path
                if c.get("still_path") and os.path.exists(c["still_path"]):
                    rel_path = os.path.relpath(c["still_path"], req.source_dir)
                    new_path = os.path.join(req.target_dir, rel_path)
                    os.makedirs(os.path.dirname(new_path), exist_ok=True)
                    shutil.move(c["still_path"], new_path)
                    c["still_path"] = new_path
                    
                # Move still_paths (lut1, lut2, log)
                if c.get("still_paths"):
                    for key, path in list(c["still_paths"].items()):
                        if path and os.path.exists(path):
                            rel_path = os.path.relpath(path, req.source_dir)
                            new_path = os.path.join(req.target_dir, rel_path)
                            os.makedirs(os.path.dirname(new_path), exist_ok=True)
                            shutil.move(path, new_path)
                            c["still_paths"][key] = new_path
                            
                # Store original prefix if not already present
                if "original_prefix" not in c:
                    src_prefix = src_data.get("project_metadata", {}).get("project_prefix", "")
                    if src_prefix:
                        c["original_prefix"] = src_prefix
                    
                # Update history in target clip
                history = c.get("move_history", [])
                history.append(os.path.basename(req.source_dir))
                c["move_history"] = history
                # Ensure moved_to is cleared if it's moving back
                if "moved_to" in c:
                    del c["moved_to"]
                clips_to_move.append(c)
                
                # Setup source placeholder
                src_placeholder["moved_to"] = os.path.basename(req.target_dir)
                src_placeholder["ingested_path"] = ""
                src_placeholder["proxy_path"] = ""
                src_placeholder["still_path"] = ""
                remaining_clips.append(src_placeholder)
            except Exception as e:
                print(f"Failed to move {clip_id}: {e}")
                remaining_clips.append(c)
        else:
            remaining_clips.append(c)
            
    if not clips_to_move:
        raise HTTPException(status_code=400, detail="No matching clips found")
        
    # Append to target and remove from source
    tgt_clips.extend(clips_to_move)
    src_data["clips"] = remaining_clips
    tgt_data["clips"] = tgt_clips
    
    export_json(src_data["clips"], src_meta_path, src_data.get("project_metadata"), preserve_backend_paths=False)
    export_json(tgt_data["clips"], tgt_meta_path, tgt_data.get("project_metadata"), preserve_backend_paths=False)
    
    # Generate new MHL for the moved clips in the new project
    try:
        generate_mhl(req.target_dir, "xxhash64", clips_to_move)
    except Exception as e:
        print(f"Failed to generate MHL: {e}")
    
    return {"status": "success", "moved_count": len(clips_to_move)}

@app.post("/api/project/init")
def init_project(req: InitProjectRequest):
    try:
        os.makedirs(req.target_dir, exist_ok=True)
        # Create standard LoaderFlow directories
        for sub in ["ingested_raw", "ingested_audio", "proxies", "final_transcode", "stills", "export_xml", "reports", "davinci_project"]:
            os.makedirs(os.path.join(req.target_dir, sub), exist_ok=True)
            
        meta_path = os.path.join(req.target_dir, "metadata.json")
        if not os.path.exists(meta_path):
            data = {"project_metadata": req.project_metadata, "clips": []}
            with open(meta_path, "w") as f:
                json.dump(data, f, indent=4)
        return {"status": "success"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/project/create_episode")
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


def run_transcode(job_id: str, dest_dir: str, lut: str = None, lut2: str = None, engine: str = "ffmpeg", project_type: str = "movie", rename_proxy: bool = False, quality: str = "proxy", resolution: str = "same", thermal_safe: bool = True, proxy_structure: str = "flat", stills_structure: str = "flat", skip_existing: bool = True, selected_cards: list = None, card_lut_map: dict = None):
    try:
        job_progress[job_id] = {"status": "running", "progress": 0, "description": f"Starting transcode using {engine}..."}
        
        metadata_path = os.path.join(dest_dir, "metadata.json")
        if not os.path.exists(metadata_path):
            raise Exception("No metadata.json found in destination directory.")
            
        with open(metadata_path, 'r') as f:
            data = json.load(f)
            
        clips = data.get("clips", [])
        if not clips:
            raise Exception("No clips found in metadata.")
            
        if project_type == "series":
            proxy_dir = os.path.join(dest_dir, "final_transcode")
        else:
            proxy_dir = os.path.join(dest_dir, "proxies")
            
        stills_dir = os.path.join(dest_dir, "stills")
        os.makedirs(proxy_dir, exist_ok=True)
        os.makedirs(stills_dir, exist_ok=True)
        
        # Clean LUTs once for all clips
        clean_lut1 = clean_ffmpeg_lut(lut, dest_dir)
        clean_lut2 = clean_ffmpeg_lut(lut2, dest_dir)
        
        failed_count = 0
        if engine == "ffmpeg":
            for idx, c in enumerate(clips):
                clip_name = c["name"]
                
                name_suffix = "_Final" if project_type == "series" else "_Proxy"
                proxy_basename = generate_proxy_filename(c, rename_proxy, suffix=name_suffix)
                
                # Structure Logic
                card = c.get("card", "")
                if not card:
                    # Fallback logic if card was not provided during ingest
                    ingested_path = c.get("ingested_path", "")
                    if ingested_path:
                        # Depending on folder structure, card could be parent of parent etc.
                        # We try to find the folder directly inside 'ingested_raw' or 'ingested_audio'
                        parts = ingested_path.replace("\\", "/").split("/")
                        for i, part in enumerate(parts):
                            if part in ("ingested_raw", "ingested_audio") and i + 1 < len(parts):
                                card = parts[i+1]
                                break
                        if not card or card == "PRIVATE":
                             card = "Unknown_Card"
                    else:
                        card = "Unknown_Card"
                        
                # Skip if card is not in selected_cards
                if selected_cards and card not in selected_cards:
                    # Still consider it "done" for progress math but skipped
                    continue
                        
                scene = str(c.get("scene", "")).replace("/", "-").replace("\\", "-") or "No_Scene"
                take = str(c.get("take", "")).replace("/", "-").replace("\\", "-") or "No_Take"
                
                # Fetch prefix
                pm = data.get("project_metadata", {})
                project_prefix = pm.get("project_prefix") or pm.get("project_code", "")
                clip_prefix = c.get("original_prefix", project_prefix)
                card_folder = f"{clip_prefix}_{card}" if clip_prefix and not card.startswith(clip_prefix) else card
                
                if proxy_structure == "by_card":
                    clip_proxy_dir = os.path.join(proxy_dir, card_folder)
                    os.makedirs(clip_proxy_dir, exist_ok=True)
                    proxy_path = os.path.join(clip_proxy_dir, f"{proxy_basename}.mov")
                    symlink_path = None
                elif proxy_structure == "by_scene_take":
                    clip_proxy_dir_actual = os.path.join(proxy_dir, card_folder)
                    clip_proxy_dir_scene = os.path.join(proxy_dir, f"Scene_{scene}", f"Take_{take}")
                    os.makedirs(clip_proxy_dir_actual, exist_ok=True)
                    os.makedirs(clip_proxy_dir_scene, exist_ok=True)
                    proxy_path = os.path.join(clip_proxy_dir_actual, f"{proxy_basename}.mov")
                    symlink_path = os.path.join(clip_proxy_dir_scene, f"{proxy_basename}.mov")
                else:
                    clip_proxy_dir = proxy_dir
                    proxy_path = os.path.join(clip_proxy_dir, f"{proxy_basename}.mov")
                    symlink_path = None
                    
                if stills_structure == "by_card":
                    still_base_path = os.path.join(stills_dir, card_folder)
                elif stills_structure == "by_scene_take":
                    still_base_path = os.path.join(stills_dir, f"Scene_{scene}", f"Take_{take}")
                else:
                    still_base_path = stills_dir
                os.makedirs(still_base_path, exist_ok=True)
                
                still_path = os.path.join(still_base_path, f"{proxy_basename}_Still.jpg")
                
                # Check skip existing
                if skip_existing and c.get("proxy_path") and os.path.exists(c["proxy_path"]) and os.path.getsize(c["proxy_path"]) > 0:
                    base_prog = (idx / len(clips)) * 100
                    job_progress[job_id] = {"status": "running", "progress": base_prog + (100/len(clips)), "description": f"Skipping {clip_name} (Already exists)"}
                    continue
                
                # Transcode logic (Proxy / Final)
                base_prog = (idx / len(clips)) * 100
                job_progress[job_id] = {"status": "running", "progress": base_prog, "description": f"Transcoding {idx+1}/{len(clips)}: {clip_name} to {quality.upper()}"}
                
                def update_progress(seconds):
                    dur = c.get("duration_seconds", 0.0)
                    if dur > 0:
                        pct = (seconds / dur) * (100 / len(clips)) * 0.5
                        job_progress[job_id]["progress"] = base_prog + pct
                        
                sync_audio_path = c.get("sync_audio_path")
                sync_offset = c.get("sync_offset", 0.0)
                
                # Determine Embedded LUT
                embedded_lut_path = None
                if card_lut_map and card:
                    c_lut = card_lut_map.get(card)
                    if c_lut:
                        if c_lut.get("mode") in ["manual", "selected", "custom"]:
                            embedded_lut_path = c_lut.get("path")
                        elif c_lut.get("mode") == "auto":
                            embedded_lut_path = find_auto_cst_lut(c.get("camera_brand"), c.get("log_profile"))
                            
                # Fix path for ffmpeg if needed
                if embedded_lut_path and os.path.exists(embedded_lut_path):
                    pass # path is valid
                else:
                    embedded_lut_path = None

                success = transcode_video(
                    input_path=c["ingested_path"],
                    output_path=proxy_path,
                    quality=quality,
                    resolution=resolution,
                    thermal_safe=True,
                    lut_path=embedded_lut_path,
                    auto_cst=(c_lut.get("mode") == "auto" if c_lut else False),
                    clip_info=c,
                    progress_callback=update_progress,
                    sync_audio_path=sync_audio_path,
                    sync_offset=sync_offset
                )
                
                if success:
                    c["proxy_path"] = proxy_path
                    if symlink_path and not os.path.exists(symlink_path):
                        try:
                            os.symlink(proxy_path, symlink_path)
                            c["proxy_path_symlink"] = symlink_path
                        except Exception as e:
                            print(f"Warning: Failed to create symlink: {e}")
                    job_progress[job_id] = {"status": "running", "progress": base_prog + (100/len(clips)*0.5), "description": f"Grabbing stills for {clip_name}..."}
                    
                    stills = {}
                    
                    # 1. Grab Log (No LUT)
                    log_path = os.path.join(still_base_path, f"{proxy_basename}_Still.jpg")
                    res_log = grab_still_from_proxy(
                        proxy_path=proxy_path, still_path=log_path, duration_seconds=c["duration_seconds"],
                        start_tc=c["start_tc"], fps=c["fps"], clip_name=c["name"],
                        scene=c.get("scene", ""), take=c.get("take", ""), rating=c.get("rating", ""),
                        notes=c.get("notes", ""), lut_path=None, output_suffix="Log"
                    )
                    if res_log: stills["log"] = res_log
                    
                    # 2. Grab LUT 1
                    if clean_lut1:
                        res_lut1 = grab_still_from_proxy(
                            proxy_path=proxy_path, still_path=log_path, duration_seconds=c["duration_seconds"],
                            start_tc=c["start_tc"], fps=c["fps"], clip_name=c["name"],
                            scene=c.get("scene", ""), take=c.get("take", ""), rating=c.get("rating", ""),
                            notes=c.get("notes", ""), lut_path=clean_lut1, output_suffix="LUT1"
                        )
                        if res_lut1: stills["lut1"] = res_lut1
                        
                    # 3. Grab LUT 2
                    if clean_lut2:
                        res_lut2 = grab_still_from_proxy(
                            proxy_path=proxy_path, still_path=log_path, duration_seconds=c["duration_seconds"],
                            start_tc=c["start_tc"], fps=c["fps"], clip_name=c["name"],
                            scene=c.get("scene", ""), take=c.get("take", ""), rating=c.get("rating", ""),
                            notes=c.get("notes", ""), lut_path=clean_lut2, output_suffix="LUT2"
                        )
                        if res_lut2: stills["lut2"] = res_lut2
                        
                    if stills:
                        c["still_paths"] = stills
                        c["still_path"] = stills.get("lut1") or stills.get("log") or log_path
                else:
                    failed_count += 1
        else:
            # DaVinci Resolve Engine
            script_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "resolve", "resolve_transcode.py")
            import subprocess
            
            if sys.platform.startswith("darwin"):
                fuscript = "/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/MacOS/fuscript"
                if not os.path.exists(fuscript):
                    fuscript = "/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Libraries/fuscript"
                if os.path.exists(fuscript):
                    cmd = [fuscript, "-l", "python3", script_path, dest_dir, "--quality", quality, "--resolution", resolution]
                else:
                    if getattr(sys, 'frozen', False):
                        cmd = [sys.executable, "--resolve-transcode", dest_dir, "--quality", quality, "--resolution", resolution]
                    else:
                        start_app_path = os.path.join(get_base_path(), "start_app.py")
                        cmd = [sys.executable, start_app_path, "--resolve-transcode", dest_dir, "--quality", quality, "--resolution", resolution]
            else:
                if getattr(sys, 'frozen', False):
                    cmd = [sys.executable, "--resolve-transcode", dest_dir, "--quality", quality, "--resolution", resolution]
                else:
                    start_app_path = os.path.join(get_base_path(), "start_app.py")
                    cmd = [sys.executable, start_app_path, "--resolve-transcode", dest_dir, "--quality", quality, "--resolution", resolution]
                    
            if rename_proxy:
                cmd.append("--rename")
            if auto_cst:
                cmd.append("--auto-cst")
                
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1 # Line buffered
            )
            
            for line in iter(process.stdout.readline, ''):
                line = line.strip()
                if line.startswith("PROGRESS:"):
                    try:
                        parts = line.split("|")
                        prog = float(parts[0].replace("PROGRESS:", "").strip())
                        desc = parts[1].strip() if len(parts) > 1 else "Rendering in Resolve..."
                        job_progress[job_id] = {"status": "running", "progress": prog, "description": desc}
                    except:
                        pass
                elif line.startswith("ERROR:"):
                    raise Exception(line)
                    
            process.wait()
            if process.returncode != 0:
                raise Exception(f"Resolve transcode script failed with code {process.returncode}")
                
            # After render, grab stills using ffmpeg for the generated proxies
            for idx, c in enumerate(clips):
                clip_name = c["name"]
                proxy_basename = generate_proxy_filename(c, rename_proxy)
                
                card = c.get("card", "")
                if not card:
                    ingested_path = c.get("ingested_path", "")
                    if ingested_path:
                        card = os.path.basename(os.path.dirname(ingested_path))
                    else:
                        card = "Unknown_Card"
                        
                scene = str(c.get("scene", "")).replace("/", "-").replace("\\", "-") or "No_Scene"
                take = str(c.get("take", "")).replace("/", "-").replace("\\", "-") or "No_Take"
                
                flat_proxy_path = os.path.join(proxy_dir, f"{proxy_basename}.mov")
                
                if proxy_structure == "by_card":
                    clip_proxy_dir = os.path.join(proxy_dir, card)
                    os.makedirs(clip_proxy_dir, exist_ok=True)
                    proxy_path = os.path.join(clip_proxy_dir, f"{proxy_basename}.mov")
                    symlink_path = None
                elif proxy_structure == "by_scene_take":
                    clip_proxy_dir_actual = os.path.join(proxy_dir, card)
                    clip_proxy_dir_scene = os.path.join(proxy_dir, f"Scene_{scene}", f"Take_{take}")
                    os.makedirs(clip_proxy_dir_actual, exist_ok=True)
                    os.makedirs(clip_proxy_dir_scene, exist_ok=True)
                    proxy_path = os.path.join(clip_proxy_dir_actual, f"{proxy_basename}.mov")
                    symlink_path = os.path.join(clip_proxy_dir_scene, f"{proxy_basename}.mov")
                else:
                    clip_proxy_dir = proxy_dir
                    proxy_path = flat_proxy_path
                    symlink_path = None
                    
                if os.path.exists(flat_proxy_path) and flat_proxy_path != proxy_path:
                    try:
                        os.rename(flat_proxy_path, proxy_path)
                    except Exception:
                        proxy_path = flat_proxy_path
                        
                if symlink_path and os.path.exists(proxy_path) and not os.path.exists(symlink_path):
                    try:
                        os.symlink(proxy_path, symlink_path)
                        c["proxy_path_symlink"] = symlink_path
                    except Exception as e:
                        print(f"Warning: Failed to create symlink: {e}")
                        
                if stills_structure == "by_card":
                    still_base_path = os.path.join(stills_dir, card)
                elif stills_structure == "by_scene_take":
                    still_base_path = os.path.join(stills_dir, f"Scene_{scene}", f"Take_{take}")
                else:
                    still_base_path = stills_dir
                os.makedirs(still_base_path, exist_ok=True)
                
                if os.path.exists(proxy_path):
                    c["proxy_path"] = proxy_path
                    
                    stills = c.get("still_paths", {})
                    if not stills:
                        job_progress[job_id] = {"status": "running", "progress": 100, "description": f"Grabbing stills for {clip_name}..."}
                        
                        # 1. Grab Log (No LUT)
                        log_path = os.path.join(still_base_path, f"{proxy_basename}_Still.jpg")
                        res_log = grab_still_from_proxy(
                            proxy_path=proxy_path, still_path=log_path, duration_seconds=c["duration_seconds"],
                            start_tc=c["start_tc"], fps=c["fps"], clip_name=c["name"],
                            scene=c.get("scene", ""), take=c.get("take", ""), rating=c.get("rating", ""),
                            notes=c.get("notes", ""), lut_path=None, output_suffix="Log"
                        )
                        if res_log: stills["log"] = res_log
                        
                        # 2. Grab LUT 1
                        if clean_lut1:
                            res_lut1 = grab_still_from_proxy(
                                proxy_path=proxy_path, still_path=log_path, duration_seconds=c["duration_seconds"],
                                start_tc=c["start_tc"], fps=c["fps"], clip_name=c["name"],
                                scene=c.get("scene", ""), take=c.get("take", ""), rating=c.get("rating", ""),
                                notes=c.get("notes", ""), lut_path=clean_lut1, output_suffix="LUT1"
                            )
                            if res_lut1: stills["lut1"] = res_lut1
                            
                        # 3. Grab LUT 2
                        if clean_lut2:
                            res_lut2 = grab_still_from_proxy(
                                proxy_path=proxy_path, still_path=log_path, duration_seconds=c["duration_seconds"],
                                start_tc=c["start_tc"], fps=c["fps"], clip_name=c["name"],
                                scene=c.get("scene", ""), take=c.get("take", ""), rating=c.get("rating", ""),
                                notes=c.get("notes", ""), lut_path=clean_lut2, output_suffix="LUT2"
                            )
                            if res_lut2: stills["lut2"] = res_lut2
                            
                    if stills:
                        c["still_paths"] = stills
                        c["still_path"] = stills.get("lut1") or stills.get("log") or c.get("still_path")
                else:
                    failed_count += 1
            
        export_json(clips, metadata_path, data.get("project_metadata"), preserve_backend_paths=False)
        
        # Regenerate reports if they exist to update gallery images
        reports_dir = os.path.join(dest_dir, "reports")
        if os.path.exists(reports_dir):
            try:
                from cli.exporters import export_html_report, export_pdf_report, export_gallery_report
                export_html_report(clips, os.path.join(reports_dir, "shoot_list_report.html"), data.get("project_metadata"))
                export_pdf_report(clips, os.path.join(reports_dir, "DIT_Report.pdf"), data.get("project_metadata"))
                export_gallery_report(clips, os.path.join(reports_dir, "gallery_report.html"), data.get("project_metadata"))
            except Exception as e:
                print(f"Warning: Failed to regenerate reports after preview stills: {e}")
        
        if failed_count == 0:
            final_msg = "Transcoding completed!"
        else:
            final_msg = f"Transcoding completed ({failed_count} failed)"
            
        job_progress[job_id] = {"status": "completed", "progress": 100, "description": final_msg}
        
        # Cleanup temp LUTs
        if clean_lut1 and os.path.exists(clean_lut1) and clean_lut1 != lut:
            os.remove(clean_lut1)
        if clean_lut2 and os.path.exists(clean_lut2) and clean_lut2 != lut2:
            os.remove(clean_lut2)
            
    except Exception as e:
        print(f"Error in background transcode: {e}")
        job_progress[job_id] = {"status": "error", "progress": 0, "description": str(e)}
        # Cleanup temp LUTs on error
        try:
            if 'clean_lut1' in locals() and clean_lut1 and os.path.exists(clean_lut1) and clean_lut1 != lut:
                os.remove(clean_lut1)
            if 'clean_lut2' in locals() and clean_lut2 and os.path.exists(clean_lut2) and clean_lut2 != lut2:
                os.remove(clean_lut2)
        except:
            pass

@app.post("/api/transcode")
async def start_transcode(req: TranscodeRequest, background_tasks: BackgroundTasks):
    if req.project_type == "series" and not req.lut:
        raise HTTPException(status_code=400, detail="LUT is required for Series project type")
        
    # Save project metadata to metadata.json
    metadata_path = os.path.join(req.dest_dir, "metadata.json")
    if os.path.exists(metadata_path):
        try:
            with open(metadata_path, "r") as f:
                data = json.load(f)
            pm = data.get("project_metadata", {})
            pm["project_title"] = req.project_title or pm.get("project_title", "")
            pm["director"] = req.director or pm.get("director", "")
            pm["dop"] = req.dop or pm.get("dop", "")
            pm["loader"] = req.loader or pm.get("loader", "")
            pm["shoot_date"] = req.shoot_date or pm.get("shoot_date", "")
            pm["location"] = req.location or pm.get("location", "")
            data["project_metadata"] = pm
            with open(metadata_path, "w") as f:
                json.dump(data, f, indent=4)
        except Exception as e:
            print(f"Warning: Could not update project metadata: {e}")

    # Start background task
    job_id = f"transcode_{int(time.time())}"
    job_progress[job_id] = {"status": "running", "progress": 0, "description": "Initializing..."}
    background_tasks.add_task(
        run_transcode, 
        job_id, 
        req.dest_dir, 
        req.lut, 
        req.lut2, 
        req.engine, 
        req.project_type,
        req.rename_proxy,
        req.quality,
        req.resolution,
        req.thermal_safe,
        req.proxy_structure,
        req.stills_structure,
        req.skip_existing,
        req.selected_cards,
        req.card_lut_map
    )
    return {"job_id": job_id}

def run_preview_stills(job_id: str, dest_dir: str, lut: str, lut2: str, project_type: str, stills_structure: str, selected_cards: list, card_lut_map: dict, skip_existing: bool):
    try:
        metadata_path = os.path.join(dest_dir, "metadata.json")
        with open(metadata_path, 'r') as f:
            data = json.load(f)
            
        clips = data.get("clips", [])
        stills_dir = os.path.join(dest_dir, "stills")
        os.makedirs(stills_dir, exist_ok=True)
        
        total = len([c for c in clips if c.get("card", "") in selected_cards])
        count = 0
        
        for c in clips:
            card = c.get("card", "")
            if not card:
                ingested_path = c.get("ingested_path", "")
                if ingested_path:
                    parts = ingested_path.replace("\\", "/").split("/")
                    for i, part in enumerate(parts):
                        if part in ("ingested_raw", "ingested_audio") and i + 1 < len(parts):
                            card = parts[i+1]
                            break
                    if not card or card == "PRIVATE":
                         card = "Unknown_Card"
                else:
                    card = "Unknown_Card"
                    
            if card not in selected_cards:
                continue
                
            count += 1
            clip_name = c["name"]
            job_progress[job_id] = {"status": "running", "progress": (count/total)*100, "description": f"Grabbing stills for {clip_name}..."}
            
            pm = data.get("project_metadata", {})
            project_prefix = pm.get("project_prefix") or pm.get("project_code", "")
            clip_prefix = c.get("original_prefix", project_prefix)
            card_folder = f"{clip_prefix}_{card}" if clip_prefix and not card.startswith(clip_prefix) else card
            
            if stills_structure == "by_card":
                still_base_path = os.path.join(stills_dir, card_folder)
            else:
                still_base_path = stills_dir
            os.makedirs(still_base_path, exist_ok=True)
            
            basename = os.path.splitext(clip_name)[0]
            log_path = os.path.join(still_base_path, f"{basename}_Still.jpg")
            
            input_path = c.get("ingested_path")
            if not input_path or not os.path.exists(input_path):
                continue
                
            stills = {}
            
            res_log = grab_still_from_proxy(
                proxy_path=input_path, still_path=log_path, duration_seconds=c["duration_seconds"],
                start_tc=c["start_tc"], fps=c["fps"], clip_name=c["name"],
                scene=c.get("scene", ""), take=c.get("take", ""), rating=c.get("rating", ""),
                notes=c.get("notes", ""), lut_path=None, output_suffix="Log"
            )
            if res_log: stills["log"] = res_log
            
            card_lut = None
            if project_type == "series" and card_lut_map:
                c_lut_info = card_lut_map.get(card, {})
                if c_lut_info.get("mode") in ["selected", "custom", "manual"]:
                    card_lut = c_lut_info.get("path")
            
            lut_to_use = card_lut if card_lut else lut
            clean_lut1 = clean_ffmpeg_lut(lut_to_use, dest_dir) if lut_to_use else None
            if clean_lut1:
                res_lut1 = grab_still_from_proxy(
                    proxy_path=input_path, still_path=log_path, duration_seconds=c["duration_seconds"],
                    start_tc=c["start_tc"], fps=c["fps"], clip_name=c["name"],
                    scene=c.get("scene", ""), take=c.get("take", ""), rating=c.get("rating", ""),
                    notes=c.get("notes", ""), lut_path=clean_lut1, output_suffix="LUT1"
                )
                if res_lut1: stills["lut1"] = res_lut1
                if os.path.exists(clean_lut1) and clean_lut1 != lut_to_use:
                    try: os.remove(clean_lut1)
                    except: pass
                
            clean_lut2 = clean_ffmpeg_lut(lut2, dest_dir) if lut2 else None
            if clean_lut2:
                res_lut2 = grab_still_from_proxy(
                    proxy_path=input_path, still_path=log_path, duration_seconds=c["duration_seconds"],
                    start_tc=c["start_tc"], fps=c["fps"], clip_name=c["name"],
                    scene=c.get("scene", ""), take=c.get("take", ""), rating=c.get("rating", ""),
                    notes=c.get("notes", ""), lut_path=clean_lut2, output_suffix="LUT2"
                )
                if res_lut2: stills["lut2"] = res_lut2
                if os.path.exists(clean_lut2) and clean_lut2 != lut2:
                    try: os.remove(clean_lut2)
                    except: pass
                
            if stills:
                c["still_paths"] = stills
                c["still_path"] = stills.get("lut1") or stills.get("lut2") or stills.get("log") or log_path
                
        export_json(clips, metadata_path, data.get("project_metadata"), preserve_backend_paths=False)
        
        # Regenerate reports if they exist to update gallery images
        reports_dir = os.path.join(dest_dir, "reports")
        if os.path.exists(reports_dir):
            try:
                from cli.exporters import export_html_report, export_pdf_report, export_gallery_report
                export_html_report(clips, os.path.join(reports_dir, "shoot_list_report.html"), data.get("project_metadata"))
                export_pdf_report(clips, os.path.join(reports_dir, "DIT_Report.pdf"), data.get("project_metadata"))
                export_gallery_report(clips, os.path.join(reports_dir, "gallery_report.html"), data.get("project_metadata"))
            except Exception as e:
                print(f"Warning: Failed to regenerate reports after preview stills: {e}")
                
        job_progress[job_id] = {"status": "completed", "progress": 100, "description": "Preview Stills completed!"}
    except Exception as e:
        job_progress[job_id] = {"status": "error", "progress": 0, "description": str(e)}

@app.post("/api/transcode/preview_stills")
def start_preview_stills(req: PreviewStillsRequest, background_tasks: BackgroundTasks):
    job_id = f"stills_{int(time.time())}"
    job_progress[job_id] = {"status": "running", "progress": 0, "description": "Initializing Preview Stills..."}
    background_tasks.add_task(
        run_preview_stills, 
        job_id, 
        req.dest_dir, 
        req.lut, 
        req.lut2, 
        req.project_type,
        req.stills_structure,
        req.selected_cards,
        req.card_lut_map,
        req.skip_existing
    )
    return {"job_id": job_id}

def run_export_organized_task(job_id: str, req: FcpExportRequest):
    try:
        job_progress[job_id] = {"status": "running", "progress": 10, "description": "Preparing export data..."}
        
        metadata_path = os.path.join(req.dest_dir, "metadata.json")
        if not os.path.exists(metadata_path):
            raise Exception("metadata.json not found")
            
        with open(metadata_path, "r") as f:
            data = json.load(f)
        
        # Update project metadata with current UI values
        pm = data.get("project_metadata", {})
        pm["project_title"] = req.project_title or pm.get("project_title", "")
        pm["director"] = req.director or pm.get("director", "")
        pm["dop"] = req.dop or pm.get("dop", "")
        pm["loader"] = req.loader or pm.get("loader", "")
        pm["shoot_date"] = req.shoot_date or pm.get("shoot_date", "")
        pm["location"] = req.location or pm.get("location", "")
        data["project_metadata"] = pm
        
        if req.clips is not None:
            # Smart Merge: Only update fields that the user can edit in the UI.
            # This protects backend paths (like still_paths) from being overwritten by stale UI state.
            # Map by ID first, fallback to name
            ui_clips_map = {c.get("id") or c["name"]: c for c in req.clips}
            for c in data["clips"]:
                key = c.get("id") or c["name"]
                if key in ui_clips_map:
                    ui_clip = ui_clips_map[key]
                    c["card"] = ui_clip.get("card", c.get("card", ""))
                    c["scene"] = ui_clip.get("scene", c.get("scene", ""))
                    c["shot"] = ui_clip.get("shot", c.get("shot", ""))
                    c["isolate_shot"] = ui_clip.get("isolate_shot", c.get("isolate_shot", False))
                    c["take"] = ui_clip.get("take", c.get("take", ""))
                    c["rating"] = ui_clip.get("rating", c.get("rating", ""))
                    c["notes"] = ui_clip.get("notes", c.get("notes", ""))
                    c["is_ot"] = ui_clip.get("is_ot", c.get("is_ot", False))
        # Save back to file
        try:
            with open(metadata_path, "w") as f:
                json.dump(data, f, indent=4)
        except Exception as e:
            print(f"Warning: Could not save updated metadata during export: {e}")
            
        clips = data.get("clips", [])
        if not clips:
            raise Exception("No clips found")
            
        import shutil
        prefix = req.project_prefix or ""
        
        for c in clips:
            card = c.get("card", "")
            if not card:
                ingested_path = c.get("ingested_path", "")
                if ingested_path:
                    parts = ingested_path.replace("\\", "/").split("/")
                    for i, part in enumerate(parts):
                        if part in ("ingested_raw", "ingested_audio") and i + 1 < len(parts):
                            card = parts[i+1]
                            break
                    if not card or card == "PRIVATE":
                        card = "Unknown_Card"
                else:
                    card = "Unknown_Card"
                    
            scene = str(c.get("scene", "")).strip().replace("/", "-").replace("\\", "-")
            shot = str(c.get("shot", "")).strip().replace("/", "-").replace("\\", "-")
            isolate = c.get("isolate_shot", False)
            
            # Use original prefix if this is a moved clip, otherwise use current project's prefix
            clip_prefix = c.get("original_prefix", prefix)
            
            subfolder_parts = []
            if scene:
                scene_name = f"{clip_prefix}_Scene_{scene}" if clip_prefix else f"Scene_{scene}"
                subfolder_parts.append(scene_name)
                if shot and isolate:
                    shot_name = f"{clip_prefix}_Shot_{shot}" if clip_prefix else f"Shot_{shot}"
                    subfolder_parts.append(shot_name)
                    
            subfolder = os.path.join(*subfolder_parts) if subfolder_parts else ""
            
            card_folder = f"{clip_prefix}_{card}" if clip_prefix else card
            
            def move_file(current_path, base_dir, subfolder):
                if not current_path or not os.path.exists(current_path):
                    return current_path
                
                filename = os.path.basename(current_path)
                target_dir = os.path.join(base_dir, card_folder, subfolder)
                target_path = os.path.join(target_dir, filename)
                
                if os.path.abspath(current_path) != os.path.abspath(target_path):
                    os.makedirs(target_dir, exist_ok=True)
                    try:
                        shutil.move(current_path, target_path)
                        return target_path
                    except Exception as e:
                        print(f"Error moving {current_path} to {target_path}: {e}")
                        return current_path
                return target_path
                
            # Move RAW
            if c.get("ingested_path"):
                c["ingested_path"] = move_file(c["ingested_path"], os.path.join(req.dest_dir, "ingested_raw"), subfolder)
                
            # Move Proxy
            if c.get("proxy_path"):
                c["proxy_path"] = move_file(c["proxy_path"], os.path.join(req.dest_dir, "proxies"), subfolder)
                
            # Move Stills
            if c.get("still_paths"):
                for k, p in list(c["still_paths"].items()):
                    if p:
                        c["still_paths"][k] = move_file(p, os.path.join(req.dest_dir, "stills"), subfolder)
                # Update main still_path fallback
                if c.get("still_path"):
                    c["still_path"] = c["still_paths"].get("lut1") or c["still_paths"].get("lut2") or c["still_paths"].get("log") or c["still_path"]

        # Save metadata again since paths might have changed
        data["clips"] = clips
        try:
            with open(metadata_path, "w") as f:
                json.dump(data, f, indent=4)
        except Exception as e:
            print(f"Warning: Could not save updated metadata after folder sync: {e}")
            
        project_metadata = data.get("project_metadata", {})
            
        audio_clips = []
        audio_metadata_path = os.path.join(req.dest_dir, "audio_metadata.json")
        if os.path.exists(audio_metadata_path):
            with open(audio_metadata_path, "r") as f:
                audio_data = json.load(f)
                audio_clips = audio_data.get("clips", [])
            
        reports_dir = os.path.join(req.dest_dir, "reports")
        xml_dir = os.path.join(req.dest_dir, "export_xml")
        os.makedirs(reports_dir, exist_ok=True)
        os.makedirs(xml_dir, exist_ok=True)

        edl_path = os.path.join(xml_dir, "timeline.edl")
        export_edl(clips, edl_path)
        
        fcpxml_ok_path = os.path.join(xml_dir, "timeline_ok.fcpxml")
        export_fcpxml(clips, fcpxml_ok_path, ok_only=True, audio_clips_data=audio_clips)
        
        fcpxml_all_path = os.path.join(xml_dir, "timeline_all.fcpxml")
        export_fcpxml(clips, fcpxml_all_path, ok_only=False, audio_clips_data=audio_clips)
        
        html_path = os.path.join(reports_dir, "shoot_list_report.html")
        export_html_report(clips, html_path, project_metadata)
        
        gallery_path = os.path.join(reports_dir, "gallery_report.html")
        from cli.exporters import export_gallery_report
        export_gallery_report(clips, gallery_path, project_metadata)
        
        pdf_path = os.path.join(reports_dir, "DIT_Report.pdf")
        try:
            from cli.exporters import export_pdf_report
            export_pdf_report(clips, pdf_path, project_metadata)
        except Exception as e:
            print(f"Warning: PDF export failed: {e}")
            
        job_progress[job_id] = {"status": "completed", "progress": 100, "description": "Export completed!"}
        
    except Exception as e:
        job_progress[job_id] = {"status": "error", "progress": 0, "description": str(e)}

@app.post("/api/export_organized")
def start_export_organized(req: FcpExportRequest, background_tasks: BackgroundTasks):
    job_id = f"export_{int(time.time())}"
    job_progress[job_id] = {"status": "running", "progress": 0, "description": "Initializing Export..."}
    background_tasks.add_task(run_export_organized_task, job_id, req)
    return {"job_id": job_id}

@app.post("/api/export_fcp")
def run_export_fcp(req: ExportFCPRequest):
    metadata_path = os.path.join(req.dest_dir, "metadata.json")
    if not os.path.exists(metadata_path):
        raise HTTPException(status_code=404, detail="metadata.json not found")
        
    with open(metadata_path, "r") as f:
        data = json.load(f)
        
    clips = data.get("clips", [])
    if not clips:
        raise HTTPException(status_code=400, detail="No clips found")
        
    audio_clips = []
    audio_metadata_path = os.path.join(req.dest_dir, "audio_metadata.json")
    if os.path.exists(audio_metadata_path):
        with open(audio_metadata_path, "r") as f:
            audio_data = json.load(f)
            audio_clips = audio_data.get("clips", [])
            
    fcpxml_ok_path = os.path.join(req.target_dir, "timeline_ok.fcpxml")
    export_fcpxml(clips, fcpxml_ok_path, ok_only=True, audio_clips_data=audio_clips)
    
    fcpxml_all_path = os.path.join(req.target_dir, "timeline_all.fcpxml")
    export_fcpxml(clips, fcpxml_all_path, ok_only=False, audio_clips_data=audio_clips)
    
    return {"status": "success", "fcpxml_ok_path": fcpxml_ok_path, "fcpxml_all_path": fcpxml_all_path}

@app.post("/api/resolve")
def run_resolve(req: FcpExportRequest):
    metadata_path = os.path.join(req.dest_dir, "metadata.json")
    if os.path.exists(metadata_path) and req.clips is not None:
        try:
            with open(metadata_path, "r") as f:
                data = json.load(f)
            data["clips"] = req.clips
            with open(metadata_path, "w") as f:
                json.dump(data, f, indent=4)
        except Exception as e:
            print(f"Warning: Could not save updated metadata during resolve: {e}")

    script_path = os.path.join(get_base_path(), "resolve", "resolve_import.py")
    
    if sys.platform.startswith("darwin"):
        fuscript = "/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/MacOS/fuscript"
        if not os.path.exists(fuscript):
            fuscript = "/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Libraries/fuscript"
        if os.path.exists(fuscript):
            cmd = [fuscript, "-l", "python3", script_path, req.dest_dir]
        else:
            if getattr(sys, 'frozen', False):
                cmd = [sys.executable, "--resolve-import", req.dest_dir]
            else:
                start_app_path = os.path.join(get_base_path(), "start_app.py")
                cmd = [sys.executable, start_app_path, "--resolve-import", req.dest_dir]
    else:
        if getattr(sys, 'frozen', False):
            cmd = [sys.executable, "--resolve-import", req.dest_dir]
        else:
            start_app_path = os.path.join(get_base_path(), "start_app.py")
            cmd = [sys.executable, start_app_path, "--resolve-import", req.dest_dir]
    try:
        import subprocess
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        return {"status": "success", "output": result.stdout}
    except subprocess.CalledProcessError as e:
        err_msg = e.stderr or e.stdout or ""
        if not err_msg:
            err_msg = "Could not connect to DaVinci Resolve. Please make sure DaVinci Resolve is OPEN and running!"
        raise HTTPException(status_code=500, detail=f"Resolve import failed: {err_msg}")

class ReportActionRequest(BaseModel):
    dest_dir: str
    report_type: Optional[str] = None
    target_dir: Optional[str] = None

class SyncAutoRequest(BaseModel):
    dest_dir: str

@app.post("/api/sync/auto")
def auto_sync_audio(req: SyncAutoRequest):
    import glob
    from api.sync_engine import sync_clip
    
    metadata_path = os.path.join(req.dest_dir, "metadata.json")
    audio_dir = os.path.join(req.dest_dir, "ingested_audio")
    
    if not os.path.exists(metadata_path):
        raise HTTPException(status_code=404, detail="No clips found to sync (metadata.json missing)")
        
    wav_files = []
    for root, _, files in os.walk(audio_dir):
        for f in files:
            if f.lower().endswith(".wav"):
                wav_files.append(os.path.join(root, f))
                
    if not wav_files:
        raise HTTPException(status_code=404, detail="No WAV files found in ingested_audio")
        
    with open(metadata_path, "r") as f:
        data = json.load(f)
        clips = data.get("clips", [])
        
    synced_count = 0
    tmp_dir = os.path.join(req.dest_dir, "tmp_sync")
    
    for clip in clips:
        # Only sync video files
        if not str(clip.get("ingested_path", "")).lower().endswith((".mp4", ".mov", ".mxf")):
            continue
            
        video_path = clip.get("ingested_path")
        if not video_path or not os.path.exists(video_path):
            continue
            
        best_offset = None
        best_confidence = 0
        best_wav = None
        
        for wav in wav_files:
            offset, confidence = sync_clip(video_path, wav, tmp_dir)
            if offset is not None and confidence > best_confidence:
                best_confidence = confidence
                best_offset = offset
                best_wav = wav
                
        if best_wav and best_confidence > 0.05: # threshold
            clip["sync_audio_path"] = best_wav
            clip["sync_offset"] = best_offset
            synced_count += 1
            
    data["clips"] = clips
    with open(metadata_path, "w") as f:
        json.dump(data, f, indent=4)
        
    if os.path.exists(tmp_dir):
        import shutil
        shutil.rmtree(tmp_dir, ignore_errors=True)
        
    return {"status": "success", "synced_count": synced_count}

@app.post("/api/reports/open")
def open_report(req: ReportActionRequest):
    import subprocess
    reports_dir = os.path.join(req.dest_dir, "reports")
    if req.report_type == 'pdf':
        file_path = os.path.join(reports_dir, "DIT_Report.pdf")
    elif req.report_type == 'html_shoot':
        file_path = os.path.join(reports_dir, "shoot_list_report.html")
    elif req.report_type == 'html_gallery':
        file_path = os.path.join(reports_dir, "gallery_report.html")
    elif req.report_type == 'root_folder':
        file_path = req.dest_dir
    else:
        raise HTTPException(status_code=400, detail="Invalid report type")

    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Path not found")
        
    try:
        if sys.platform.startswith("darwin"):
            env = os.environ.copy()
            env.pop("DYLD_LIBRARY_PATH", None)
            env.pop("LD_LIBRARY_PATH", None)
            subprocess.run(["open", file_path], env=env)
        elif sys.platform.startswith("win"):
            os.startfile(file_path)
        else:
            subprocess.run(["xdg-open", file_path])
        return {"status": "success"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/reports/copy")
def copy_reports(req: ReportActionRequest):
    if not req.target_dir:
        raise HTTPException(status_code=400, detail="Target directory required")
        
    reports_dir = os.path.join(req.dest_dir, "reports")
    if not os.path.exists(reports_dir):
        raise HTTPException(status_code=404, detail="Reports directory not found")
        
    try:
        import shutil
        import re
        
        folder_name = "LoaderFlow_Reports"
        metadata_path = os.path.join(req.dest_dir, "metadata.json")
        if os.path.exists(metadata_path):
            with open(metadata_path, "r") as f:
                data = json.load(f)
                project_title = data.get("project_metadata", {}).get("project_title", "")
                if project_title:
                    clean_title = re.sub(r'[^a-zA-Z0-9_\-]', '_', project_title)
                    folder_name = f"LoaderFlow_Reports_{clean_title}"
                    
        dest_deliverables = os.path.join(req.target_dir, folder_name)
        
        # If it already exists, remove it first to overwrite
        if os.path.exists(dest_deliverables):
            shutil.rmtree(dest_deliverables)
            
        os.makedirs(dest_deliverables, exist_ok=True)
        
        shutil.copytree(reports_dir, os.path.join(dest_deliverables, "reports"))
        
        # Also copy stills for HTML report portability
        stills_dir = os.path.join(req.dest_dir, "stills")
        if os.path.exists(stills_dir):
            shutil.copytree(stills_dir, os.path.join(dest_deliverables, "stills"))
            
        # Also copy export_xml
        xml_dir = os.path.join(req.dest_dir, "export_xml")
        if os.path.exists(xml_dir):
            shutil.copytree(xml_dir, os.path.join(dest_deliverables, "export_xml"))
            
        # Copy MHL files from the root
        import glob
        mhl_files = glob.glob(os.path.join(req.dest_dir, "*.mhl"))
        for mhl_file in mhl_files:
            shutil.copy2(mhl_file, dest_deliverables)
            
        return {"status": "success", "copied_to": dest_deliverables}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/trial-status")
def get_trial_status():
    import base64
    import time
    from pathlib import Path
    
    trial_file = Path.home() / ".loaderflow_trial"
    trial_duration_days = 30
    
    try:
        if not trial_file.exists():
            # First launch, save current time
            now = time.time()
            data = json.dumps({"start": now})
            encoded = base64.b64encode(data.encode()).decode()
            trial_file.write_text(encoded)
            return {"days_remaining": trial_duration_days, "expired": False}
        else:
            # Read existing time
            encoded = trial_file.read_text().strip()
            data = json.loads(base64.b64decode(encoded).decode())
            start_time = data.get("start", 0)
            elapsed_days = (time.time() - start_time) / (24 * 3600)
            remaining = int(trial_duration_days - elapsed_days)
            
            if remaining <= 0:
                return {"days_remaining": 0, "expired": True}
            else:
                return {"days_remaining": remaining, "expired": False}
    except Exception as e:
        print(f"Error checking trial status: {e}")
        # For a soft lock, just return expired to be safe if they corrupted the file
        return {"days_remaining": 0, "expired": True}

@app.get("/api/luts/status")
def get_lut_status():
    base_dir = os.path.expanduser("~/Movies/LoaderFlow_LUTs")
    if not os.path.exists(base_dir):
        return {"status": "missing_base_dir"}
    
    status = {}
    for brand in ["ARRI", "BLACKMAGIC", "RED", "SONY", "Custom"]:
        brand_dir = os.path.join(base_dir, brand)
        if os.path.exists(brand_dir):
            allowed_exts = (".cube", ".dat", ".3dl")
            luts = [f for f in os.listdir(brand_dir) if f.lower().endswith(allowed_exts)]
            status[brand] = len(luts)
        else:
            status[brand] = 0
            
    return {"status": "ok", "counts": status}

@app.post("/api/luts/open_folder")
def open_lut_folder():
    base_dir = os.path.expanduser("~/Movies/LoaderFlow_LUTs")
    if not os.path.exists(base_dir):
        init_lut_directories()
        
    import subprocess
    try:
        if sys.platform == "darwin":
            subprocess.run(["open", base_dir])
        elif sys.platform == "win32":
            os.startfile(base_dir)
        else:
            subprocess.run(["xdg-open", base_dir])
        return {"success": True}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/file")
def get_file(path: str):
    from fastapi.responses import FileResponse
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(path)

@app.get("/api/workspace/{b64_dest_dir}/{rest_of_path:path}")
def serve_workspace_file(b64_dest_dir: str, rest_of_path: str):
    import base64
    from fastapi.responses import FileResponse
    try:
        # Add padding back if it was stripped
        pad = len(b64_dest_dir) % 4
        if pad:
            b64_dest_dir += "=" * (4 - pad)
        dest_dir = base64.urlsafe_b64decode(b64_dest_dir).decode("utf-8")
        file_path = os.path.join(dest_dir, rest_of_path)
        if not os.path.exists(file_path):
            raise HTTPException(status_code=404, detail="File not found")
        return FileResponse(file_path)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid workspace path: {str(e)}")

frontend_dist = os.path.join(get_base_path(), "frontend", "dist")
if os.path.exists(frontend_dist):
    from fastapi.responses import FileResponse
    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.responses import Response
    
    class NoCacheMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request, call_next):
            response = await call_next(request)
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
            return response
    
    app.add_middleware(NoCacheMiddleware)
    
    @app.get("/")
    async def serve_index():
        return FileResponse(os.path.join(frontend_dist, "index.html"), headers={"Cache-Control": "no-cache, no-store, must-revalidate"})
    
    # Mount the rest of the dist folder (assets, etc.)
    app.mount("/", StaticFiles(directory=frontend_dist, html=False), name="static")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("api.main:app", host="127.0.0.1", port=8000, reload=True)
