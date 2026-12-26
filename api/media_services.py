"""Media helpers shared by the transcode, export and report endpoints.

They lived in api/main.py next to the code that used them, but more than one
router needs them now, so they are here rather than inside any one router.
"""

import logging
import os
import subprocess
import sys

from fastapi import HTTPException

from api.metadata_io import load_metadata_safe
from api.paths import get_base_path
from cli.license_manager import get_license_status
from cli.binary_paths import find_auto_cst_lut  # re-export: api.main + routers.transcode keep importing it from here
from typing import Optional

logger = logging.getLogger(__name__)

def effective_proxy_quality(quality: Optional[str]) -> str:
    """Resolve the built-in 'proxy'/None default to a concrete codec quality.

    Linux/Windows (Chromium/WebKitGTK) cannot decode ProRes/DNxHD natively, so the default
    proxy is H.264 MP4 — instantly browser-playable with zero on-open web-cache transcode.
    macOS keeps ProRes (AVFoundation hardware decode) with identical 'proxy' semantics.
    """
    q = (quality or "proxy").strip().lower()
    if q in ("proxy", "default", "", "none"):
        return "h264_proxy" if not sys.platform.startswith("darwin") else "prores_proxy"
    return q


def get_canonical_project_prefix(dest_dir: str, pm: dict = None, req_prefix: str = None) -> str:
    """
    Guarantees consistent canonical project prefix extraction.
    Checks explicit req_prefix -> project_metadata (project_prefix / project_code) -> directory name heuristic.
    """
    if req_prefix and req_prefix.strip():
        return req_prefix.strip()
    if pm is None:
        try:
            data = load_metadata_safe(dest_dir, "metadata.json")
            pm = data.get("project_metadata", {})
        except Exception:
            pm = {}
    prefix = (pm.get("project_prefix") or pm.get("project_code") or "").strip()
    if not prefix and dest_dir:
        folder_name = os.path.basename(os.path.normpath(dest_dir))
        if "_" in folder_name:
            cand = folder_name.split("_")[0].strip()
            if cand and len(cand) <= 8 and cand.isupper():
                prefix = cand
    return prefix

def verify_license_access():
    try:
        status = get_license_status()
        if status and status.get("is_trial") and status.get("trial_expired"):
            raise HTTPException(status_code=403, detail="TRIAL_EXPIRED")
    except HTTPException:
        raise
    except Exception as e:
        logger.warning(f"License verification check fallback: {e}")
        return True
    return True
