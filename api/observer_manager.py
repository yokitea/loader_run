"""
LoaderFlow Observer Manager — Remote Live DIT Monitoring & Review Portal
========================================================================
Enables on-set review for Directors, DoPs, Producers, and Script Supervisors
via local Wi-Fi hotspot and secure Cloudflare Live Tunnel.

Key Capabilities:
1. Ultra-Low Latency Live Video Village Monitor (WebSocket frame stream + OSD)
2. Live DIT Transfer & Hashing HUD (Card progress, MB/s, MHL status)
3. High-Res Still Review with Rec.709 vs LOG Instant Comparison
4. On-Demand Lightweight Web Proxy Stream Player with Audio & Timecode
5. Director & Script Supervisor Remote Take Rating & Notes Sync (OK/ALT/NG/PRINT)
6. Zero-Dependency SVG QR Code Pairing & Optional PIN Authentication
"""

import os
import re
import secrets
import sys
import json
import time
import socket
import shutil
import logging
import asyncio
import threading
import subprocess
from typing import Optional, List, Dict, Any, Set, Type
from fastapi import APIRouter, HTTPException, Request, Response, Query, Body, status, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, StreamingResponse, FileResponse, JSONResponse
from pydantic import BaseModel

from cli.qrcode_gen import generate_qr_svg

logger = logging.getLogger("observer")
router = APIRouter(prefix="/api/observer", tags=["observer"])

# ─── Observer State Singleton ──────────────────────────────────────────
class ObserverState:
    def __init__(self):
        self.is_active = False
        self.port = 8000
        self.pin_code = ""
        self.pin_enabled = False
        self.use_cloudflare = True
        self.tunnel_process: Optional[subprocess.Popen] = None
        self.tunnel_url: Optional[str] = None
        self.local_ips: List[str] = []
        self.lock = threading.Lock()
        self.start_time: Optional[float] = None
        
        # Live video stream cache
        self.latest_frame_b64: Optional[str] = None
        self.latest_frame_bytes: Optional[bytes] = None
        self.latest_hud: Dict[str, Any] = {
            "camera": "CAM A",
            "scene": "1",
            "shot": "1",
            "take": "1",
            "look": "CLEAN REC.709",
            "cst": "LOG",
            "fps": 24.0,
            "tc": "00:00:00:00",
            "status": "LIVE"
        }
        self.connected_observers: Dict[str, Dict[str, Any]] = {}
        self.refresh_local_ips()

    def refresh_local_ips(self):
        ips = set()
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ips.add(s.getsockname()[0])
            s.close()
        except Exception:
            pass
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None):
                ip = info[4][0]
                if ":" not in ip and not ip.startswith("127."):
                    ips.add(ip)
        except Exception:
            pass
        self.local_ips = sorted(list(ips)) or ["127.0.0.1"]

    def get_primary_local_url(self) -> str:
        ip = self.local_ips[0] if self.local_ips else "127.0.0.1"
        return f"http://{ip}:{self.port}/observer"

    def get_best_public_url(self) -> str:
        if self.tunnel_url:
            return f"{self.tunnel_url}/observer"
        return self.get_primary_local_url()

observer_state = ObserverState()
_observer_ws_clients: Set[WebSocket] = set()


def _start_cloudflare_tunnel(port: int = 8000) -> Optional[str]:
    """Spawns cloudflared quick tunnel and extracts trycloudflare.com URL."""
    cf_bin = shutil.which("cloudflared")
    if not cf_bin:
        for p in ["/usr/local/bin/cloudflared", "/opt/homebrew/bin/cloudflared"]:
            if os.path.isfile(p):
                cf_bin = p
                break
    if not cf_bin:
        logger.info("[Observer] cloudflared binary not found, using Local LAN only.")
        return None

    try:
        cmd = [cf_bin, "tunnel", "--url", f"http://127.0.0.1:{port}"]
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1
        )
        observer_state.tunnel_process = proc

        # Scan output for tunnel URL (timeout 12s)
        found_url = None
        start = time.time()
        while time.time() - start < 12:
            if proc.poll() is not None:
                break
            line = proc.stderr.readline()
            if not line:
                time.sleep(0.1)
                continue
            m = re.search(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com", line)
            if m:
                found_url = m.group(0)
                break

        if found_url:
            logger.info(f"[Observer] Cloudflare live tunnel established: {found_url}")
            return found_url
        else:
            logger.warning("[Observer] Cloudflare tunnel started but URL pattern not captured.")
            return None
    except Exception as e:
        logger.error(f"[Observer] Failed to start cloudflared: {e}")
        return None


def _stop_cloudflare_tunnel():
    """Terminates active cloudflared tunnel."""
    if observer_state.tunnel_process:
        try:
            observer_state.tunnel_process.terminate()
            observer_state.tunnel_process.wait(timeout=2)
        except Exception:
            try:
                observer_state.tunnel_process.kill()
            except Exception:
                pass
        observer_state.tunnel_process = None
    observer_state.tunnel_url = None


# ─── Pydantic Request Models ──────────────────────────────────────────
class StartObserverRequest(BaseModel):
    pin_code: Optional[str] = ""
    pin_enabled: Optional[bool] = False
    use_cloudflare: Optional[bool] = True

class ObserverConfigRequest(BaseModel):
    pin_code: Optional[str] = None
    pin_enabled: Optional[bool] = None

class RateTakeRequest(BaseModel):
    clip_name: str
    card: Optional[str] = None
    rating: str  # OK, ALT, NG, PRINT, CLEAR
    director_notes: Optional[str] = None
    script_notes: Optional[str] = None
    pin: Optional[str] = None

class BroadcastFrameRequest(BaseModel):
    image: Optional[str] = None  # Base64 data URL or raw b64
    hud: Optional[Dict[str, Any]] = None


# ─── Endpoints ────────────────────────────────────────────────────────
@router.get("/status")
def get_observer_status():
    """Returns current live observer broadcaster status, URLs, and QR code."""
    with observer_state.lock:
        observer_state.refresh_local_ips()
        best_url = observer_state.get_best_public_url()
        local_url = observer_state.get_primary_local_url()
        qr_svg = generate_qr_svg(best_url, box_size=8, border=3)

        return {
            "is_active": observer_state.is_active,
            "port": observer_state.port,
            "pin_enabled": observer_state.pin_enabled,
            "pin_code": observer_state.pin_code if observer_state.pin_enabled else "",
            "local_ips": observer_state.local_ips,
            "primary_local_url": local_url,
            "tunnel_url": f"{observer_state.tunnel_url}/observer" if observer_state.tunnel_url else None,
            "best_url": best_url,
            "qr_svg": qr_svg,
            "has_cloudflared": bool(shutil.which("cloudflared") or os.path.exists("/usr/local/bin/cloudflared") or os.path.exists("/opt/homebrew/bin/cloudflared")),
            "uptime_seconds": int(time.time() - observer_state.start_time) if observer_state.start_time and observer_state.is_active else 0,
            "connected_observers_count": len(_observer_ws_clients),
            "connected_observers": list(observer_state.connected_observers.values())
        }


@router.post("/start")
def start_observer(req: StartObserverRequest = Body(default=StartObserverRequest())):
    """Starts the observer portal and optional cloudflare tunnel."""
    with observer_state.lock:
        pin_code = (req.pin_code or "").strip()
        if not pin_code:
            # **Never an open portal.** A LAN viewer can watch the live village
            # feed and write take ratings, so the default is a generated PIN
            # rather than no PIN. It is shown in the UI (and the pairing flow),
            # and an operator who wants none has to ask for it explicitly.
            pin_code = f"{secrets.randbelow(90000) + 10000}"
        observer_state.pin_enabled = True
        observer_state.pin_code = pin_code
        observer_state.use_cloudflare = req.use_cloudflare if req.use_cloudflare is not None else True
        observer_state.is_active = True
        observer_state.start_time = time.time()
        observer_state.refresh_local_ips()

        if observer_state.use_cloudflare and not observer_state.tunnel_url:
            tunnel_url = _start_cloudflare_tunnel(port=observer_state.port)
            observer_state.tunnel_url = tunnel_url

    return get_observer_status()


@router.post("/config")
def update_observer_config(req: ObserverConfigRequest):
    """Updates observer PIN code or security settings."""
    with observer_state.lock:
        if req.pin_enabled is not None:
            observer_state.pin_enabled = req.pin_enabled
        if req.pin_code is not None:
            observer_state.pin_code = req.pin_code
    return {"status": "ok", "pin_enabled": observer_state.pin_enabled}


@router.post("/stop")
def stop_observer():
    """Stops the observer portal and terminates any background tunnel."""
    with observer_state.lock:
        observer_state.is_active = False
        observer_state.start_time = None
        _stop_cloudflare_tunnel()
    return {"status": "stopped", "is_active": False}


@router.get("/feed")
def get_observer_feed(pin: Optional[str] = Query(None)):
    """
    Returns sanitized, read-only live project telemetry for Observer clients:
    - Ingest HUD & MHL progress
    - Shoot List clips with still thumbnails & proxy URLs
    - Today's take statistics (Total clips, OK takes, Duration)
    """
    if observer_state.pin_enabled and observer_state.pin_code:
        if pin != observer_state.pin_code:
            raise HTTPException(status_code=401, detail="Invalid Observer PIN Code")

    from api.main import (
        project_config, global_io_state, is_transcoding, 
        transcode_progress, transcode_status_text,
        get_metadata_path
    )

    meta_path = get_metadata_path()
    clips = []
    if os.path.exists(meta_path):
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                clips = json.load(f)
        except Exception as e:
            logger.error(f"[Observer] Read metadata error: {e}")

    # Build sanitized clips list with relative still & proxy endpoints
    sanitized_clips = []
    total_duration_sec = 0.0
    ok_takes_count = 0
    alt_takes_count = 0
    ng_takes_count = 0
    print_takes_count = 0

    for c in reversed(clips):  # Newest takes first for director review
        dur = float(c.get("duration_seconds") or 0.0)
        total_duration_sec += dur
        rating = (c.get("rating") or "").upper()
        if rating == "OK": ok_takes_count += 1
        elif rating == "ALT": alt_takes_count += 1
        elif rating == "NG": ng_takes_count += 1
        elif rating == "PRINT": print_takes_count += 1

        still_filename = c.get("still") or ""
        log_still_filename = c.get("log_still") or ""
        proxy_filename = c.get("proxy") or ""
        card = c.get("card") or "NO_CARD"
        ep = c.get("episode") or "GLOBAL"

        # Stills URL
        still_url = f"/api/stills/{card}/{ep}/{os.path.basename(still_filename)}" if still_filename else None
        log_still_url = f"/api/stills/{card}/{ep}/{os.path.basename(log_still_filename)}" if log_still_filename else None
        proxy_url = f"/api/proxies/{card}/{os.path.basename(proxy_filename)}" if proxy_filename else None

        sanitized_clips.append({
            "name": c.get("name"),
            "card": card,
            "camera": c.get("cam_label") or c.get("camera", "A"),
            "reel": c.get("reel", ""),
            "scene": c.get("scene", "-"),
            "shot": c.get("shot", "-"),
            "take": c.get("take", "-"),
            "fps": c.get("fps", 24.0),
            "start_tc": c.get("start_tc", ""),
            "duration_str": c.get("duration", "00:00:00:00"),
            "rating": rating,
            "director_notes": c.get("director_notes") or c.get("notes", ""),
            "script_notes": c.get("script_notes", ""),
            "audio_tracks": c.get("audio_tracks", []),
            "still_url": still_url,
            "log_still_url": log_still_url,
            "proxy_url": proxy_url,
            "has_proxy": bool(proxy_url),
            "time_recorded": c.get("created_at", c.get("date", ""))
        })

    # Duration formatter
    hours = int(total_duration_sec // 3600)
    minutes = int((total_duration_sec % 3600) // 60)
    seconds = int(total_duration_sec % 60)
    dur_formatted = f"{hours:02d}:{minutes:02d}:{seconds:02d}"

    return {
        "project_title": project_config.get("project_title", "Untitled Project"),
        "project_type": project_config.get("project_type", "movie"),
        "director": project_config.get("director", ""),
        "dop": project_config.get("dop", ""),
        "editor": project_config.get("editor", ""),
        "stats": {
            "total_clips": len(clips),
            "ok_takes": ok_takes_count,
            "alt_takes": alt_takes_count,
            "ng_takes": ng_takes_count,
            "print_takes": print_takes_count,
            "total_duration": dur_formatted,
            "total_duration_seconds": total_duration_sec
        },
        "ingest_hud": {
            "is_copying": global_io_state.get("is_copying", False),
            "active_card": global_io_state.get("active_card", ""),
            "card_speed_mb": global_io_state.get("card_speed_mb", 0.0),
            "progress": global_io_state.get("progress", 0.0),
            "description": global_io_state.get("description", "Idle / Ready"),
            "is_transcoding": is_transcoding,
            "transcode_progress": transcode_progress,
            "transcode_status": transcode_status_text
        },
        "clips": sanitized_clips
    }


@router.post("/rate_take")
async def rate_take(req: RateTakeRequest):
    """
    Allows Director / DoP / Script Supervisor to tap 'OK', 'ALT', 'NG', 'PRINT' or update notes.
    Atomically syncs with LoaderFlow DIT Cart database and pushes update via WebSocket to observers.
    """
    if observer_state.pin_enabled and observer_state.pin_code:
        if req.pin != observer_state.pin_code:
            raise HTTPException(status_code=401, detail="Invalid Observer PIN Code")

    from api.main import get_metadata_path, atomic_save_metadata

    meta_path = get_metadata_path()
    if not os.path.exists(meta_path):
        raise HTTPException(status_code=404, detail="Project metadata not found")

    updated = False
    with observer_state.lock:
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                clips = json.load(f)

            for c in clips:
                if c.get("name") == req.clip_name:
                    if req.card and c.get("card") != req.card:
                        continue
                    if req.rating:
                        c["rating"] = req.rating.upper() if req.rating != "CLEAR" else ""
                    if req.director_notes is not None:
                        c["director_notes"] = req.director_notes.strip()
                        c["notes"] = req.director_notes.strip()
                    if req.script_notes is not None:
                        c["script_notes"] = req.script_notes.strip()
                    updated = True
                    break

            if updated:
                atomic_save_metadata(clips, meta_path)
                logger.info(f"[Observer] Take rating updated: {req.clip_name} -> {req.rating}")
        except Exception as e:
            logger.error(f"[Observer] Failed to update take rating: {e}")
            raise HTTPException(status_code=500, detail=str(e))

    if not updated:
        raise HTTPException(status_code=404, detail=f"Clip {req.clip_name} not found")

    # Broadcast rating event to connected observer sockets
    broadcast_msg = {
        "type": "RATING_UPDATE",
        "clip_name": req.clip_name,
        "rating": req.rating,
        "director_notes": req.director_notes,
        "script_notes": req.script_notes
    }
    await _broadcast_to_observers(broadcast_msg)

    return {"status": "success", "clip_name": req.clip_name, "rating": req.rating}


@router.post("/broadcast/frame")
async def broadcast_live_frame(req: BroadcastFrameRequest):
    """
    Receives live frame (base64 JPEG/WebP) + HUD telemetry from LoaderFlow desktop console
    and broadcasts immediately to all connected mobile observer viewports.
    """
    if not observer_state.is_active:
        return {"status": "ignored", "reason": "observer inactive"}

    if req.image:
        observer_state.latest_frame_b64 = req.image
    if req.hud:
        observer_state.latest_hud.update(req.hud)

    payload = {
        "type": "LIVE_FRAME",
        "image": observer_state.latest_frame_b64,
        "hud": observer_state.latest_hud
    }
    await _broadcast_to_observers(payload)
    return {"status": "ok", "observers": len(_observer_ws_clients)}


@router.get("/live/snapshot")
def get_live_snapshot():
    """Returns latest live frame as raw JPEG snapshot image."""
    if not observer_state.latest_frame_b64:
        raise HTTPException(status_code=404, detail="No active live signal")
    
    img_data = observer_state.latest_frame_b64
    if "," in img_data:
        img_data = img_data.split(",", 1)[1]
    
    import base64
    try:
        raw_bytes = base64.b64decode(img_data)
        return Response(content=raw_bytes, media_type="image/jpeg")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Decode error: {e}")


async def _broadcast_to_observers(data: dict):
    """Asynchronously broadcasts JSON payload to all active observer WebSockets."""
    if not _observer_ws_clients:
        return
    disconnected = set()
    for ws in list(_observer_ws_clients):
        try:
            await ws.send_json(data)
        except Exception:
            disconnected.add(ws)
    for ws in disconnected:
        _observer_ws_clients.discard(ws)


# ─── Observer WebSocket Hub ───────────────────────────────────────────
@router.websocket("/ws/stream")
async def websocket_observer_stream(websocket: WebSocket):
    """
    Persistent WebSocket connection for real-time live monitoring, HUD telemetry,
    and instantaneous rating updates.
    """
    await websocket.accept()
    client_id = str(id(websocket))
    client_ip = websocket.client.host if websocket.client else "unknown"
    _observer_ws_clients.add(websocket)
    
    with observer_state.lock:
        observer_state.connected_observers[client_id] = {
            "id": client_id,
            "ip": client_ip,
            "connected_at": time.time(),
            "user_agent": "Observer Client"
        }

    # Send initial status & last cached frame immediately
    try:
        init_payload = {
            "type": "INIT",
            "is_active": observer_state.is_active,
            "hud": observer_state.latest_hud,
            "image": observer_state.latest_frame_b64
        }
        await websocket.send_json(init_payload)

        while True:
            # Keep-alive / incoming client actions (ping, rating tap, role registration)
            msg = await websocket.receive_json()
            if msg.get("type") == "PING":
                await websocket.send_json({"type": "PONG", "t": time.time()})
            elif msg.get("type") == "RATE_TAKE":
                clip_name = msg.get("clip_name")
                card = msg.get("card")
                rating = msg.get("rating", "OK")
                d_notes = msg.get("director_notes")
                s_notes = msg.get("script_notes")
                pin = msg.get("pin")
                if observer_state.pin_enabled and observer_state.pin_code and pin != observer_state.pin_code:
                    await websocket.send_json({"type": "ERROR", "message": "Invalid PIN"})
                    continue
                
                # Perform metadata update
                from api.main import get_metadata_path, atomic_save_metadata
                meta_path = get_metadata_path()
                if os.path.exists(meta_path):
                    with observer_state.lock:
                        try:
                            with open(meta_path, "r", encoding="utf-8") as f:
                                clips = json.load(f)
                            for c in clips:
                                if c.get("name") == clip_name:
                                    if card and c.get("card") != card: continue
                                    c["rating"] = rating.upper() if rating != "CLEAR" else ""
                                    if d_notes is not None:
                                        c["director_notes"] = d_notes.strip()
                                        c["notes"] = d_notes.strip()
                                    if s_notes is not None:
                                        c["script_notes"] = s_notes.strip()
                                    break
                            atomic_save_metadata(clips, meta_path)
                        except Exception as e:
                            logger.error(f"[Observer WS] Rating error: {e}")

                # Fan-out to all clients
                await _broadcast_to_observers({
                    "type": "RATING_UPDATE",
                    "clip_name": clip_name,
                    "rating": rating,
                    "director_notes": d_notes,
                    "script_notes": s_notes
                })
    except (WebSocketDisconnect, Exception):
        pass
    finally:
        _observer_ws_clients.discard(websocket)
        with observer_state.lock:
            observer_state.connected_observers.pop(client_id, None)


# ─── Observer Standalone Web App HTML ─────────────────────────────────
@router.get("", response_class=HTMLResponse)
@router.get("/", response_class=HTMLResponse)
def get_observer_portal_html():
    """Serves the complete, standalone mobile-first Observer PWA application."""
    html = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no, viewport-fit=cover">
  <meta name="theme-color" content="#090a0f">
  <meta name="apple-mobile-web-app-capable" content="yes">
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
  <meta name="apple-mobile-web-app-title" content="LF Observer">
  <title>LoaderFlow Observer — Live DIT Portal</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800;900&family=JetBrains+Mono:wght@500;700;800&display=swap" rel="stylesheet">
  <style>
    :root {
      --bg-primary: #08090d;
      --bg-surface: #10131a;
      --bg-card: #151923;
      --bg-card-hover: #1c2230;
      --accent: #3b82f6;
      --accent-glow: rgba(59, 130, 246, 0.4);
      --green: #10b981;
      --amber: #f59e0b;
      --red: #ef4444;
      --purple: #8b5cf6;
      --text-main: #f3f4f6;
      --text-muted: #9ca3af;
      --text-dim: #6b7280;
      --border: rgba(255, 255, 255, 0.08);
      --border-accent: rgba(59, 130, 246, 0.3);
      --font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
      --font-mono: 'JetBrains Mono', monospace;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; -webkit-tap-highlight-color: transparent; }
    body {
      background-color: var(--bg-primary);
      color: var(--text-main);
      font-family: var(--font-family);
      -webkit-font-smoothing: antialiased;
      padding-bottom: 74px;
      overflow-x: hidden;
      min-height: 100vh;
    }
    
    /* Header */
    header {
      background: rgba(16, 19, 26, 0.88);
      backdrop-filter: blur(16px);
      -webkit-backdrop-filter: blur(16px);
      position: sticky;
      top: 0;
      z-index: 100;
      border-bottom: 1px solid var(--border);
      padding: 12px 16px;
      display: flex;
      align-items: center;
      justify-content: space-between;
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 10px;
    }
    .live-dot {
      width: 10px;
      height: 10px;
      border-radius: 50%;
      background: var(--red);
      box-shadow: 0 0 12px var(--red);
      animation: pulse 1.5s infinite;
    }
    @keyframes pulse {
      0%, 100% { transform: scale(1); opacity: 1; }
      50% { transform: scale(1.35); opacity: 0.6; }
    }
    .brand-title { font-weight: 800; font-size: 15px; letter-spacing: -0.3px; color: #fff; }
    .brand-sub { font-size: 11px; color: var(--text-muted); font-weight: 500; }
    .header-badge {
      font-size: 10px;
      font-family: var(--font-mono);
      color: var(--accent);
      background: rgba(59, 130, 246, 0.12);
      border: 1px solid var(--border-accent);
      padding: 4px 10px;
      border-radius: 20px;
      font-weight: 700;
      letter-spacing: 0.5px;
    }

    /* Tab Content Containers */
    .tab-pane { display: none; }
    .tab-pane.active { display: block; }

    /* Live Monitor Tab */
    .monitor-wrap {
      position: relative;
      width: 100%;
      aspect-ratio: 16 / 9;
      background: #000;
      overflow: hidden;
      border-bottom: 1px solid var(--border);
    }
    .monitor-canvas, .monitor-img {
      width: 100%;
      height: 100%;
      object-fit: contain;
      display: block;
    }
    .monitor-overlay {
      position: absolute;
      top: 0; left: 0; right: 0; bottom: 0;
      pointer-events: none;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      padding: 12px;
    }
    .osd-top {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
    }
    .osd-pill {
      background: rgba(0, 0, 0, 0.72);
      backdrop-filter: blur(8px);
      border: 1px solid rgba(255, 255, 255, 0.15);
      border-radius: 6px;
      padding: 4px 10px;
      font-size: 11px;
      font-weight: 800;
      font-family: var(--font-mono);
      display: flex;
      align-items: center;
      gap: 6px;
    }
    .osd-bottom {
      display: flex;
      justify-content: space-between;
      align-items: flex-end;
    }
    .guide-box {
      position: absolute;
      top: 0; left: 0; right: 0; bottom: 0;
      border: 1px dashed rgba(255, 255, 255, 0.25);
      margin: auto;
      pointer-events: none;
      display: none;
    }
    .guide-239 { width: 100%; height: 75%; border-top: 1px solid rgba(255,255,255,0.4); border-bottom: 1px solid rgba(255,255,255,0.4); }
    .guide-916 { height: 100%; width: 56.25%; border-left: 1px solid rgba(255,255,255,0.4); border-right: 1px solid rgba(255,255,255,0.4); }

    /* Controls Bar under Monitor */
    .monitor-controls {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 10px 16px;
      background: var(--bg-surface);
      border-bottom: 1px solid var(--border);
    }
    .ctrl-btn {
      background: var(--bg-card);
      border: 1px solid var(--border);
      color: var(--text-main);
      padding: 6px 12px;
      border-radius: 6px;
      font-size: 11px;
      font-weight: 700;
      display: flex;
      align-items: center;
      gap: 6px;
      cursor: pointer;
    }
    .ctrl-btn:active { transform: scale(0.96); }
    .ctrl-btn.active { background: var(--accent); color: #fff; border-color: var(--accent); }

    /* Ingest & Transfer HUD */
    .hud-card {
      background: var(--bg-surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 14px;
      margin: 12px 16px;
    }
    .hud-header {
      display: flex;
      justify-content: space-between;
      font-size: 12px;
      color: var(--text-muted);
      margin-bottom: 8px;
      font-weight: 600;
    }
    .progress-bar-bg {
      height: 6px;
      background: rgba(255, 255, 255, 0.08);
      border-radius: 3px;
      overflow: hidden;
      margin-bottom: 12px;
    }
    .progress-bar-fill {
      height: 100%;
      background: linear-gradient(90deg, var(--accent), #60a5fa);
      width: 0%;
      transition: width 0.3s ease;
    }
    .hud-stats-grid {
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 8px;
    }
    .stat-box {
      background: var(--bg-card);
      border-radius: 8px;
      padding: 8px 6px;
      text-align: center;
    }
    .stat-val { font-size: 14px; font-weight: 800; font-family: var(--font-mono); color: #fff; }
    .stat-lbl { font-size: 9px; color: var(--text-muted); font-weight: 600; margin-top: 2px; text-transform: uppercase; }

    /* Filter & Search Bar */
    .filter-bar {
      display: flex;
      gap: 8px;
      padding: 0 16px 10px 16px;
      overflow-x: auto;
      scrollbar-width: none;
    }
    .filter-bar::-webkit-scrollbar { display: none; }
    .filter-chip {
      background: var(--bg-surface);
      border: 1px solid var(--border);
      color: var(--text-muted);
      padding: 6px 14px;
      border-radius: 20px;
      font-size: 12px;
      font-weight: 600;
      white-space: nowrap;
      cursor: pointer;
    }
    .filter-chip.active {
      background: rgba(59, 130, 246, 0.15);
      border-color: var(--accent);
      color: #fff;
    }

    /* Clip Cards List */
    .section-title {
      font-size: 13px;
      font-weight: 800;
      text-transform: uppercase;
      letter-spacing: 0.5px;
      color: var(--text-dim);
      padding: 10px 16px 6px 16px;
    }
    .clip-list {
      padding: 0 16px;
      display: flex;
      flex-direction: column;
      gap: 12px;
    }
    .clip-card {
      background: var(--bg-surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      overflow: hidden;
      display: flex;
      flex-direction: column;
    }
    .clip-thumb-wrap {
      position: relative;
      width: 100%;
      aspect-ratio: 16 / 9;
      background: #000;
      cursor: pointer;
    }
    .clip-thumb-img {
      width: 100%;
      height: 100%;
      object-fit: cover;
      display: block;
    }
    .thumb-badge {
      position: absolute;
      bottom: 8px;
      left: 8px;
      background: rgba(0, 0, 0, 0.75);
      backdrop-filter: blur(4px);
      border-radius: 4px;
      padding: 3px 6px;
      font-size: 10px;
      font-weight: 800;
      font-family: var(--font-mono);
      color: #fff;
    }
    .rating-badge {
      position: absolute;
      top: 8px;
      right: 8px;
      padding: 3px 8px;
      border-radius: 4px;
      font-size: 11px;
      font-weight: 800;
      font-family: var(--font-mono);
    }
    .rate-ok { background: var(--green); color: #fff; }
    .rate-alt { background: var(--amber); color: #000; }
    .rate-ng { background: var(--red); color: #fff; }
    .rate-print { background: var(--purple); color: #fff; }

    .clip-info { padding: 12px; }
    .clip-title-row {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 6px;
    }
    .clip-name { font-weight: 700; font-size: 13px; font-family: var(--font-mono); color: #fff; }
    .clip-dur { font-size: 11px; color: var(--text-muted); font-family: var(--font-mono); }
    .clip-tags {
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
      margin-bottom: 10px;
    }
    .tag {
      background: var(--bg-card);
      border: 1px solid var(--border);
      padding: 2px 6px;
      border-radius: 4px;
      font-size: 10px;
      color: var(--text-muted);
      font-weight: 600;
    }

    /* Circle Take Rating Buttons */
    .rating-actions {
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 6px;
      margin-top: 6px;
    }
    .rate-btn {
      border: 1px solid var(--border);
      background: var(--bg-card);
      color: var(--text-muted);
      padding: 8px 4px;
      border-radius: 6px;
      font-size: 11px;
      font-weight: 800;
      cursor: pointer;
      display: flex;
      align-items: center;
      justify-content: center;
      gap: 4px;
      transition: all 0.15s ease;
    }
    .rate-btn:active { transform: scale(0.95); }
    .rate-btn.active-rating.btn-ok { background: var(--green); color: #fff; border-color: var(--green); }
    .rate-btn.active-rating.btn-alt { background: var(--amber); color: #000; border-color: var(--amber); }
    .rate-btn.active-rating.btn-ng { background: var(--red); color: #fff; border-color: var(--red); }
    .rate-btn.active-rating.btn-print { background: var(--purple); color: #fff; border-color: var(--purple); }

    /* Notes Input Area */
    .notes-input-wrap {
      margin-top: 8px;
    }
    .notes-input {
      width: 100%;
      background: var(--bg-card);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 8px 10px;
      font-size: 12px;
      color: var(--text-main);
      font-family: var(--font-family);
      resize: vertical;
      min-height: 48px;
    }
    .notes-input:focus {
      outline: none;
      border-color: var(--accent);
      background: #181d28;
    }

    /* Still Compare Modal */
    .still-modal {
      display: none;
      position: fixed;
      top: 0; left: 0; right: 0; bottom: 0;
      background: #000;
      z-index: 250;
      flex-direction: column;
    }
    .modal-header {
      padding: 12px 16px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      background: rgba(16, 19, 26, 0.9);
      backdrop-filter: blur(8px);
      position: absolute;
      top: 0; left: 0; right: 0;
      z-index: 260;
    }
    .still-img-wrap {
      flex: 1;
      display: flex;
      align-items: center;
      justify-content: center;
      position: relative;
    }
    .still-zoom-img {
      max-width: 100%;
      max-height: 100%;
      object-fit: contain;
    }
    .still-bottom-bar {
      position: absolute;
      bottom: 16px;
      left: 50%;
      transform: translateX(-50%);
      background: rgba(0, 0, 0, 0.8);
      backdrop-filter: blur(8px);
      border: 1px solid rgba(255,255,255,0.2);
      border-radius: 30px;
      padding: 6px 16px;
      display: flex;
      gap: 12px;
      z-index: 260;
    }
    .toggle-pill {
      background: transparent;
      border: none;
      color: var(--text-muted);
      font-size: 12px;
      font-weight: 700;
      cursor: pointer;
      padding: 4px 10px;
      border-radius: 20px;
    }
    .toggle-pill.active {
      background: var(--accent);
      color: #fff;
    }

    /* Video Player Modal */
    .player-modal {
      display: none;
      position: fixed;
      top: 0; left: 0; right: 0; bottom: 0;
      background: #000;
      z-index: 200;
      flex-direction: column;
    }
    .player-header {
      padding: 12px 16px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      background: rgba(0,0,0,0.85);
      position: absolute;
      top: 0; left: 0; right: 0;
      z-index: 210;
    }
    .close-btn {
      background: rgba(255,255,255,0.2);
      border: none;
      color: #fff;
      font-size: 14px;
      padding: 6px 14px;
      border-radius: 6px;
      font-weight: 700;
      cursor: pointer;
    }
    .video-wrap {
      flex: 1;
      display: flex;
      align-items: center;
      justify-content: center;
    }
    video {
      width: 100%;
      height: 100%;
      object-fit: contain;
    }

    /* Bottom Navigation Bar */
    .nav-bar {
      position: fixed;
      bottom: 0; left: 0; right: 0;
      height: 60px;
      background: rgba(16, 19, 26, 0.95);
      backdrop-filter: blur(16px);
      -webkit-backdrop-filter: blur(16px);
      border-top: 1px solid var(--border);
      display: flex;
      justify-content: space-around;
      align-items: center;
      z-index: 100;
      padding-bottom: env(safe-area-inset-bottom);
    }
    .nav-item {
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 3px;
      font-size: 10px;
      color: var(--text-muted);
      cursor: pointer;
      font-weight: 700;
      padding: 6px 12px;
      border-radius: 8px;
    }
    .nav-item.active { color: var(--accent); }
    .nav-icon { font-size: 18px; }
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <div class="live-dot" id="liveDot"></div>
      <div>
        <div class="brand-title" id="projTitle">LoaderFlow Observer</div>
        <div class="brand-sub" id="projSubtitle">Live Village Feed</div>
      </div>
    </div>
    <div class="header-badge" id="connStatus">
      SYNCED
    </div>
  </header>

  <!-- TAB 1: LIVE MONITOR -->
  <div class="tab-pane active" id="tabLive">
    <div class="monitor-wrap" id="monitorWrap">
      <img class="monitor-img" id="liveMonitorImg" src="" alt="Waiting for live signal..." />
      <div class="monitor-overlay">
        <div class="osd-top">
          <div class="osd-pill" style="color: #fff;">
            <span style="display:inline-block;width:6px;height:6px;border-radius:50%;background:#ef4444;"></span>
            <span id="osdCam">CAM A</span>
          </div>
          <div class="osd-pill" id="osdLook" style="color: #fbbf24;">
            CLEAN REC.709
          </div>
        </div>
        <div class="osd-bottom">
          <div class="osd-pill" id="osdScene">
            SC 1 | SH 1 | TK 1
          </div>
          <div class="osd-pill" id="osdTC" style="color: #60a5fa;">
            00:00:00:00
          </div>
        </div>
      </div>
      <!-- Aspect Guides -->
      <div class="guide-box guide-239" id="guide239"></div>
      <div class="guide-box guide-916" id="guide916"></div>
    </div>

    <!-- Live Controls Bar -->
    <div class="monitor-controls">
      <button class="ctrl-btn" id="btnGuide239" onclick="toggleGuide('239')">2.39:1 Scope</button>
      <button class="ctrl-btn" id="btnGuide916" onclick="toggleGuide('916')">9:16 Mobile</button>
      <button class="ctrl-btn" onclick="toggleFullscreen()">⛶ Fullscreen</button>
    </div>

    <!-- Quick Rating Bar for Current Live Take -->
    <div class="hud-card" style="margin-top: 12px;">
      <div class="hud-header">
        <span>Current Live Take Rating</span>
        <span id="liveTakeLabel">Ready</span>
      </div>
      <div class="rating-actions">
        <button class="rate-btn btn-ok" onclick="rateCurrentLive('OK')">✓ OK</button>
        <button class="rate-btn btn-alt" onclick="rateCurrentLive('ALT')">▲ ALT</button>
        <button class="rate-btn btn-ng" onclick="rateCurrentLive('NG')">✕ NG</button>
        <button class="rate-btn btn-print" onclick="rateCurrentLive('PRINT')">★ PRINT</button>
      </div>
    </div>
  </div>

  <!-- TAB 2: TAKES & STILLS -->
  <div class="tab-pane" id="tabTakes">
    <!-- Filter Chips -->
    <div class="filter-bar" style="margin-top: 12px;">
      <div class="filter-chip active" onclick="setFilter('ALL')">All Takes</div>
      <div class="filter-chip" onclick="setFilter('OK')">✓ OK Only</div>
      <div class="filter-chip" onclick="setFilter('ALT')">▲ ALT</div>
      <div class="filter-chip" onclick="setFilter('PRINT')">★ PRINT</div>
    </div>

    <div class="clip-list" id="clipList">
      <!-- Injected via JS -->
    </div>
  </div>

  <!-- TAB 3: DIT HUD & TELEMETRY -->
  <div class="tab-pane" id="tabHUD">
    <div class="hud-card" id="hudCard" style="margin-top: 14px;">
      <div class="hud-header">
        <span id="hudStatus">DIT Ingest Status: Idle</span>
        <span id="hudSpeed">0 MB/s</span>
      </div>
      <div class="progress-bar-bg">
        <div class="progress-bar-fill" id="hudProgressFill"></div>
      </div>
      <div class="hud-stats-grid">
        <div class="stat-box">
          <div class="stat-val" id="statClips">0</div>
          <div class="stat-lbl">Clips</div>
        </div>
        <div class="stat-box">
          <div class="stat-val" id="statOk" style="color: var(--green);">0</div>
          <div class="stat-lbl">OK</div>
        </div>
        <div class="stat-box">
          <div class="stat-val" id="statPrint" style="color: var(--purple);">0</div>
          <div class="stat-lbl">PRINT</div>
        </div>
        <div class="stat-box">
          <div class="stat-val" id="statDuration">00:00:00</div>
          <div class="stat-lbl">Duration</div>
        </div>
      </div>
    </div>

    <div class="hud-card">
      <div class="hud-header"><span>Crew & Production Info</span></div>
      <div style="font-size: 12px; display: flex; flex-direction: column; gap: 8px; color: var(--text-muted);">
        <div>Director: <b id="infoDirector" style="color:#fff;">-</b></div>
        <div>DoP: <b id="infoDop" style="color:#fff;">-</b></div>
        <div>Editor: <b id="infoEditor" style="color:#fff;">-</b></div>
        <div>DIT Station: <b style="color:var(--green);">LoaderFlow Studio Cart</b></div>
      </div>
    </div>
  </div>

  <!-- Bottom Navigation -->
  <div class="nav-bar">
    <div class="nav-item active" id="navLive" onclick="switchTab('tabLive')">
      <div class="nav-icon">📺</div>
      <span>Live Feed</span>
    </div>
    <div class="nav-item" id="navTakes" onclick="switchTab('tabTakes')">
      <div class="nav-icon">🎬</div>
      <span>Takes</span>
    </div>
    <div class="nav-item" id="navHUD" onclick="switchTab('tabHUD')">
      <div class="nav-icon">📊</div>
      <span>DIT HUD</span>
    </div>
  </div>

  <!-- Still Zoom & Compare Modal -->
  <div class="still-modal" id="stillModal">
    <div class="modal-header">
      <div id="stillTitle" style="font-weight: 700; font-size: 13px; font-family: var(--font-mono);"></div>
      <button class="close-btn" onclick="closeStillModal()">✕ Close</button>
    </div>
    <div class="still-img-wrap">
      <img class="still-zoom-img" id="modalStillImg" src="" />
    </div>
    <div class="still-bottom-bar">
      <button class="toggle-pill active" id="btnStill709" onclick="toggleStillMode('REC709')">Look (Rec.709)</button>
      <button class="toggle-pill" id="btnStillLog" onclick="toggleStillMode('LOG')">LOG Sensor</button>
    </div>
  </div>

  <!-- Proxy Video Player Modal -->
  <div class="player-modal" id="playerModal">
    <div class="player-header">
      <div id="playerTitle" style="font-weight: 700; font-size: 13px; font-family: var(--font-mono);"></div>
      <button class="close-btn" onclick="closePlayer()">✕ Close</button>
    </div>
    <div class="video-wrap">
      <video id="playerVideo" controls playsinline></video>
    </div>
  </div>

  <script>
    let activeFeedData = null;
    let activeFilter = 'ALL';
    let currentModalClip = null;
    let ws = null;
    let currentLiveHUD = {};

    function switchTab(tabId) {
      document.querySelectorAll('.tab-pane').forEach(el => el.classList.remove('active'));
      document.querySelectorAll('.nav-item').forEach(el => el.classList.remove('active'));
      document.getElementById(tabId).classList.add('active');
      if (tabId === 'tabLive') document.getElementById('navLive').classList.add('active');
      if (tabId === 'tabTakes') document.getElementById('navTakes').classList.add('active');
      if (tabId === 'tabHUD') document.getElementById('navHUD').classList.add('active');
    }

    function setFilter(f) {
      activeFilter = f;
      document.querySelectorAll('.filter-chip').forEach(c => c.classList.remove('active'));
      event.target.classList.add('active');
      if (activeFeedData) renderClips(activeFeedData.clips);
    }

    function toggleGuide(g) {
      const el239 = document.getElementById('guide239');
      const el916 = document.getElementById('guide916');
      const btn239 = document.getElementById('btnGuide239');
      const btn916 = document.getElementById('btnGuide916');
      if (g === '239') {
        const show = el239.style.display !== 'block';
        el239.style.display = show ? 'block' : 'none';
        btn239.classList.toggle('active', show);
      } else if (g === '916') {
        const show = el916.style.display !== 'block';
        el916.style.display = show ? 'block' : 'none';
        btn916.classList.toggle('active', show);
      }
    }

    function toggleFullscreen() {
      const el = document.getElementById('monitorWrap');
      if (!document.fullscreenElement) {
        if (el.requestFullscreen) el.requestFullscreen();
      } else {
        if (document.exitFullscreen) document.exitFullscreen();
      }
    }

    // Connect WebSocket for Ultra-Low Latency Live Feed
    function initWebSocket() {
      const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const wsUrl = `${proto}//${window.location.host}/api/observer/ws/stream`;
      ws = new WebSocket(wsUrl);

      ws.onopen = () => {
        document.getElementById('connStatus').innerText = 'LIVE WS';
        document.getElementById('connStatus').style.color = '#10b981';
      };

      ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data);
          if (msg.type === 'LIVE_FRAME' || msg.type === 'INIT') {
            if (msg.image) {
              document.getElementById('liveMonitorImg').src = msg.image;
            }
            if (msg.hud) {
              currentLiveHUD = msg.hud;
              updateHUD(msg.hud);
            }
          } else if (msg.type === 'RATING_UPDATE') {
            fetchFeed();
          }
        } catch (e) {}
      };

      ws.onclose = () => {
        document.getElementById('connStatus').innerText = 'RECONNECTING';
        document.getElementById('connStatus').style.color = '#ef4444';
        setTimeout(initWebSocket, 2000);
      };
    }

    function updateHUD(hud) {
      if (hud.camera) document.getElementById('osdCam').innerText = hud.camera;
      if (hud.look) document.getElementById('osdLook').innerText = hud.look;
      if (hud.scene || hud.shot || hud.take) {
        const scText = `SC ${hud.scene || '1'} | SH ${hud.shot || '1'} | TK ${hud.take || '1'}`;
        document.getElementById('osdScene').innerText = scText;
        document.getElementById('liveTakeLabel').innerText = scText;
      }
      if (hud.tc) document.getElementById('osdTC').innerText = hud.tc;
    }

    async function rateCurrentLive(rating) {
      if (!activeFeedData || !activeFeedData.clips || activeFeedData.clips.length === 0) return;
      // Rate the latest clip
      const latestClip = activeFeedData.clips[0];
      rateTake(latestClip.name, latestClip.card, rating);
    }

    async function fetchFeed() {
      try {
        const res = await fetch('/api/observer/feed');
        if (!res.ok) return;
        const data = await res.json();
        activeFeedData = data;
        renderFeed(data);
      } catch (e) {
        console.error("Feed error:", e);
      }
    }

    function renderFeed(data) {
      document.getElementById('projTitle').innerText = data.project_title || 'LoaderFlow Observer';
      document.getElementById('projSubtitle').innerText = (data.director ? 'Dir: ' + data.director + ' • ' : '') + 'Live DIT Feed';
      
      // HUD Telemetry
      const hud = data.ingest_hud;
      if (hud.is_copying) {
        document.getElementById('hudStatus').innerText = 'Copying ' + (hud.active_card || '') + ' (' + Math.round(hud.progress) + '%)';
        document.getElementById('hudSpeed').innerText = (hud.card_speed_mb || 0) + ' MB/s';
        document.getElementById('hudProgressFill').style.width = hud.progress + '%';
      } else if (hud.is_transcoding) {
        document.getElementById('hudStatus').innerText = 'Transcoding Proxy (' + Math.round(hud.transcode_progress) + '%)';
        document.getElementById('hudSpeed').innerText = 'GPU Busy';
        document.getElementById('hudProgressFill').style.width = hud.transcode_progress + '%';
      } else {
        document.getElementById('hudStatus').innerText = 'DIT Station Ready';
        document.getElementById('hudSpeed').innerText = 'Idle';
        document.getElementById('hudProgressFill').style.width = '0%';
      }

      // Stats
      document.getElementById('statClips').innerText = data.stats.total_clips || 0;
      document.getElementById('statOk').innerText = data.stats.ok_takes || 0;
      document.getElementById('statPrint').innerText = data.stats.print_takes || 0;
      document.getElementById('statDuration').innerText = data.stats.total_duration || '00:00:00';

      // Production info
      document.getElementById('infoDirector').innerText = data.director || '-';
      document.getElementById('infoDop').innerText = data.dop || '-';
      document.getElementById('infoEditor').innerText = data.editor || '-';

      renderClips(data.clips);
    }

    function renderClips(clips) {
      const list = document.getElementById('clipList');
      if (!clips || clips.length === 0) {
        list.innerHTML = '<div style="text-align: center; color: var(--text-muted); padding: 40px;">No clips ingested yet today.</div>';
        return;
      }

      let filtered = clips;
      if (activeFilter !== 'ALL') {
        filtered = clips.filter(c => (c.rating || '').toUpperCase() === activeFilter);
      }

      list.innerHTML = filtered.map(c => {
        const ratingBadge = c.rating ? `<div class="rating-badge rate-${c.rating.toLowerCase()}">${c.rating}</div>` : '';
        const thumbSrc = c.still_url || 'data:image/svg+xml;utf8,<svg xmlns="http://www.w3.org/2000/svg" width="320" height="180"><rect width="100%" height="100%" fill="%23181d28"/><text x="50%" y="50%" fill="%23666" text-anchor="middle">No Still</text></svg>';
        
        return `
          <div class="clip-card">
            <div class="clip-thumb-wrap" onclick="openStillModal('${c.name}')">
              <img class="clip-thumb-img" src="${thumbSrc}" loading="lazy" />
              <div class="thumb-badge">SC ${c.scene || '-'} / SH ${c.shot || '-'} / TK ${c.take || '-'}</div>
              ${ratingBadge}
              ${c.has_proxy ? `<div style="position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%); width: 44px; height: 44px; background: rgba(0,0,0,0.65); border-radius: 50%; display: flex; align-items: center; justify-content: center; font-size: 18px; color: #fff;" onclick="event.stopPropagation(); playProxy('${c.proxy_url}', '${c.name}')">▶</div>` : ''}
            </div>
            <div class="clip-info">
              <div class="clip-title-row">
                <div class="clip-name">${c.name}</div>
                <div class="clip-dur">${c.duration_str || ''}</div>
              </div>
              <div class="clip-tags">
                <span class="tag">CAM ${c.camera || 'A'}</span>
                <span class="tag">${c.card || ''}</span>
                <span class="tag">${c.fps || 24} FPS</span>
                ${c.start_tc ? `<span class="tag">TC: ${c.start_tc}</span>` : ''}
              </div>
              <div class="rating-actions">
                <button class="rate-btn btn-ok ${c.rating === 'OK' ? 'active-rating' : ''}" onclick="rateTake('${c.name}', '${c.card}', 'OK')">✓ OK</button>
                <button class="rate-btn btn-alt ${c.rating === 'ALT' ? 'active-rating' : ''}" onclick="rateTake('${c.name}', '${c.card}', 'ALT')">▲ ALT</button>
                <button class="rate-btn btn-ng ${c.rating === 'NG' ? 'active-rating' : ''}" onclick="rateTake('${c.name}', '${c.card}', 'NG')">✕ NG</button>
                <button class="rate-btn btn-print ${c.rating === 'PRINT' ? 'active-rating' : ''}" onclick="rateTake('${c.name}', '${c.card}', 'PRINT')">★ PRINT</button>
              </div>
              <div class="notes-input-wrap">
                <input class="notes-input" type="text" placeholder="Add Director / Script notes..." value="${c.director_notes || ''}" onchange="saveNotes('${c.name}', '${c.card}', this.value)" />
              </div>
            </div>
          </div>
        `;
      }).join('');
    }

    async function rateTake(clipName, card, rating) {
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({
          type: 'RATE_TAKE',
          clip_name: clipName,
          card: card,
          rating: rating
        }));
      } else {
        await fetch('/api/observer/rate_take', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ clip_name: clipName, card: card, rating: rating })
        });
        fetchFeed();
      }
    }

    async function saveNotes(clipName, card, notes) {
      await fetch('/api/observer/rate_take', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ clip_name: clipName, card: card, rating: '', director_notes: notes })
      });
    }

    function openStillModal(clipName) {
      if (!activeFeedData || !activeFeedData.clips) return;
      const c = activeFeedData.clips.find(x => x.name === clipName);
      if (!c) return;
      currentModalClip = c;
      document.getElementById('stillTitle').innerText = c.name + ` (SC ${c.scene}/SH ${c.shot}/TK ${c.take})`;
      document.getElementById('modalStillImg').src = c.still_url || '';
      document.getElementById('btnStill709').classList.add('active');
      document.getElementById('btnStillLog').classList.remove('active');
      document.getElementById('stillModal').style.display = 'flex';
    }

    function toggleStillMode(mode) {
      if (!currentModalClip) return;
      if (mode === 'REC709') {
        document.getElementById('modalStillImg').src = currentModalClip.still_url || '';
        document.getElementById('btnStill709').classList.add('active');
        document.getElementById('btnStillLog').classList.remove('active');
      } else {
        document.getElementById('modalStillImg').src = currentModalClip.log_still_url || currentModalClip.still_url || '';
        document.getElementById('btnStillLog').classList.add('active');
        document.getElementById('btnStill709').classList.remove('active');
      }
    }

    function closeStillModal() {
      document.getElementById('stillModal').style.display = 'none';
      currentModalClip = null;
    }

    function playProxy(url, name) {
      if (!url) {
        alert("Proxy video for this clip is still transcoding.");
        return;
      }
      const modal = document.getElementById('playerModal');
      const video = document.getElementById('playerVideo');
      document.getElementById('playerTitle').innerText = name;
      video.src = url;
      modal.style.display = 'flex';
      video.play();
    }

    function closePlayer() {
      const modal = document.getElementById('playerModal');
      const video = document.getElementById('playerVideo');
      video.pause();
      video.src = '';
      modal.style.display = 'none';
    }

    fetchFeed();
    initWebSocket();
    setInterval(fetchFeed, 3000);
  </script>
</body>
</html>
"""
    return HTMLResponse(content=html, status_code=200)
