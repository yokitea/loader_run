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

def find_auto_cst_lut(camera_brand: str, log_profile: str = "") -> Optional[str]:
    if sys.platform == "darwin":
        base_dir = os.path.expanduser("~/Movies/LoaderFlow_LUTs")
    else:
        base_dir = os.path.expanduser("~/Videos/LoaderFlow_LUTs")
    if not camera_brand:
        return None
    
    brand = str(camera_brand).upper()
    log = str(log_profile or "").upper()
    
    target_dir = None
    if "ARRI" in brand: target_dir = os.path.join(base_dir, "ARRI")
    elif "BLACKMAGIC" in brand or "BRAW" in brand: target_dir = os.path.join(base_dir, "BLACKMAGIC")
    elif "RED" in brand or "R3D" in brand: target_dir = os.path.join(base_dir, "RED")
    elif "SONY" in brand: target_dir = os.path.join(base_dir, "SONY")
    elif "CANON" in brand: target_dir = os.path.join(base_dir, "CANON")
    elif "PANASONIC" in brand: target_dir = os.path.join(base_dir, "PANASONIC")
    elif "DJI" in brand: target_dir = os.path.join(base_dir, "DJI")
    elif "FUJI" in brand: target_dir = os.path.join(base_dir, "FUJIFILM")
    elif "GOPRO" in brand: target_dir = os.path.join(base_dir, "GOPRO")
    elif "NIKON" in brand: target_dir = os.path.join(base_dir, "NIKON")
    
    if not target_dir or not os.path.exists(target_dir):
        return None
        
    # Support standard FFmpeg lut3d extensions
    allowed_exts = (".cube", ".dat", ".3dl")
    luts = [f for f in os.listdir(target_dir) if f.lower().endswith(allowed_exts)]
    
    # 1. Match with log profile if available
    for lut in luts:
        lut_lower = lut.lower()
        if "SONY" in brand and "SLOG3" in log:
            if "slog3" in lut_lower and ("sgamut3cine" in lut_lower or "sgamut3.cine" in lut_lower or "sgamut3" in lut_lower):
                return os.path.join(target_dir, lut)
        elif "ARRI" in brand:
            if "logc" in lut_lower or "arrilogc" in lut_lower or "alexa" in lut_lower or "rec709" in lut_lower:
                return os.path.join(target_dir, lut)
        elif "BLACKMAGIC" in brand or "BRAW" in brand:
            if "film" in lut_lower or "video" in lut_lower or "gen5" in lut_lower or "gen4" in lut_lower:
                return os.path.join(target_dir, lut)
        elif "RED" in brand or "R3D" in brand:
            if "log3g10" in lut_lower or "redlog" in lut_lower or "r3d" in lut_lower:
                return os.path.join(target_dir, lut)
        elif "CANON" in brand:
            if "clog" in lut_lower or "canon" in lut_lower:
                return os.path.join(target_dir, lut)
        elif "PANASONIC" in brand:
            if "vlog" in lut_lower or "panasonic" in lut_lower:
                return os.path.join(target_dir, lut)
        elif "DJI" in brand:
            if "dlog" in lut_lower or "d-log" in lut_lower:
                return os.path.join(target_dir, lut)
        elif "FUJI" in brand:
            if "flog" in lut_lower or "f-log" in lut_lower:
                return os.path.join(target_dir, lut)
        elif "NIKON" in brand:
            if "nlog" in lut_lower or "n-log" in lut_lower:
                return os.path.join(target_dir, lut)
        elif "GOPRO" in brand:
            if "gopro" in lut_lower or "flat" in lut_lower or "protune" in lut_lower:
                return os.path.join(target_dir, lut)
                
    # 2. Fallback to first valid LUT in the brand folder
    if luts:
        return os.path.join(target_dir, luts[0])
        
    return None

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
