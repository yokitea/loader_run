"""DaVinci Resolve integration: status and the import job."""

from fastapi import APIRouter
import os
import sys
from fastapi import HTTPException
from api.paths import get_base_path
from api.metadata_io import load_metadata_safe, save_metadata_atomic
from api.models import FcpExportRequest
import logging

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/api/resolve/status")
def check_resolve_status():
    import subprocess
    import sys
    is_running = False
    try:
        if sys.platform.startswith("win"):
            output = subprocess.check_output('tasklist | findstr /I "Resolve.exe"', shell=True, text=True)
            if "Resolve.exe" in output:
                is_running = True
        else:
            output = subprocess.check_output(['pgrep', '-x', 'Resolve'], text=True)
            if output.strip():
                is_running = True
    except subprocess.CalledProcessError:
        is_running = False
    except Exception as e:
        print(f"Error checking Resolve status: {e}")
        is_running = False
        
    return {"is_running": is_running}

@router.post("/api/resolve")
def run_resolve(req: FcpExportRequest):
    metadata_path = os.path.join(req.dest_dir, "metadata.json")
    if os.path.exists(metadata_path) and req.clips is not None:
        try:
            data = load_metadata_safe(req.dest_dir, "metadata.json")
            data["clips"] = req.clips
            save_metadata_atomic(req.dest_dir, data, "metadata.json")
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
