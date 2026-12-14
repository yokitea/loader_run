"""FastAPI middleware applying api/access_policy.py to every /api route."""

from __future__ import annotations

import time

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from api.access_policy import decide_access
from cli.license_manager import get_license_status

_DETAIL = {
    "DEMO_RESTRICTED": "Fitur ini tidak tersedia di demo 14 hari. Aktifkan lisensi untuk membukanya.",
    "TRIAL_EXPIRED": "Masa demo sudah habis. Aplikasi sekarang read-only; aktifkan lisensi untuk melanjutkan.",
}


class LicenseGateMiddleware(BaseHTTPMiddleware):
    """Applies the allowlist before a request reaches any router."""

    def __init__(self, app, status_provider=get_license_status, cache_seconds: float = 2.0):
        super().__init__(app)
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

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if request.method == "OPTIONS" or not path.startswith("/api/"):
            return await call_next(request)

        status = self._status() or {}
        allowed, code = decide_access(
            path,
            request.method,
            licensed=bool(status.get("is_licensed")),
            trial_expired=bool(status.get("trial_expired")),
        )
        if not allowed:
            return JSONResponse(
                status_code=403,
                content={"detail": code, "message": _DETAIL.get(code, "License required.")},
            )
        return await call_next(request)
