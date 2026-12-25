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
import socket
import shutil
import subprocess
import threading
import time
import logging
import asyncio
import queue
from pathlib import Path
from typing import Optional, Set
from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect, Body
from fastapi.responses import StreamingResponse, Response
from pydantic import BaseModel

logger = logging.getLogger("decklink")
router = APIRouter(prefix="/api/decklink", tags=["decklink"])

if os.name == "nt":
    _CREATE_NO_WINDOW = 0x08000000

    def _hidden_startupinfo():
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = subprocess.SW_HIDE
        return si

    _NO_WINDOW = {
        "creationflags": _CREATE_NO_WINDOW,
        "startupinfo": _hidden_startupinfo(),
    }
else:
    _CREATE_NO_WINDOW = 0
    _NO_WINDOW = {}

ENGINE_BIN = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "native", "decklink", "decklink_output_engine"
)

UDP_IPC_PORT = 9099

def _send_udp_grade(params: dict, port: int = UDP_IPC_PORT):
    """Kirim update parameter color grading / assists ke C++ engine via non-blocking UDP."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(0.02)
        payload = json.dumps(params).encode('utf-8')
        sock.sendto(payload, ("127.0.0.1", port))
        sock.close()
    except Exception as e:
        logger.debug(f"[DeckLink] UDP IPC send error: {e}")

from PIL import Image, ImageDraw

def _create_split_composite(left_path: str, right_path: str, split_pos: float = 50.0) -> str:
    """
    Buat composite split screen frame dari 2 still (kiri vs kanan) dengan garis pemisah presisi.
    Disimpan ke /tmp/loaderflow_decklink_split.jpg untuk di-pipe instan ke DeckLink SDI.
    """
    target_out = "/tmp/loaderflow_decklink_split.jpg" if sys.platform != "win32" else os.path.join(os.environ.get("TEMP", "."), "loaderflow_decklink_split.jpg")
    try:
        split_pct = max(0.0, min(100.0, float(split_pos))) / 100.0
        split_x = int(1920 * split_pct)

        with Image.open(left_path) as im_l, Image.open(right_path) as im_r:
            im_l_rgb = im_l.convert("RGB").resize((1920, 1080), Image.Resampling.BILINEAR)
            im_r_rgb = im_r.convert("RGB").resize((1920, 1080), Image.Resampling.BILINEAR)

            comp = Image.new("RGB", (1920, 1080))
            if split_x > 0:
                comp.paste(im_l_rgb.crop((0, 0, split_x, 1080)), (0, 0))
            if split_x < 1920:
                comp.paste(im_r_rgb.crop((split_x, 0, 1920, 1080)), (split_x, 0))

            # Garis pemisah oranye presisi (3px)
            draw = ImageDraw.Draw(comp)
            draw.line([(split_x, 0), (split_x, 1080)], fill=(232, 106, 37), width=3)

            comp.save(target_out, format="JPEG", quality=95)
            return target_out
    except Exception as e:
        logger.error(f"[DeckLink] Split composite creation error: {e}")
        return left_path if os.path.exists(left_path) else right_path

class StartDeckLinkRequest(BaseModel):
    device_index: int = 0
    display_mode: str = "1080p25"
    # FFmpeg-native mode: langsung baca file ini dari disk
    video_path: Optional[str] = None
    still_path: Optional[str] = None
    # Split screen comparison mode (e.g. LUT 1 vs Log, LUT 1 vs LUT 2)
    split_mode: Optional[bool] = False
    split_left_path: Optional[str] = None
    split_right_path: Optional[str] = None
    split_pos: Optional[float] = 50.0  # percentage 0..100
    # Top-bar display modes & assists: 'lut1' | 'log' | 'false_color' | 'zebra' | 'blue_only' | 'mono'
    view_mode: Optional[str] = "lut1"
    bypass: Optional[bool] = False
    zebra_mode: Optional[str] = "highlights"  # 'highlights' | 'skin' | 'gray'
    log_format: Optional[str] = "sony_slog3"
    # Primary & CDL parameters untuk live grade
    exposure: Optional[float] = 0.0       # EV stops (-4.0 to +4.0)
    contrast: Optional[float] = 1.0       # Contrast (0.5 to 2.0)
    pivot: Optional[float] = 0.18         # Contrast pivot (0.0 to 1.0)
    temperature: Optional[float] = 0.0    # Color Temp (-1.0 to +1.0)
    tint: Optional[float] = 0.0           # Color Tint (-1.0 to +1.0)
    highlights: Optional[float] = 0.0     # Highlights Rolloff (-1.0 to +1.0)
    shadows: Optional[float] = 0.0        # Shadows Lift (-1.0 to +1.0)
    cdl_slope: Optional[list] = None      # [r, g, b]
    cdl_offset: Optional[list] = None     # [r, g, b]
    cdl_power: Optional[list] = None      # [r, g, b]
    cdl_saturation: Optional[float] = None  # scalar
    lut_path: Optional[str] = None
    lut_mix: float = 1.0
    curves: Optional[dict] = None
    loop: bool = True
    start_time: float = 0.0
    is_paused: bool = True  # Default: mulai dalam kondisi PAUSED (render 1 frame & hold), bukan langsung putar
    # FFmpeg native mode — output BGRA langsung (skip R/B swap di engine, ~10x lebih cepat)
    bgra_native: bool = True
    # SDI Sync Offset — in frames (default 1.0)
    sync_offset_frames: Optional[float] = 1.0
    mark_in: Optional[float] = None
    mark_out: Optional[float] = None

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
        self.still_path: Optional[str] = None
        self.split_mode: bool = False
        self.split_left_path: Optional[str] = None
        self.split_right_path: Optional[str] = None
        self.split_pos: float = 50.0
        self.loop: bool = True
        self.mark_in: Optional[float] = None
        self.mark_out: Optional[float] = None
        self._pipe_thread: Optional[threading.Thread] = None
        # Stop event untuk setiap pipe thread — mencegah race condition
        self._pipe_stop_event: threading.Event = threading.Event()
        # Write lock — pastikan hanya 1 thread yang tulis ke engine.stdin
        self._engine_write_lock: threading.Lock = threading.Lock()
        # Top bar view assists & bypass state
        self.view_mode: str = "lut1"
        self.bypass: bool = False
        self.zebra_mode: str = "highlights"
        self.log_format: str = "sony_slog3"
        self.exposure: float = 0.0
        self.contrast: float = 1.0
        self.pivot: float = 0.18
        self.temperature: float = 0.0
        self.tint: float = 0.0
        self.highlights: float = 0.0
        self.shadows: float = 0.0
        self.cdl_slope: Optional[list] = None
        self.cdl_offset: Optional[list] = None
        self.cdl_power: Optional[list] = None
        self.cdl_saturation: Optional[float] = None
        self.lut_path: Optional[str] = None
        self.lut_mix: float = 1.0
        self.curves: Optional[dict] = None
        self.last_known_time: float = 0.0
        self.last_known_frame: int = 0
        # Tracking for Master-Slave Sync
        self.play_start_time: float = 0.0
        self.play_start_offset: float = 0.0
        self.frames_written: int = 0
        self.fps: float = 25.0
        # Mode flag — True = FFmpeg output bgra pix_fmt (engine pakai memcpy, lebih cepat)
        self.bgra_native: bool = True
        # Dual-thread ring buffer: reader + writer
        self._reader_thread: Optional[threading.Thread] = None
        self._first_frame_event: threading.Event = threading.Event()
        # SDI Sync Offset — number of frames DeckLink output leads/lags preview (default 1 = tight)
        self.sync_offset_frames: float = 1.0
        self.speed: float = 1.0
        self.mode: str = "idle"

state = DeckLinkState()

def _sync_decklink_grade(action: str = None, extra: dict = None):
    """Kirim snapshot lengkap seluruh parameter color grading & view assists dari state ke C++ engine via UDP."""
    grade_payload = {
        "time": state.last_known_time,
        "frame": state.last_known_frame,
        "view_mode": state.view_mode,
        "bypass": state.bypass,
        "zebra_mode": state.zebra_mode,
        "log_format": state.log_format,
        "exposure": state.exposure,
        "contrast": state.contrast,
        "pivot": state.pivot,
        "temperature": state.temperature,
        "tint": state.tint,
        "highlights": state.highlights,
        "shadows": state.shadows,
        "cdl_slope": state.cdl_slope if state.cdl_slope is not None else [1.0, 1.0, 1.0],
        "cdl_offset": state.cdl_offset if state.cdl_offset is not None else [0.0, 0.0, 0.0],
        "cdl_power": state.cdl_power if state.cdl_power is not None else [1.0, 1.0, 1.0],
        "cdl_saturation": state.cdl_saturation if state.cdl_saturation is not None else 1.0,
        "lut_path": resolve_decklink_lut_path(state.lut_path) or "",
        "lut_mix": state.lut_mix if state.lut_mix is not None else 1.0,
        "curves": state.curves,
        "video_path": (state.video_path.replace("\\", "/") if state.video_path else ""),
        "sync_offset_frames": state.sync_offset_frames,
        "loop": state.loop,
        "speed": getattr(state, "speed", 1.0),
        "mark_in": float(getattr(state, "mark_in", -1.0)) if getattr(state, "mark_in", None) is not None else -1.0,
        "mark_out": float(getattr(state, "mark_out", -1.0)) if getattr(state, "mark_out", None) is not None else -1.0,
    }
    if action:
        grade_payload["action"] = action
    if extra:
        grade_payload.update(extra)
    _send_udp_grade(grade_payload)

LOG_FORMAT_INDEX = {
    'arri_logc3': 0,
    'arri_logc4': 1,
    'red_log3g10': 2,
    'sony_slog3': 3,
    'bmd_gen5': 4,
    'canon_clog2': 5,
    'canon_clog3': 6,
    'dji_dlog': 7,
    'dji_dlog_m': 8,
    'panasonic_vlog': 9,
    'fuji_flog': 10,
    'rec709': 11,
}

def _decode_log(v: float, fmt_idx: int) -> float:
    v = max(0.0, min(1.0, v))
    if fmt_idx == 0:  # ARRI LogC3
        if v < 0.1496582:
            return max(0.0, (v - 0.0928) / 5.555556)
        return max(0.0, (pow(10.0, (v - 0.385537) / 0.247190) - 0.052272) / 5.555556)
    if fmt_idx == 1:  # ARRI LogC4
        a = (262144.0 - 16.0) / 117.45
        b = 928.0 / 1023.0
        c = 95.0 / 1023.0
        lin = (pow(2.0, (v - c) / b * 14.0) - 0.015625) / (a * 0.015625)
        return max(0.0, lin * (0.18 / 0.695612))
    if fmt_idx == 2:  # RED Log3G10
        if v < 0.0:
            return max(0.0, (v / 15.1927) - 0.01)
        return max(0.0, (pow(10.0, v / 0.224282) - 1.0) / 155.975327 - 0.01)
    if fmt_idx == 3:  # Sony S-Log3
        if v >= 0.16736:
            return max(0.0, pow(10.0, (v - 0.410557) / 0.25562) * 0.18 - 0.01)
        return max(0.0, (v - 0.09286) * 0.01 / (0.16736 - 0.09286))
    if fmt_idx == 4:  # BMD Gen5
        if v < 0.13388:
            return max(0.0, (v - 0.005494) / 0.086928)
        import math
        return max(0.0, math.exp((v - 0.6300586) * 8.2836059))
    if fmt_idx in (5, 6):  # Canon C-Log2 / C-Log3
        if v < 0.09286:
            return max(0.0, -(pow(10.0, (0.09286 - v) / 0.24136)) * 0.135529 + 0.135529)
        return max(0.0, (pow(10.0, (v - 0.24136)) * 0.135529 - 0.135529))
    if fmt_idx == 7:  # DJI D-Log (Ronin 4D, Inspire 3, Mavic 3 Pro)
        if v <= 0.14:
            return max(0.0, (v - 0.0929) / 6.025)
        return max(0.0, (pow(10.0, (v - 0.398) / 0.261) - 0.0054) / 0.9946)
    if fmt_idx == 8:  # DJI D-Log M (Pocket 3, Action 4/5, Air 3)
        if v < 0.08:
            return max(0.0, v / 1.5)
        return max(0.0, pow(max(0.0, (v - 0.06) / 0.94), 2.4))
    if fmt_idx == 9:  # Panasonic V-Log
        if v < 0.181:
            return max(0.0, (v - 0.125) / 5.6)
        return max(0.0, pow(10.0, (v - 0.423) / 0.2415) - 0.0087)
    if fmt_idx == 10:  # Fujifilm F-Log
        if v < 0.100583:
            return max(0.0, (v - 0.092864) / 8.799461)
        return max(0.0, (pow(10.0, (v - 0.384316) / 0.245281) - 0.006497) / 0.993503)
    return pow(v, 2.2)

def _get_false_color(ev: float):
    if ev >= 6.0: return (1.0, 1.0, 1.0)        # Clip White (+6 EV)
    if ev >= 4.0: return (0.902, 0.0, 0.0)      # Over Danger (+4 to +6 EV)
    if ev >= 2.0: return (1.0, 0.647, 0.0)      # Skin Highlight (+2 to +4 EV)
    if ev >= 1.0: return (0.463, 0.843, 0.769)  # Upper Mid (+1 to +2 EV)
    if ev >= -0.5: return (0.502, 0.502, 0.502) # 18% Middle Gray (-0.5 to +1 EV)
    if ev >= -2.0: return (0.204, 0.596, 0.859) # Lower Mid (-2 to -0.5 EV)
    if ev >= -4.0: return (0.122, 0.306, 0.475) # Shadow (-4 to -2 EV)
    if ev >= -6.0: return (0.424, 0.204, 0.514) # Deep Shadow (-6 to -4 EV)
    return (0.0, 0.0, 0.0)                      # Clip Black (< -6 EV)

def _get_or_create_false_color_lut(log_format: str) -> str:
    import math
    tmp_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "oc_temp")
    os.makedirs(tmp_dir, exist_ok=True)
    fmt_clean = (log_format or "sony_slog3").lower().replace("-", "_")
    fmt_idx = LOG_FORMAT_INDEX.get(fmt_clean, 3)
    lut_file = os.path.join(tmp_dir, f"decklink_false_color_{fmt_idx}.cube")
    if os.path.exists(lut_file) and os.path.getsize(lut_file) > 100000:
        return lut_file
    
    size = 65
    lines = [f'TITLE "DeckLink_FalseColor_{fmt_clean}"', f'LUT_3D_SIZE {size}']
    for b_idx in range(size):
        b = b_idx / (size - 1)
        for g_idx in range(size):
            g = g_idx / (size - 1)
            for r_idx in range(size):
                r = r_idx / (size - 1)
                lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
                lin = _decode_log(lum, fmt_idx)
                ev = (lin <= 0.00001 and -12.0) or math.log2(max(0.000001, lin / 0.18))
                cr, cg, cb = _get_false_color(ev)
                lines.append(f"{cr:.6f} {cg:.6f} {cb:.6f}")
    with open(lut_file, "w") as f:
        f.write("\n".join(lines))
    return lut_file

def _get_or_create_zebra_stripes_png() -> str:
    """Generate 1920x1080 45-degree diagonal black & white zebra stripe mask."""
    tmp_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "oc_temp")
    os.makedirs(tmp_dir, exist_ok=True)
    pattern_path = os.path.join(tmp_dir, "zebra_stripes_1080p.png")
    if not os.path.exists(pattern_path):
        try:
            from PIL import Image, ImageDraw
            img = Image.new("RGB", (1920, 1080), color=(0, 0, 0))
            draw = ImageDraw.Draw(img)
            # 45-degree diagonal alternating black and white stripes (8px white, 8px black)
            for i in range(-1080, 1920 + 1080, 16):
                draw.line([(i, 0), (i + 1080, 1080)], fill=(255, 255, 255), width=8)
            img.save(pattern_path)
        except Exception as e:
            logger.warning(f"[DeckLink] Failed to create zebra stripes PNG: {e}")
    return pattern_path

def _sanitize_lut_for_ffmpeg(lut_path: str) -> str:
    """
    Sanitasi file .cube agar 100% kompatibel dengan parser FFmpeg vf_lut3d.
    Menghapus header non-standar DaVinci Resolve (seperti LUT_3D_INPUT_RANGE)
    dan menormalkan line endings CRLF -> LF.
    """
    if not lut_path or not os.path.exists(lut_path):
        return lut_path
    
    tmp_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "oc_temp", "sanitized_luts")
    os.makedirs(tmp_dir, exist_ok=True)
    
    try:
        mtime = os.path.getmtime(lut_path)
        import hashlib
        h = hashlib.md5(f"{lut_path}_{mtime}".encode()).hexdigest()
        clean_path = os.path.join(tmp_dir, f"lut_{h}.cube")
        
        if os.path.exists(clean_path) and os.path.getsize(clean_path) > 100:
            return clean_path
        
        with open(lut_path, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()
        
        # Cek apakah butuh sanitasi (DaVinci Resolve keywords atau CRLF)
        needs_clean = ('INPUT_RANGE' in content or 'OUTPUT_RANGE' in content or '\r\n' in content)
        if not needs_clean:
            return lut_path
        
        lines = []
        for line in content.splitlines():
            s = line.strip()
            if not s or s.startswith('#'):
                continue
            if 'INPUT_RANGE' in s or 'OUTPUT_RANGE' in s:
                continue
            lines.append(s)
        
        with open(clean_path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines) + '\n')
        
        logger.info(f"[DeckLink] Sanitized 3D LUT for FFmpeg: {os.path.basename(lut_path)} -> {os.path.basename(clean_path)}")
        return clean_path
    except Exception as e:
        logger.warning(f"[DeckLink] Failed to sanitize LUT {lut_path}: {e}")
        return lut_path

def get_engine_binary() -> str:
    bin_name = "decklink_output_engine.exe" if sys.platform == "win32" else "decklink_output_engine"
    if hasattr(sys, '_MEIPASS'):
        cand = os.path.join(sys._MEIPASS, "native", "decklink", bin_name)
        if os.path.exists(cand):
            return cand

    exe_dir = os.path.dirname(sys.executable)
    for sub in [
        os.path.join(exe_dir, "native", "decklink", bin_name),
        os.path.join(exe_dir, "..", "Resources", "native", "decklink", bin_name),
        os.path.join(exe_dir, "..", "native", "decklink", bin_name)
    ]:
        if os.path.exists(sub):
            return os.path.abspath(sub)

    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cand_dev = os.path.join(base_dir, "native", "decklink", bin_name)
    if os.path.exists(cand_dev):
        return cand_dev

    native_dir = os.path.join(base_dir, "native", "decklink")
    if os.path.exists(native_dir):
        if sys.platform == "win32" and os.path.exists(os.path.join(native_dir, "compile_win.bat")):
            try:
                subprocess.run(["cmd.exe", "/c", "compile_win.bat"], cwd=native_dir, capture_output=True, check=True, **_NO_WINDOW)
                if os.path.exists(cand_dev):
                    return cand_dev
            except Exception as e:
                logger.error(f"Failed to auto-compile Windows decklink engine: {e}")
        elif sys.platform != "win32" and os.path.exists(os.path.join(native_dir, "Makefile")):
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
        # H7: only accept exists if arch/format checkable; bare shutil.which can
        # return a foreign-OS binary earlier on PATH.
        def _ok(p: str) -> bool:
            try:
                from api.config_manager import _is_runnable_binary
                return _is_runnable_binary(p)
            except Exception:
                return Path(p).exists()

        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg and _ok(ffmpeg):
            return ffmpeg
        repo_root = Path(__file__).resolve().parent.parent
        for cand in [
            repo_root / "ffmpeg" / "bin" / "ffmpeg",
            repo_root / "ffmpeg" / "ffmpeg",
            Path("/usr/local/bin/ffmpeg"),
            Path("/opt/homebrew/bin/ffmpeg"),
            Path("/usr/bin/ffmpeg")
        ]:
            if _ok(str(cand)):
                return str(cand)
        return "ffmpeg"

def _display_mode_to_fps(mode: str) -> str:
    """Map display mode string ke ffmpeg framerate."""
    clean_mode = mode.replace(" ", "").replace("_", "").replace("-", "").lower() if mode else ""
    if clean_mode.endswith("fps"):
        clean_mode = clean_mode[:-3]
    mapping = {
        "720p50": "50",
        "720p5994": "60000/1001",
        "720p60": "60",
        "1080p2398": "24000/1001",
        "1080p24": "24",
        "1080p25": "25",
        "1080p2997": "30000/1001",
        "1080p30": "30",
        "1080p50": "50",
        "1080p5994": "60000/1001",
        "1080p60": "60",
        "1080i50": "25",
        "1080i5994": "30000/1001",
        "1080i60": "30",
        "2160p2398": "24000/1001",
        "2160p24": "24",
        "2160p25": "25",
        "2160p2997": "30000/1001",
        "2160p30": "30",
        "2160p50": "50",
        "2160p5994": "60000/1001",
        "2160p60": "60",
    }
    return mapping.get(clean_mode, mapping.get(mode, "25"))

def _display_mode_to_fps_float(mode: str) -> float:
    """Convert display mode to float numeric fps."""
    fps_str = _display_mode_to_fps(mode)
    if "/" in fps_str:
        num, den = fps_str.split("/")
        return float(num) / float(den)
    return float(fps_str)

def _build_ffmpeg_cmd(video_path: str, display_mode: str, req: StartDeckLinkRequest, single_frame: bool = False) -> list:
    """
    Bangun command FFmpeg decoupled: pure video decoder outputting clean uncompressed
    1920x1080 BGRA frames. Seluruh color grading (CDL, LUT, Exposure, Assists)
    dieksekusi secara real-time in-memory oleh C++ engine via SIMD/multithreading.
    """
    fps = _display_mode_to_fps(display_mode)
    ffmpeg = _get_ffmpeg()

    cmd = [ffmpeg, "-hide_banner", "-loglevel", "warning"]

    is_image = video_path.lower().endswith(('.jpg', '.jpeg', '.png', '.webp', '.tif', '.tiff', '.bmp'))

    # Real-time pacing flag (-re) during continuous stream playback so FFmpeg produces frames at exact target FPS
    if not single_frame and not is_image:
        cmd += ["-re"]

    # Fast frame-accurate input seek for both single frame and stream playback (video only)
    if not is_image and req.start_time is not None and req.start_time >= 0:
        cmd += ["-ss", f"{req.start_time:.3f}", "-accurate_seek"]

    # Stream loop if requested (for continuous video playback)
    if not single_frame and not is_image and getattr(req, 'loop', False):
        cmd += ["-stream_loop", "-1"]

    # Hardware acceleration per platform (videos only, not for still images)
    if not is_image:
        if sys.platform == "darwin":
            cmd += ["-hwaccel", "videotoolbox"]
        elif sys.platform == "win32":
            cmd += ["-hwaccel", "d3d11va"]

    cmd += ["-i", video_path]

    if single_frame or is_image:
        cmd += ["-frames:v", "1"]

    # Pure geometry scaling & target fps (no color filters - pure flat feed!)
    filters = [
        "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=black",
        f"fps={fps}"
    ]
    cmd += ["-vf", ",".join(filters)]

    if not single_frame and not is_image:
        cmd += ["-fps_mode", "cfr"]

    # Output: BGRA raw via Unix Domain Socket (macOS/Linux) or Local Loopback
    socket_target = "unix:///tmp/loaderflow_decklink.sock" if sys.platform != "win32" else "tcp://127.0.0.1:9098"
    cmd += [
        "-f", "rawvideo",
        "-pix_fmt", "bgra",
        "-an",           # no audio
        socket_target
    ]
    return cmd

def _stop_ffmpeg_only():
    """Hentikan HANYA proses FFmpeg, biarkan engine tetap hidup."""
    proc = state.ffmpeg_proc
    if proc:
        try:
            proc.terminate()
            proc.wait(timeout=0.1)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        state.ffmpeg_proc = None
        logger.info("[DeckLink] FFmpeg process stopped (engine stays alive holding last frame)")

def resolve_decklink_media_path(path: Optional[str], dest_dir: Optional[str] = None) -> Optional[str]:
    """
    Resolve still image or video path to an absolute path.
    Supports absolute paths, relative paths (e.g. 'stills/...', 'ingested_raw/...', 'proxies/...'),
    and resolving via universal volume-agnostic resolve_project_file_path.
    """
    if not path or not isinstance(path, str):
        return None
    
    clean_path = path.strip()
    if not clean_path:
        return None
        
    try:
        from api.config_manager import resolve_project_file_path
        resolved = resolve_project_file_path(clean_path, dest_dir)
        if resolved and os.path.exists(resolved):
            return os.path.abspath(resolved)
    except Exception as e:
        logger.debug(f"[DeckLink] resolve_project_file_path failed: {e}")
        
    if os.path.exists(clean_path):
        return os.path.abspath(clean_path)
        
    return clean_path

def resolve_decklink_lut_path(path: Optional[str], dest_dir: Optional[str] = None) -> Optional[str]:
    """Resolve cross-platform (Mac <-> Windows) 3D LUT paths to local filesystem."""
    if not path or not isinstance(path, str):
        return None
    clean = path.strip()
    if not clean:
        return None
    if os.path.exists(clean):
        return os.path.abspath(clean)

    clean_fwd = clean.replace("\\", "/")
    rel_sub = None
    for m in ["LoaderFlow_LUTs/", "loaderflow_luts/"]:
        if m.lower() in clean_fwd.lower():
            idx = clean_fwd.lower().index(m.lower())
            rel_sub = clean_fwd[idx + len(m):]
            break

    search_dirs = [
        os.path.expanduser("~/Videos/LoaderFlow_LUTs"),
        os.path.expanduser("~/Movies/LoaderFlow_LUTs"),
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "presets", "LoaderFlow_LUTs"),
    ]
    if dest_dir:
        search_dirs.insert(0, os.path.join(dest_dir, "LoaderFlow_LUTs"))

    for base in search_dirs:
        if rel_sub:
            cand = os.path.join(base, rel_sub.replace("/", os.sep))
            if os.path.exists(cand):
                return os.path.abspath(cand)
        base_cand = os.path.join(base, os.path.basename(clean))
        if os.path.exists(base_cand):
            return os.path.abspath(base_cand)

    # Recursive subfolder search for cross-platform/relative LUT filename matching
    target_name = os.path.basename(clean).lower()
    for base in search_dirs:
        if not os.path.exists(base):
            continue
        for root, _, files in os.walk(base):
            for f in files:
                if f.lower() == target_name:
                    return os.path.abspath(os.path.join(root, f))

    return clean

def _render_and_send_still_to_socket(still_path: str = None, left_path: str = None, right_path: str = None, split_pos: float = 50.0) -> bool:
    """
    Render 1920x1080 BGRA raw frame dari still / split stills menggunakan PIL dan push langsung
    ke memory socket (/tmp/loaderflow_decklink.sock). Bypass total FFmpeg process overhead (< 3ms).
    """
    sock_path = "/tmp/loaderflow_decklink.sock"
    if sys.platform != "win32":
        # Wait up to 1.5s for socket file to appear
        for _ in range(30):
            if os.path.exists(sock_path):
                break
            time.sleep(0.05)
        if not os.path.exists(sock_path):
            logger.warning(f"[DeckLink] Socket file {sock_path} not found.")
            return False

    try:
        from PIL import Image

        if left_path and right_path:
            img_a = Image.open(left_path).convert("RGB")
            img_b = Image.open(right_path).convert("RGB")
            w_a, h_a = img_a.size
            w_b, h_b = img_b.size
            split_x = int(1920 * (max(0.0, min(100.0, split_pos)) / 100.0))

            canvas = Image.new("RGB", (1920, 1080), (0, 0, 0))

            def _fit_to_1080(im):
                iw, ih = im.size
                scale = min(1920 / iw, 1080 / ih)
                nw, nh = int(iw * scale), int(ih * scale)
                res = im.resize((nw, nh), Image.Resampling.BILINEAR)
                bg = Image.new("RGB", (1920, 1080), (0, 0, 0))
                bg.paste(res, ((1920 - nw) // 2, (1080 - nh) // 2))
                return bg

            fitted_a = _fit_to_1080(img_a)
            fitted_b = _fit_to_1080(img_b)

            if split_x > 0:
                crop_a = fitted_a.crop((0, 0, split_x, 1080))
                canvas.paste(crop_a, (0, 0))
            if split_x < 1920:
                crop_b = fitted_b.crop((split_x, 0, 1920, 1080))
                canvas.paste(crop_b, (split_x, 0))
            final_img = canvas
        elif still_path:
            img = Image.open(still_path).convert("RGB")
            iw, ih = img.size
            scale = min(1920 / iw, 1080 / ih)
            nw, nh = int(iw * scale), int(ih * scale)
            res = img.resize((nw, nh), Image.Resampling.BILINEAR)
            canvas = Image.new("RGB", (1920, 1080), (0, 0, 0))
            canvas.paste(res, ((1920 - nw) // 2, (1080 - nh) // 2))
            final_img = canvas
        else:
            return False

        # Convert to byte buffer (1920 * 1080 * 4 = 8,294,400 bytes)
        import numpy as np
        arr_rgb = np.array(final_img, dtype=np.uint8)
        if state.bgra_native:
            # Direct top-down BGRA (for --noflip mode)
            arr_bgra = np.empty((1080, 1920, 4), dtype=np.uint8)
            arr_bgra[..., 0] = arr_rgb[..., 2] # B
            arr_bgra[..., 1] = arr_rgb[..., 1] # G
            arr_bgra[..., 2] = arr_rgb[..., 0] # R
            arr_bgra[..., 3] = 255             # A
            raw_bytes = arr_bgra.tobytes()
        else:
            # Standard bottom-up RGBA (for default stream mode)
            arr_rgba = np.empty((1080, 1920, 4), dtype=np.uint8)
            arr_rgba[..., 0] = arr_rgb[..., 0] # R
            arr_rgba[..., 1] = arr_rgb[..., 1] # G
            arr_rgba[..., 2] = arr_rgb[..., 2] # B
            arr_rgba[..., 3] = 255             # A
            arr_rgba = np.flipud(arr_rgba)
            raw_bytes = arr_rgba.tobytes()

        if sys.platform == "win32":
            connected = False
            for _ in range(30):
                try:
                    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    s.settimeout(2.0)
                    s.connect(("127.0.0.1", 9098))
                    connected = True
                    break
                except Exception:
                    time.sleep(0.05)
            if not connected:
                logger.warning("[DeckLink] Failed to connect to Windows TCP 9098")
                return False
            s.sendall(raw_bytes)
            time.sleep(0.02)
            s.close()
        else:
            connected = False
            for _ in range(30):
                try:
                    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    s.settimeout(2.0)
                    s.connect(sock_path)
                    connected = True
                    break
                except Exception:
                    time.sleep(0.05)
            if not connected:
                logger.warning(f"[DeckLink] Failed to connect to Unix socket {sock_path}")
                return False
            s.sendall(raw_bytes)
            time.sleep(0.02)
            s.close()
        logger.info("[DeckLink] Direct socket raw still sent successfully")
        return True
    except Exception as e:
        logger.debug(f"[DeckLink] Direct socket raw still error: {e}")
        return False

def _send_single_frame_to_engine(seek_time: float):
    """
    Kirim 1 frame ke memory socket / TCP loopback lalu biarkan engine hold di hardware.
    Untuk still frame / split frame: kirim raw BGRA bytes langsung via memory socket (super cepat < 3ms, zero glitch).
    Untuk video frame: gunakan FFmpeg single frame decoder.
    """
    if not state.engine_proc:
        return

    state.still_path = resolve_decklink_media_path(state.still_path)
    state.video_path = resolve_decklink_media_path(state.video_path)
    state.split_left_path = resolve_decklink_media_path(state.split_left_path)
    state.split_right_path = resolve_decklink_media_path(state.split_right_path)

    # 1. Split Screen Still Frame: Direct memory stream (super cepat & aman dari kedip)
    if state.split_mode and state.split_left_path and state.split_right_path and os.path.exists(state.split_left_path) and os.path.exists(state.split_right_path):
        if _render_and_send_still_to_socket(left_path=state.split_left_path, right_path=state.split_right_path, split_pos=state.split_pos):
            logger.info(f"[DeckLink] Split still rendered via direct memory socket at pos={state.split_pos:.1f}% (zero-glitch)")
            return

    # 2. Single Still Frame: Direct memory stream (super cepat & aman dari kedip)
    if state.still_path and os.path.exists(state.still_path) and (not state.video_path or state.is_paused):
        if _render_and_send_still_to_socket(still_path=state.still_path):
            logger.info(f"[DeckLink] Single still rendered via direct memory socket: '{os.path.basename(state.still_path)}'")
            return

    # 3. Video frame (at seek_time)
    source_media = None
    if state.video_path and os.path.exists(state.video_path):
        source_media = state.video_path
    elif state.still_path and os.path.exists(state.still_path):
        source_media = state.still_path

    if not source_media or not os.path.exists(source_media):
        return

    _stop_ffmpeg_only()
    _send_udp_grade({"action": "flush_pipe"})

    req = StartDeckLinkRequest(
        device_index=state.active_device_index or 0,
        display_mode=state.active_mode or "1080p25",
        video_path=source_media,
        still_path=state.still_path,
        split_mode=state.split_mode,
        split_left_path=state.split_left_path,
        split_right_path=state.split_right_path,
        split_pos=state.split_pos,
        loop=False,
        start_time=seek_time if source_media == state.video_path else 0.0,
        view_mode=state.view_mode,
        bypass=state.bypass,
        zebra_mode=state.zebra_mode,
        log_format=state.log_format,
        exposure=state.exposure,
        contrast=state.contrast,
        pivot=state.pivot,
        temperature=state.temperature,
        tint=state.tint,
        highlights=state.highlights,
        shadows=state.shadows,
        cdl_slope=state.cdl_slope,
        cdl_offset=state.cdl_offset,
        cdl_power=state.cdl_power,
        cdl_saturation=state.cdl_saturation,
        lut_path=state.lut_path,
        lut_mix=state.lut_mix,
        bgra_native=state.bgra_native,
    )

    ffmpeg_cmd = _build_ffmpeg_cmd(source_media, state.active_mode or "1080p25", req, single_frame=True)
    try:
        subprocess.run(ffmpeg_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5.0, **_NO_WINDOW)
        logger.info(f"[DeckLink] Single frame rendered from '{os.path.basename(source_media)}' at t={seek_time:.3f}s (mode={state.view_mode}, split={state.split_mode}, pos={state.split_pos}%)")
    except Exception as e:
        logger.error(f"[DeckLink] Failed to render single frame: {e}")


def _restart_ffmpeg_only(seek_time: float = 0.0):
    """
    Restart HANYA FFmpeg — engine tetap hidup.
    Pipes uncompressed 1920x1080 BGRA frames ke C++ engine via Unix socket (Mac) atau TCP loopback (Windows).
    """
    if not state.video_path or not state.engine_proc:
        return

    _stop_ffmpeg_only()
    _send_udp_grade({"action": "flush_pipe"})
    time.sleep(0.05)  # Give socket server and engine time to flush and accept fresh connection

    # Rebuild FFmpeg command dengan CDL/LUT/Assists terkini dari state
    req = StartDeckLinkRequest(
        device_index=state.active_device_index or 0,
        display_mode=state.active_mode or "1080p25",
        video_path=state.video_path,
        loop=state.loop,
        start_time=seek_time,
        view_mode=state.view_mode,
        bypass=state.bypass,
        zebra_mode=state.zebra_mode,
        log_format=state.log_format,
        exposure=state.exposure,
        contrast=state.contrast,
        pivot=state.pivot,
        temperature=state.temperature,
        tint=state.tint,
        highlights=state.highlights,
        shadows=state.shadows,
        cdl_slope=state.cdl_slope,
        cdl_offset=state.cdl_offset,
        cdl_power=state.cdl_power,
        cdl_saturation=state.cdl_saturation,
        lut_path=state.lut_path,
        lut_mix=state.lut_mix,
        bgra_native=state.bgra_native,
    )

    state.fps = _display_mode_to_fps_float(state.active_mode or "1080p25")
    state.frames_written = int(seek_time * state.fps)
    state.play_start_offset = seek_time

    ffmpeg_cmd = _build_ffmpeg_cmd(state.video_path, state.active_mode or "1080p25", req, single_frame=False)
    logger.info(f"[DeckLink] FFmpeg restart t={seek_time:.3f}s (mode={state.view_mode}, exp={state.exposure})")

    # Output to Unix domain socket (Mac) or TCP loopback (Windows)
    ffmpeg_proc = subprocess.Popen(
        ffmpeg_cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        **_NO_WINDOW
    )
    state.ffmpeg_proc = ffmpeg_proc
    state.is_paused = False
    state.play_start_time = time.monotonic()
    # No blocking wait here — pipe threads deliver frames independently.
    # Holding state.lock + blocking = deadlock entire FastAPI event loop.

def _stop_all_procs():
    """Hentikan engine + ffmpeg secara tuntas dan bersih serta hapus socket file."""
    for attr, name in [("ffmpeg_proc", "ffmpeg"), ("engine_proc", "engine")]:
        proc = getattr(state, attr)
        if proc:
            pid = proc.pid
            try:
                if hasattr(proc, 'stdin') and proc.stdin:
                    proc.stdin.close()
            except Exception:
                pass
            try:
                proc.terminate()
                proc.wait(timeout=0.2)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=0.2)
                except Exception:
                    pass
            if sys.platform == "win32" and pid:
                try:
                    subprocess.run(["taskkill", "/F", "/PID", str(pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_NO_WINDOW)
                except Exception:
                    pass
            setattr(state, attr, None)
            logger.info(f"[DeckLink] {name} stopped")

    _stop_ffmpeg_only()
    if sys.platform == "win32":
        cleanup_orphaned_decklink_engines()
    sock_path = "/tmp/loaderflow_decklink.sock"
    if os.path.exists(sock_path):
        try:
            os.unlink(sock_path)
        except Exception:
            pass
    state.is_streaming = False
    state.is_paused = False
    state.mode = "idle"
    state.video_path = None
    state.still_path = None
    state.split_mode = False
    state.split_left_path = None
    state.split_right_path = None
    state.last_known_time = 0.0

def cleanup_orphaned_decklink_engines():
    """Kill lingering decklink_output_engine processes from previous crash/exit."""
    if sys.platform == "win32":
        try:
            subprocess.run(["taskkill", "/F", "/IM", "decklink_output_engine.exe"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_NO_WINDOW)
        except Exception:
            pass
    else:
        try:
            subprocess.run(["pkill", "-9", "-f", "decklink_output_engine"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            sock_path = "/tmp/loaderflow_decklink.sock"
            if os.path.exists(sock_path):
                try:
                    os.unlink(sock_path)
                except Exception:
                    pass
        except Exception:
            pass

def _engine_process_running() -> bool:
    """
    P1-14 pre-spawn probe: cek apakah proses `decklink_output_engine` sudah
    berjalan di sistem — owner mana pun (sidecar ini, Rust/Tauri, atau sisa
    crash sebelumnya). Dipakai SEBELUM spawn engine supaya sidecar dan Rust
    tidak sama-sama spawn engine: di mac/linux dua engine sama-sama bind TCP
    8765 → salah satu kalah bind → WS transport gagal. Name-based kill
    (pkill/taskkill /IM) juga saling hit antar owner, jadi probe proses ini
    adalah pengaman utama anti double-spawn.

    Cross-platform:
    - unix (macOS & Linux): `pgrep -x decklink_output_engine` → returncode 0
      berarti ada proses. Catatan Linux: comm process name dipotong 15 karakter
      ("decklink_output"), sehingga pola nama penuh TIDAK akan pernah match di
      Linux — pola terpotong ikut dicoba sebagai fallback (terverifikasi:
      `pgrep -x decklink_output_engine` → rc=1, `pgrep -x decklink_output` → rc=0).
    - Windows: `tasklist /FI "IMAGENAME eq decklink_output_engine.exe" /NH`
      → cek string nama image ada di output.

    Graceful: pgrep/tasklist tidak tersedia, timeout, atau error lain → False
    (pemanggil tetap spawn seperti biasa).
    """
    try:
        if sys.platform == "win32":
            res = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq decklink_output_engine.exe", "/NH"],
                capture_output=True,
                text=True,
                timeout=5,
                **_NO_WINDOW,
            )
            return "decklink_output_engine.exe" in (res.stdout or "")
        for pattern in ("decklink_output_engine", "decklink_output"):
            try:
                res = subprocess.run(["pgrep", "-x", pattern], capture_output=True, timeout=5)
            except OSError:
                return False  # pgrep tidak tersedia / gagal spawn → graceful
            if res.returncode == 0:
                return True
        return False
    except Exception:
        return False


import atexit
atexit.register(_stop_all_procs)


# ─── REST / WebSocket API ───────────────────────────────────────────────────

@router.get("/devices")
async def get_decklink_devices():
    """Enumerate all connected Blackmagic DeckLink devices."""
    bin_path = get_engine_binary()
    if not os.path.exists(bin_path):
        return {"ok": False, "error": "DeckLink engine binary not compiled.", "devices": []}

    try:
        res = subprocess.run([bin_path, "--list"], capture_output=True, text=True, timeout=5, **_NO_WINDOW)
        if res.returncode != 0:
            # Self-healing: If execution failed (e.g. dyld library mismatch after system FFmpeg upgrade), attempt recompilation
            base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            native_dir = os.path.join(base_dir, "native", "decklink")
            if sys.platform != "win32" and os.path.exists(os.path.join(native_dir, "Makefile")):
                try:
                    logger.warning(f"[DeckLink] Engine execution failed ({res.stderr.strip()}). Auto-recompiling with local system libraries...")
                    subprocess.run(["make", "-C", native_dir, "clean"], capture_output=True)
                    subprocess.run(["make", "-C", native_dir], capture_output=True, check=True)
                    res = subprocess.run([bin_path, "--list"], capture_output=True, text=True, timeout=5, **_NO_WINDOW)
                except Exception as compile_err:
                    logger.error(f"[DeckLink] Auto-recompilation attempt failed: {compile_err}")

        if res.returncode != 0:
            return {"ok": False, "error": res.stderr.strip() or "Failed to list devices", "devices": []}

        devices = json.loads(res.stdout)
        active_session = None
        if state.is_streaming and state.active_device_index is not None and state.active_device_index >= 0:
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
            "active_session": active_session,
            "is_virtual": bool(state.is_streaming and state.active_device_index is not None and state.active_device_index < 0)
        }
    except Exception as e:
        logger.exception("Error listing DeckLink devices")
        return {"ok": False, "error": str(e), "devices": []}


@router.post("/start")
def start_decklink_output(req: StartDeckLinkRequest):
    """
    Start DeckLink SDI output.
    """
    with state.lock:
        # Resolve all input media paths (handles relative paths, stills, proxies)
        req.still_path = resolve_decklink_media_path(req.still_path)
        req.video_path = resolve_decklink_media_path(req.video_path)
        req.split_left_path = resolve_decklink_media_path(req.split_left_path)
        req.split_right_path = resolve_decklink_media_path(req.split_right_path)

        if req.display_mode:
            clean_dm = req.display_mode.replace(" ", "").replace("_", "").replace("-", "").lower()
            if clean_dm.endswith("fps"):
                clean_dm = clean_dm[:-3]
            req.display_mode = clean_dm

        # Native direct C++ in-memory engine with WebSocket 8765 streaming (macOS & Linux parity)
        is_ffmpeg_native = bool(
            (
                (req.video_path and os.path.exists(req.video_path)) or 
                (req.still_path and os.path.exists(req.still_path)) or 
                (req.split_mode and req.split_left_path and req.split_right_path and os.path.exists(req.split_left_path) and os.path.exists(req.split_right_path))
            )
        )

        # FAST PATH: If engine is ALREADY running on the requested device and display mode,
        # update stream/still parameters instantly WITHOUT killing the engine (zero flicker / < 3ms)
        if (state.is_streaming and state.engine_proc and state.engine_proc.poll() is None
            and state.active_device_index == req.device_index
            and state.active_mode == req.display_mode):

            state.video_path = req.video_path
            state.still_path = req.still_path
            state.split_mode = bool(req.split_mode)
            state.split_left_path = req.split_left_path
            state.split_right_path = req.split_right_path
            state.split_pos = req.split_pos if req.split_pos is not None else 50.0
            state.loop = req.loop
            state.mark_in = req.mark_in
            state.mark_out = req.mark_out
            state.bgra_native = req.bgra_native
            state.mode = "ffmpeg_native" if is_ffmpeg_native else "websocket_push"
            state.view_mode = req.view_mode or "lut1"
            state.bypass = bool(req.bypass)
            state.zebra_mode = req.zebra_mode or "highlights"
            state.log_format = req.log_format or "sony_slog3"
            if req.exposure is not None: state.exposure = req.exposure
            if req.contrast is not None: state.contrast = req.contrast
            if req.pivot is not None: state.pivot = req.pivot
            if req.temperature is not None: state.temperature = req.temperature
            if req.tint is not None: state.tint = req.tint
            if req.highlights is not None: state.highlights = req.highlights
            if req.shadows is not None: state.shadows = req.shadows
            if req.cdl_slope: state.cdl_slope = req.cdl_slope
            if req.cdl_offset: state.cdl_offset = req.cdl_offset
            if req.cdl_power: state.cdl_power = req.cdl_power
            if req.cdl_saturation is not None: state.cdl_saturation = req.cdl_saturation
            if req.lut_path: state.lut_path = req.lut_path
            if req.lut_mix is not None: state.lut_mix = req.lut_mix
            if req.curves is not None: state.curves = req.curves
            if req.sync_offset_frames is not None:
                state.sync_offset_frames = max(-30.0, min(30.0, float(req.sync_offset_frames)))
            state.last_known_time = req.start_time
            state.is_paused = req.is_paused

            _sync_decklink_grade()

            if req.video_path:
                _stop_ffmpeg_only()
                clean_vp = req.video_path.replace("\\", "/")
                if req.is_paused:
                    if req.still_path and os.path.exists(req.still_path) and req.start_time <= 0.05:
                        ok = _render_and_send_still_to_socket(still_path=req.still_path)
                        if not ok:
                            _send_single_frame_to_engine(req.start_time)
                        logger.info(f"[DeckLink] Fast-path still hold updated: {req.still_path}")
                    else:
                        _send_udp_grade({"action": "pause", "time": req.start_time, "video_path": clean_vp})
                        logger.info(f"[DeckLink] Fast-path video paused at t={req.start_time:.3f}s: {clean_vp}")
                else:
                    _send_udp_grade({"action": "play", "time": req.start_time, "video_path": clean_vp, "loop": state.loop})
                    logger.info(f"[DeckLink] Fast-path video stream playing at t={req.start_time:.3f}s: {clean_vp}")
            else:
                _send_single_frame_to_engine(req.start_time)
                logger.info(f"[DeckLink] Fast-path still/split updated at pos={state.split_pos}% (mode={state.view_mode})")

            return {
                "ok": True,
                "status": "active",
                "mode": "ffmpeg_native" if is_ffmpeg_native else "websocket_push",
                "is_paused": state.is_paused,
                "device_index": req.device_index,
                "display_mode": req.display_mode,
                "video_path": req.video_path,
                "fps": _display_mode_to_fps(req.display_mode),
                "sdi_enabled": req.device_index >= 0
            }

        if state.is_streaming:
            _stop_all_procs()
            time.sleep(0.15)

        # P1-14 pre-spawn probe: engine decklink_output_engine sudah jalan di
        # sistem (owner mana pun) DAN engine milik sidecar tidak hidup → JANGAN
        # spawn engine kedua (cegah dua engine sama-sama bind TCP 8765 di
        # mac/linux). Engine eksternal bukan milik sidecar → state.engine_proc
        # sengaja tetap None; semua konsumen (seek/pause/play/speed/transport/
        # status/WS) sudah guard terhadap None sehingga degrade gracefully.
        if _engine_process_running() and (state.engine_proc is None or state.engine_proc.poll() is not None):
            logger.info("[DeckLink] Engine already running externally — reusing, not double-spawning (P1-14 probe)")
            state.engine_proc = None
            state.active_device_index = req.device_index
            state.active_mode = req.display_mode
            state.is_streaming = True
            state.bgra_native = req.bgra_native
            state.mode = "ffmpeg_native" if is_ffmpeg_native else "websocket_push"
            state.fps = _display_mode_to_fps_float(req.display_mode)

            if is_ffmpeg_native:
                state.video_path = req.video_path
                state.still_path = req.still_path
                state.split_mode = bool(req.split_mode)
                state.split_left_path = req.split_left_path
                state.split_right_path = req.split_right_path
                state.split_pos = req.split_pos if req.split_pos is not None else 50.0
                state.loop = req.loop
                state.view_mode = req.view_mode or "lut1"
                state.bypass = bool(req.bypass)
                state.zebra_mode = req.zebra_mode or "highlights"
                state.log_format = req.log_format or "sony_slog3"
                state.exposure = req.exposure or 0.0
                state.contrast = req.contrast if req.contrast is not None else 1.0
                state.pivot = req.pivot if req.pivot is not None else 0.18
                state.temperature = req.temperature or 0.0
                state.tint = req.tint or 0.0
                state.highlights = req.highlights or 0.0
                state.shadows = req.shadows or 0.0
                state.cdl_slope = req.cdl_slope
                state.cdl_offset = req.cdl_offset
                state.cdl_power = req.cdl_power
                state.cdl_saturation = req.cdl_saturation
                state.lut_path = req.lut_path
                state.lut_mix = req.lut_mix
                state.curves = req.curves
                if req.sync_offset_frames is not None:
                    state.sync_offset_frames = max(-30.0, min(30.0, float(req.sync_offset_frames)))
                state.last_known_time = req.start_time
                state.is_paused = req.is_paused

                # Samakan grade + kirim perintah initial ke engine eksternal via
                # UDP IPC. Harmless kalau engine tidak listen UDP; helper lain
                # (_send_single_frame_to_engine, _render_and_send_still_to_socket)
                # graceful saat engine_proc None.
                _sync_decklink_grade()

                if req.is_paused or not req.video_path:
                    state.is_paused = True
                    if req.still_path and os.path.exists(req.still_path) and req.start_time <= 0.05:
                        ok = _render_and_send_still_to_socket(still_path=req.still_path)
                        if not ok:
                            _send_single_frame_to_engine(req.start_time)
                        logger.info(f"[DeckLink] Reused engine — Log Still hold: {req.still_path} (ok={ok})")
                    elif req.video_path:
                        clean_vp = req.video_path.replace("\\", "/")
                        _send_udp_grade({"action": "pause", "time": req.start_time, "video_path": clean_vp})
                        logger.info(f"[DeckLink] Reused engine — PAUSED video hold at t={req.start_time:.3f}s: {clean_vp}")
                    else:
                        _send_single_frame_to_engine(req.start_time)
                        logger.info(f"[DeckLink] Reused engine — Still hold (mode={state.view_mode})")
                else:
                    state.is_paused = False
                    state.play_start_time = time.monotonic()
                    clean_vp = req.video_path.replace("\\", "/")
                    _send_udp_grade({"action": "play", "time": req.start_time, "video_path": clean_vp, "loop": state.loop})
                    logger.info(f"[DeckLink] Reused engine — video playing at t={req.start_time:.3f}s: {clean_vp}")

                return {
                    "ok": True,
                    "status": "active",
                    "mode": "ffmpeg_native",
                    "reused": True,
                    "is_paused": state.is_paused,
                    "device_index": req.device_index,
                    "display_mode": req.display_mode,
                    "video_path": req.video_path,
                    "fps": _display_mode_to_fps(req.display_mode),
                    "sdi_enabled": req.device_index >= 0
                }
            else:
                state.video_path = None
                state.bgra_native = False
                return {
                    "ok": True,
                    "status": "active",
                    "mode": "websocket_push",
                    "reused": True,
                    "device_index": req.device_index,
                    "display_mode": req.display_mode,
                    "sdi_enabled": req.device_index >= 0
                }

        bin_path = get_engine_binary()
        if not os.path.exists(bin_path):
            raise HTTPException(status_code=500, detail=f"DeckLink output engine binary not found: {bin_path}")

        cmd_engine = [bin_path, "--stream", str(req.device_index), req.display_mode]
        if is_ffmpeg_native:
            cmd_engine += ["--noflip", "--udp-port", str(UDP_IPC_PORT)]
            if req.video_path and os.path.exists(req.video_path):
                cmd_engine += ["--video", req.video_path]
            if req.start_time is not None and req.start_time > 0.0:
                cmd_engine += ["--time", f"{req.start_time:.3f}"]
            logger.info(f"[DeckLink] Engine mode: Direct C++ in-memory decoder (UDP IPC {UDP_IPC_PORT}): {' '.join(cmd_engine)}")
        else:
            logger.info(f"[DeckLink] Engine mode: WebSocket Push (flip+rgba default): {' '.join(cmd_engine)}")


        try:
            engine_proc = subprocess.Popen(
                cmd_engine,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
                **_NO_WINDOW
            )

            # Tunggu READY signal
            ready = False
            sdi_hardware_confirmed = False
            for _ in range(30):
                line = engine_proc.stdout.readline().decode('utf-8', errors='ignore').strip()
                if "SDI Hardware Output ENABLED" in line:
                    sdi_hardware_confirmed = True
                    logger.info(f"[DeckLink] {line}")
                if "READY" in line:
                    ready = True
                    break
                if engine_proc.poll() is not None:
                    err = engine_proc.stderr.read().decode('utf-8', errors='ignore')
                    raise RuntimeError(f"DeckLink engine exited prematurely: {err}")

            if not ready:
                _stop_all_procs()
                raise RuntimeError("DeckLink engine timed out waiting for READY signal")

            # Continuously drain stdout & stderr so OS pipe buffers never fill up and stall the engine
            def _drain_decklink_pipe(pipe):
                try:
                    while pipe and pipe.read(4096):
                        pass
                except Exception:
                    pass

            threading.Thread(target=_drain_decklink_pipe, args=(engine_proc.stdout,), daemon=True).start()
            threading.Thread(target=_drain_decklink_pipe, args=(engine_proc.stderr,), daemon=True).start()

            state.engine_proc = engine_proc
            state.active_device_index = req.device_index
            state.active_mode = req.display_mode
            state.is_streaming = True
            state.bgra_native = req.bgra_native
            state.mode = "ffmpeg_native" if is_ffmpeg_native else "websocket_push"
            state.fps = _display_mode_to_fps_float(req.display_mode)

            logger.info(f"[DeckLink] Hardware Output running on device {req.device_index} ({req.display_mode})")

            # Mode FFmpeg Native — jalankan FFmpeg dan pipe ke engine
            if is_ffmpeg_native:
                state.video_path = req.video_path
                state.still_path = req.still_path
                state.split_mode = bool(req.split_mode)
                state.split_left_path = req.split_left_path
                state.split_right_path = req.split_right_path
                state.split_pos = req.split_pos if req.split_pos is not None else 50.0
                state.loop = req.loop
                # Simpan View Assists, Bypass, & Primary/CDL/LUT ke state
                state.view_mode      = req.view_mode or "lut1"
                state.bypass         = bool(req.bypass)
                state.zebra_mode     = req.zebra_mode or "highlights"
                state.log_format     = req.log_format or "sony_slog3"
                state.exposure       = req.exposure or 0.0
                state.contrast       = req.contrast if req.contrast is not None else 1.0
                state.pivot          = req.pivot if req.pivot is not None else 0.18
                state.temperature    = req.temperature or 0.0
                state.tint           = req.tint or 0.0
                state.highlights     = req.highlights or 0.0
                state.shadows        = req.shadows or 0.0
                state.cdl_slope      = req.cdl_slope
                state.cdl_offset     = req.cdl_offset
                state.cdl_power      = req.cdl_power
                state.cdl_saturation = req.cdl_saturation
                state.lut_path       = req.lut_path
                state.lut_mix        = req.lut_mix
                state.curves         = req.curves
                if req.sync_offset_frames is not None:
                    state.sync_offset_frames = max(-30.0, min(30.0, float(req.sync_offset_frames)))
                state.last_known_time = req.start_time
                state.is_paused      = req.is_paused

                # Kirim initial grade parameters ke C++ engine via UDP IPC
                _sync_decklink_grade()

                if req.is_paused or not req.video_path:
                    # Mulai dalam kondisi PAUSED / Still hold — hold pada hardware VSYNC
                    state.is_paused = True
                    if req.still_path and os.path.exists(req.still_path) and req.start_time <= 0.05:
                        ok = _render_and_send_still_to_socket(still_path=req.still_path)
                        if not ok:
                            _send_single_frame_to_engine(req.start_time)
                        logger.info(f"[DeckLink] Started in Log Still hold mode: {req.still_path} (ok={ok})")
                    elif req.video_path:
                        clean_vp = req.video_path.replace("\\", "/")
                        _send_udp_grade({"action": "pause", "time": req.start_time, "video_path": clean_vp})
                        logger.info(f"[DeckLink] Started in PAUSED video hold mode at t={req.start_time:.3f}s: {clean_vp}")
                    else:
                        _send_single_frame_to_engine(req.start_time)
                        logger.info(f"[DeckLink] Started in Still hold mode at t={req.start_time:.3f}s (mode={state.view_mode})")
                else:
                    # Mulai langsung playback continuous
                    state.is_paused = False
                    state.play_start_time = time.monotonic()
                    clean_vp = req.video_path.replace("\\", "/")
                    _send_udp_grade({"action": "play", "time": req.start_time, "video_path": clean_vp, "loop": state.loop})
                    logger.info(f"[DeckLink] Video Playing at t={req.start_time:.3f}s (mode={state.view_mode}): {clean_vp}")

                return {
                    "ok": True,
                    "status": "active",
                    "mode": "ffmpeg_native",
                    "is_paused": state.is_paused,
                    "device_index": req.device_index,
                    "display_mode": req.display_mode,
                    "video_path": req.video_path,
                    "fps": _display_mode_to_fps(req.display_mode),
                    "sdi_enabled": sdi_hardware_confirmed if req.device_index >= 0 else False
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
                    "display_mode": req.display_mode,
                    "sdi_enabled": sdi_hardware_confirmed if req.device_index >= 0 else False
                }

        except Exception as e:
            logger.warning(f"[DeckLink] Failed to start DeckLink output: {e}")
            _stop_all_procs()
            return {"ok": False, "error": str(e), "detail": str(e)}


@router.post("/seek")
def decklink_seek(body: dict):
    """
    Seek ke posisi baru via direct in-memory C++ engine (0ms latency, zero subprocess).
    Jika still_path aktif: render 1 frame instan dan push ke memory socket.
    """
    seek_time = float(body.get("time", 0))
    with state.lock:
        if not state.is_streaming or not state.engine_proc:
            return {"ok": False, "error": "Not streaming"}
        if not state.video_path and not state.still_path:
            return {"ok": False, "error": "Not in FFmpeg native mode"}
        seek_time = float(body.get("time", 0.0))
        state.last_known_time = seek_time

        if state.video_path:
            clean_vp = state.video_path.replace("\\", "/")
            _sync_decklink_grade(action="pause", extra={"time": seek_time, "video_path": clean_vp})
            _sync_decklink_grade(action="seek", extra={"time": seek_time, "video_path": clean_vp})
            logger.info(f"[DeckLink] Direct C++ Engine Seek & Pause to t={seek_time:.3f}s")
        else:
            _sync_decklink_grade()
            _send_single_frame_to_engine(seek_time)

        return {"ok": True, "seek_time": seek_time, "is_paused": state.is_paused}


@router.post("/sync")
def decklink_sync(body: dict):
    """Heartbeat sync from GUI WebKit player to keep C++ engine in phase-lock."""
    if not state.is_streaming or not state.engine_proc:
        return {"ok": False}
    current_time = float(body.get("time", 0))
    _send_udp_grade({"action": "sync", "time": current_time, "sync_offset_frames": state.sync_offset_frames})
    return {"ok": True}


@router.post("/pause")
def decklink_pause(body: dict):
    """
    Pause: kirim perintah pause ke C++ engine via UDP. Engine tetap hidup dan hold frame pada VSYNC hardware.
    """
    with state.lock:
        current_time = float(body.get("time", state.last_known_time))

        if not state.is_streaming or not state.engine_proc:
            return {"ok": False, "error": "Not streaming"}

        state.last_known_time = current_time
        state.is_paused = True
        state.speed = 0.0
        _stop_ffmpeg_only()
        clean_vp = state.video_path.replace("\\", "/") if state.video_path else ""
        _sync_decklink_grade(action="pause", extra={"time": current_time, "speed": 0.0, "video_path": clean_vp})
        logger.info(f"[DeckLink] Paused at t={current_time:.3f}s — holding frame on hardware VSYNC")
        return {"ok": True, "paused": True, "time": current_time}


@router.post("/play")
def decklink_play(body: dict):
    """
    Play: mulai continuous playback via direct in-memory C++ decoding (The Bridge 2.0).
    Mendukung speed maju (1x, 2x, 4x, 8x) maupun reverse shuttle (-1x, -2x, -4x, -8x).
    """
    with state.lock:
        start_time = float(body.get("time", state.last_known_time))
        video_path = body.get("video_path")
        speed = float(body.get("speed", 1.0))

        if not state.is_streaming or not state.engine_proc:
            return {"ok": False, "error": "Not streaming"}

        if video_path and os.path.exists(video_path):
            state.video_path = video_path

        state.loop = bool(body.get("loop", False))
        if "mark_in" in body: state.mark_in = float(body["mark_in"]) if body["mark_in"] is not None else None
        if "mark_out" in body: state.mark_out = float(body["mark_out"]) if body["mark_out"] is not None else None
        state.speed = speed

        if "view_mode" in body and body["view_mode"] is not None: state.view_mode = body["view_mode"]
        if "bypass" in body and body["bypass"] is not None:       state.bypass = bool(body["bypass"])
        if "zebra_mode" in body and body["zebra_mode"] is not None: state.zebra_mode = body["zebra_mode"]
        if "log_format" in body and body["log_format"] is not None: state.log_format = body["log_format"]
        if "exposure" in body and body["exposure"] is not None: state.exposure       = float(body["exposure"])
        if "contrast" in body and body["contrast"] is not None: state.contrast       = float(body["contrast"])
        if "pivot" in body and body["pivot"] is not None:       state.pivot          = float(body["pivot"])
        if "temperature" in body and body["temperature"] is not None: state.temperature = float(body["temperature"])
        if "tint" in body and body["tint"] is not None:         state.tint           = float(body["tint"])
        if "highlights" in body and body["highlights"] is not None: state.highlights = float(body["highlights"])
        if "shadows" in body and body["shadows"] is not None:   state.shadows        = float(body["shadows"])
        if "cdl_slope" in body and body["cdl_slope"]:           state.cdl_slope      = body["cdl_slope"]
        if "cdl_offset" in body and body["cdl_offset"]:         state.cdl_offset     = body["cdl_offset"]
        if "cdl_power" in body and body["cdl_power"]:           state.cdl_power      = body["cdl_power"]
        if "cdl_saturation" in body and body["cdl_saturation"]: state.cdl_saturation = float(body["cdl_saturation"])
        if "lut_path" in body:                                  state.lut_path       = resolve_decklink_lut_path(body["lut_path"])
        if "lut_mix" in body and body["lut_mix"] is not None:  state.lut_mix        = float(body["lut_mix"])
        if "curves" in body:                                   state.curves         = body["curves"]

        if not state.video_path:
            return {"ok": False, "error": "No video file available for playback"}

        state.last_known_time = start_time
        state.is_paused = False

        _stop_ffmpeg_only()
        clean_vp = state.video_path.replace("\\", "/") if state.video_path else ""
        _sync_decklink_grade(action="play", extra={"time": start_time, "speed": speed, "video_path": clean_vp, "loop": state.loop})
        logger.info(f"[DeckLink] Playing from t={start_time:.3f}s, speed={speed}x (mode={state.view_mode}): {state.video_path}")
        return {"ok": True, "playing": True, "time": start_time, "speed": speed, "fps": state.fps}


@router.post("/speed")
def decklink_speed(body: dict):
    """
    Update playback shuttle speed on-the-fly via direct UDP IPC to C++ engine.
    """
    with state.lock:
        if not state.is_streaming or not state.engine_proc:
            return {"ok": False, "error": "Not streaming"}
        speed = float(body.get("speed", 1.0))
        state.speed = speed
        _send_udp_grade({"action": "speed", "speed": speed})
        logger.info(f"[DeckLink] Transport speed set to {speed}x")
        return {"ok": True, "speed": speed}


@router.post("/transport")
def decklink_transport(body: dict):
    """
    Unified transport command dispatch for play, pause, seek, scrub, speed.
    """
    with state.lock:
        if not state.is_streaming or not state.engine_proc:
            return {"ok": False, "error": "Not streaming"}
        action = body.get("action")
        if action == "pause":
            state.is_paused = True
            state.speed = 0.0
        elif action == "play":
            state.is_paused = False
            state.speed = float(body.get("speed", 1.0))
        elif action == "speed":
            state.speed = float(body.get("speed", 1.0))
        _send_udp_grade(body)
        return {"ok": True}



def _apply_grade_payload(body: dict) -> bool:
    """Apply grade parameters and top-bar assists instantly to C++ engine via UDP IPC."""
    with state.lock:
        if not state.is_streaming or not state.engine_proc:
            return False

        # Update Top-Bar View Assists & Bypass state
        if "view_mode" in body and body["view_mode"] is not None: state.view_mode = body["view_mode"]
        if "bypass" in body and body["bypass"] is not None:       state.bypass = bool(body["bypass"])
        if "zebra_mode" in body and body["zebra_mode"] is not None: state.zebra_mode = body["zebra_mode"]
        if "log_format" in body and body["log_format"] is not None: state.log_format = body["log_format"]
        if "loop" in body and body["loop"] is not None:             state.loop = bool(body["loop"])

        # Update Primary & CDL/LUT state
        if "exposure" in body and body["exposure"] is not None: state.exposure       = float(body["exposure"])
        if "contrast" in body and body["contrast"] is not None: state.contrast       = float(body["contrast"])
        if "pivot" in body and body["pivot"] is not None:       state.pivot          = float(body["pivot"])
        if "temperature" in body and body["temperature"] is not None: state.temperature = float(body["temperature"])
        if "tint" in body and body["tint"] is not None:         state.tint           = float(body["tint"])
        if "highlights" in body and body["highlights"] is not None: state.highlights = float(body["highlights"])
        if "shadows" in body and body["shadows"] is not None:   state.shadows        = float(body["shadows"])
        if "cdl_slope" in body:      state.cdl_slope      = body["cdl_slope"]
        if "cdl_offset" in body:     state.cdl_offset     = body["cdl_offset"]
        if "cdl_power" in body:      state.cdl_power      = body["cdl_power"]
        if "cdl_saturation" in body: state.cdl_saturation = float(body["cdl_saturation"]) if body["cdl_saturation"] is not None else None
        
        # Only update lut_path if explicitly specified; do not wipe out cached LUT on view_mode toggle
        if "lut_path" in body:
            raw_lp = body["lut_path"]
            if raw_lp:
                state.lut_path = resolve_decklink_lut_path(raw_lp)
            elif body.get("clear_lut") or (raw_lp == "" and state.view_mode == "lut1"):
                state.lut_path = None
        if "lut_mix" in body and body["lut_mix"] is not None: state.lut_mix = float(body["lut_mix"])
        if "curves" in body:         state.curves         = body["curves"]
        
        has_media_change = False
        if "split_mode" in body:
            new_split = bool(body["split_mode"])
            if new_split != state.split_mode:
                state.split_mode = new_split
                has_media_change = True
        if "split_left_path" in body and body["split_left_path"]:
            new_l = resolve_decklink_media_path(body["split_left_path"])
            if new_l and os.path.normpath(new_l) != os.path.normpath(state.split_left_path or ""):
                state.split_left_path = new_l
                has_media_change = True
        if "split_right_path" in body and body["split_right_path"]:
            new_r = resolve_decklink_media_path(body["split_right_path"])
            if new_r and os.path.normpath(new_r) != os.path.normpath(state.split_right_path or ""):
                state.split_right_path = new_r
                has_media_change = True
        if "split_pos" in body and body["split_pos"] is not None:
            new_pos = float(body["split_pos"])
            if abs(new_pos - state.split_pos) > 0.1:
                state.split_pos = new_pos
                has_media_change = True
        if "still_path" in body and body["still_path"]:
            new_still = resolve_decklink_media_path(body["still_path"])
            if new_still and os.path.normpath(new_still) != os.path.normpath(state.still_path or ""):
                state.still_path = new_still
                has_media_change = True
        if "video_path" in body and body["video_path"]:
            new_vid = resolve_decklink_media_path(body["video_path"])
            if new_vid and os.path.normpath(new_vid) != os.path.normpath(state.video_path or ""):
                state.video_path = new_vid
                has_media_change = True
        if "time" in body and body["time"] is not None: 
            state.last_known_time = float(body["time"])
            if "frame" in body and body["frame"] is not None:
                state.last_known_frame = int(body["frame"])
            else:
                state.last_known_frame = int(round(state.last_known_time * state.fps))
        elif "frame" in body and body["frame"] is not None:
            state.last_known_frame = int(body["frame"])
            state.last_known_time = float(state.last_known_frame / max(1.0, state.fps))

        # Hot-update SDI sync offset (from UI slider)
        if "sync_offset_frames" in body and body["sync_offset_frames"] is not None:
            new_offset = float(body["sync_offset_frames"])
            state.sync_offset_frames = max(-30.0, min(30.0, new_offset))

        _sync_decklink_grade()

        # Re-render frame from python socket ONLY if a completely different still/split file is selected or paused on Linux
        if state.is_paused and has_media_change:
            _send_single_frame_to_engine(state.last_known_time)

        return True

@router.post("/update_grade")
def decklink_update_grade(body: dict = Body(...)):
    """
    Hot reload CDL, Curves, LUT, assists, atau split view parameter saat modal QuickCDL aktif.
    Mengirim parameter baru via ultra-low latency UDP IPC ke C++ engine.
    """
    if not state.is_streaming or not state.engine_proc:
        return {"ok": False, "error": "Not streaming"}
    applied = _apply_grade_payload(body)
    return {"ok": applied, "applied": applied, "mode": "udp_live_ipc"}

@router.websocket("/ws")
async def decklink_websocket_stream(websocket: WebSocket):
    """
    Ultra-High-Throughput WebSocket handler: terima raw RGBA frame dari browser (WebSocket fallback mode).
    Jika mode ffmpeg_native aktif, frame WebSocket diabaikan untuk mencegah pipe collision & upside down.
    """
    await websocket.accept()
    expected_size = 1920 * 1080 * 4
    frame_q = queue.Queue(maxsize=1)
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
        sock = None
        sock_path = "/tmp/loaderflow_decklink.sock"

        def _get_socket():
            nonlocal sock
            if sock:
                return sock
            try:
                if sys.platform == "win32":
                    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    s.settimeout(1.0)
                    s.connect(("127.0.0.1", 9098))
                else:
                    if not os.path.exists(sock_path):
                        return None
                    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    s.settimeout(1.0)
                    s.connect(sock_path)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 16 * 1024 * 1024)
                sock = s
                return sock
            except Exception:
                sock = None
                return None

        while not stop_event.is_set():
            try:
                data = frame_q.get(timeout=0.05)
            except queue.Empty:
                # If FFmpeg is running forward, ensure sock is closed immediately so FFmpeg has 100% exclusive access
                if sock and state.ffmpeg_proc and state.ffmpeg_proc.poll() is None and not state.is_paused:
                    try: sock.close()
                    except Exception: pass
                    sock = None
                continue

            if data is None:
                break

            # If playing forward via FFmpeg, don't write WebSocket frames and close any open socket
            if state.ffmpeg_proc and state.ffmpeg_proc.poll() is None and not state.is_paused:
                if sock:
                    try: sock.close()
                    except Exception: pass
                    sock = None
                continue

            if state.is_streaming and state.engine_proc:
                s = _get_socket()
                if s:
                    try:
                        t0 = _time.monotonic()
                        s.sendall(data)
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
                        if sock:
                            try: sock.close()
                            except Exception: pass
                        sock = None
                else:
                    # Fallback to stdin if socket not present
                    engine = state.engine_proc
                    if engine and engine.stdin:
                        try:
                            engine.stdin.write(data)
                            engine.stdin.flush()
                            _diag_written += 1
                        except (BrokenPipeError, OSError):
                            pass

        if sock:
            try: sock.close()
            except Exception: pass

    t = threading.Thread(target=_writer_thread, daemon=True, name="decklink-ws-writer")
    t.start()

    try:
        while True:
            msg = await websocket.receive()
            if "bytes" in msg and msg["bytes"]:
                data = msg["bytes"]
                _diag_received += 1
                if state.ffmpeg_proc and state.ffmpeg_proc.poll() is None and not state.is_paused:
                    continue

                if len(data) == expected_size and state.is_streaming and state.engine_proc:
                    while not frame_q.empty():
                        try:
                            frame_q.get_nowait()
                            _diag_dropped += 1
                        except queue.Empty:
                            break
                    frame_q.put_nowait(data)
            elif "text" in msg and msg["text"]:
                try:
                    payload = json.loads(msg["text"])
                    _apply_grade_payload(payload)
                except Exception as err:
                    logger.debug(f"[DeckLink WS] Text grade payload error: {err}")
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
    if not state.is_streaming or not state.engine_proc:
        return {"ok": False, "error": "DeckLink SDI output is not running"}

    try:
        body = await request.body()
        expected_size = 1920 * 1080 * 4

        if len(body) == expected_size:
            sock_path = "/tmp/loaderflow_decklink.sock"
            sent = False
            if sys.platform != "win32" and os.path.exists(sock_path):
                try:
                    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    s.settimeout(1.0)
                    s.connect(sock_path)
                    s.sendall(body)
                    s.close()
                    sent = True
                except Exception:
                    pass
            if not sent and state.engine_proc and state.engine_proc.stdin:
                state.engine_proc.stdin.write(body)
                state.engine_proc.stdin.flush()
            return {"ok": True}
        else:
            return {"ok": False, "error": f"Invalid frame size: {len(body)} (expected {expected_size})"}
    except Exception as e:
        logger.error(f"Error pushing frame to DeckLink: {e}")
        return {"ok": False, "error": str(e)}

@router.post("/stop")
def stop_decklink_stream():
    """Stop active DeckLink SDI output session and release hardware port."""
    with state.lock:
        _stop_all_procs()
        state.active_device_index = None
        state.active_mode = None
        return {"ok": True, "status": "stopped"}

@router.get("/status")
def get_decklink_status():
    """Get status of active DeckLink SDI streaming session."""
    with state.lock:
        # Check if native engine process is alive
        if state.is_streaming and state.engine_proc and state.engine_proc.poll() is not None:
            logger.warning(f"[DeckLink] Engine process terminated with code {state.engine_proc.poll()} — resetting streaming state")
            state.is_streaming = False
            state.engine_proc = None
            state.is_paused = True

        if state.is_streaming and not state.is_paused and state.ffmpeg_proc and state.play_start_time > 0:
            decklink_time = (time.monotonic() - state.play_start_time) + state.play_start_offset
        else:
            decklink_time = state.last_known_time

        return {
            "ok": True,
            "is_streaming": state.is_streaming,
            "device_index": state.active_device_index,
            "display_mode": state.active_mode,
            "video_path": state.video_path,
            "mode": state.mode if state.is_streaming else "idle",
            "playback_time": decklink_time,
            "frames_written": state.frames_written,
            "fps": state.fps,
            "is_paused": state.is_paused,
            "is_sdi_active": bool(state.is_streaming and state.active_device_index is not None and state.active_device_index >= 0),
            "is_virtual": bool(state.is_streaming and state.active_device_index is not None and state.active_device_index < 0)
        }


# ─── Live Feed & On-Set Look Bank Architecture (V2 Studio Milestone) ─────────

class StartLiveFeedRequest(BaseModel):
    input_device_index: int = 0
    output_device_index: Optional[int] = -1
    display_mode: str = "1080p25"
    log_format: Optional[str] = "sony_slog3"
    view_mode: Optional[str] = "lut1"
    custom_lut_path: Optional[str] = None
    custom_lut_mix: Optional[float] = 1.0


class GrabLiveLookRequest(BaseModel):
    project_path: Optional[str] = None
    scene: Optional[str] = "1"
    shot: Optional[str] = "1"
    take: Optional[str] = "1"
    camera_label: Optional[str] = "CAM A"
    notes: Optional[str] = ""
    # Color Grading Parameters
    exposure: Optional[float] = 0.0
    contrast: Optional[float] = 1.0
    pivot: Optional[float] = 0.18
    temperature: Optional[float] = 0.0
    tint: Optional[float] = 0.0
    highlights: Optional[float] = 0.0
    shadows: Optional[float] = 0.0
    slope_r: Optional[float] = 1.0
    slope_g: Optional[float] = 1.0
    slope_b: Optional[float] = 1.0
    offset_r: Optional[float] = 0.0
    offset_g: Optional[float] = 0.0
    offset_b: Optional[float] = 0.0
    power_r: Optional[float] = 1.0
    power_g: Optional[float] = 1.0
    power_b: Optional[float] = 1.0
    saturation: Optional[float] = 1.0
    lut_name: Optional[str] = None
    lut_path: Optional[str] = None
    lut_mix: Optional[float] = 1.0
    log_format: Optional[str] = "sony_slog3"
    image_base64: Optional[str] = None


def generate_cdl_xml(look_id: str, scene: str, shot: str, take: str, cdl_data: dict) -> str:
    """Generate standard ASC CDL XML string (v1.2 conformant with DaVinci Resolve)."""
    slope_r = cdl_data.get("slope_r", 1.0)
    slope_g = cdl_data.get("slope_g", 1.0)
    slope_b = cdl_data.get("slope_b", 1.0)
    offset_r = cdl_data.get("offset_r", 0.0)
    offset_g = cdl_data.get("offset_g", 0.0)
    offset_b = cdl_data.get("offset_b", 0.0)
    power_r = cdl_data.get("power_r", 1.0)
    power_g = cdl_data.get("power_g", 1.0)
    power_b = cdl_data.get("power_b", 1.0)
    sat = cdl_data.get("saturation", 1.0)

    xml_lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<ColorCorrectionCollection xmlns="urn:ASC:CDL:v1.2">',
        f'  <ColorCorrection id="{look_id}">',
        '    <SOPNode>',
        f'      <Slope>{slope_r:.6f} {slope_g:.6f} {slope_b:.6f}</Slope>',
        f'      <Offset>{offset_r:.6f} {offset_g:.6f} {offset_b:.6f}</Offset>',
        f'      <Power>{power_r:.6f} {power_g:.6f} {power_b:.6f}</Power>',
        '    </SOPNode>',
        '    <SatNode>',
        f'      <Saturation>{sat:.6f}</Saturation>',
        '    </SatNode>',
        '    <Description>',
        f'      Scene: {scene} | Shot: {shot} | Take: {take}',
        '    </Description>',
        '  </ColorCorrection>',
        '</ColorCorrectionCollection>'
    ]
    return '\n'.join(xml_lines)


@router.post("/live/start")
def start_live_feed(req: StartLiveFeedRequest):
    """
    Start DeckLink SDI Live Feed session.
    If output_device_index >= 0, enables simultaneous real-time SDI output monitor playout.
    """
    with state.lock:
        _stop_all_procs()
        state.is_streaming = True
        state.video_path = None  # Ensure WebSocket frames pass through to SDI playout
        state.active_device_index = req.output_device_index if req.output_device_index is not None and req.output_device_index >= 0 else None
        state.active_mode = req.display_mode
        state.fps = _display_mode_to_fps_float(req.display_mode)
        state.view_mode = "log"  # Pass through graded canvas frames 1:1 without double-grading
        state.log_format = req.log_format or "sony_slog3"
        state.custom_lut_path = req.custom_lut_path
        state.custom_lut_mix = req.custom_lut_mix if req.custom_lut_mix is not None else 1.0

        # P1-14 pre-spawn probe: kalau engine decklink_output_engine sudah jalan
        # (owner mana pun — Rust/Tauri, sidecar lain, atau sisa crash) DAN engine
        # milik sidecar tidak hidup, JANGAN spawn engine kedua. Dua engine di
        # mac/linux sama-sama bind TCP 8765 → salah satu kalah → WS transport
        # gagal. Engine eksternal bukan milik sidecar → state.engine_proc tetap
        # None (sama seperti jalur READY-timeout yang sudah ada; konsumen sudah
        # guard terhadap None).
        _external_engine_running = _engine_process_running() and (
            state.engine_proc is None or state.engine_proc.poll() is not None
        )
        if _external_engine_running:
            logger.info("[DeckLink Live] Engine already running externally — reusing, not double-spawning (P1-14 probe)")

        # Start DeckLink engine if output device is selected
        if not _external_engine_running:
            bin_path = get_engine_binary()
            if os.path.exists(bin_path) and req.output_device_index is not None and req.output_device_index >= 0:
                cmd = [bin_path, "--stream", str(req.output_device_index), req.display_mode]
                logger.info(f"[DeckLink Live] Spawning SDI output engine: {' '.join(cmd)}")
                try:
                    engine_proc = subprocess.Popen(
                        cmd,
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        bufsize=0,
                        **_NO_WINDOW
                    )
                    ready = False
                    for _ in range(30):
                        line = engine_proc.stdout.readline().decode('utf-8', errors='ignore').strip()
                        if "READY" in line:
                            ready = True
                            break
                        if engine_proc.poll() is not None:
                            err = engine_proc.stderr.read().decode('utf-8', errors='ignore')
                            logger.error(f"[DeckLink Live] Engine exited prematurely: {err}")
                            break
                    if ready:
                        state.engine_proc = engine_proc
                        logger.info(f"[DeckLink Live] Engine READY on SDI output #{req.output_device_index}")
                    else:
                        engine_proc.kill()
                        logger.error("[DeckLink Live] Timed out waiting for READY from engine")
                except Exception as e:
                    logger.error(f"[DeckLink Live] Failed to spawn engine proc: {e}")

        return {
            "ok": True,
            "status": "live_feed_started",
            "input_device_index": req.input_device_index,
            "output_device_index": req.output_device_index,
            "display_mode": req.display_mode
        }


@router.post("/live/stop")
def stop_live_feed():
    """Stop active Live Feed session."""
    with state.lock:
        _stop_all_procs()
        state.active_device_index = None
        state.active_mode = None
        return {"ok": True, "status": "live_feed_stopped"}


@router.post("/live/grab_still")
def grab_live_look(req: GrabLiveLookRequest):
    """
    Save current on-set look snapshot (still frame image + ASC CDL XML + JSON metadata)
    into the project's session_looks/ bank.
    """
    import base64
    import datetime

    proj_path = req.project_path
    if not proj_path or not os.path.exists(proj_path):
        # Fallback to TEMP folder if no project is active
        proj_path = os.environ.get("TEMP", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

    session_dir = os.path.join(proj_path, "session_looks")
    os.makedirs(session_dir, exist_ok=True)

    timestamp_str = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_scene = "".join(c for c in (req.scene or "1") if c.isalnum() or c in ("-", "_"))
    safe_shot = "".join(c for c in (req.shot or "1") if c.isalnum() or c in ("-", "_"))
    safe_take = "".join(c for c in (req.take or "1") if c.isalnum() or c in ("-", "_"))
    safe_cam = "".join(c for c in (req.camera_label or "CAM_A") if c.isalnum() or c in ("-", "_"))

    look_id = f"LOOK_{timestamp_str}_SC{safe_scene}_SH{safe_shot}_TK{safe_take}"
    base_name = f"{timestamp_str}_SC{safe_scene}_SH{safe_shot}_TK{safe_take}_{safe_cam}"

    # 1. Save Still Frame JPG
    still_filename = f"{base_name}.jpg"
    still_path = os.path.join(session_dir, still_filename)
    if req.image_base64:
        try:
            clean_b64 = req.image_base64
            if "," in clean_b64:
                clean_b64 = clean_b64.split(",", 1)[1]
            img_bytes = base64.b64decode(clean_b64)
            with open(still_path, "wb") as f:
                f.write(img_bytes)
        except Exception as e:
            logger.error(f"[DeckLink Live] Failed to write still image: {e}")

    # 2. Save ASC CDL XML file
    cdl_filename = f"{base_name}.cdl"
    cdl_path = os.path.join(session_dir, cdl_filename)
    cdl_data = {
        "exposure": req.exposure or 0.0,
        "contrast": req.contrast or 1.0,
        "pivot": req.pivot or 0.18,
        "temperature": req.temperature or 0.0,
        "tint": req.tint or 0.0,
        "highlights": req.highlights or 0.0,
        "shadows": req.shadows or 0.0,
        "slope_r": req.slope_r or 1.0,
        "slope_g": req.slope_g or 1.0,
        "slope_b": req.slope_b or 1.0,
        "offset_r": req.offset_r or 0.0,
        "offset_g": req.offset_g or 0.0,
        "offset_b": req.offset_b or 0.0,
        "power_r": req.power_r or 1.0,
        "power_g": req.power_g or 1.0,
        "power_b": req.power_b or 1.0,
        "saturation": req.saturation or 1.0,
    }
    cdl_xml = generate_cdl_xml(look_id, req.scene or "1", req.shot or "1", req.take or "1", cdl_data)
    try:
        with open(cdl_path, "w", encoding="utf-8") as f:
            f.write(cdl_xml)
    except Exception as e:
        logger.error(f"[DeckLink Live] Failed to write CDL XML: {e}")

    # 3. Update session_looks.json database
    db_path = os.path.join(session_dir, "session_looks.json")
    looks_list = []
    if os.path.exists(db_path):
        try:
            with open(db_path, "r", encoding="utf-8") as f:
                looks_list = json.load(f)
        except Exception:
            looks_list = []

    new_look_entry = {
        "id": look_id,
        "timestamp": datetime.datetime.now().isoformat(),
        "scene": req.scene or "1",
        "shot": req.shot or "1",
        "take": req.take or "1",
        "camera_label": req.camera_label or "CAM A",
        "notes": req.notes or "",
        "still_file": still_filename,
        "cdl_file": cdl_filename,
        "lut_name": req.lut_name or "",
        "lut_path": req.lut_path or "",
        "lut_mix": req.lut_mix if req.lut_mix is not None else 1.0,
        "log_format": req.log_format or "sony_slog3",
        "cdl": cdl_data
    }

    # Prepend newest look at the beginning of the bank
    looks_list.insert(0, new_look_entry)

    try:
        with open(db_path, "w", encoding="utf-8") as f:
            json.dump(looks_list, f, indent=2)
    except Exception as e:
        logger.error(f"[DeckLink Live] Failed to update session_looks.json: {e}")

    return {
        "ok": True,
        "look": new_look_entry,
        "message": f"Saved look {look_id} to Session Look Bank."
    }


@router.get("/live/session_bank")
def get_session_bank(project_path: Optional[str] = None):
    """Retrieve all looks captured in the Session Look Bank."""
    proj_path = project_path
    if not proj_path or not os.path.exists(proj_path):
        proj_path = os.environ.get("TEMP", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

    session_dir = os.path.join(proj_path, "session_looks")
    db_path = os.path.join(session_dir, "session_looks.json")

    if not os.path.exists(db_path):
        return {"ok": True, "looks": []}

    try:
        with open(db_path, "r", encoding="utf-8") as f:
            looks = json.load(f)
            return {"ok": True, "looks": looks}
    except Exception as e:
        logger.error(f"[DeckLink Live] Error reading session_looks.json: {e}")
        return {"ok": False, "error": str(e), "looks": []}


@router.delete("/live/session_bank/{look_id}")
def delete_session_look(look_id: str, project_path: Optional[str] = None):
    """Delete a look from the Session Look Bank."""
    proj_path = project_path
    if not proj_path or not os.path.exists(proj_path):
        proj_path = os.environ.get("TEMP", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

    session_dir = os.path.join(proj_path, "session_looks")
    db_path = os.path.join(session_dir, "session_looks.json")

    if not os.path.exists(db_path):
        return {"ok": False, "error": "Session bank not found."}

    try:
        with open(db_path, "r", encoding="utf-8") as f:
            looks = json.load(f)

        target = next((l for l in looks if l.get("id") == look_id), None)
        if not target:
            return {"ok": False, "error": f"Look ID '{look_id}' not found."}

        looks = [l for l in looks if l.get("id") != look_id]

        # Clean up files
        if target.get("still_file"):
            sf = os.path.join(session_dir, target["still_file"])
            if os.path.exists(sf):
                try: os.remove(sf)
                except Exception: pass

        if target.get("cdl_file"):
            cf = os.path.join(session_dir, target["cdl_file"])
            if os.path.exists(cf):
                try: os.remove(cf)
                except Exception: pass

        with open(db_path, "w", encoding="utf-8") as f:
            json.dump(looks, f, indent=2)

        return {"ok": True, "message": f"Deleted look '{look_id}'."}
    except Exception as e:
        logger.error(f"[DeckLink Live] Error deleting look from session bank: {e}")
        return {"ok": False, "error": str(e)}


@router.get("/live/ip_camera_mjpeg")
def stream_ip_camera_mjpeg(rtsp_url: Optional[str] = None):
    """
    Ultra-low latency MJPEG proxy relay for IP camera / CCTV RTSP stream into browser WebGL / canvas.
    Optimized for zero-lag live preview (<100ms response) with hardware-friendly buffers.
    """
    target_url = rtsp_url or "rtsp://admin:Bond0707@192.168.1.108:554/cam/realmonitor?channel=1&subtype=1"

    def _gen_mjpeg():
        from api.config_manager import get_ffmpeg_path
        ffmpeg_bin = get_ffmpeg_path()
        cmd = [
            ffmpeg_bin,
            "-rtsp_transport", "tcp",
            "-timeout", "3000000",
            "-fflags", "nobuffer+discardcorrupt",
            "-flags", "low_delay",
            "-analyzeduration", "500000",
            "-probesize", "500000",
            "-max_delay", "50000",
            "-threads", "4",
            "-i", target_url,
            "-an",
            "-vf", "scale=-2:720",
            "-c:v", "mjpeg",
            "-q:v", "6",
            "-r", "25",
            "-flush_packets", "1",
            "-f", "mpjpeg",
            "-"
        ]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **_NO_WINDOW)
        try:
            while True:
                chunk = os.read(proc.stdout.fileno(), 32768)
                if not chunk:
                    break
                yield chunk
        except Exception:
            pass
        finally:
            try: proc.kill()
            except Exception: pass

    return StreamingResponse(
        _gen_mjpeg(),
        media_type="multipart/x-mixed-replace; boundary=ffmpeg",
        headers={
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET, OPTIONS",
            "Cache-Control": "no-cache, no-store, must-revalidate"
        }
    )


