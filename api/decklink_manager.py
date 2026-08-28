import os
import sys
import json
import subprocess
import threading
import logging
import base64
from typing import Optional, Dict, Any, List
from fastapi import APIRouter, HTTPException, Body, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

logger = logging.getLogger("decklink")
router = APIRouter(prefix="/api/decklink", tags=["decklink"])

# Path to the compiled native binary
ENGINE_BIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "native", "decklink", "decklink_output_engine")

class StartDeckLinkRequest(BaseModel):
    device_index: int = 0
    display_mode: str = "1080p25"

class DeckLinkState:
    def __init__(self):
        self.process: Optional[subprocess.Popen] = None
        self.active_device_index: Optional[int] = None
        self.active_mode: Optional[str] = None
        self.is_streaming: bool = False
        self.lock = threading.Lock()
        self.last_frame_time: float = 0

state = DeckLinkState()

def get_engine_binary() -> str:
    # 1. Check PyInstaller extracted directory (_MEIPASS)
    if hasattr(sys, '_MEIPASS'):
        cand = os.path.join(sys._MEIPASS, "native", "decklink", "decklink_output_engine")
        if os.path.exists(cand):
            return cand
            
    # 2. Check MacOS app bundle Resources/Frameworks/MacOS relative to sys.executable
    exe_dir = os.path.dirname(sys.executable)
    for sub in [
        os.path.join(exe_dir, "native", "decklink", "decklink_output_engine"),
        os.path.join(exe_dir, "..", "Resources", "native", "decklink", "decklink_output_engine"),
        os.path.join(exe_dir, "..", "native", "decklink", "decklink_output_engine")
    ]:
        if os.path.exists(sub):
            return os.path.abspath(sub)
            
    # 3. Check development repo directory
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cand_dev = os.path.join(base_dir, "native", "decklink", "decklink_output_engine")
    if os.path.exists(cand_dev):
        return cand_dev
        
    # 4. Fallback compile on the fly in development if source exists
    native_dir = os.path.join(base_dir, "native", "decklink")
    if os.path.exists(native_dir) and os.path.exists(os.path.join(native_dir, "Makefile")):
        try:
            subprocess.run(["make", "-C", native_dir], capture_output=True, check=True)
            if os.path.exists(cand_dev):
                return cand_dev
        except Exception as e:
            logger.error(f"Failed to auto-compile decklink engine: {e}")
            
    return ENGINE_BIN

@router.get("/devices")
async def get_decklink_devices():
    """Enumerate all connected Blackmagic DeckLink devices."""
    bin_path = get_engine_binary()
    if not os.path.exists(bin_path):
        return {"ok": False, "error": "DeckLink engine binary not compiled.", "devices": []}

    try:
        res = subprocess.run([bin_path, "--list"], capture_output=True, text=True, timeout=5)
        if res.returncode != 0:
            return {"ok": False, "error": res.stderr.strip() or "Failed to list devices", "devices": []}
        
        devices = json.loads(res.stdout)
        return {
            "ok": True,
            "devices": devices,
            "active_session": {
                "is_streaming": state.is_streaming,
                "device_index": state.active_device_index,
                "display_mode": state.active_mode
            } if state.is_streaming else None
        }
    except Exception as e:
        logger.exception("Error listing DeckLink devices")
        return {"ok": False, "error": str(e), "devices": []}

@router.post("/start")
async def start_decklink_stream(req: StartDeckLinkRequest):
    """Start real-time SDI output stream on selected DeckLink card."""
    bin_path = get_engine_binary()
    if not os.path.exists(bin_path):
        raise HTTPException(status_code=500, detail="DeckLink engine binary missing.")

    with state.lock:
        if state.is_streaming and state.process:
            # Stop existing session first
            try:
                state.process.stdin.close()
                state.process.terminate()
                state.process.wait(timeout=2)
            except Exception:
                state.process.kill()
            state.process = None
            state.is_streaming = False

        cmd = [bin_path, "--stream", str(req.device_index), req.display_mode]
        logger.info(f"Starting DeckLink engine: {' '.join(cmd)}")

        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0
            )

            # Wait for READY signal
            ready = False
            for _ in range(30):
                line = proc.stdout.readline().decode('utf-8', errors='ignore').strip()
                if "READY" in line:
                    ready = True
                    break
                if proc.poll() is not None:
                    err = proc.stderr.read().decode('utf-8', errors='ignore')
                    raise RuntimeError(f"DeckLink engine exited prematurely: {err}")

            if not ready:
                proc.kill()
                raise RuntimeError("DeckLink engine timed out waiting for READY.")

            state.process = proc
            state.active_device_index = req.device_index
            state.active_mode = req.display_mode
            state.is_streaming = True

            return {
                "ok": True,
                "status": "active",
                "device_index": req.device_index,
                "display_mode": req.display_mode
            }
        except Exception as e:
            logger.exception("Failed to start DeckLink output")
            raise HTTPException(status_code=500, detail=str(e))

@router.websocket("/ws")
async def decklink_websocket_stream(websocket: WebSocket):
    """Zero-overhead WebSocket binary stream for 60/25/24 FPS smooth DeckLink SDI playback."""
    await websocket.accept()
    expected_size = 1920 * 1080 * 4
    try:
        while True:
            data = await websocket.receive_bytes()
            if len(data) == expected_size and state.is_streaming and state.process and state.process.stdin:
                state.process.stdin.write(data)
                state.process.stdin.flush()
    except (WebSocketDisconnect, Exception):
        pass

@router.post("/push_frame")
async def push_decklink_frame(request: Request):
    """Push raw 1920x1080 RGBA binary pixel buffer to active DeckLink SDI output."""
    if not state.is_streaming or not state.process or not state.process.stdin:
        return {"ok": False, "error": "DeckLink SDI output is not running"}

    try:
        body = await request.body()
        expected_size = 1920 * 1080 * 4  # 8,294,400 bytes for 1080p RGBA
        
        if len(body) != expected_size:
            # Maybe sent as JSON base64
            if body.startswith(b'{'):
                data = json.loads(body.decode('utf-8'))
                if "data" in data:
                    raw_b64 = data["data"]
                    if "," in raw_b64:
                        raw_b64 = raw_b64.split(",", 1)[1]
                    body = base64.b64decode(raw_b64)

        if len(body) == expected_size:
            state.process.stdin.write(body)
            state.process.stdin.flush()
            return {"ok": True}
        else:
            return {"ok": False, "error": f"Invalid frame size: {len(body)} (expected {expected_size})"}
    except Exception as e:
        logger.error(f"Error pushing frame to DeckLink: {e}")
        return {"ok": False, "error": str(e)}

@router.post("/stop")
async def stop_decklink_stream():
    """Stop active DeckLink SDI output session and release hardware port."""
    with state.lock:
        if state.process:
            try:
                state.process.stdin.close()
                state.process.terminate()
                state.process.wait(timeout=2)
            except Exception:
                try:
                    state.process.kill()
                except:
                    pass
            state.process = None

        state.is_streaming = False
        state.active_device_index = None
        state.active_mode = None

        return {"ok": True, "status": "stopped"}

@router.get("/status")
async def get_decklink_status():
    """Get status of active DeckLink SDI streaming session."""
    return {
        "ok": True,
        "is_streaming": state.is_streaming,
        "device_index": state.active_device_index,
        "display_mode": state.active_mode
    }
