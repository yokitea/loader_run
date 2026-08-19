#!/usr/bin/env python3
"""
LoaderFlow Project Structure Repair & Trackback Utility.
Automatically scans a project directory for:
1. Loose video/audio files placed in project root -> moves to ingested_raw/<card> or ingested_audio/<card>.
2. Orphan stills folder created in parent directory -> moves to <project>/stills/<card>.
3. Updates metadata.json with the restored file paths.
"""

import os
import sys
import json
import shutil

VIDEO_EXTS = ('.mov', '.mxf', '.mp4', '.r3d', '.braw', '.avi', '.mkv', '.m4v')
AUDIO_EXTS = ('.wav', '.mp3', '.aif', '.aiff', '.m4a', '.aac', '.flac', '.ogg')

def repair_project_structure(project_dir: str) -> dict:
    if not os.path.exists(project_dir):
        return {"status": "error", "message": f"Directory '{project_dir}' not found."}

    meta_path = os.path.join(project_dir, "metadata.json")
    if not os.path.exists(meta_path):
        return {"status": "error", "message": f"No metadata.json found in '{project_dir}'."}

    with open(meta_path, "r", encoding="utf-8") as f:
        meta_data = json.load(f)

    clips = meta_data.get("clips", [])
    pm = meta_data.get("project_metadata", {})
    prefix = pm.get("project_prefix") or pm.get("project_code", "")

    moved_count = 0
    stills_moved = 0
    parent_dir = os.path.dirname(project_dir)

    # 1. Scan root project folder for loose media files
    for fname in os.listdir(project_dir):
        fpath = os.path.join(project_dir, fname)
        if not os.path.isfile(fpath):
            continue

        lower = fname.lower()
        is_video = lower.endswith(VIDEO_EXTS)
        is_audio = lower.endswith(AUDIO_EXTS)

        if is_video or is_audio:
            base_folder = "ingested_audio" if is_audio else "ingested_raw"
            # Find matching clip in metadata
            clip_match = None
            for c in clips:
                if c.get("name") == fname or os.path.basename(c.get("ingested_path", "")) == fname:
                    clip_match = c
                    break

            card = clip_match.get("card") if clip_match else "Card_1"
            safe_card = f"{prefix}_{card}" if prefix and not card.startswith(prefix) else card
            safe_card = safe_card.replace(" ", "_")

            target_dir = os.path.join(project_dir, base_folder, safe_card)
            os.makedirs(target_dir, exist_ok=True)
            target_path = os.path.join(target_dir, fname)

            print(f"📦 Relocating: {fname} -> {target_path}")
            shutil.move(fpath, target_path)
            moved_count += 1

            # Handle macOS AppleDouble hidden sidecar (._filename)
            dot_file = os.path.join(project_dir, "._" + fname)
            if os.path.exists(dot_file):
                try:
                    shutil.move(dot_file, os.path.join(target_dir, "._" + fname))
                except Exception:
                    pass

            if clip_match:
                clip_match["ingested_path"] = target_path
                clip_match["card"] = safe_card

    # 2. Check for orphan stills in parent directory
    parent_stills = os.path.join(parent_dir, "stills")
    if os.path.exists(parent_stills) and os.path.isdir(parent_stills):
        for sub in os.listdir(parent_stills):
            sub_path = os.path.join(parent_stills, sub)
            if os.path.isdir(sub_path):
                safe_sub = f"{prefix}_{sub}" if prefix and not sub.startswith(prefix) else sub
                target_still_dir = os.path.join(project_dir, "stills", safe_sub)
                os.makedirs(target_still_dir, exist_ok=True)
                for sfile in os.listdir(sub_path):
                    src_s = os.path.join(sub_path, sfile)
                    dst_s = os.path.join(target_still_dir, sfile)
                    print(f"🖼️ Relocating still: {sfile} -> {dst_s}")
                    shutil.move(src_s, dst_s)
                    stills_moved += 1
                try:
                    os.rmdir(sub_path)
                except Exception:
                    pass
        try:
            os.rmdir(parent_stills)
            print("✨ Cleaned up orphan parent stills folder.")
        except Exception:
            pass

    # 3. Synchronize still paths in metadata
    for c in clips:
        card = c.get("card", "Card_1")
        safe_card = f"{prefix}_{card}" if prefix and not card.startswith(prefix) else card
        c["card"] = safe_card
        sp = c.get("still_path", "")
        if sp:
            base_s = os.path.basename(sp)
            expected_still = os.path.join(project_dir, "stills", safe_card, base_s)
            if os.path.exists(expected_still):
                c["still_path"] = expected_still
                c["ingest_still_path"] = expected_still

    # 4. Save metadata.json
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta_data, f, indent=2)

    return {
        "status": "success",
        "media_files_moved": moved_count,
        "stills_moved": stills_moved,
        "message": f"Successfully restored {moved_count} media file(s) and {stills_moved} still(s)."
    }

if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "/Volumes/krupuk/Target/PKM_Pendekar_Kayu_Mahoni"
    res = repair_project_structure(target)
    print(json.dumps(res, indent=2))
