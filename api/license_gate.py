"""ASGI middleware applying api/access_policy.py to every /api and /ws route."""

from __future__ import annotations

import time

from fastapi.responses import JSONResponse

from api.access_policy import decide_access
from cli.license_manager import get_license_status

_DETAIL = {
    "DEMO_RESTRICTED": "Fitur ini tidak tersedia di demo 14 hari. Aktifkan lisensi untuk membukanya.",
    "TRIAL_EXPIRED": "Masa demo sudah habis. Aplikasi sekarang read-only; aktifkan lisensi untuk melanjutkan.",
}

# Both namespaces are gated. /ws is included because the WebSocket hubs do not
# live under /api, and BaseHTTPMiddleware never saw them in the first place.
_GATED_PREFIXES = ("/api/", "/ws/")


class LicenseGateMiddleware:
    """Applies the allowlist before a request reaches any router.

    Plain ASGI on purpose: BaseHTTPMiddleware only intercepts HTTP scopes, so
    using it left every WebSocket (scopes, progress) outside the gate.
    """

    def __init__(self, app, status_provider=get_license_status, cache_seconds: float = 2.0):
        self.app = app
        self._status_provider = status_provider
        self._cache_seconds = cache_seconds
        self._cached_at = 0.0
        self._cached_status = None

    def _status(self):
        now = time.monotonic()
        if self._cached_status is None or (now - self._cached_at) > self._cache_seconds:
            self._cached_status = self._status_provider()
            self._cached_at = now
        return self._cached_status

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        # A WebSocket handshake has no method; policy treats it as a read.
        method = scope.get("method", "GET") if scope["type"] == "http" else "GET"
        if method == "OPTIONS" or not path.startswith(_GATED_PREFIXES):
            await self.app(scope, receive, send)
            return

        status = self._status() or {}
        allowed, code = decide_access(
            path,
            method,
            licensed=bool(status.get("is_licensed")),
            trial_expired=bool(status.get("trial_expired")),
        )
        if not allowed:
            if scope["type"] == "websocket":
                # Closing before accept rejects the handshake with HTTP 403.
                await send({"type": "websocket.close", "code": 4403})
            else:
                response = JSONResponse(
                    status_code=403,
                    content={"detail": code, "message": _DETAIL.get(code, "License required.")},
                )
                await response(scope, receive, send)
            return

        await self.app(scope, receive, send)
