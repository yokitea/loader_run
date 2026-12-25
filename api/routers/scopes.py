"""The preview scopes WebSocket hub and the progress stream."""

from fastapi import APIRouter
import json
import asyncio
from fastapi import WebSocket, WebSocketDisconnect
from api.runtime_state import job_progress
import logging

logger = logging.getLogger(__name__)

router = APIRouter()

_scope_clients = set()
_latest_scope_frame = None


@router.websocket("/ws/scopes")
async def websocket_scopes(websocket: WebSocket):
    await websocket.accept()
    _scope_clients.add(websocket)
    # Send latest frame immediately on connection if available
    global _latest_scope_frame
    if _latest_scope_frame is not None:
        try:
            if isinstance(_latest_scope_frame, str):
                await websocket.send_text(_latest_scope_frame)
            elif isinstance(_latest_scope_frame, bytes):
                await websocket.send_bytes(_latest_scope_frame)
            else:
                await websocket.send_json(_latest_scope_frame)
        except Exception:
            pass
    try:
        while True:
            msg = await websocket.receive()
            if "text" in msg and msg["text"]:
                raw_text = msg["text"]
                _latest_scope_frame = raw_text
                for client in list(_scope_clients):
                    if client != websocket:
                        try:
                            await client.send_text(raw_text)
                        except Exception:
                            _scope_clients.discard(client)
            elif "bytes" in msg and msg["bytes"]:
                raw_bytes = msg["bytes"]
                _latest_scope_frame = raw_bytes
                for client in list(_scope_clients):
                    if client != websocket:
                        try:
                            await client.send_bytes(raw_bytes)
                        except Exception:
                            _scope_clients.discard(client)
    except (WebSocketDisconnect, Exception):
        pass
    finally:
        _scope_clients.discard(websocket)

@router.post("/api/scopes/close")
async def scopes_close():
    """Broadcast a close command to every connected scopes webview.

    BroadcastChannel does not cross separate WKWebView processes, so the
    FastAPI WS hub is the reliable dual-monitor close path.
    """
    payload = json.dumps({"type": "close", "cmd": "close"})
    for client in list(_scope_clients):
        try:
            await client.send_text(payload)
        except Exception:
            _scope_clients.discard(client)
    return {"ok": True, "clients": len(_scope_clients)}

@router.websocket("/ws/progress")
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
                        if state.get("status") in ["completed", "error", "cancelled"] or state.get("overall_status") in ["completed", "error", "cancelled"]:
                            break
                    await asyncio.sleep(0.5)
    except WebSocketDisconnect:
        pass
