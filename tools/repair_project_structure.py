#!/usr/bin/env python3
"""
LoaderFlow Project Structure Repair & Trackback Utility.
Automatically scans a project directory for:
1. Loose video/audio files placed in project root -> moves to ingested_raw/<card> or ingested_audio/<card>.
2. Orphan stills folder created in parent directory -> moves to <project>/stills/<card>.
3. Un-nest looping card folders in stills/ and proxies/.
4. Consolidate un-prefixed scene folders (e.g. Scene_4 -> BM_Scene_4) in stills/ and proxies/.
5. Updates metadata.json with all restored file and still dictionary paths.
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
    prefix = (pm.get("project_prefix") or pm.get("project_code") or "").strip()
    if not prefix:
        folder_name = os.path.basename(os.path.normpath(project_dir))
        if "_" in folder_name:
            cand = folder_name.split("_")[0].strip()
            if cand and len(cand) <= 8 and cand.isupper():
                prefix = cand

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

            card = (clip_match.get("card") if clip_match else "Card_1") or "Card_1"
            safe_card = f"{prefix}_{card}" if prefix and not card.startswith(prefix) else card.replace(" ", "_")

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

    # 3. Un-nest any looping card folders inside stills/ and proxies/
    for tree_name in ["stills", "proxies"]:
        tree_dir = os.path.join(project_dir, tree_name)
        if os.path.exists(tree_dir):
            for root, dirs, files in list(os.walk(tree_dir, topdown=False)):
                folder_name = os.path.basename(root)
                parent_path = os.path.dirname(root)
                rel_to_tree = os.path.relpath(root, tree_dir)
                parts = rel_to_tree.replace("\\", "/").split("/")
                if parts.count(folder_name) > 1:
                    print(f"🔄 Un-nesting looping folder: {root} -> {parent_path}")
                    for sfile in files:
                        src_f = os.path.join(root, sfile)
                        dst_f = os.path.join(parent_path, sfile)
                        try:
                            shutil.move(src_f, dst_f)
                            stills_moved += 1
                        except Exception:
                            pass
                    try:
                        os.rmdir(root)
                    except Exception:
                        pass

    # 4. Consolidate un-prefixed Scene folders (e.g., Scene_4 -> BM_Scene_4)
    if prefix:
        for tree_name in ["stills", "proxies"]:
            tree_dir = os.path.join(project_dir, tree_name)
            if os.path.exists(tree_dir):
                for card_name in os.listdir(tree_dir):
                    card_path = os.path.join(tree_dir, card_name)
                    if os.path.isdir(card_path) and not card_name.startswith("."):
                        for item in list(os.listdir(card_path)):
                            if item.startswith("Scene_"):
                                sc_num = item[6:]
                                target_sc = f"{prefix}_Scene_{sc_num}"
                                src_dir = os.path.join(card_path, item)
                                dst_dir = os.path.join(card_path, target_sc)
                                if os.path.isdir(src_dir):
                                    os.makedirs(dst_dir, exist_ok=True)
                                    for sf in os.listdir(src_dir):
                                        src_f = os.path.join(src_dir, sf)
                                        dst_f = os.path.join(dst_dir, sf)
                                        if not os.path.exists(dst_f):
                                            print(f"📁 Consolidating {src_f} -> {dst_f}")
                                            shutil.move(src_f, dst_f)
                                            stills_moved += 1
                                        else:
                                            try: os.remove(src_f)
                                            except Exception: pass
                                    try:
                                        os.rmdir(src_dir)
                                        print(f"✨ Removed un-prefixed folder {src_dir}")
                                    except Exception:
                                        pass

    # 5. Synchronize still paths & dictionary paths in metadata
    project_stills = os.path.join(project_dir, "stills")
    for c in clips:
        card = c.get("card", "Card_1")
        safe_card = f"{prefix}_{card}" if prefix and not card.startswith(prefix) else card
        c["card"] = safe_card

        # Check still_path
        sp = c.get("still_path", "")
        if sp:
            base_s = os.path.basename(sp)
            if os.path.exists(project_stills):
                for root, _, files in os.walk(project_stills):
                    if base_s in files:
                        found = os.path.join(root, base_s)
                        c["still_path"] = found
                        c["preview_still_path"] = found
                        break

        # Check ingest_still_path
        isp = c.get("ingest_still_path", "")
        if isp:
            base_is = os.path.basename(isp)
            if os.path.exists(project_stills):
                for root, _, files in os.walk(project_stills):
                    if base_is in files:
                        found = os.path.join(root, base_is)
                        c["ingest_still_path"] = found
                        break

        # Check still_paths dictionary
        if isinstance(c.get("still_paths"), dict):
            for slot, path_val in list(c["still_paths"].items()):
                if path_val:
                    base_val = os.path.basename(path_val)
                    if os.path.exists(project_stills):
                        for root, _, files in os.walk(project_stills):
                            if base_val in files:
                                c["still_paths"][slot] = os.path.join(root, base_val)
                                break

        # If still_paths is missing or empty, build it from available files
        if not isinstance(c.get("still_paths"), dict):
            c["still_paths"] = {}
        
        # Look for LUT1, LUT2, Log stills on disk for this clip
        raw_clip_name = os.path.splitext(c.get("name", ""))[0]
        if os.path.exists(project_stills) and raw_clip_name:
            card_stills_dir = os.path.join(project_stills, safe_card)
            search_dir = card_stills_dir if os.path.exists(card_stills_dir) else project_stills
            for root, _, files in os.walk(search_dir):
                for f in files:
                    if raw_clip_name in f and f.lower().endswith(('.jpg', '.jpeg', '.png')):
                        full_f = os.path.join(root, f)
                        if 'LUT1' in f:
                            if not c["still_paths"].get("lut1") or not os.path.exists(c["still_paths"]["lut1"]):
                                c["still_paths"]["lut1"] = full_f
                        elif 'LUT2' in f:
                            if not c["still_paths"].get("lut2") or not os.path.exists(c["still_paths"]["lut2"]):
                                c["still_paths"]["lut2"] = full_f
                        elif 'Log' in f or 'RawThumb' in f:
                            if not c["still_paths"].get("log") or not os.path.exists(c["still_paths"]["log"]):
                                c["still_paths"]["log"] = full_f
                                c["ingest_still_path"] = full_f
                        elif 'Thumb' in f or '_Proxy_Thumb' in f:
                            c["proxy_still_path"] = full_f
                            c["still_path"] = full_f
                            c["preview_still_path"] = full_f

    # 6. Save metadata.json
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta_data, f, indent=2)

    return {
        "status": "success",
        "media_files_moved": moved_count,
        "stills_moved": stills_moved,
        "message": f"Successfully restored {moved_count} media file(s) and consolidated {stills_moved} still(s)."
    }

if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "/Volumes/krupuk/Target/BM_Betmen_Mules"
    res = repair_project_structure(target)
    print(json.dumps(res, indent=2))
