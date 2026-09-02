"""
flow_player_manager.py — Native Flow Video Player Bridge
=========================================================
Python bridge antara flow_player_engine (C++ native) dan frontend React.

Arsitektur:
  [Frontend WebGL Canvas] ← WebSocket binary ← [Python WS /api/flow/ws]
                                                      ↑
                                        [Unix Socket /tmp/loaderflow_flow.sock]
                                                      ↑
                                         [flow_player_engine (C++ subprocess)]
                                                      ↑
                                            [UDP JSON commands :9098]
                                                      ↑
                                        [Frontend seeks/grade updates/J-K-L]

Frame format dari engine:
  [4 bytes LE uint32 = frame_size] [BGRA raw bytes]
  [4 bytes = 0xFFFFFFFF sentinel]  [4 bytes LE uint32 = json_size] [JSON string]
"""

import os
import sys
import json
import socket
import struct
import shutil
import subprocess
import threading
import asyncio
import time
import logging
from typing import Optional, Set
from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect, Body
from pydantic import BaseModel

logger = logging.getLogger("flow_player")
router = APIRouter(prefix="/api/flow", tags=["flow_player"])

# ─── Paths & Ports ───────────────────────────────────────────────────────────

ENGINE_BIN = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "native", "flow_player", "flow_player_engine"
)
FLOW_SOCK_PATH = "/tmp/loaderflow_flow.sock"
UDP_IPC_PORT   = 9098

def get_engine_binary() -> str:
    bin_name = "flow_player_engine.exe" if sys.platform == "win32" else "flow_player_engine"
    if hasattr(sys, '_MEIPASS'):
        cand = os.path.join(sys._MEIPASS, "native", "flow_player", bin_name)
        if os.path.exists(cand):
            return cand

    exe_dir = os.path.dirname(sys.executable)
    for sub in [
        os.path.join(exe_dir, "native", "flow_player", bin_name),
        os.path.join(exe_dir, "..", "Resources", "native", "flow_player", bin_name),
        os.path.join(exe_dir, "..", "native", "flow_player", bin_name)
    ]:
        if os.path.exists(sub):
            return os.path.abspath(sub)

    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cand_dev = os.path.join(base_dir, "native", "flow_player", bin_name)
    if os.path.exists(cand_dev):
        return cand_dev

    native_dir = os.path.join(base_dir, "native", "flow_player")
    if os.path.exists(native_dir) and os.path.exists(os.path.join(native_dir, "Makefile")):
        try:
            subprocess.run(["make", "-C", native_dir], capture_output=True, check=True)
            if os.path.exists(cand_dev):
                return cand_dev
        except Exception as e:
            logger.error(f"[FlowPlayer] Failed to auto-compile engine: {e}")

    return ENGINE_BIN

# ─── Engine Process Manager ──────────────────────────────────────────────────

class FlowPlayerEngine:
    def __init__(self):
        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()
        self._server_sock: Optional[socket.socket] = None
        self._client_sock: Optional[socket.socket] = None
        self._reader_thread: Optional[threading.Thread] = None
        self._ws_clients: Set[WebSocket] = set()
        self._ws_lock = asyncio.Lock()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._running = False
        self._frame_buf = bytearray()
        self._meta_buf  = bytearray()

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def start(self):
        """Start the flow_player_engine subprocess and Unix socket server."""
        with self._lock:
            if self._proc and self._proc.poll() is None:
                return  # Already running

            bin_path = get_engine_binary()
            if not os.path.exists(bin_path):
                logger.warning(f"[FlowPlayer] Engine binary not found: {bin_path}")
                return

            # Clean up old socket
            try:
                os.unlink(FLOW_SOCK_PATH)
            except FileNotFoundError:
                pass

            # Start Unix socket server (we listen, engine connects)
            self._server_sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self._server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self._server_sock.bind(FLOW_SOCK_PATH)
            self._server_sock.listen(1)
            self._server_sock.settimeout(10.0)

            # Launch engine subprocess
            cmd = [bin_path, "--sock", FLOW_SOCK_PATH, "--port", str(UDP_IPC_PORT)]
            self._proc = subprocess.Popen(cmd, stderr=subprocess.PIPE)
            logger.info(f"[FlowPlayer] Engine started PID={self._proc.pid}")

            # Continuously drain stderr in background thread to prevent pipe buffer deadlock
            def _drain_stderr(proc):
                try:
                    for line in proc.stderr:
                        if not line: break
                except Exception:
                    pass
            threading.Thread(target=_drain_stderr, args=(self._proc,), daemon=True).start()

            # Accept engine connection
            try:
                conn, _ = self._server_sock.accept()
                self._client_sock = conn
                self._client_sock.setblocking(False)
                logger.info("[FlowPlayer] Engine connected via Unix socket")
            except socket.timeout:
                logger.error("[FlowPlayer] Engine did not connect in time")
                return

            self._running = True
            self._reader_thread = threading.Thread(target=self._socket_reader, daemon=True)
            self._reader_thread.start()

    def stop(self):
        """Gracefully stop the engine."""
        with self._lock:
            self._running = False
            self._send_udp_cmd({"cmd": "quit"})
            time.sleep(0.1)
            if self._proc:
                self._proc.terminate()
                try: self._proc.wait(timeout=2)
                except: self._proc.kill()
                self._proc = None
            if self._client_sock:
                try: self._client_sock.close()
                except: pass
                self._client_sock = None
            if self._server_sock:
                try: self._server_sock.close()
                except: pass
                self._server_sock = None
            if hasattr(self, '_udp_sock') and self._udp_sock:
                try: self._udp_sock.close()
                except: pass
                self._udp_sock = None
            try:
                os.unlink(FLOW_SOCK_PATH)
            except: pass

    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    # ── UDP IPC ───────────────────────────────────────────────────────────────

    def _send_udp_cmd(self, params: dict):
        """Non-blocking UDP command to engine (< 0.05ms)."""
        try:
            if not hasattr(self, '_udp_sock') or self._udp_sock is None:
                self._udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                self._udp_sock.settimeout(0.05)
            payload = json.dumps(params).encode('utf-8')
            self._udp_sock.sendto(payload, ("127.0.0.1", UDP_IPC_PORT))
        except Exception as e:
            logger.debug(f"[FlowPlayer] UDP send failed: {e}")
            try:
                if hasattr(self, '_udp_sock') and self._udp_sock:
                    self._udp_sock.close()
            except:
                pass
            self._udp_sock = None

    # ── Socket Reader Thread ──────────────────────────────────────────────────

    def _socket_reader(self):
        """
        Reads frames and metadata from engine via Unix socket.
        Dispatch to WebSocket clients.
        """
        recv_buf = bytearray()
        CHUNK = 524288  # 512 KB per recv syscall

        while self._running:
            try:
                chunk = self._client_sock.recv(CHUNK)
                if not chunk:
                    logger.warning("[FlowPlayer] Engine socket disconnected")
                    break
                recv_buf.extend(chunk)
            except BlockingIOError:
                time.sleep(0.001)
                continue
            except Exception as e:
                if self._running:
                    logger.error(f"[FlowPlayer] Socket read error: {e}")
                break

            # Parse complete messages from buffer
            while len(recv_buf) >= 4:
                header = struct.unpack_from('<I', recv_buf, 0)[0]

                if header == 0xFFFFFFFF:
                    # Metadata JSON: sentinel + 4-byte json_size + json_string
                    if len(recv_buf) < 8: break
                    json_size = struct.unpack_from('<I', recv_buf, 4)[0]
                    if len(recv_buf) < 8 + json_size: break
                    json_str = recv_buf[8:8+json_size].decode('utf-8', errors='replace')
                    recv_buf = recv_buf[8+json_size:]
                    self._dispatch_metadata(json_str)
                else:
                    # Video frame: 4-byte frame_size + BGRA bytes
                    frame_size = header
                    if len(recv_buf) < 4 + frame_size: break
                    frame_data = bytes(recv_buf[4:4+frame_size])
                    recv_buf = recv_buf[4+frame_size:]
                    self._dispatch_frame(frame_data)

    def _dispatch_frame(self, frame_data: bytes):
        """Push RGBA frame to all connected WebSocket clients."""
        if self._loop and self._ws_clients:
            asyncio.run_coroutine_threadsafe(
                self._broadcast_frame(frame_data), self._loop
            )

    def _dispatch_metadata(self, json_str: str):
        """Push metadata JSON to all connected WebSocket clients."""
        if self._loop and self._ws_clients:
            asyncio.run_coroutine_threadsafe(
                self._broadcast_metadata(json_str), self._loop
            )

    async def _broadcast_frame(self, frame_data: bytes):
        """Send raw BGRA frame to all WebSocket clients."""
        dead = set()
        async with self._ws_lock:
            for ws in self._ws_clients:
                try:
                    await ws.send_bytes(frame_data)
                except Exception:
                    dead.add(ws)
            self._ws_clients -= dead

    async def _broadcast_metadata(self, json_str: str):
        """Send metadata JSON as text to all WebSocket clients."""
        dead = set()
        async with self._ws_lock:
            for ws in self._ws_clients:
                try:
                    await ws.send_text(json_str)
                except Exception:
                    dead.add(ws)
            self._ws_clients -= dead

    # ── Public Control API ────────────────────────────────────────────────────

    def open_file(self, path: str):
        if not self.is_running():
            self.start()
            time.sleep(0.05)
        self._send_udp_cmd({"cmd": "open", "path": path})

    def play(self):
        if not self.is_running():
            self.start()
            time.sleep(0.05)
        self._send_udp_cmd({"cmd": "play"})

    def pause(self):
        if self.is_running():
            self._send_udp_cmd({"cmd": "pause"})

    def seek(self, time_sec: float):
        if not self.is_running():
            self.start()
            time.sleep(0.05)
        self._send_udp_cmd({"cmd": "seek", "time": time_sec})

    def set_speed(self, rate: float):
        """J-K-L shuttle: rate = -8, -4, -2, -1, 0, 1, 2, 4, 8"""
        if not self.is_running():
            self.start()
            time.sleep(0.05)
        self._send_udp_cmd({"cmd": "set_speed", "rate": rate})

    def step(self, delta: int = 1):
        """Frame-accurate step forward (+1) or backward (-1) from memory cache."""
        if not self.is_running():
            self.start()
            time.sleep(0.05)
        self._send_udp_cmd({"cmd": "step", "delta": delta})

    def send_grade(self, params: dict):
        """Push color grade update (< 0.05ms, no playback interruption)."""
        if self.is_running():
            cmd = {"cmd": "grade", **params}
            self._send_udp_cmd(cmd)


# Singleton
_engine = FlowPlayerEngine()


# ─── FastAPI Routes ───────────────────────────────────────────────────────────

@router.on_event("startup")
async def startup():
    """Engine auto-starts on demand when needed."""
    pass

@router.on_event("shutdown")
async def shutdown():
    _engine.stop()

@router.post("/start")
def start_engine():
    _engine.start()
    return {"ok": True, "running": _engine.is_running()}

@router.post("/stop")
def stop_engine():
    _engine.stop()
    return {"ok": True, "running": False}

class OpenRequest(BaseModel):
    path: str

class SeekRequest(BaseModel):
    time: float

class StepRequest(BaseModel):
    delta: int = 1

class SpeedRequest(BaseModel):
    rate: float

@router.post("/open")
def engine_open(req: OpenRequest):
    _engine.open_file(req.path)
    return {"ok": True}

@router.post("/play")
def engine_play():
    _engine.play()
    return {"ok": True}

@router.post("/pause")
def engine_pause():
    _engine.pause()
    return {"ok": True}

@router.post("/seek")
def engine_seek(req: SeekRequest):
    _engine.seek(req.time)
    return {"ok": True}

@router.post("/step")
def engine_step(req: StepRequest):
    _engine.step(req.delta)
    return {"ok": True}

@router.post("/set_speed")
def engine_set_speed(req: SpeedRequest):
    _engine.set_speed(req.rate)
    return {"ok": True}

@router.post("/grade")
def engine_grade(params: dict = Body(...)):
    _engine.send_grade(params)
    return {"ok": True}

@router.websocket("/ws")
async def flow_websocket(websocket: WebSocket):
    """
    WebSocket untuk menerima frame dari engine.
    Binary frames = BGRA raw pixel data (width × height × 4 bytes)
    Text frames = JSON metadata (timecode, loaded, error)
    """
    await websocket.accept()
    if not _engine.is_running():
        _engine.start()

    _engine._loop = asyncio.get_event_loop()
    async with _engine._ws_lock:
        _engine._ws_clients.add(websocket)
    logger.info(f"[FlowPlayer WS] Client connected. Total: {len(_engine._ws_clients)}")

    try:
        while True:
            # Receive commands from frontend (J-K-L etc.)
            msg = await websocket.receive_text()
            try:
                data = json.loads(msg)
                cmd = data.get("cmd", "")
                if cmd == "seek":
                    _engine.seek(float(data.get("time", 0)))
                elif cmd == "step":
                    _engine.step(int(data.get("delta", 1)))
                elif cmd == "play":
                    _engine.play()
                elif cmd == "pause":
                    _engine.pause()
                elif cmd == "set_speed":
                    _engine.set_speed(float(data.get("rate", 1.0)))
                elif cmd == "grade":
                    _engine.send_grade(data)
                elif cmd == "open":
                    _engine.open_file(data.get("path", ""))
            except Exception as e:
                logger.debug(f"[FlowPlayer WS] Command parse error: {e}")
    except (WebSocketDisconnect, RuntimeError, Exception):
        pass
    finally:
        async with _engine._ws_lock:
            _engine._ws_clients.discard(websocket)
            remaining_clients = len(_engine._ws_clients)
        logger.info(f"[FlowPlayer WS] Client disconnected. Total: {remaining_clients}")
        if remaining_clients == 0 and _engine.is_running():
            _engine.pause()
