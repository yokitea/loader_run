"""Path resolution shared by the API and its routers.

Three helpers that used to live in api/main.py and are used from more than one
domain: the volume-agnostic project path resolver and the LUT library lookup.
They are deliberately separate from get_base_path, which has to stay in main.py:
it bootstraps sys.path before any `api.*` import can work when the file is run
as a script.
"""

import os
import sys
from typing import Optional

from api.config_manager import get_config


def get_base_path():
    if getattr(sys, 'frozen', False):
        return sys._MEIPASS
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def resolve_dest_path(p: str, dest_dir: str) -> str:
    r"""
    Volume-Agnostic Path Resolver:
    Ensures that any file path (stills, proxies, raw) is re-anchored to the currently active dest_dir,
    even if the project was created on Linux (/run/media/...), Windows (D:\...), or a different Mac volume (/Volumes/...).
    """
    if not p or not dest_dir:
        return p or ""
    clean_p = str(p).replace("\\", "/")
    clean_dest = str(dest_dir).replace("\\", "/").rstrip("/")

    # If the path is already inside dest_dir, normalize and keep it
    if clean_p.startswith(clean_dest + "/"):
        return os.path.normpath(clean_p)

    # Check common canonical project subdirectories:
    for sub in ["stills", "proxies", "ingested_raw", "ingested_audio", "reports", "cdl_exports"]:
        idx = clean_p.find(f"/{sub}/")
        if idx != -1:
            rel_part = clean_p[idx + 1:]
            return os.path.normpath(os.path.join(clean_dest, rel_part))

    # If not absolute or points to a foreign/non-existent root, test relative to dest_dir
    if not os.path.isabs(clean_p) or not os.path.exists(clean_p):
        rel = clean_p.lstrip("/")
        candidate = os.path.join(clean_dest, rel)
        if os.path.exists(candidate):
            return candidate

    return os.path.normpath(clean_p)

def get_lut_library_dir():
    try:
        config = get_config()
        configured = config.get("lut_dir")
        if configured and os.path.exists(configured):
            return configured
    except Exception:
        pass
    if sys.platform == "darwin":
        return os.path.expanduser("~/Movies/LoaderFlow_LUTs")
    else:
        return os.path.expanduser("~/Videos/LoaderFlow_LUTs")

def resolve_lut_file_path(path_or_name: Optional[str]) -> Optional[str]:
    """Robust resolution of 3D LUT paths across absolute, library, Custom, and bundled directories."""
    if not path_or_name or str(path_or_name).strip() in ("", "none", "null", "undefined"):
        return None
    p = str(path_or_name).strip()
    
    # 1. Absolute path check
    if os.path.isabs(p) and os.path.exists(p):
        return p
        
    lib_dir = get_lut_library_dir()
    
    # 2. Direct relative path under lib_dir
    cand1 = os.path.join(lib_dir, p)
    if os.path.exists(cand1):
        return cand1
        
    # 3. Inside lib_dir/Custom/
    cand2 = os.path.join(lib_dir, "Custom", p)
    if os.path.exists(cand2):
        return cand2
        
    # 4. Search by basename across lib_dir tree
    base = os.path.basename(p)
    if os.path.exists(lib_dir):
        for root, _, files in os.walk(lib_dir):
            if base in files:
                return os.path.join(root, base)
                
    # 5. Bundled technical LUTs
    root_proj = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    bundled_cand = os.path.join(root_proj, "frontend", "public", "luts", p)
    if os.path.exists(bundled_cand):
        return bundled_cand
    bundled_base = os.path.join(root_proj, "frontend", "public", "luts", base)
    if os.path.exists(bundled_base):
        return bundled_base
        
    return None
