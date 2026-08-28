"""
DeckLink Manager — LoaderFlow Studio
=====================================
Pipeline yang BENAR untuk broadcast monitor output:

  [Proxy .mov / .mp4]
        │
        ▼
  [FFmpeg] ─→ rawvideo pipe (RGBA 1920×1080) ─→ [decklink_output_engine] ─→ [SDI out]

Mengapa pendekatan sebelumnya salah:
  - gl.readPixels() = GPU→CPU = 30-80ms per frame (terlalu lambat untuk 25fps)
  - Mengirim 8.3MB via WebSocket + Python → STDIN menambah 3 hop latency
  - Arsitektur ini BYPASS browser sepenuhnya — FFmpeg langsung baca file media
"""

import os
import sys
import json
import shutil
import subprocess
import threading
import time
import logging
from typing import Optional
from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

logger = logging.getLogger("decklink")
router = APIRouter(prefix="/api/decklink", tags=["decklink"])

ENGINE_BIN = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "native", "decklink", "decklink_output_engine"
)

class StartDeckLinkRequest(BaseModel):
    device_index: int = 0
    display_mode: str = "1080p25"
    # FFmpeg-native mode: langsung baca file ini dari disk
    video_path: Optional[str] = None
    # CDL parameters untuk live grade (optional — bila None, pass-through)
    cdl_slope: Optional[list] = None   # [r, g, b]
    cdl_offset: Optional[list] = None  # [r, g, b]
    cdl_power: Optional[list] = None   # [r, g, b]
    lut_path: Optional[str] = None
    lut_mix: float = 1.0
    loop: bool = True
    start_time: float = 0.0

class DeckLinkState:
    def __init__(self):
        self.engine_proc: Optional[subprocess.Popen] = None
        self.ffmpeg_proc: Optional[subprocess.Popen] = None
        self.active_device_index: Optional[int] = None
        self.active_mode: Optional[str] = None
        self.is_streaming: bool = False
        self.is_paused: bool = False
        self.lock = threading.Lock()
        self.video_path: Optional[str] = None
        self.loop: bool = True
        self._pipe_thread: Optional[threading.Thread] = None
        # CDL/LUT state — disimpan agar bisa di-replay saat restart FFmpeg
        self.cdl_slope: Optional[list] = None
        self.cdl_offset: Optional[list] = None
        self.cdl_power: Optional[list] = None
        self.cdl_saturation: float = 1.0
        self.cdl_exposure: float = 0.0
        self.lut_path: Optional[str] = None
        self.lut_mix: float = 1.0
        self.last_known_time: float = 0.0  # posisi video terakhir dari frontend

state = DeckLinkState()

def get_engine_binary() -> str:
    if hasattr(sys, '_MEIPASS'):
        cand = os.path.join(sys._MEIPASS, "native", "decklink", "decklink_output_engine")
        if os.path.exists(cand):
            return cand

    exe_dir = os.path.dirname(sys.executable)
    for sub in [
        os.path.join(exe_dir, "native", "decklink", "decklink_output_engine"),
        os.path.join(exe_dir, "..", "Resources", "native", "decklink", "decklink_output_engine"),
        os.path.join(exe_dir, "..", "native", "decklink", "decklink_output_engine")
    ]:
        if os.path.exists(sub):
            return os.path.abspath(sub)

    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cand_dev = os.path.join(base_dir, "native", "decklink", "decklink_output_engine")
    if os.path.exists(cand_dev):
        return cand_dev

    native_dir = os.path.join(base_dir, "native", "decklink")
    if os.path.exists(native_dir) and os.path.exists(os.path.join(native_dir, "Makefile")):
        try:
            subprocess.run(["make", "-C", native_dir], capture_output=True, check=True)
            if os.path.exists(cand_dev):
                return cand_dev
        except Exception as e:
            logger.error(f"Failed to auto-compile decklink engine: {e}")

    return ENGINE_BIN

def _get_ffmpeg() -> str:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        return ffmpeg
    for cand in ["/usr/local/bin/ffmpeg", "/opt/homebrew/bin/ffmpeg", "/usr/bin/ffmpeg"]:
        if os.path.exists(cand):
            return cand
    return "ffmpeg"

def _display_mode_to_fps(mode: str) -> str:
    """Map display mode string ke ffmpeg framerate."""
    mapping = {
        "1080p2398": "24000/1001",
        "1080p24": "24",
        "1080p25": "25",
        "1080p2997": "30000/1001",
        "1080p30": "30",
        "1080p50": "50",
        "1080p5994": "60000/1001",
        "1080p60": "60",
    }
    return mapping.get(mode, "25")

def _build_ffmpeg_cmd(video_path: str, display_mode: str, req: StartDeckLinkRequest) -> list:
    """
    Bangun command FFmpeg yang menghasilkan raw RGBA 1920×1080 ke stdout.
    FFmpeg mengurus: decode → scale → fps → CDL grade → LUT → rawvideo output.
    """
    fps = _display_mode_to_fps(display_mode)
    ffmpeg = _get_ffmpeg()

    # Base command with -re for native framerate throttle
    if req.loop:
        # stream_loop -1 with -re after loop flag for native rate
        cmd = [ffmpeg, "-hide_banner", "-loglevel", "warning",
               "-stream_loop", "-1"]
        if req.start_time and req.start_time > 0:
            cmd += ["-ss", str(req.start_time)]
        cmd += ["-re", "-i", video_path]
    else:
        cmd = [ffmpeg, "-hide_banner", "-loglevel", "warning"]
        if req.start_time and req.start_time > 0:
            cmd += ["-ss", str(req.start_time)]
        cmd += ["-re", "-i", video_path]

    # Build filtergraph
    filters = []

    # Scale ke 1920×1080, pad letterbox kalau perlu
    filters.append("scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2")

    # Framerate target
    filters.append(f"fps={fps}")

    # CDL grade jika ada (slope/offset/power)
    if req.cdl_slope and req.cdl_offset and req.cdl_power:
        rs, gs, bs = req.cdl_slope
        ro, go, bo = req.cdl_offset
        rp, gp, bp = req.cdl_power
        filters.append(
            f"colorchannelmixer={rs}:0:0:0:{ro}:"
            f"0:{gs}:0:0:{go}:"
            f"0:0:{bs}:0:{bo}"
        )

    # LUT jika ada
    if req.lut_path and os.path.exists(req.lut_path):
        lut_escaped = req.lut_path.replace("\\", "/").replace(":", "\\:")
        if req.lut_mix and req.lut_mix < 1.0:
            filters.append(f"split[orig][lutinput]")
            filters.append(f"[lutinput]lut3d='{lut_escaped}'[graded]")
            filters.append(f"[orig][graded]blend=all_expr='A*{1.0 - req.lut_mix}+B*{req.lut_mix}'")
        else:
            filters.append(f"lut3d='{lut_escaped}'")

    filter_str = ",".join(filters)
    cmd += ["-vf", filter_str]

    # Output: raw RGBA ke stdout
    cmd += [
        "-f", "rawvideo",
        "-pix_fmt", "rgba",
        "-an",           # no audio
        "pipe:1"
    ]

    return cmd

def _stop_ffmpeg_only():
    """Hentikan HANYA FFmpeg — engine tetap hidup, last frame di-hold di broadcast monitor."""
    proc = state.ffmpeg_proc
    if proc:
        try:
            proc.terminate()
            proc.wait(timeout=1)
        except Exception:
            try: proc.kill()
            except: pass
        state.ffmpeg_proc = None
        logger.info("[DeckLink] FFmpeg stopped (engine still running)")

def _restart_ffmpeg_only(seek_time: float = 0.0):
    """
    Restart FFmpeg saja (tidak menyentuh engine).
    Digunakan untuk: seek, update_grade, play setelah pause.
    CDL/LUT diambil dari state.cdl_* yang sudah tersimpan.
    """
    if not state.video_path or not state.engine_proc:
        return

    _stop_ffmpeg_only()

    # Rebuild request dari state tersimpan
    req = StartDeckLinkRequest(
        device_index=state.active_device_index or 0,
        display_mode=state.active_mode or "1080p25",
        video_path=state.video_path,
        loop=state.loop,
        start_time=seek_time,
        cdl_slope=state.cdl_slope,
        cdl_offset=state.cdl_offset,
        cdl_power=state.cdl_power,
        lut_path=state.lut_path,
        lut_mix=state.lut_mix,
    )

    ffmpeg_cmd = _build_ffmpeg_cmd(state.video_path, state.active_mode or "1080p25", req)
    logger.info(f"[DeckLink] Restarting FFmpeg: {' '.join(ffmpeg_cmd)}")

    ffmpeg_proc = subprocess.Popen(
        ffmpeg_cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=0
    )
    state.ffmpeg_proc = ffmpeg_proc
    state.is_paused = False

    pipe_thread = threading.Thread(
        target=_pipe_ffmpeg_to_engine_thread,
        daemon=True,
        name="decklink-pipe"
    )
    pipe_thread.start()
    state._pipe_thread = pipe_thread

def _pipe_ffmpeg_to_engine_thread():
    """
    Thread: pipe output FFmpeg (rawvideo RGBA) ke stdin engine.
    Jalan terus sampai state.is_streaming = False.
    """
    chunk_size = 1024 * 64  # 64KB per read

    while state.is_streaming:
        ffmpeg = state.ffmpeg_proc
        engine = state.engine_proc
        if not ffmpeg or not engine:
            time.sleep(0.05)
            continue

        try:
            chunk = ffmpeg.stdout.read(chunk_size)
            if not chunk:
                # FFmpeg habis (video selesai, tidak loop)
                logger.info("[DeckLink] FFmpeg stream ended")
                # Tampilkan frame terakhir terus (hold) — jangan matikan engine
                time.sleep(0.04)
                continue

            engine.stdin.write(chunk)
            engine.stdin.flush()
        except (BrokenPipeError, OSError) as e:
            logger.warning(f"[DeckLink] Pipe error: {e}")
            break
        except Exception as e:
            logger.error(f"[DeckLink] Pipe thread error: {e}")
            break

    logger.info("[DeckLink] Pipe thread exited")

def _stop_all_procs():
    """Hentikan engine + ffmpeg secara paksa."""
    for attr, name in [("engine_proc", "engine"), ("ffmpeg_proc", "ffmpeg")]:
        proc = getattr(state, attr)
        if proc:
            try:
                proc.stdin.close() if hasattr(proc, 'stdin') and proc.stdin else None
            except Exception:
                pass
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            setattr(state, attr, None)
            logger.info(f"[DeckLink] {name} stopped")

    state.is_streaming = False
    state.is_paused = False
    state.video_path = None
    state.last_known_time = 0.0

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
                "display_mode": state.active_mode,
                "video_path": state.video_path,
            } if state.is_streaming else None
        }
    except Exception as e:
        logger.exception("Error listing DeckLink devices")
        return {"ok": False, "error": str(e), "devices": []}

@router.post("/start")
async def start_decklink_stream(req: StartDeckLinkRequest):
    """
    Start DeckLink SDI output stream.

    Mode 1 — FFmpeg Native (Recommended, FAST):
      Kirim video_path → FFmpeg langsung decode & pipe ke engine
      Zero browser overhead, penuh framerate hardware.

    Mode 2 — WebSocket Push (Legacy fallback):
      Frame dikirim dari browser WebGL readPixels via /api/decklink/ws
      Lebih lambat tapi tetap tersedia untuk still frame / CDL preview.
    """
    bin_path = get_engine_binary()
    if not os.path.exists(bin_path):
        raise HTTPException(status_code=500, detail="DeckLink engine binary missing.")

    with state.lock:
        # Stop sesi lama jika ada
        _stop_all_procs()
        time.sleep(0.1)

        # Jalankan engine
        # --noflip: FFmpeg native mode output frames top-to-bottom (no WebGL flip needed)
        # Default (WebSocket push): WebGL readPixels is bottom-to-top, flip required
        use_noflip = bool(req.video_path and os.path.exists(req.video_path))
        cmd_engine = [bin_path, "--stream", str(req.device_index), req.display_mode]
        if use_noflip:
            cmd_engine.append("--noflip")
        logger.info(f"[DeckLink] Starting engine: {' '.join(cmd_engine)}")

        try:
            engine_proc = subprocess.Popen(
                cmd_engine,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0
            )

            # Tunggu READY signal
            ready = False
            for _ in range(30):
                line = engine_proc.stdout.readline().decode('utf-8', errors='ignore').strip()
                if "READY" in line:
                    ready = True
                    break
                if engine_proc.poll() is not None:
                    err = engine_proc.stderr.read().decode('utf-8', errors='ignore')
                    raise RuntimeError(f"DeckLink engine exited prematurely: {err}")

            if not ready:
                engine_proc.kill()
                raise RuntimeError("DeckLink engine timed out waiting for READY.")

            state.engine_proc = engine_proc
            state.active_device_index = req.device_index
            state.active_mode = req.display_mode
            state.is_streaming = True

            # Mode FFmpeg Native — jalankan FFmpeg dan pipe ke engine
            if req.video_path and os.path.exists(req.video_path):
                state.video_path = req.video_path
                state.loop = req.loop

                ffmpeg_cmd = _build_ffmpeg_cmd(req.video_path, req.display_mode, req)
                logger.info(f"[DeckLink] FFmpeg native: {' '.join(ffmpeg_cmd)}")

                ffmpeg_proc = subprocess.Popen(
                    ffmpeg_cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    bufsize=0
                )
                state.ffmpeg_proc = ffmpeg_proc

                # Mulai thread pipe
                pipe_thread = threading.Thread(
                    target=_pipe_ffmpeg_to_engine_thread,
                    daemon=True,
                    name="decklink-pipe"
                )
                pipe_thread.start()
                state._pipe_thread = pipe_thread

                return {
                    "ok": True,
                    "status": "active",
                    "mode": "ffmpeg_native",
                    "device_index": req.device_index,
                    "display_mode": req.display_mode,
                    "video_path": req.video_path,
                    "fps": _display_mode_to_fps(req.display_mode)
                }
            else:
                # Mode WebSocket Push — engine siap, browser kirim frame via /ws
                return {
                    "ok": True,
                    "status": "active",
                    "mode": "websocket_push",
                    "device_index": req.device_index,
                    "display_mode": req.display_mode
                }

        except Exception as e:
            logger.exception("Failed to start DeckLink output")
            _stop_all_procs()
            raise HTTPException(status_code=500, detail=str(e))

@router.post("/seek")
async def decklink_seek(request: Request):
    """
    Seek ke posisi baru. FFmpeg di-restart dari timestamp baru, CDL/LUT dipertahankan.
    """
    body = await request.json()
    seek_time = float(body.get("time", 0))

    with state.lock:
        if not state.is_streaming or not state.engine_proc:
            return {"ok": False, "error": "Not streaming"}
        if not state.video_path:
            return {"ok": False, "error": "Not in FFmpeg native mode"}

        state.last_known_time = seek_time
        _restart_ffmpeg_only(seek_time)
        return {"ok": True, "seek_time": seek_time}


@router.post("/pause")
async def decklink_pause(request: Request):
    """
    Pause: matikan FFmpeg. Engine tetap hidup dan hold last frame.
    """
    body = await request.json()
    current_time = float(body.get("time", state.last_known_time))

    with state.lock:
        if not state.is_streaming or not state.engine_proc:
            return {"ok": False, "error": "Not streaming"}

        state.last_known_time = current_time
        _stop_ffmpeg_only()
        state.is_paused = True
        logger.info(f"[DeckLink] Paused at t={current_time:.3f}s — engine holding last frame")
        return {"ok": True, "paused": True, "time": current_time}


@router.post("/play")
async def decklink_play(request: Request):
    """
    Play: restart FFmpeg dari posisi yang dikirim frontend.
    """
    body = await request.json()
    start_time = float(body.get("time", state.last_known_time))

    with state.lock:
        if not state.is_streaming or not state.engine_proc:
            return {"ok": False, "error": "Not streaming"}
        if not state.video_path:
            return {"ok": False, "error": "Not in FFmpeg native mode"}

        state.last_known_time = start_time
        _restart_ffmpeg_only(start_time)
        logger.info(f"[DeckLink] Playing from t={start_time:.3f}s")
        return {"ok": True, "playing": True, "time": start_time}


@router.post("/update_grade")
async def decklink_update_grade(request: Request):
    """
    Live Grade Sync: update CDL/LUT dan restart FFmpeg dengan filter baru.
    Engine tetap hidup — tidak ada gap pada SDI output (max ~200ms blip saat restart).
    """
    body = await request.json()

    with state.lock:
        if not state.is_streaming or not state.engine_proc:
            return {"ok": False, "error": "Not streaming"}
        if not state.video_path:
            return {"ok": False, "error": "Not in FFmpeg native mode"}

        # Update CDL/LUT state dari payload frontend
        if "cdl_slope" in body:   state.cdl_slope  = body["cdl_slope"]
        if "cdl_offset" in body:  state.cdl_offset = body["cdl_offset"]
        if "cdl_power" in body:   state.cdl_power  = body["cdl_power"]
        if "lut_path" in body:    state.lut_path   = body["lut_path"]
        if "lut_mix" in body:     state.lut_mix    = float(body["lut_mix"])
        if "time" in body:        state.last_known_time = float(body["time"])

        # Jika sedang paused, jangan restart FFmpeg — hanya update state
        if state.is_paused:
            logger.info("[DeckLink] Grade updated (paused — FFmpeg will use new grade on next play)")
            return {"ok": True, "applied": False, "reason": "paused"}

        # Restart FFmpeg dari posisi terakhir dengan grade baru
        _restart_ffmpeg_only(state.last_known_time)
        logger.info(f"[DeckLink] Grade hot-reloaded (FFmpeg restarted from t={state.last_known_time:.3f}s)")
        return {"ok": True, "applied": True}

@router.websocket("/ws")
async def decklink_websocket_stream(websocket: WebSocket):
    """
    WebSocket fallback: terima raw RGBA frame dari browser (still/CDL preview mode).
    Digunakan saat mode WebSocket Push (tidak ada video_path).
    """
    await websocket.accept()
    expected_size = 1920 * 1080 * 4
    try:
        while True:
            data = await websocket.receive_bytes()
            engine = state.engine_proc
            if len(data) == expected_size and state.is_streaming and engine and engine.stdin:
                engine.stdin.write(data)
                engine.stdin.flush()
    except (WebSocketDisconnect, Exception):
        pass

@router.post("/push_frame")
async def push_decklink_frame(request: Request):
    """HTTP POST fallback untuk still frame push (CDL grade preview)."""
    engine = state.engine_proc
    if not state.is_streaming or not engine or not engine.stdin:
        return {"ok": False, "error": "DeckLink SDI output is not running"}

    try:
        body = await request.body()
        expected_size = 1920 * 1080 * 4

        if len(body) == expected_size:
            engine.stdin.write(body)
            engine.stdin.flush()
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
        _stop_all_procs()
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
        "display_mode": state.active_mode,
        "video_path": state.video_path,
        "mode": "ffmpeg_native" if state.ffmpeg_proc else ("websocket_push" if state.is_streaming else "idle")
    }
