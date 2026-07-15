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

def get_base_path():
    if getattr(sys, 'frozen', False):
        return sys._MEIPASS
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Add project root to path
sys.path.append(get_base_path())

from cli.utils import add_ffmpeg_to_path, generate_proxy_filename, clean_ffmpeg_lut
from cli.ingest import scan_and_ingest
from cli.transcoder import transcode_video, grab_still_from_proxy
from cli.exporters import export_json, export_edl, export_html_report

app = FastAPI(title="LoaderFlow API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Ensure FFmpeg is available
add_ffmpeg_to_path()

# Models
class PathRequest(BaseModel):
    path: str

class IngestRequest(BaseModel):
    src_dir: str
    dest_dir: str
    project_title: Optional[str] = None
    director: Optional[str] = None
    dop: Optional[str] = None
    loader: Optional[str] = None
    shoot_date: Optional[str] = None
    location: Optional[str] = None

class TranscodeRequest(BaseModel):
    dest_dir: str
    lut: Optional[str] = None
    lut2: Optional[str] = None
    engine: str = "ffmpeg"
    project_title: Optional[str] = None
    director: Optional[str] = None
    dop: Optional[str] = None
    loader: Optional[str] = None
    shoot_date: Optional[str] = None
    location: Optional[str] = None
    rename_proxy: bool = False
    quality: str = "proxy"

class ExportRequest(BaseModel):
    dest_dir: str

class TagRequest(BaseModel):
    dest_dir: str
    clip: str
    card: Optional[str] = None
    scene: Optional[str] = None
    shot: Optional[str] = None
    take: Optional[str] = None
    rating: Optional[str] = None
    notes: Optional[str] = None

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
                        if state.get("status") in ["completed", "error"]:
                            break
                    await asyncio.sleep(0.5)
    except WebSocketDisconnect:
        pass

def run_ingest(job_id: str, src_dir: str, dest_dir: str, project_metadata: dict = None):
    job_progress[job_id] = {"status": "running", "progress": 0, "description": "Starting ingest..."}
    try:
        def progress_cb(filename, current, total, phase):
            percent_per_file = 100 / total
            copied_percent = (current - 1) * percent_per_file
            if phase == "copying":
                p = copied_percent + (percent_per_file * 0.5)
                desc = f"Copying {filename} ({current}/{total})"
            else:
                p = current * percent_per_file
                desc = f"Analyzing {filename} ({current}/{total})"
            
            job_progress[job_id] = {"status": "running", "progress": p, "description": desc}

        clips = scan_and_ingest(src_dir, dest_dir, progress_cb)
        if clips:
            metadata_path = os.path.join(dest_dir, "metadata.json")
            export_json(clips, metadata_path, project_metadata)
            job_progress[job_id] = {"status": "completed", "progress": 100, "description": "Ingestion complete!", "clips_count": len(clips)}
        else:
            job_progress[job_id] = {"status": "error", "progress": 0, "description": "No video clips found."}
    except Exception as e:
        job_progress[job_id] = {"status": "error", "progress": 0, "description": str(e)}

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
    job_id = str(uuid.uuid4())
    pm = {
        "project_title": req.project_title or "",
        "director": req.director or "",
        "dop": req.dop or "",
        "loader": req.loader or "",
        "shoot_date": req.shoot_date or "",
        "location": req.location or ""
    }
    background_tasks.add_task(run_ingest, job_id, req.src_dir, req.dest_dir, pm)
    return {"job_id": job_id}

@app.get("/api/metadata")
def get_metadata(dest_dir: str):
    metadata_path = os.path.join(dest_dir, "metadata.json")
    if not os.path.exists(metadata_path):
        raise HTTPException(status_code=404, detail="metadata.json not found")
    with open(metadata_path, "r") as f:
        return json.load(f)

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
                
                clips = data.get("clips", [])
                for clip in clips:
                    # Enrich clip with folder location and project metadata
                    clip["folder_location"] = root_dir
                    clip["shoot_date"] = shoot_date
                    clip["project_title"] = project_title
                    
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
        if c["name"] == req.clip or os.path.basename(c["name"]) == req.clip:
            if req.card is not None: c["card"] = req.card
            if req.scene is not None: c["scene"] = req.scene
            if req.shot is not None: c["shot"] = req.shot
            if req.take is not None: c["take"] = req.take
            if req.rating is not None: c["rating"] = req.rating.upper()
            if req.notes is not None: c["notes"] = req.notes
            found = True
            break
            
    if not found:
        raise HTTPException(status_code=404, detail="Clip not found")
        
    export_json(clips, metadata_path)
    return {"status": "success"}



def run_transcode(job_id: str, dest_dir: str, lut: str = None, lut2: str = None, engine: str = "ffmpeg", rename_proxy: bool = False, quality: str = "proxy"):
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
                proxy_basename = generate_proxy_filename(c, rename_proxy)
                proxy_path = os.path.join(proxy_dir, f"{proxy_basename}.mov")
                still_path = os.path.join(stills_dir, f"{proxy_basename}_Still.jpg")
                
                p_base = (idx / len(clips)) * 100
                
                job_progress[job_id] = {"status": "running", "progress": p_base, "description": f"Transcoding {clip_name} to {quality.upper()}..."}
                success = transcode_video(c["ingested_path"], proxy_path, quality)
                if success:
                    c["proxy_path"] = proxy_path
                    job_progress[job_id] = {"status": "running", "progress": p_base + (100/len(clips)*0.5), "description": f"Grabbing stills for {clip_name}..."}
                    
                    stills = {}
                    
                    # 1. Grab Log (No LUT)
                    log_path = os.path.join(stills_dir, f"{proxy_basename}_Still.jpg")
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
                    cmd = [fuscript, "-l", "python3", script_path, dest_dir]
                else:
                    if getattr(sys, 'frozen', False):
                        cmd = [sys.executable, "--resolve-transcode", dest_dir]
                    else:
                        start_app_path = os.path.join(get_base_path(), "start_app.py")
                        cmd = [sys.executable, start_app_path, "--resolve-transcode", dest_dir]
            else:
                if getattr(sys, 'frozen', False):
                    cmd = [sys.executable, "--resolve-transcode", dest_dir]
                else:
                    start_app_path = os.path.join(get_base_path(), "start_app.py")
                    cmd = [sys.executable, start_app_path, "--resolve-transcode", dest_dir]
                    
            if rename_proxy:
                cmd.append("--rename")
            cmd.extend(["--quality", quality])
                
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
                proxy_path = os.path.join(proxy_dir, f"{proxy_basename}.mov")
                still_path = os.path.join(stills_dir, f"{proxy_basename}_Still.jpg")
                
                if os.path.exists(proxy_path):
                    c["proxy_path"] = proxy_path
                    job_progress[job_id] = {"status": "running", "progress": 100, "description": f"Grabbing stills for {clip_name}..."}
                    
                    stills = {}
                    
                    # 1. Grab Log (No LUT)
                    log_path = os.path.join(stills_dir, f"{proxy_basename}_Still.jpg")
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
            
        export_json(clips, metadata_path, data.get("project_metadata"))
        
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
    # Save project metadata to metadata.json
    metadata_path = os.path.join(req.dest_dir, "metadata.json")
    if os.path.exists(metadata_path):
        try:
            with open(metadata_path, "r") as f:
                data = json.load(f)
            data["project_metadata"] = {
                "project_title": req.project_title or "",
                "director": req.director or "",
                "dop": req.dop or "",
                "loader": req.loader or "",
                "shoot_date": req.shoot_date or "",
                "location": req.location or ""
            }
            with open(metadata_path, "w") as f:
                json.dump(data, f, indent=4)
        except Exception as e:
            print(f"Warning: Could not update project metadata: {e}")

    import uuid
    job_id = str(uuid.uuid4())
    background_tasks.add_task(run_transcode, job_id, req.dest_dir, req.lut, req.lut2, req.engine, req.rename_proxy, req.quality)
    return {"job_id": job_id}

@app.post("/api/export")
def run_export(req: ExportRequest):
    metadata_path = os.path.join(req.dest_dir, "metadata.json")
    if not os.path.exists(metadata_path):
        raise HTTPException(status_code=404, detail="metadata.json not found")
        
    with open(metadata_path, "r") as f:
        data = json.load(f)
        
    clips = data.get("clips", [])
    if not clips:
        raise HTTPException(status_code=400, detail="No clips found")
        
    project_metadata = data.get("project_metadata", {})
        
    edl_path = os.path.join(req.dest_dir, "timeline.edl")
    export_edl(clips, edl_path)
    
    html_path = os.path.join(req.dest_dir, "shoot_list_report.html")
    export_html_report(clips, html_path, project_metadata)
    
    gallery_path = os.path.join(req.dest_dir, "gallery_report.html")
    from cli.exporters import export_gallery_report
    export_gallery_report(clips, gallery_path, project_metadata)
    
    return {"status": "success", "edl_path": edl_path, "html_path": html_path, "gallery_path": gallery_path}

@app.post("/api/resolve")
def run_resolve(req: ExportRequest):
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
        dest_dir = base64.urlsafe_b64decode(b64_dest_dir).decode("utf-8")
        file_path = os.path.join(dest_dir, rest_of_path)
        if not os.path.exists(file_path):
            raise HTTPException(status_code=404, detail="File not found")
        return FileResponse(file_path)
    except Exception as e:
        raise HTTPException(status_code=400, detail="Invalid workspace path")

frontend_dist = os.path.join(get_base_path(), "frontend", "dist")
if os.path.exists(frontend_dist):
    app.mount("/", StaticFiles(directory=frontend_dist, html=True), name="static")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("api.main:app", host="127.0.0.1", port=8000, reload=True)
