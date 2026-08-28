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
    # Primary & CDL parameters untuk live grade
    exposure: Optional[float] = 0.0       # EV stops (-4.0 to +4.0)
    contrast: Optional[float] = 1.0       # Contrast (0.5 to 2.0)
    pivot: Optional[float] = 0.18         # Contrast pivot (0.0 to 1.0)
    temperature: Optional[float] = 0.0    # Color Temp (-1.0 to +1.0)
    tint: Optional[float] = 0.0           # Color Tint (-1.0 to +1.0)
    cdl_slope: Optional[list] = None      # [r, g, b]
    cdl_offset: Optional[list] = None     # [r, g, b]
    cdl_power: Optional[list] = None      # [r, g, b]
    cdl_saturation: Optional[float] = None  # scalar
    lut_path: Optional[str] = None
    lut_mix: float = 1.0
    loop: bool = True
    start_time: float = 0.0
    is_paused: bool = True  # Default: mulai dalam kondisi PAUSED (render 1 frame & hold), bukan langsung putar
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
        # Primary & CDL/LUT state
        self.exposure: float = 0.0
        self.contrast: float = 1.0
        self.pivot: float = 0.18
        self.temperature: float = 0.0
        self.tint: float = 0.0
        self.cdl_slope: Optional[list] = None
        self.cdl_offset: Optional[list] = None
        self.cdl_power: Optional[list] = None
        self.cdl_saturation: Optional[float] = None
        self.lut_path: Optional[str] = None
        self.lut_mix: float = 1.0
        self.last_known_time: float = 0.0
        # Mode flag — True = FFmpeg output bgra pix_fmt (engine pakai memcpy, lebih cepat)
        self.bgra_native: bool = True
        # Dual-thread ring buffer: reader + writer
        self._reader_thread: Optional[threading.Thread] = None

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

def _build_ffmpeg_cmd(video_path: str, display_mode: str, req: StartDeckLinkRequest, single_frame: bool = False) -> list:
    """
    Bangun command FFmpeg yang menghasilkan raw BGRA 1920×1080 ke stdout.

    KEY CHANGES:
      - single_frame=True: Digunakan saat PAUSED untuk render 1 frame instan tanpa -re / -stream_loop.
      - single_frame=False: Playback continuous real-time dengan -re dan -stream_loop.
      - pix_fmt bgra: Engine memcpy baris tanpa R/B swap.
    """
    fps = _display_mode_to_fps(display_mode)
    ffmpeg = _get_ffmpeg()

    cmd = [ffmpeg, "-hide_banner", "-loglevel", "warning"]

    # Frame-accurate seek
    if req.start_time and req.start_time > 0:
        cmd += ["-ss", f"{req.start_time:.3f}", "-accurate_seek"]

    if not single_frame:
        # -re: rate-limit FFmpeg output ke real-time (kunci fps)
        cmd += ["-re"]

        # Force CFR output — WAJIB untuk VFR source
        cmd += ["-vsync", "cfr"]

        if req.loop:
            cmd += ["-stream_loop", "-1"]

    # Hardware acceleration di macOS (VideoToolbox)
    if sys.platform == "darwin":
        cmd += ["-hwaccel", "videotoolbox"]

    cmd += ["-i", video_path]

    if single_frame:
        cmd += ["-frames:v", "1"]

    # Build filtergraph
    filters = []

    # Scale ke 1920×1080 (NO vflip — video source sudah top-down, engine pakai --noflip)
    filters.append("scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=black")

    # Framerate target — letakkan setelah scale untuk efisiensi
    filters.append(f"fps={fps}")

    # ── Full Primary & CDL Fusion ───────────────────────────────────────────
    # 1. Exposure (EV Stops multiplier)
    exp_val = getattr(req, 'exposure', 0.0) or 0.0
    exp_mult = 2.0 ** exp_val

    # 2. White Balance: Temperature & Tint
    temp = getattr(req, 'temperature', 0.0) or 0.0
    tint = getattr(req, 'tint', 0.0) or 0.0
    gain_r = max(0.0, 1.0 + temp * 0.4 + tint * 0.2)
    gain_g = max(0.0, 1.0 - tint * 0.4)
    gain_b = max(0.0, 1.0 - temp * 0.4 + tint * 0.2)

    # 3. Contrast around Pivot
    contrast = getattr(req, 'contrast', 1.0) or 1.0
    pivot = getattr(req, 'pivot', 0.18) or 0.18
    pivot_offset = pivot * (1.0 - contrast)

    # 4. CDL: Slope (Gain) combined with WB, Exposure, Contrast
    base_sr, base_sg, base_sb = req.cdl_slope if req.cdl_slope else [1.0, 1.0, 1.0]
    final_sr = base_sr * gain_r * exp_mult * contrast
    final_sg = base_sg * gain_g * exp_mult * contrast
    final_sb = base_sb * gain_b * exp_mult * contrast

    # 5. CDL: Offset (Lift) combined with Contrast Pivot
    base_or, base_og, base_ob = req.cdl_offset if req.cdl_offset else [0.0, 0.0, 0.0]
    final_or = base_or * contrast + pivot_offset
    final_og = base_og * contrast + pivot_offset
    final_ob = base_ob * contrast + pivot_offset

    # Apply Color Channel Mixer (Gain / Slope / Exposure / WB)
    if abs(final_sr - 1.0) > 0.001 or abs(final_sg - 1.0) > 0.001 or abs(final_sb - 1.0) > 0.001:
        filters.append(f"colorchannelmixer=rr={final_sr:.4f}:gg={final_sg:.4f}:bb={final_sb:.4f}")

    # Apply Offset (Lift / Contrast Pivot) via lutrgb
    if abs(final_or) > 0.001 or abs(final_og) > 0.001 or abs(final_ob) > 0.001:
        filters.append(f"lutrgb=r='clip(val+({final_or:.4f}*255),0,255)':g='clip(val+({final_og:.4f}*255),0,255)':b='clip(val+({final_ob:.4f}*255),0,255)'")

    # CDL: Power (gamma per channel) via lut filter
    if req.cdl_power:
        pr, pg, pb = req.cdl_power
        if abs(pr - 1.0) > 0.001 or abs(pg - 1.0) > 0.001 or abs(pb - 1.0) > 0.001:
            filters.append(
                f"lut=r='clip(pow(val/255.0,{pr:.4f})*255,0,255)'"
                f":g='clip(pow(val/255.0,{pg:.4f})*255,0,255)'"
                f":b='clip(pow(val/255.0,{pb:.4f})*255,0,255)'"
            )

    # CDL: Saturation via hue filter
    cdl_sat = getattr(req, 'cdl_saturation', 1.0) or 1.0
    if abs(cdl_sat - 1.0) > 0.001:
        filters.append(f"hue=s={cdl_sat:.4f}")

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

    # 3. Tunggu KEDUA threads selesai (reader + writer)
    t = state._pipe_thread
    if t and t.is_alive():
        t.join(timeout=2.0)
    state._pipe_thread = None

    t_r = state._reader_thread
    if t_r and t_r.is_alive():
        t_r.join(timeout=2.0)
    state._reader_thread = None

    logger.info("[DeckLink] FFmpeg stopped, reader+writer threads joined")

def _start_pipe_thread(ffmpeg_proc):
    """
    Dual-thread ring-buffer pipe: zero-copy, zero-stutter.

    ARSITEKTUR:
      Thread READER: baca frame dari FFmpeg stdout → simpan ke slot ring buffer
      Thread WRITER: ambil slot dari ring buffer → tulis ke engine stdin

    Kenapa lebih smooth dari single-thread pipe:
      Single-thread: baca FFmpeg → tulis engine (sequential, blocking both ways)
        Kalau FFmpeg lambat (I-frame decode, VFR gap), engine stdin KELAPARAN.
        Display thread repeat frame → terlihat putus-putus.

      Dual-thread + ring buffer (8 slot × 8MB = 64MB pre-buffer):
        Reader mengisi buffer independen. Writer menguras ke engine independen.
        Selama FFmpeg average lebih cepat dari real-time (VideoToolbox: ~10x),
        ring buffer SELALU penuh → engine tidak pernah kelaparan.

    Ring buffer protocol:
      free_queue  → slot index siap diisi oleh reader
      ready_queue → slot index berisi frame siap dikirim oleh writer
      Setelah writer selesai kirim, slot dikembalikan ke free_queue.
      Zero memcpy: frame_views[idx] langsung di-write ke engine stdin.
    """
    state._pipe_stop_event.clear()

    FRAME_W, FRAME_H = 1920, 1080
    FRAME_SIZE = FRAME_W * FRAME_H * 4
    POOL_SIZE = 8  # 8 slot × ~8MB = ~64MB pre-buffer ≈ 8 frames @ 30fps

    import queue as _queue

    # Pre-allocate ring buffer (zero GC pressure)
    _pool = [bytearray(FRAME_SIZE) for _ in range(POOL_SIZE)]
    _pool_views = [memoryview(b) for b in _pool]

    free_q = _queue.Queue()
    ready_q = _queue.Queue()
    for i in range(POOL_SIZE):
        free_q.put(i)

    stop = state._pipe_stop_event

    # ── Thread READER: FFmpeg stdout → ring buffer slot ──────────────────────
    def _reader_worker():
        logger.info(f"[DeckLink] Reader thread started (ring-buffer {POOL_SIZE}×{FRAME_SIZE//1024//1024}MB)")
        while not stop.is_set():
            # Validasi: pastikan FFmpeg proc masih yang sama
            if state.ffmpeg_proc is not ffmpeg_proc or not state.engine_proc:
                break

            # Ambil slot kosong dari pool
            try:
                idx = free_q.get(timeout=0.5)
            except _queue.Empty:
                continue  # ready_q penuh (writer lambat?), coba lagi

            if stop.is_set():
                free_q.put(idx)
                break

            # Baca tepat FRAME_SIZE bytes ke slot (zero-copy via memoryview)
            view = _pool_views[idx]
            pos = 0
            ok = True
            while pos < FRAME_SIZE:
                if stop.is_set():
                    ok = False
                    break
                try:
                    r = ffmpeg_proc.stdout.readinto(view[pos:])
                except Exception:
                    ok = False
                    break
                if not r:
                    ok = False
                    break
                pos += r

            if not ok or stop.is_set():
                free_q.put(idx)
                break

            # Push slot berisi frame ke ready queue
            try:
                ready_q.put(idx, timeout=1.0)
            except _queue.Full:
                # ready_q penuh (seharusnya tidak terjadi dengan maxsize unbounded)
                free_q.put(idx)

        logger.info("[DeckLink] Reader thread exited")

    # ── Thread WRITER: ring buffer slot → engine stdin ───────────────────────
    def _writer_worker():
        logger.info("[DeckLink] Writer thread started")
        engine = state.engine_proc
        while not stop.is_set():
            # Ambil slot berisi frame
            try:
                idx = ready_q.get(timeout=0.5)
            except _queue.Empty:
                continue

            if stop.is_set():
                free_q.put(idx)
                break

            # Tulis ke engine stdin (zero-copy memoryview write)
            with state._engine_write_lock:
                if stop.is_set():
                    free_q.put(idx)
                    break
                current_engine = state.engine_proc
                if not current_engine or not current_engine.stdin:
                    free_q.put(idx)
                    break
                try:
                    current_engine.stdin.write(_pool_views[idx])
                    current_engine.stdin.flush()
                except (BrokenPipeError, OSError):
                    free_q.put(idx)
                    break

            # Kembalikan slot ke free pool
            free_q.put(idx)

        logger.info("[DeckLink] Writer thread exited")

    t_reader = threading.Thread(target=_reader_worker, daemon=True, name="dl-reader")
    t_writer = threading.Thread(target=_writer_worker, daemon=True, name="dl-writer")
    t_reader.start()
    t_writer.start()

    state._pipe_thread = t_writer
    state._reader_thread = t_reader
    return t_writer

def _send_single_frame_to_engine(seek_time: float):
    """
    Kirim tepat 1 frame ke engine saat PAUSED (misal: saat seek atau CDL slider di-geser).
    Engine akan langsung me-refresh display dan me-lock/hold frame tersebut di VSYNC hardware.
    Tidak ada proses FFmpeg yang tertinggal berjalan di background.
    """
    if not state.video_path or not state.engine_proc:
        return

    _stop_ffmpeg_only()

    req = StartDeckLinkRequest(
        device_index=state.active_device_index or 0,
        display_mode=state.active_mode or "1080p25",
        video_path=state.video_path,
        loop=False,
        start_time=seek_time,
        exposure=state.exposure,
        contrast=state.contrast,
        pivot=state.pivot,
        temperature=state.temperature,
        tint=state.tint,
        cdl_slope=state.cdl_slope,
        cdl_offset=state.cdl_offset,
        cdl_power=state.cdl_power,
        cdl_saturation=state.cdl_saturation,
        lut_path=state.lut_path,
        lut_mix=state.lut_mix,
        bgra_native=state.bgra_native,
    )

    ffmpeg_cmd = _build_ffmpeg_cmd(state.video_path, state.active_mode or "1080p25", req, single_frame=True)
    try:
        proc = subprocess.run(ffmpeg_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=2.0)
        expected_size = 1920 * 1080 * 4
        if len(proc.stdout) >= expected_size:
            raw_frame = proc.stdout[:expected_size]
            with state._engine_write_lock:
                if state.engine_proc and state.engine_proc.stdin:
                    state.engine_proc.stdin.write(raw_frame)
                    state.engine_proc.stdin.flush()
            logger.info(f"[DeckLink] Single frame rendered at t={seek_time:.3f}s (paused hold, exp={state.exposure})")
    except Exception as e:
        logger.error(f"[DeckLink] Failed to render single frame: {e}")


def _restart_ffmpeg_only(seek_time: float = 0.0):
    """
    Restart HANYA FFmpeg — engine tetap hidup.
    Digunakan untuk: seek saat playing, update_grade saat playing, play.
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
        exposure=state.exposure,
        contrast=state.contrast,
        pivot=state.pivot,
        temperature=state.temperature,
        tint=state.tint,
        cdl_slope=state.cdl_slope,
        cdl_offset=state.cdl_offset,
        cdl_power=state.cdl_power,
        cdl_saturation=state.cdl_saturation,
        lut_path=state.lut_path,
        lut_mix=state.lut_mix,
        bgra_native=state.bgra_native,
    )

    ffmpeg_cmd = _build_ffmpeg_cmd(state.video_path, state.active_mode or "1080p25", req, single_frame=False)
    logger.info(f"[DeckLink] FFmpeg restart t={seek_time:.3f}s (exp={state.exposure})")

    ffmpeg_proc = subprocess.Popen(
        ffmpeg_cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=0   # unbuffered raw — ring buffer handles jitter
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
                proc.wait(timeout=0.3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            setattr(state, attr, None)
            logger.info(f"[DeckLink] {name} stopped")

    _stop_ffmpeg_only()
    state.is_streaming = False
    state.is_paused = False
    state.video_path = None
    state.last_known_time = 0.0


# ─── REST / WebSocket API ───────────────────────────────────────────────────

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
        active_session = None
        if state.is_streaming and state.active_device_index is not None:
            active_session = {
                "is_streaming": state.is_streaming,
                "device_index": state.active_device_index,
                "display_mode": state.active_mode,
                "video_path": state.video_path,
                "is_paused": state.is_paused,
                "fps": _display_mode_to_fps(state.active_mode) if state.active_mode else "25",
                "bgra_native": state.bgra_native
            }
        return {
            "ok": True,
            "devices": devices,
            "active_session": active_session
        }
    except Exception as e:
        logger.exception("Error listing DeckLink devices")
        return {"ok": False, "error": str(e), "devices": []}


@router.post("/start")
async def start_decklink_output(req: StartDeckLinkRequest):
    """
    Start DeckLink SDI output.
    """
    with state.lock:
        if state.is_streaming:
            _stop_all_procs()
            time.sleep(0.15)

        bin_path = get_engine_binary()
        if not os.path.exists(bin_path):
            raise HTTPException(status_code=500, detail=f"DeckLink output engine binary not found: {bin_path}")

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
                # Simpan Primary & CDL/LUT ke state agar _restart_ffmpeg_only bisa rebuild
                state.exposure       = req.exposure or 0.0
                state.contrast       = req.contrast if req.contrast is not None else 1.0
                state.pivot          = req.pivot if req.pivot is not None else 0.18
                state.temperature    = req.temperature or 0.0
                state.tint           = req.tint or 0.0
                state.cdl_slope      = req.cdl_slope
                state.cdl_offset     = req.cdl_offset
                state.cdl_power      = req.cdl_power
                state.cdl_saturation = req.cdl_saturation
                state.lut_path       = req.lut_path
                state.lut_mix        = req.lut_mix
                state.last_known_time = req.start_time
                state.is_paused      = req.is_paused

                if req.is_paused:
                    # Mulai dalam kondisi PAUSED — render 1 frame instan dan hold pada hardware VSYNC
                    _send_single_frame_to_engine(req.start_time)
                    logger.info(f"[DeckLink] Started in PAUSED hold mode at t={req.start_time:.3f}s")
                else:
                    # Mulai langsung playback continuous
                    ffmpeg_cmd = _build_ffmpeg_cmd(req.video_path, req.display_mode, req, single_frame=False)
                    logger.info(f"[DeckLink] FFmpeg native playing (bgra={req.bgra_native}): {' '.join(ffmpeg_cmd)}")

                    ffmpeg_proc = subprocess.Popen(
                        ffmpeg_cmd,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        bufsize=0   # unbuffered raw — ring buffer handles jitter
                    )
                    state.ffmpeg_proc = ffmpeg_proc
                    _start_pipe_thread(ffmpeg_proc)

                return {
                    "ok": True,
                    "status": "active",
                    "mode": "ffmpeg_native",
                    "is_paused": state.is_paused,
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
    Seek ke posisi baru.
    Jika sedang paused: render 1 frame instan dan hold di hardware.
    Jika sedang playing: restart stream continuous dari timestamp baru.
    """
    body = await request.json()
    seek_time = float(body.get("time", 0))

    with state.lock:
        if not state.is_streaming or not state.engine_proc:
            return {"ok": False, "error": "Not streaming"}
        if not state.video_path:
            return {"ok": False, "error": "Not in FFmpeg native mode"}

        state.last_known_time = seek_time
        if state.is_paused:
            _send_single_frame_to_engine(seek_time)
        else:
            _restart_ffmpeg_only(seek_time)
        return {"ok": True, "seek_time": seek_time, "is_paused": state.is_paused}


@router.post("/pause")
async def decklink_pause(request: Request):
    """
    Pause: matikan FFmpeg. Engine tetap hidup dan hold last frame pada VSYNC hardware.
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

        if "exposure" in body and body["exposure"] is not None: state.exposure       = float(body["exposure"])
        if "contrast" in body and body["contrast"] is not None: state.contrast       = float(body["contrast"])
        if "pivot" in body and body["pivot"] is not None:       state.pivot          = float(body["pivot"])
        if "temperature" in body and body["temperature"] is not None: state.temperature = float(body["temperature"])
        if "tint" in body and body["tint"] is not None:         state.tint           = float(body["tint"])
        if "cdl_slope" in body and body["cdl_slope"]:           state.cdl_slope      = body["cdl_slope"]
        if "cdl_offset" in body and body["cdl_offset"]:         state.cdl_offset     = body["cdl_offset"]
        if "cdl_power" in body and body["cdl_power"]:           state.cdl_power      = body["cdl_power"]
        if "cdl_saturation" in body and body["cdl_saturation"]: state.cdl_saturation = float(body["cdl_saturation"])
        if "lut_path" in body:                                  state.lut_path       = body["lut_path"]
        if "lut_mix" in body and body["lut_mix"] is not None:  state.lut_mix        = float(body["lut_mix"])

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
    Live Grade Sync: update Primary & CDL/LUT.
    Jika sedang paused: render 1 frame instan dengan grade baru dan hold.
    Jika sedang playing: hot-reload FFmpeg continuous stream.
    """
    body = await request.json()

    with state.lock:
        if not state.is_streaming or not state.engine_proc:
            return {"ok": False, "error": "Not streaming"}
        if not state.video_path:
            return {"ok": False, "error": "Not in FFmpeg native mode"}

        # Update Primary & CDL/LUT state dari payload frontend
        if "exposure" in body and body["exposure"] is not None: state.exposure       = float(body["exposure"])
        if "contrast" in body and body["contrast"] is not None: state.contrast       = float(body["contrast"])
        if "pivot" in body and body["pivot"] is not None:       state.pivot          = float(body["pivot"])
        if "temperature" in body and body["temperature"] is not None: state.temperature = float(body["temperature"])
        if "tint" in body and body["tint"] is not None:         state.tint           = float(body["tint"])
        if "cdl_slope" in body:      state.cdl_slope      = body["cdl_slope"]
        if "cdl_offset" in body:     state.cdl_offset     = body["cdl_offset"]
        if "cdl_power" in body:      state.cdl_power      = body["cdl_power"]
        if "cdl_saturation" in body: state.cdl_saturation = float(body["cdl_saturation"]) if body["cdl_saturation"] is not None else None
        if "lut_path" in body:       state.lut_path       = body["lut_path"]
        if "lut_mix" in body:        state.lut_mix        = float(body["lut_mix"])
        if "time" in body:           state.last_known_time = float(body["time"])

        if state.is_paused:
            _send_single_frame_to_engine(state.last_known_time)
            logger.info(f"[DeckLink] Grade updated for paused frame at t={state.last_known_time:.3f}s (exp={state.exposure})")
            return {"ok": True, "applied": True, "mode": "paused_single_frame"}
        else:
            # Restart FFmpeg dari posisi terakhir dengan grade baru
            _restart_ffmpeg_only(state.last_known_time)
            logger.info(f"[DeckLink] Grade hot-reloaded (FFmpeg restarted from t={state.last_known_time:.3f}s, exp={state.exposure})")
            return {"ok": True, "applied": True, "mode": "playing_continuous"}

@router.websocket("/ws")
async def decklink_websocket_stream(websocket: WebSocket):
    """
    Ultra-High-Throughput WebSocket handler: terima raw RGBA frame dari browser (WebSocket fallback mode).
    Jika mode ffmpeg_native aktif, frame WebSocket diabaikan untuk mencegah pipe collision & upside down.
    """
    await websocket.accept()
    expected_size = 1920 * 1080 * 4
    frame_q = queue.Queue(maxsize=3)
    stop_event = threading.Event()

    # ── FPS Diagnostics ─────────────────────────────────────────────────────
    import time as _time
    _diag_received  = 0
    _diag_dropped   = 0
    _diag_written   = 0
    _diag_start     = _time.monotonic()
    _diag_last_log  = _diag_start

    def _writer_thread():
        nonlocal _diag_written, _diag_last_log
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
                    t0 = _time.monotonic()
                    engine.stdin.write(data)
                    engine.stdin.flush()
                    write_ms = (_time.monotonic() - t0) * 1000
                    _diag_written += 1

                    now = _time.monotonic()
                    if now - _diag_last_log >= 2.0:
                        elapsed = now - _diag_start
                        logger.info(
                            f"[DeckLink WS] DIAG — "
                            f"received={_diag_received/elapsed:.1f}fps  "
                            f"dropped={_diag_dropped/elapsed:.1f}fps  "
                            f"written={_diag_written/elapsed:.1f}fps  "
                            f"write_latency={write_ms:.1f}ms"
                        )
                        _diag_last_log = now
                except (BrokenPipeError, OSError):
                    break

    t = threading.Thread(target=_writer_thread, daemon=True, name="decklink-ws-writer")
    t.start()

    try:
        while True:
            data = await websocket.receive_bytes()
            _diag_received += 1
            # Di mode ffmpeg_native, engine memakai --noflip --bgra.
            # Jangan biarkan frame WebGL (bottom-up RGBA) masuk mengotori output atau membuat gambar terbalik.
            if state.video_path:
                continue

            if len(data) == expected_size and state.is_streaming and state.engine_proc:
                if frame_q.full():
                    try:
                        frame_q.get_nowait()
                        _diag_dropped += 1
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
        elapsed = _time.monotonic() - _diag_start
        if elapsed > 0:
            logger.info(
                f"[DeckLink WS] SESSION END — "
                f"total_received={_diag_received} ({_diag_received/elapsed:.1f}fps avg)  "
                f"total_dropped={_diag_dropped} ({_diag_dropped/elapsed:.1f}fps avg)  "
                f"total_written={_diag_written}"
            )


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
