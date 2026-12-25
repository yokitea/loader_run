"""Project-folder operations shared by the API and the project router.

These were helpers inside api/main.py. They are here because two callers use
them: the project maintenance endpoints and the clip endpoints (delete, raw
metadata). Keeping them in the router would make main.py import its own route
module.
"""

import json
import os
import shutil
import subprocess
import sys
import time
from typing import Optional

def build_dir_tree(current_path: str, max_depth: int = 5, current_depth: int = 0, registered_cards: set = None, registered_clip_paths: set = None, registered_clip_keys: set = None, registered_basenames: set = None, parent_name: str = "", is_in_quarantine: bool = False, root_path: str = "") -> Optional[dict]:
    try:
        stat = os.stat(current_path)
    except Exception:
        return None
        
    name = os.path.basename(current_path) or current_path
    norm_path = os.path.normpath(os.path.abspath(current_path))
    actual_root = root_path or current_path
    
    is_current_quarantine_root = name in ["_quarantine", "_orphans", "_inbox"]
    is_current_quarantine = is_in_quarantine or is_current_quarantine_root
    
    if os.path.isfile(current_path):
        ext = os.path.splitext(name)[1].lower()
        is_orphan_file = False
        if not is_current_quarantine:
            rel_proj = os.path.relpath(current_path, actual_root).replace("\\", "/")
            top_dir = rel_proj.split("/")[0] if "/" in rel_proj else ""
            
            # System root files and standard report/project files are NEVER orphan
            if not top_dir and (name.endswith(('.mhl', '.json', '.bak', '.drp', '.xml', '.fcpxml', '.csv', '.html', '.pdf')) or name.startswith('.')):
                is_orphan_file = False
            elif top_dir in ["reports", "davinci_project"]:
                is_orphan_file = False
            elif ext in ['.mp4', '.mov', '.braw', '.mxf', '.r3d', '.ari', '.arx', '.crm', '.wav', '.jpg', '.jpeg', '.png']:
                norm_lower = norm_path.lower()
                key = (parent_name.lower(), name.lower())
                name_base = os.path.splitext(name)[0].lower()
                
                if registered_clip_paths and norm_lower in registered_clip_paths:
                    is_orphan_file = False
                elif registered_clip_keys and key in registered_clip_keys:
                    is_orphan_file = False
                elif registered_basenames and any(base in name_base for base in registered_basenames):
                    is_orphan_file = False
                else:
                    is_orphan_file = True

        return {
            "name": name,
            "path": current_path,
            "type": "file",
            "size_bytes": stat.st_size,
            "size": format_byte_size(stat.st_size),
            "ext": ext,
            "is_orphan": is_orphan_file,
            "is_quarantine": is_current_quarantine,
            "is_quarantine_root": False,
            "modified": int(stat.st_mtime)
        }
        
    children = []
    total_dir_size = 0
    total_files = 0
    
    if current_depth < max_depth:
        try:
            with os.scandir(current_path) as entries:
                # Sort: directories first, then alphabetical
                sorted_entries = sorted(entries, key=lambda e: (not e.is_dir(), e.name.lower()))
                for entry in sorted_entries:
                    # Skip hidden system metadata
                    if entry.name.startswith(".") or entry.name in ["Thumbs.db", "$RECYCLE.BIN", "System Volume Information"]:
                        continue
                    child_node = build_dir_tree(entry.path, max_depth, current_depth + 1, registered_cards, registered_clip_paths, registered_clip_keys, registered_basenames, parent_name=name, is_in_quarantine=is_current_quarantine, root_path=actual_root)
                    if child_node:
                        children.append(child_node)
                        total_dir_size += child_node.get("size_bytes", 0)
                        if child_node.get("type") == "file":
                            total_files += 1
                        else:
                            total_files += child_node.get("file_count", 0)
        except (PermissionError, FileNotFoundError):
            pass

    is_orphan_dir = False
    if not is_current_quarantine and parent_name in ["ingested_raw", "ingested_audio"] and registered_cards is not None:
        if name not in registered_cards and name.lower() not in registered_cards:
            is_orphan_dir = True

    return {
        "name": name,
        "path": current_path,
        "type": "directory",
        "size_bytes": total_dir_size,
        "size": format_byte_size(total_dir_size),
        "file_count": total_files,
        "is_orphan": is_orphan_dir,
        "is_quarantine": is_current_quarantine,
        "is_quarantine_root": is_current_quarantine_root,
        "children": children
    }

def cleanup_empty_quarantine(dest_dir: str):
    """If _quarantine folder is empty, immediately delete it completely from disk."""
    quarantine_dir = os.path.join(dest_dir, "_quarantine")
    if os.path.exists(quarantine_dir):
        has_files = False
        for root, dirs, files in os.walk(quarantine_dir):
            valid_files = [f for f in files if f not in [".DS_Store", "Thumbs.db"] and not f.startswith("._")]
            if valid_files:
                has_files = True
                break
        if not has_files:
            shutil.rmtree(quarantine_dir, ignore_errors=True)

def find_triad_assets(dest_dir: str, target_path: str) -> dict:
    """
    Finds all associated files/folders across the triad (ingested_raw, proxies, stills, ingested_audio)
    for a given file or folder path.
    """
    dest_dir = os.path.normpath(os.path.abspath(dest_dir))
    target_path = os.path.normpath(os.path.abspath(target_path))
    
    is_dir = os.path.isdir(target_path)
    quarantine_dir = os.path.join(dest_dir, "_quarantine")
    
    # Identify anchor and card name
    rel_p = ""
    try:
        rel_p = os.path.relpath(target_path, dest_dir).replace("\\", "/")
    except Exception:
        pass
        
    parts = rel_p.split("/") if rel_p else []
    anchor = parts[0] if parts else ""
    
    all_paths = []
    card_name = ""
    clean_stem = ""
    
    if is_dir:
        card_name = os.path.basename(target_path)
        if anchor == "_quarantine":
            if len(parts) >= 3 and parts[1] in ["ingested_raw", "proxies", "stills", "ingested_audio"]:
                card_name = parts[2]
            elif len(parts) >= 2:
                card_name = parts[1]
        elif anchor in ["ingested_raw", "proxies", "stills", "ingested_audio"]:
            if len(parts) >= 2:
                card_name = parts[1]
            
        all_paths.append(target_path)
        # Search sibling card directories in canonical project folders
        for tree in ["ingested_raw", "proxies", "stills", "ingested_audio"]:
            if card_name:
                p = os.path.join(dest_dir, tree, card_name)
                if os.path.exists(p) and p not in all_paths:
                    all_paths.append(p)
                
        # Also check inside _quarantine
        if os.path.exists(quarantine_dir) and card_name:
            for root, dirs, _ in os.walk(quarantine_dir):
                for d in dirs:
                    if d.lower() == card_name.lower():
                        dp = os.path.join(root, d)
                        if dp not in all_paths:
                            all_paths.append(dp)
                            
        return {
            "is_dir": True,
            "card_name": card_name,
            "clean_stem": None,
            "all_paths": all_paths
        }
    else:
        # File node
        file_name = os.path.basename(target_path)
        raw_stem = os.path.splitext(file_name)[0]
        
        # Determine card_name from parent hierarchy
        parent_dir = os.path.dirname(target_path)
        parent_name = os.path.basename(parent_dir)
        # If file is directly in project root, parent_name == project folder name - don't use as card
        is_root_level = (os.path.normpath(parent_dir) == dest_dir)
        if is_root_level:
            card_name = ""
        elif anchor == "_quarantine":
            if len(parts) >= 4 and parts[1] in ["ingested_raw", "proxies", "stills", "ingested_audio"]:
                card_name = parts[2]
            elif len(parts) >= 3:
                card_name = parts[1]
            else:
                card_name = ""
        elif anchor in ["ingested_raw", "proxies", "stills", "ingested_audio"]:
            if len(parts) >= 3:
                card_name = parts[1]
            elif len(parts) == 2:
                card_name = parts[1]
            else:
                card_name = ""
        else:
            card_name = parent_name
            
        # Extract clean clip stem by removing common suffixes
        clean_stem = raw_stem
        for suffix in ["_Proxy_Thumb", "_Proxy", "_Still_LUT1", "_Still_LUT2", "_Still_Log", "_Still", "_LUT1", "_LUT2", "_Log", "_RawThumb", "_Preview", "_Thumb"]:
            if clean_stem.endswith(suffix):
                clean_stem = clean_stem[:-len(suffix)]
                break
                
        all_paths.append(target_path)
        
        # Build search dirs — always include canonical subdirs
        search_dirs = []
        if card_name:
            search_dirs += [
                os.path.join(dest_dir, "ingested_raw", card_name),
                os.path.join(dest_dir, "proxies", card_name),
                os.path.join(dest_dir, "stills", card_name),
                os.path.join(dest_dir, "ingested_audio", card_name),
            ]
        search_dirs += [
            os.path.join(dest_dir, "ingested_raw"),
            os.path.join(dest_dir, "proxies"),
            os.path.join(dest_dir, "stills"),
            os.path.join(dest_dir, "ingested_audio"),
            quarantine_dir
        ]
        
        # Also scan project root itself for sibling files (root-level orphans)
        if is_root_level:
            search_dirs.insert(0, dest_dir)
        
        MEDIA_EXTS = {'.mp4', '.mov', '.braw', '.mxf', '.r3d', '.ari', '.arx', '.crm',
                      '.wav', '.mp3', '.aac', '.jpg', '.jpeg', '.png'}
        SKIP_NAMES = {"metadata.json", "metadata.json.bak", "audio_metadata.json",
                      "Thumbs.db", ".DS_Store"}
        
        for sdir in search_dirs:
            if os.path.exists(sdir):
                # For project root, only look at direct children (non-recursive) to avoid scanning entire project
                if os.path.normpath(sdir) == dest_dir:
                    try:
                        with os.scandir(sdir) as it:
                            for entry in it:
                                if entry.is_file() and not entry.name.startswith(".") and entry.name not in SKIP_NAMES:
                                    if os.path.splitext(entry.name)[1].lower() in MEDIA_EXTS:
                                        f_stem = os.path.splitext(entry.name)[0]
                                        if clean_stem.lower() in f_stem.lower() or f_stem.lower().startswith(clean_stem.lower()):
                                            fp = os.path.normpath(entry.path)
                                            if fp not in all_paths:
                                                all_paths.append(fp)
                    except Exception:
                        pass
                else:
                    for root, _, files in os.walk(sdir):
                        for f in files:
                            if f.startswith(".") or f in SKIP_NAMES:
                                continue
                            f_stem = os.path.splitext(f)[0]
                            # Match if clean_stem is in filename or matches prefix
                            if clean_stem.lower() in f_stem.lower() or f_stem.lower().startswith(clean_stem.lower()):
                                fp = os.path.join(root, f)
                                if fp not in all_paths:
                                    all_paths.append(fp)
                                
        return {
            "is_dir": False,
            "card_name": card_name,
            "clean_stem": clean_stem,
            "all_paths": all_paths
        }

def format_byte_size(bytes_size: int) -> str:
    if bytes_size < 1024:
        return f"{bytes_size} B"
    elif bytes_size < 1024 * 1024:
        return f"{bytes_size / 1024:.1f} KB"
    elif bytes_size < 1024 * 1024 * 1024:
        return f"{bytes_size / (1024 * 1024):.1f} MB"
    else:
        return f"{bytes_size / (1024 * 1024 * 1024):.2f} GB"

def get_registered_project_info(dest_dir: str):
    registered_cards = set()
    registered_clip_paths = set()
    registered_clip_keys = set()
    registered_basenames = set()
    
    # 1. Video metadata.json
    meta_file = os.path.join(dest_dir, "metadata.json")
    if os.path.exists(meta_file):
        try:
            with open(meta_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                for clip in data.get("clips", []):
                    card = str(clip.get("card", "")).strip()
                    name = str(clip.get("name", "")).strip()
                    base = os.path.splitext(name)[0]
                    if card:
                        registered_cards.add(card)
                        registered_cards.add(card.lower())
                    if card and name:
                        registered_clip_keys.add((card.lower(), name.lower()))
                    if base:
                        registered_basenames.add(base.lower())
                    
                    for p_key in ("ingested_path", "proxy_path", "proxy_path_symlink", "still_path", "ingest_still_path", "preview_still_path"):
                        p_val = clip.get(p_key)
                        if p_val:
                            registered_clip_paths.add(os.path.normpath(os.path.abspath(p_val)).lower())
                    
                    # Register Gallery stills (dict): still_paths & preview_still_paths
                    # Tanpa ini, LUT1/Log/LUT2 stills bisa false-positive orphan di Project Explorer
                    for dict_key in ("still_paths", "preview_still_paths"):
                        d = clip.get(dict_key)
                        if d and isinstance(d, dict):
                            for p_val in d.values():
                                if p_val:
                                    registered_clip_paths.add(os.path.normpath(os.path.abspath(p_val)).lower())
                    
                    # Register prefixed card alias (e.g. "BM_ARRI01") derived from
                    # actual file paths — prevents prefixed card folders from being
                    # false-positive orphans in Project Explorer
                    for _p_key in ("proxy_path", "ingested_path"):
                        _p = clip.get(_p_key)
                        if _p and card:
                            # Walk up path to find the folder directly under proxies/stills/ingested_raw
                            _parts = os.path.normpath(_p).replace("\\", "/").split("/")
                            for _anchor in ("proxies", "stills", "ingested_raw", "ingested_audio"):
                                if _anchor in _parts:
                                    _idx = _parts.index(_anchor)
                                    if _idx + 1 < len(_parts):
                                        _card_dir = _parts[_idx + 1]
                                        if _card_dir not in ("_inbox", "_quarantine", "_orphans"):
                                            registered_cards.add(_card_dir)
                                            registered_cards.add(_card_dir.lower())
                                    break
        except Exception:
            pass

    # 2. Audio audio_metadata.json
    audio_meta_file = os.path.join(dest_dir, "audio_metadata.json")
    if os.path.exists(audio_meta_file):
        try:
            with open(audio_meta_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                for clip in data.get("clips", []):
                    card = str(clip.get("card", "")).strip()
                    name = str(clip.get("name", "")).strip()
                    if card:
                        registered_cards.add(card)
                        registered_cards.add(card.lower())
                    if card and name:
                        registered_clip_keys.add((card.lower(), name.lower()))
                    ingested_path = clip.get("ingested_path")
                    if ingested_path:
                        registered_clip_paths.add(os.path.normpath(os.path.abspath(ingested_path)).lower())
        except Exception:
            pass

    return registered_cards, registered_clip_paths, registered_clip_keys, registered_basenames

def purge_quarantine_triad_assets(dest_dir: str, clean_stem: str):
    """
    Purges/deletes any stale proxies, stills, and audio for clean_stem from _quarantine/
    during a fresh re-ingest, ensuring no leftovers remain in quarantine.
    """
    quarantine_dir = os.path.join(dest_dir, "_quarantine")
    if not os.path.exists(quarantine_dir) or not clean_stem:
        return
        
    for root, _, files in os.walk(quarantine_dir):
        for f in files:
            if f.startswith(".") or f in ["Thumbs.db", ".DS_Store"]:
                continue
            f_stem = os.path.splitext(f)[0]
            if clean_stem.lower() in f_stem.lower() or f_stem.lower().startswith(clean_stem.lower()):
                src_path = os.path.join(root, f)
                try:
                    os.remove(src_path)
                except Exception:
                    pass
                    
    # Prune empty quarantine directories
    try:
        from cli.utils import prune_empty_directories
        prune_empty_directories(quarantine_dir)
        cleanup_empty_quarantine(dest_dir)
    except Exception:
        pass

def robust_move(src: str, dst: str):
    """Atomic move: tries os.rename first (same-filesystem, instant),
    falls back to shutil.copy2 + os.remove for cross-device (exFAT, etc)."""
    if not os.path.exists(src):
        return
    if os.path.abspath(src) == os.path.abspath(dst):
        return
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.exists(dst):
        if os.path.isdir(dst):
            shutil.rmtree(dst, ignore_errors=True)
        else:
            try:
                os.remove(dst)
            except Exception:
                pass
    try:
        os.rename(src, dst)
    except OSError:
        if os.path.isdir(src):
            shutil.copytree(src, dst, dirs_exist_ok=True)
            shutil.rmtree(src, ignore_errors=True)
        else:
            shutil.copy2(src, dst)
            try:
                os.remove(src)
            except Exception:
                pass

def safe_delete_or_trash(target_p: str, permanent: bool = False):
    """Safely moves a file/folder to Trash, or removes permanently. Failsafe across external drives."""
    if not os.path.exists(target_p):
        return
    if permanent:
        if os.path.isdir(target_p):
            shutil.rmtree(target_p, ignore_errors=True)
        else:
            try:
                os.remove(target_p)
            except Exception:
                pass
        return

    # Try OS Trash first
    trashed = False
    if sys.platform == "darwin":
        try:
            cmd = f'tell application "Finder" to delete POSIX file "{os.path.abspath(target_p)}"'
            r = subprocess.run(["osascript", "-e", cmd], capture_output=True, text=True, timeout=5)
            if r.returncode == 0:
                trashed = True
        except Exception:
            pass
            
        if not trashed:
            try:
                user_trash = os.path.expanduser("~/.Trash")
                if os.path.exists(user_trash):
                    target_name = os.path.basename(target_p)
                    trash_dest = os.path.join(user_trash, target_name)
                    if os.path.exists(trash_dest):
                        stem, ext = os.path.splitext(target_name)
                        trash_dest = os.path.join(user_trash, f"{stem}_{int(time.time())}{ext}")
                    shutil.move(target_p, trash_dest)
                    trashed = True
            except Exception:
                pass
                
    # Fallback to permanent delete if OS trash was blocked
    if not trashed and os.path.exists(target_p):
        if os.path.isdir(target_p):
            shutil.rmtree(target_p, ignore_errors=True)
        else:
            try:
                os.remove(target_p)
            except Exception:
                pass
