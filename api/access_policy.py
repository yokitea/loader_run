"""Pure access policy for LoaderFlow's demo and license states.

No FastAPI, no RSA, no filesystem: this module only decides whether a method +
path is allowed for a given license state, so it can be tested in isolation.

The policy is an allowlist on purpose. A new endpoint is closed to the demo
until it is added here, instead of being open until someone remembers to
protect it.
"""

from __future__ import annotations

import fnmatch

# Reachable in every state: the UI needs them to show status and activate.
ALWAYS = (
    "/api/license/status",
    "/api/license/activate",
    "/api/license/pick_and_activate",
    "/api/system/edition",
    "/api/trial-status",
)

# Safe reads. These are only honoured for GET/HEAD.
READ_ONLY = (
    "/api/status/*",
    "/api/project/tree",
    "/api/project/storage_telemetry",
    "/api/metadata",
    "/api/clip/raw_metadata",
    "/api/database/scan",
    "/api/workspace/*",
    "/api/fs/*",
    "/api/disk/*",
    "/api/inspect_drive_bus",
    "/api/luts",
    "/api/luts/status",
    "/api/luts/official_portals",
    "/api/color/formats",
    "/api/color/looks",
    "/api/resolve/status",
    "/api/system/io_status",
    "/api/system/licenses_text",
    "/api/get-system-user",
)

# Writes the demo intentionally keeps: ingest and the folder management that
# makes an ingest usable, plus the lightweight project metadata a demo user
# may edit.
DEMO_WRITE = (
    "/api/ingest",
    "/api/ingest/cancel/*",
    "/api/project/init",
    "/api/project/create_episode",
    "/api/project/scan_root",
    "/api/inspect_ingest_topology",
    "/api/tag",
    "/api/clip/update_marks",
    "/api/clips/bulk_rating",
    "/api/system/open_url",
    "/api/system/open_in_finder",
    "/api/system/reveal_in_finder",
    "/api/scopes/close",
)

# WebSocket hubs are live reads (preview scopes, job progress). They are not
# under /api, so they need their own allowlist; a new WS endpoint is closed
# until it is listed here.
WS_READ = (
    "/ws/scopes",
    "/ws/progress",
)

# After the demo expires only activation and help links remain.
EXPIRED_WRITE = (
    "/api/license/activate",
    "/api/license/pick_and_activate",
    "/api/system/open_url",
)


def _matches(path: str, patterns) -> bool:
    return any(fnmatch.fnmatch(path, pattern) for pattern in patterns)


def decide_access(path: str, method: str, licensed: bool, trial_expired: bool):
    """Pure policy decision. Returns (allowed, code)."""
    method = (method or "GET").upper()

    if method == "OPTIONS":
        return True, "preflight"
    is_ws = path.startswith("/ws/")
    if not is_ws and not path.startswith("/api/"):
        return True, "static"
    if _matches(path, ALWAYS):
        return True, "license-ui"
    if licensed:
        return True, "licensed"

    # A WebSocket handshake is a read (the stream carries no writes), so it
    # follows the same semantics as GET: open to the demo while it lasts,
    # read-only afterwards.
    if is_ws:
        if not _matches(path, WS_READ):
            return (False, "TRIAL_EXPIRED") if trial_expired else (False, "DEMO_RESTRICTED")
        return (True, "read-only") if trial_expired else (True, "demo")

    is_read = method in ("GET", "HEAD")
    if is_read and _matches(path, READ_ONLY):
        return True, "read-only"

    if not trial_expired:
        if not is_read and _matches(path, DEMO_WRITE):
            return True, "demo"
        return False, "DEMO_RESTRICTED"

    if not is_read and _matches(path, EXPIRED_WRITE):
        return True, "activation"
    return False, "TRIAL_EXPIRED"
