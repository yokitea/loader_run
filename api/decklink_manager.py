"""
DeckLink Manager — LoaderFlow Studio
=====================================
Pipeline WebSocket Push (mode aktif untuk Live Grade):

  [Browser WebGL Canvas] → gl.readPixels() → ArrayBuffer (RGBA 1920x1080)
        │
        ▼ WebSocket Binary
  [Python /ws handler] → engine.stdin (RGBA frame)
        │
        ▼
  [decklink_output_engine] → flip vertikal (WebGL bottom-to-top) → SDI out

Catatan:
  - WebGL readPixels menghasilkan frame bottom-to-top (OpenGL convention)
  - DeckLink engine pakai --flip (default) untuk koreksi orientasi
  - Tidak ada FFmpeg dalam Live Grade mode — CDL/LUT sudah ter-apply di WebGL
"""

import os
import sys
import json
import shutil
import subprocess
import threading
import time
import logging
import asyncio
import queue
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
    # FFmpeg native mode — output BGRA langsung (skip R/B swap di engine, ~10x lebih cepat)
    bgra_native: bool = True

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
        # Stop event untuk setiap pipe thread — mencegah race condition
        self._pipe_stop_event: threading.Event = threading.Event()
        # Write lock — pastikan hanya 1 thread yang tulis ke engine.stdin
        self._engine_write_lock: threading.Lock = threading.Lock()
        # CDL/LUT state
        self.cdl_slope: Optional[list] = None
        self.cdl_offset: Optional[list] = None
        self.cdl_power: Optional[list] = None
        self.lut_path: Optional[str] = None
        self.lut_mix: float = 1.0
        self.last_known_time: float = 0.0
        # Mode flag — True = FFmpeg output bgra pix_fmt (engine pakai memcpy, lebih cepat)
        self.bgra_native: bool = True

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
    try:
        from api.config_manager import get_ffmpeg_path
        return get_ffmpeg_path()
    except Exception:
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg:
            return ffmpeg
        repo_root = Path(__file__).resolve().parent.parent
        for cand in [
            repo_root / "ffmpeg" / "bin" / "ffmpeg",
            repo_root / "ffmpeg" / "ffmpeg",
            Path("/usr/local/bin/ffmpeg"),
            Path("/opt/homebrew/bin/ffmpeg"),
            Path("/usr/bin/ffmpeg")
        ]:
            if cand.exists():
                return str(cand)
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
    Bangun command FFmpeg yang menghasilkan raw BGRA 1920×1080 ke stdout.

    KEY CHANGES vs versi lama:
      - Hapus -re: FFmpeg decode secepat mungkin, bukan rate-lock software.
        Quad-buffer (4 frame) di engine + DisplayVideoFrameSync hardware VSYNC
        sudah menjadi natural throttle — jauh lebih smooth dari software clock.
      - Hapus vflip: Di FFmpeg native mode tidak ada WebGL (sudah top-down).
        Engine dipanggil dengan --noflip sehingga tidak ada double-flip.
      - pix_fmt bgra: Engine tinggal memcpy baris tanpa R/B swap — ~10x lebih cepat.
    """
    fps = _display_mode_to_fps(display_mode)
    ffmpeg = _get_ffmpeg()

    cmd = [ffmpeg, "-hide_banner", "-loglevel", "warning"]

    # Frame-accurate seek
    if req.start_time and req.start_time > 0:
        cmd += ["-ss", f"{req.start_time:.3f}", "-accurate_seek"]

    # TIDAK ada -re — biarkan FFmpeg decode ahead ke quad-buffer.
    # DisplayVideoFrameSync() di engine sudah lock ke hardware VSYNC —
    # itulah jam yang mengatur laju output, bukan software clock.

    # Hardware acceleration di macOS (VideoToolbox)
    if sys.platform == "darwin":
        cmd += ["-hwaccel", "videotoolbox"]

    if req.loop:
        cmd += ["-stream_loop", "-1"]

    cmd += ["-i", video_path]

    # Build filtergraph
    filters = []

    # Scale ke 1920×1080 (NO vflip — video source sudah top-down, engine pakai --noflip)
    filters.append("scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=black")

    # Framerate target — letakkan setelah scale untuk efisiensi
    filters.append(f"fps={fps}")

    # CDL slope (gain) jika berbeda dari 1.0
    if req.cdl_slope:
        rs, gs, bs = req.cdl_slope
        if abs(rs - 1.0) > 0.001 or abs(gs - 1.0) > 0.001 or abs(bs - 1.0) > 0.001:
            filters.append(f"colorchannelmixer=rr={rs:.4f}:gg={gs:.4f}:bb={bs:.4f}")

    # CDL offset (lift) jika berbeda dari 0.0
    if req.cdl_offset:
        ro, go, bo = req.cdl_offset
        if abs(ro) > 0.001 or abs(go) > 0.001 or abs(bo) > 0.001:
            filters.append(f"lutrgb=r='clip(val+({ro:.4f}*255),0,255)':g='clip(val+({go:.4f}*255),0,255)':b='clip(val+({bo:.4f}*255),0,255)'")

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

    # Output: BGRA raw ke stdout — engine skip R/B swap, langsung memcpy ke DeckLink frame
    bgra = getattr(req, 'bgra_native', True)
    pix_fmt = "bgra" if bgra else "rgba"
    cmd += [
        "-f", "rawvideo",
        "-pix_fmt", pix_fmt,
        "-an",           # no audio
        "pipe:1"
    ]

    return cmd

def _stop_ffmpeg_only():
    """
    Hentikan FFmpeg + sinyal stop ke pipe thread.
    Tunggu pipe thread benar-benar berhenti sebelum return.
    Engine tetap hidup — hold last frame.
    """
    # 1. Kirim stop signal ke pipe thread yang sedang berjalan
    state._pipe_stop_event.set()

    # 2. Kill FFmpeg process
    proc = state.ffmpeg_proc
    if proc:
        try:
            proc.stdout.close()  # unblock .read() di pipe thread
        except Exception:
            pass
        try:
            proc.terminate()
            proc.wait(timeout=2)
        except Exception:
            try: proc.kill()
            except: pass
        state.ffmpeg_proc = None

    # 3. Tunggu pipe thread selesai (max 2 detik)
    t = state._pipe_thread
    if t and t.is_alive():
        t.join(timeout=2.0)
    state._pipe_thread = None

    logger.info("[DeckLink] FFmpeg stopped, pipe thread joined")

def _start_pipe_thread(ffmpeg_proc):
    """
    Buat dan jalankan pipe thread baru dengan zero-heap allocation.
    """
    state._pipe_stop_event.clear()

    FRAME_W, FRAME_H = 1920, 1080
    FRAME_SIZE = FRAME_W * FRAME_H * 4

    frame_buf = bytearray(FRAME_SIZE)
    frame_view = memoryview(frame_buf)

    def _read_exact(pipe, n):
        """Baca tepat n bytes ke memoryview tanpa garbage collection overhead."""
        pos = 0
        while pos < n:
            if state._pipe_stop_event.is_set():
                return False
            try:
                r = pipe.readinto(frame_view[pos:])
            except Exception:
                return False
            if not r:
                return False
            pos += r
        return True

    def _pipe_worker():
        stop = state._pipe_stop_event
        logger.info("[DeckLink] Pipe thread started (zero-alloc hardware clocked)")
        while not stop.is_set():
            current_ffmpeg = state.ffmpeg_proc
            engine = state.engine_proc

            if current_ffmpeg is not ffmpeg_proc or not engine:
                break

            if not _read_exact(ffmpeg_proc.stdout, FRAME_SIZE):
                if not stop.is_set():
                    time.sleep(0.01)
                continue

            if stop.is_set():
                break

            with state._engine_write_lock:
                if stop.is_set():
                    break
                try:
                    engine.stdin.write(frame_view)
                    engine.stdin.flush()
                except (BrokenPipeError, OSError):
                    break

        logger.info("[DeckLink] Pipe thread exited cleanly")

    t = threading.Thread(target=_pipe_worker, daemon=True, name="decklink-pipe")
    t.start()
    state._pipe_thread = t
    return t

def _restart_ffmpeg_only(seek_time: float = 0.0):
    """
    Restart HANYA FFmpeg — engine tetap hidup.
    Digunakan untuk: seek, update_grade, play.
    CDL/LUT diambil dari state yang tersimpan.
    """
    if not state.video_path or not state.engine_proc:
        return

    # KRITIS: Stop thread lama dulu, tunggu hingga benar-benar mati
    _stop_ffmpeg_only()

    # Rebuild FFmpeg command dengan CDL/LUT terkini dari state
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
        bgra_native=state.bgra_native,
    )

    ffmpeg_cmd = _build_ffmpeg_cmd(state.video_path, state.active_mode or "1080p25", req)
    logger.info(f"[DeckLink] FFmpeg restart t={seek_time:.3f}s")

    ffmpeg_proc = subprocess.Popen(
        ffmpeg_cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=8*1024*1024  # 8 MB pipe buffer
    )
    state.ffmpeg_proc = ffmpeg_proc
    state.is_paused = False

    _start_pipe_thread(ffmpeg_proc)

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

        # ── Tentukan mode dulu sebelum engine start ─────────────────────────────
        # Engine flags TIDAK bisa diubah setelah process berjalan, jadi harus benar
        # dari awal.
        #
        #   FFmpeg Native (video_path ada):
        #     --noflip  → video file sudah top-down (bukan WebGL bottom-up)
        #     --bgra    → FFmpeg output pix_fmt=bgra → engine cukup memcpy, skip R/B swap
        #
        #   WebSocket Push (tanpa video_path):
        #     default   → engine flip karena WebGL readPixels menghasilkan bottom-up RGBA
        #     (tidak ada --noflip, tidak ada --bgra)
        is_ffmpeg_native = bool(req.video_path and os.path.exists(req.video_path))

        cmd_engine = [bin_path, "--stream", str(req.device_index), req.display_mode]
        if is_ffmpeg_native:
            cmd_engine += ["--noflip", "--bgra"]   # top-down BGRA dari FFmpeg
            logger.info(f"[DeckLink] Engine mode: FFmpeg native (--noflip --bgra): {' '.join(cmd_engine)}")
        else:
            logger.info(f"[DeckLink] Engine mode: WebSocket Push (flip+rgba default): {' '.join(cmd_engine)}")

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
            if is_ffmpeg_native:
                state.video_path = req.video_path
                state.loop = req.loop
                state.bgra_native = req.bgra_native

                ffmpeg_cmd = _build_ffmpeg_cmd(req.video_path, req.display_mode, req)
                logger.info(f"[DeckLink] FFmpeg native (bgra={req.bgra_native}): {' '.join(ffmpeg_cmd)}")

                ffmpeg_proc = subprocess.Popen(
                    ffmpeg_cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    bufsize=8*1024*1024  # 8 MB pipe buffer
                )
                state.ffmpeg_proc = ffmpeg_proc
                _start_pipe_thread(ffmpeg_proc)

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
                state.video_path = None
                state.bgra_native = False  # WebSocket Push = RGBA dari browser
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
    Play: mulai atau restart FFmpeg dari posisi yang dikirim frontend.
    """
    body = await request.json()
    start_time = float(body.get("time", state.last_known_time))
    video_path = body.get("video_path")

    with state.lock:
        if not state.is_streaming or not state.engine_proc:
            return {"ok": False, "error": "Not streaming"}

        if video_path and os.path.exists(video_path):
            state.video_path = video_path

        state.loop = bool(body.get("loop", False))

        if "cdl_slope" in body and body["cdl_slope"]:   state.cdl_slope  = body["cdl_slope"]
        if "cdl_offset" in body and body["cdl_offset"]:  state.cdl_offset = body["cdl_offset"]
        if "cdl_power" in body and body["cdl_power"]:   state.cdl_power  = body["cdl_power"]
        if "lut_path" in body:                           state.lut_path   = body["lut_path"]
        if "lut_mix" in body and body["lut_mix"] is not None: state.lut_mix = float(body["lut_mix"])

        if not state.video_path:
            return {"ok": False, "error": "No video file available for playback"}

        state.last_known_time = start_time
        state.is_paused = False
        _restart_ffmpeg_only(start_time)
        logger.info(f"[DeckLink] Playing from t={start_time:.3f}s: {state.video_path}")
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
    Ultra-High-Throughput WebSocket handler: terima raw RGBA frame dari browser.
    Menggunakan dedicated queue writer thread agar asyncio loop tidak pernah ter-block oleh pipe write OS.
    """
    await websocket.accept()
    expected_size = 1920 * 1080 * 4
    frame_q = queue.Queue(maxsize=3)
    stop_event = threading.Event()

    def _writer_thread():
        while not stop_event.is_set():
            try:
                data = frame_q.get(timeout=0.1)
            except queue.Empty:
                continue
            if data is None:
                break
            engine = state.engine_proc
            if engine and engine.stdin:
                try:
                    engine.stdin.write(data)
                    engine.stdin.flush()
                except (BrokenPipeError, OSError):
                    break

    t = threading.Thread(target=_writer_thread, daemon=True, name="decklink-ws-writer")
    t.start()

    try:
        while True:
            data = await websocket.receive_bytes()
            if len(data) == expected_size and state.is_streaming and state.engine_proc:
                if frame_q.full():
                    try:
                        frame_q.get_nowait()
                    except queue.Empty:
                        pass
                frame_q.put_nowait(data)
    except (WebSocketDisconnect, Exception):
        pass
    finally:
        stop_event.set()
        try:
            frame_q.put_nowait(None)
        except Exception:
            pass
        t.join(timeout=0.5)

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
