import os
import sys
import json
import shutil
import logging
from typing import Dict, Any, List, Optional

logger = logging.getLogger("LoaderFlow.ProjectMerger")

def format_bytes(byte_count: int) -> str:
    """Format bytes into a human readable string."""
    if byte_count >= 1024 ** 4:
        return f"{byte_count / (1024 ** 4):.2f} TB"
    if byte_count >= 1024 ** 3:
        return f"{byte_count / (1024 ** 3):.2f} GB"
    if byte_count >= 1024 ** 2:
        return f"{byte_count / (1024 ** 2):.1f} MB"
    if byte_count >= 1024:
        return f"{byte_count / 1024:.1f} KB"
    return f"{byte_count} B"

def get_dir_size_and_files(path: str) -> tuple:
    """Recursively calculate directory size in bytes and file count."""
    total_size = 0
    total_files = 0
    if not os.path.exists(path):
        return 0, 0
    for root, _, files in os.walk(path):
        for f in files:
            if f.startswith("."):
                continue
            fp = os.path.join(root, f)
            try:
                total_size += os.path.getsize(fp)
                total_files += 1
            except (OSError, IOError):
                pass
    return total_size, total_files

def inspect_project_for_merge(target_dir: str, source_dir: str) -> Dict[str, Any]:
    """
    Inspect source project to determine what cards, clips, proxies, and audio can be merged into target.
    """
    target_dir = os.path.abspath(target_dir)
    source_dir = os.path.abspath(source_dir)

    if not os.path.exists(source_dir):
        return {"ok": False, "error": f"Source directory '{source_dir}' does not exist."}
    
    if not os.path.exists(target_dir):
        return {"ok": False, "error": f"Target project directory '{target_dir}' does not exist."}
    
    if os.path.samefile(target_dir, source_dir):
        return {"ok": False, "error": "Source and Target directories cannot be the same."}

    # Load source metadata
    src_meta_file = os.path.join(source_dir, "metadata.json")
    src_meta = {}
    if os.path.exists(src_meta_file):
        try:
            with open(src_meta_file, "r", encoding="utf-8") as f:
                src_meta = json.load(f)
        except Exception as e:
            logger.warning(f"Failed to read source metadata: {e}")

    # Load target metadata
    tgt_meta_file = os.path.join(target_dir, "metadata.json")
    tgt_meta = {}
    if os.path.exists(tgt_meta_file):
        try:
            with open(tgt_meta_file, "r", encoding="utf-8") as f:
                tgt_meta = json.load(f)
        except Exception as e:
            logger.warning(f"Failed to read target metadata: {e}")

    src_clips = src_meta.get("clips", [])
    tgt_clips = tgt_meta.get("clips", [])

    # Identify existing target card names & clip keys
    tgt_cards = set()
    tgt_clip_keys = set()
    for c in tgt_clips:
        card = c.get("card", "")
        if card:
            tgt_cards.add(card)
        tgt_clip_keys.add((c.get("name"), c.get("card")))

    # Scan raw card folders in source
    src_raw_dir = os.path.join(source_dir, "ingested_raw")
    src_cards_on_disk = []
    if os.path.exists(src_raw_dir):
        try:
            for entry in os.scandir(src_raw_dir):
                if entry.is_dir() and not entry.name.startswith("."):
                    sz, count = get_dir_size_and_files(entry.path)
                    src_cards_on_disk.append({
                        "card": entry.name,
                        "path": entry.path,
                        "size_bytes": sz,
                        "size_formatted": format_bytes(sz),
                        "file_count": count,
                        "is_new": entry.name not in tgt_cards
                    })
        except Exception as e:
            logger.warning(f"Error scanning source ingested_raw: {e}")

    # Scan audio cards in source
    src_audio_dir = os.path.join(source_dir, "ingested_audio")
    src_audio_cards = []
    if os.path.exists(src_audio_dir):
        try:
            for entry in os.scandir(src_audio_dir):
                if entry.is_dir() and not entry.name.startswith("."):
                    sz, count = get_dir_size_and_files(entry.path)
                    src_audio_cards.append({
                        "card": entry.name,
                        "path": entry.path,
                        "size_bytes": sz,
                        "size_formatted": format_bytes(sz),
                        "file_count": count
                    })
        except Exception as e:
            logger.warning(f"Error scanning source ingested_audio: {e}")

    # Count new clips in source metadata
    new_clips = []
    existing_clips = []
    for c in src_clips:
        key = (c.get("name"), c.get("card"))
        if key in tgt_clip_keys:
            existing_clips.append(c)
        else:
            new_clips.append(c)

    # Calculate total size to copy
    total_raw_bytes = sum(c["size_bytes"] for c in src_cards_on_disk if c["is_new"])
    proxies_size, proxies_count = get_dir_size_and_files(os.path.join(source_dir, "proxies"))
    stills_size, stills_count = get_dir_size_and_files(os.path.join(source_dir, "stills"))
    audio_size = sum(a["size_bytes"] for a in src_audio_cards)

    # Check target disk free space
    tgt_free_bytes = 0
    try:
        tgt_free_bytes = shutil.disk_usage(target_dir).free
    except Exception:
        pass

    return {
        "ok": True,
        "source_dir": source_dir,
        "target_dir": target_dir,
        "source_project_title": src_meta.get("project_title", os.path.basename(source_dir)),
        "source_project_prefix": src_meta.get("project_prefix", ""),
        "total_source_clips": len(src_clips),
        "new_clips_count": len(new_clips),
        "existing_clips_count": len(existing_clips),
        "cards": src_cards_on_disk,
        "new_cards_count": sum(1 for c in src_cards_on_disk if c["is_new"]),
        "audio_cards": src_audio_cards,
        "total_raw_bytes": total_raw_bytes,
        "total_raw_formatted": format_bytes(total_raw_bytes),
        "proxies_bytes": proxies_size,
        "proxies_formatted": format_bytes(proxies_size),
        "stills_bytes": stills_size,
        "stills_formatted": format_bytes(stills_size),
        "audio_bytes": audio_size,
        "audio_formatted": format_bytes(audio_size),
        "total_estimated_bytes": total_raw_bytes + proxies_size + stills_size + audio_size,
        "total_estimated_formatted": format_bytes(total_raw_bytes + proxies_size + stills_size + audio_size),
        "target_disk_free_bytes": tgt_free_bytes,
        "target_disk_free_formatted": format_bytes(tgt_free_bytes),
        "has_enough_space": tgt_free_bytes > (total_raw_bytes + proxies_size + stills_size + audio_size + 1024*1024*1024)
    }

def execute_project_merge(
    target_dir: str,
    source_dir: str,
    include_raw: bool = True,
    include_proxies: bool = True,
    include_stills: bool = True,
    include_audio: bool = True,
    copy_mode: str = "copy"
) -> Dict[str, Any]:
    """
    Execute merge of cards, proxies, stills, audio, and metadata from source_dir into target_dir.
    """
    target_dir = os.path.abspath(target_dir)
    source_dir = os.path.abspath(source_dir)

    inspection = inspect_project_for_merge(target_dir, source_dir)
    if not inspection.get("ok"):
        return inspection

    merged_cards = []
    copied_files_count = 0
    total_copied_bytes = 0

    # 1. Merge Ingested RAW Cards
    if include_raw:
        src_raw_dir = os.path.join(source_dir, "ingested_raw")
        tgt_raw_dir = os.path.join(target_dir, "ingested_raw")
        os.makedirs(tgt_raw_dir, exist_ok=True)

        if os.path.exists(src_raw_dir):
            for entry in os.scandir(src_raw_dir):
                if entry.is_dir() and not entry.name.startswith("."):
                    src_card_path = entry.path
                    tgt_card_path = os.path.join(tgt_raw_dir, entry.name)

                    try:
                        if not os.path.exists(tgt_card_path):
                            if copy_mode == "move":
                                shutil.move(src_card_path, tgt_card_path)
                            else:
                                shutil.copytree(src_card_path, tgt_card_path, dirs_exist_ok=True)
                            merged_cards.append(entry.name)
                        else:
                            # Card folder exists, copy missing clips inside
                            for root, _, files in os.walk(src_card_path):
                                rel_sub = os.path.relpath(root, src_card_path)
                                tgt_sub = os.path.join(tgt_card_path, rel_sub) if rel_sub != "." else tgt_card_path
                                os.makedirs(tgt_sub, exist_ok=True)
                                for f in files:
                                    if f.startswith("."):
                                        continue
                                    src_fp = os.path.join(root, f)
                                    tgt_fp = os.path.join(tgt_sub, f)
                                    if not os.path.exists(tgt_fp):
                                        shutil.copy2(src_fp, tgt_fp)
                                        copied_files_count += 1
                            merged_cards.append(entry.name)
                    except Exception as e:
                        logger.error(f"Error copying card {entry.name}: {e}")

    # 2. Merge Proxies
    if include_proxies:
        src_proxies_dir = os.path.join(source_dir, "proxies")
        tgt_proxies_dir = os.path.join(target_dir, "proxies")
        if os.path.exists(src_proxies_dir):
            os.makedirs(tgt_proxies_dir, exist_ok=True)
            try:
                shutil.copytree(src_proxies_dir, tgt_proxies_dir, dirs_exist_ok=True)
            except Exception as e:
                logger.warning(f"Error copying proxies: {e}")

    # 3. Merge Stills
    if include_stills:
        src_stills_dir = os.path.join(source_dir, "stills")
        tgt_stills_dir = os.path.join(target_dir, "stills")
        if os.path.exists(src_stills_dir):
            os.makedirs(tgt_stills_dir, exist_ok=True)
            try:
                shutil.copytree(src_stills_dir, tgt_stills_dir, dirs_exist_ok=True)
            except Exception as e:
                logger.warning(f"Error copying stills: {e}")

    # 4. Merge Ingested Audio
    if include_audio:
        src_audio_dir = os.path.join(source_dir, "ingested_audio")
        tgt_audio_dir = os.path.join(target_dir, "ingested_audio")
        if os.path.exists(src_audio_dir):
            os.makedirs(tgt_audio_dir, exist_ok=True)
            try:
                shutil.copytree(src_audio_dir, tgt_audio_dir, dirs_exist_ok=True)
            except Exception as e:
                logger.warning(f"Error copying audio: {e}")

    # 5. Smart Metadata Merge
    src_meta_file = os.path.join(source_dir, "metadata.json")
    tgt_meta_file = os.path.join(target_dir, "metadata.json")

    src_meta = {}
    tgt_meta = {}
    if os.path.exists(src_meta_file):
        try:
            with open(src_meta_file, "r", encoding="utf-8") as f:
                src_meta = json.load(f)
        except Exception:
            pass

    if os.path.exists(tgt_meta_file):
        try:
            with open(tgt_meta_file, "r", encoding="utf-8") as f:
                tgt_meta = json.load(f)
        except Exception:
            pass

    tgt_clips = tgt_meta.get("clips", [])
    src_clips = src_meta.get("clips", [])

    # Index existing target clips
    tgt_index = {(c.get("name"), c.get("card")): idx for idx, c in enumerate(tgt_clips)}
    added_clips = 0
    updated_clips = 0

    for c in src_clips:
        # Re-path clip paths relative to target_dir
        updated_clip = dict(c)
        for path_key in ["path", "ingested_path", "proxy_path", "proxy_path_symlink", "still_path", "ingest_still_path", "sync_audio_path", "synced_audio_path"]:
            val = updated_clip.get(path_key)
            if val and isinstance(val, str):
                if val.startswith(source_dir):
                    rel = os.path.relpath(val, source_dir)
                    updated_clip[path_key] = os.path.join(target_dir, rel)

        key = (updated_clip.get("name"), updated_clip.get("card"))
        if key in tgt_index:
            # Clip exists: merge non-empty fields
            idx = tgt_index[key]
            for k, v in updated_clip.items():
                if v and not tgt_clips[idx].get(k):
                    tgt_clips[idx][k] = v
            updated_clips += 1
        else:
            tgt_clips.append(updated_clip)
            tgt_index[key] = len(tgt_clips) - 1
            added_clips += 1

    tgt_meta["clips"] = tgt_clips
    try:
        with open(tgt_meta_file, "w", encoding="utf-8") as f:
            json.dump(tgt_meta, f, indent=2)
    except Exception as e:
        logger.error(f"Error saving merged metadata.json: {e}")

    # 6. Merge Audio Metadata
    src_audio_meta_file = os.path.join(source_dir, "audio_metadata.json")
    tgt_audio_meta_file = os.path.join(target_dir, "audio_metadata.json")
    if os.path.exists(src_audio_meta_file):
        try:
            with open(src_audio_meta_file, "r", encoding="utf-8") as f:
                src_audio_meta = json.load(f)
            tgt_audio_meta = {}
            if os.path.exists(tgt_audio_meta_file):
                with open(tgt_audio_meta_file, "r", encoding="utf-8") as f:
                    tgt_audio_meta = json.load(f)
            
            tgt_audio_clips = tgt_audio_meta.get("clips", [])
            src_audio_clips = src_audio_meta.get("clips", [])
            tgt_a_index = {(a.get("name"), a.get("card")): i for i, a in enumerate(tgt_audio_clips)}

            for a in src_audio_clips:
                up_a = dict(a)
                val = up_a.get("path")
                if val and isinstance(val, str) and val.startswith(source_dir):
                    rel = os.path.relpath(val, source_dir)
                    up_a["path"] = os.path.join(target_dir, rel)
                key = (up_a.get("name"), up_a.get("card"))
                if key not in tgt_a_index:
                    tgt_audio_clips.append(up_a)
                    tgt_a_index[key] = len(tgt_audio_clips) - 1
            
            tgt_audio_meta["clips"] = tgt_audio_clips
            with open(tgt_audio_meta_file, "w", encoding="utf-8") as f:
                json.dump(tgt_audio_meta, f, indent=2)
        except Exception as e:
            logger.warning(f"Error merging audio_metadata.json: {e}")

    # 7. Merge session_looks.json (CDL looks)
    src_looks_file = os.path.join(source_dir, "session_looks.json")
    tgt_looks_file = os.path.join(target_dir, "session_looks.json")
    if os.path.exists(src_looks_file):
        try:
            with open(src_looks_file, "r", encoding="utf-8") as f:
                src_looks = json.load(f)
            tgt_looks = {}
            if os.path.exists(tgt_looks_file):
                with open(tgt_looks_file, "r", encoding="utf-8") as f:
                    tgt_looks = json.load(f)
            tgt_looks.update(src_looks)
            with open(tgt_looks_file, "w", encoding="utf-8") as f:
                json.dump(tgt_looks, f, indent=2)
        except Exception as e:
            logger.warning(f"Error merging session_looks.json: {e}")

    return {
        "ok": True,
        "status": "success",
        "merged_cards": list(set(merged_cards)),
        "added_clips_count": added_clips,
        "updated_clips_count": updated_clips,
        "total_clips_count": len(tgt_clips),
        "message": f"Successfully consolidated {len(merged_cards)} cards ({added_clips} new clips) into active project."
    }
