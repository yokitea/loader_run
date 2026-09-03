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

    # 4. Consolidate un-prefixed Episode folders (e.g., Episode_01 -> COBA_Episode_01)
    #    and Scene folders (e.g., Scene_4 -> COBA_Scene_4)
    if prefix:
        for tree_name in ["stills", "proxies", "ingested_raw", "ingested_audio"]:
            tree_dir = os.path.join(project_dir, tree_name)
            if not os.path.exists(tree_dir):
                continue
            for card_name in os.listdir(tree_dir):
                card_path = os.path.join(tree_dir, card_name)
                if not os.path.isdir(card_path) or card_name.startswith("."):
                    continue
                # Traverse child directories in card_path (could be Episode_* or Scene_*)
                for root, dirs, files in list(os.walk(card_path, topdown=False)):
                    dname = os.path.basename(root)
                    parent_d = os.path.dirname(root)
                    
                    target_dname = None
                    if prefix and dname.startswith(f"{prefix}_Episode_"):
                        # Canonical Episode folder name is Episode_X (strip project prefix)
                        target_dname = dname[len(prefix) + 1:]
                    elif dname.startswith("Scene_") and not dname.startswith(f"{prefix}_"):
                        target_dname = f"{prefix}_{dname}"
                    elif dname.startswith("Shot_") and not dname.startswith(f"{prefix}_"):
                        target_dname = f"{prefix}_{dname}"
                    
                    if target_dname and target_dname != dname:
                        dst_dir = os.path.join(parent_d, target_dname)
                        def merge_and_prune(s_dir, d_dir):
                            os.makedirs(d_dir, exist_ok=True)
                            for sf in os.listdir(s_dir):
                                if sf in {'.DS_Store', 'Thumbs.db'} or sf.startswith('._'):
                                    try: os.remove(os.path.join(s_dir, sf))
                                    except Exception: pass
                                    continue
                                src_f = os.path.join(s_dir, sf)
                                dst_f = os.path.join(d_dir, sf)
                                if os.path.isdir(src_f):
                                    merge_and_prune(src_f, dst_f)
                                else:
                                    if not os.path.exists(dst_f):
                                        print(f"📁 Consolidating {src_f} -> {dst_f}")
                                        shutil.move(src_f, dst_f)
                                    else:
                                        # Duplicate file in src: safe remove
                                        try: os.remove(src_f)
                                        except Exception: pass
                            try:
                                for jf in os.listdir(s_dir):
                                    try: os.remove(os.path.join(s_dir, jf))
                                    except Exception: pass
                                os.rmdir(s_dir)
                                print(f"✨ Cleaned up redundant folder: {s_dir}")
                            except Exception:
                                pass

                        merge_and_prune(root, dst_dir)

    # 4b. Relocate loose MHL files from project root to respective card folders
    mhl_relocated = 0
    import xml.etree.ElementTree as ET
    for fname in os.listdir(project_dir):
        if fname.lower().endswith(".mhl") and not fname.startswith("."):
            mhl_fpath = os.path.join(project_dir, fname)
            if not os.path.isfile(mhl_fpath):
                continue
            try:
                tree = ET.parse(mhl_fpath)
                root = tree.getroot()
                # Find first file entry to determine target card
                target_card = None
                for h in root.findall("hash"):
                    f_elem = h.find("file")
                    if f_elem is not None and f_elem.text:
                        p_parts = f_elem.text.replace("\\", "/").split("/")
                        # Pattern e.g. ingested_raw/COBA_RED01/A007.R3D or COBA_RED01/A007.R3D
                        for part in p_parts:
                            if any(part.startswith(c.get("card", "___")) for c in clips if c.get("card")):
                                target_card = part
                                break
                            if prefix and part.startswith(f"{prefix}_"):
                                target_card = part
                                break
                        if target_card:
                            break
                if target_card:
                    # Look for card in ingested_raw or ingested_audio
                    card_dest = os.path.join(project_dir, "ingested_raw", target_card)
                    if not os.path.exists(card_dest):
                        card_dest = os.path.join(project_dir, "ingested_audio", target_card)
                    if os.path.exists(card_dest):
                        target_mhl_name = fname
                        if not target_mhl_name.startswith(f"{target_card}_"):
                            target_mhl_name = f"{target_card}_{fname}"
                        dest_mhl_path = os.path.join(card_dest, target_mhl_name)
                        shutil.move(mhl_fpath, dest_mhl_path)
                        print(f"📜 Relocated MHL: {fname} -> {dest_mhl_path}")
                        mhl_relocated += 1
                        continue
                # If no matching card or empty MHL, move to _quarantine or delete if 0 hashes
                hashes = root.findall("hash")
                if not hashes:
                    os.remove(mhl_fpath)
                    print(f"🗑️ Removed empty 0-hash MHL: {fname}")
            except Exception as mhl_err:
                print(f"Warning parsing MHL {fname}: {mhl_err}")

        # 4b2. Clean up any alien root directories created by cross-platform drive letters (e.g. D:, D\uf022, C:)
    for item in os.listdir(project_dir):
        item_path = os.path.join(project_dir, item)
        if os.path.isdir(item_path):
            # Check for alien Windows drive letter folders (D:, D\uf022, C:, etc.)
            is_alien_drive = (len(item) >= 2 and item[0].isalpha() and (item[1] == ':' or ord(item[1]) == 0xF022)) or (len(item) == 1 and ord(item[0]) == 0xF022)
            if is_alien_drive:
                print(f"🧹 Found alien cross-platform drive folder: {repr(item)}")
                # Walk inside alien folder and move any stills/media back to canonical location if missing
                for root, _, files in os.walk(item_path):
                    for f in files:
                        for anchor in ["stills", "proxies", "ingested_raw", "ingested_audio"]:
                            if anchor in root:
                                rel_sub = root[root.index(anchor):]
                                target_canon_dir = os.path.join(project_dir, rel_sub)
                                os.makedirs(target_canon_dir, exist_ok=True)
                                target_file = os.path.join(target_canon_dir, f)
                                if not os.path.exists(target_file):
                                    shutil.copy2(os.path.join(root, f), target_file)
                                    print(f"  Consolidated from alien drive to: {target_file}")
                # Remove alien drive folder completely
                try:
                    shutil.rmtree(item_path)
                    print(f"🗑️ Removed alien drive directory: {repr(item)}")
                except Exception as ex:
                    print(f"Warning removing alien dir {item}: {ex}")

    # 4c. Clean up orphan still files on disk that do not belong to any active clip in metadata
    valid_still_filenames = set()
    for c in clips:
        for sf in ["still_path", "proxy_still_path", "ingest_still_path", "preview_still_path", "log_still", "lut1_still", "lut2_still"]:
            p = c.get(sf)
            if p: valid_still_filenames.add(os.path.basename(p))
        for sdf in ["still_paths", "preview_still_paths", "stills"]:
            d = c.get(sdf)
            if isinstance(d, dict):
                for v in d.values():
                    if v: valid_still_filenames.add(os.path.basename(v))

    orphan_stills_cleaned = 0
    project_stills = os.path.join(project_dir, "stills")
    if os.path.exists(project_stills):
        for root, dirs, files in os.walk(project_stills):
            for f in files:
                if f.lower().endswith(('.jpg', '.jpeg', '.png')) and not f.startswith('.'):
                    if f not in valid_still_filenames:
                        orphan_fpath = os.path.join(root, f)
                        try:
                            # Move to _quarantine/stills/ preserving subpath
                            quar_stills = os.path.join(project_dir, "_quarantine", "stills")
                            os.makedirs(quar_stills, exist_ok=True)
                            shutil.move(orphan_fpath, os.path.join(quar_stills, f))
                            orphan_stills_cleaned += 1
                            print(f"🧹 Quarantined orphan still: {f}")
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

    # 7. Prune any remaining empty directories in all trees
    try:
        from cli.utils import prune_empty_directories
        for tree in ["ingested_raw", "ingested_audio", "proxies", "stills"]:
            prune_empty_directories(os.path.join(project_dir, tree))
        prune_empty_directories(project_dir, protected_names={"ingested_raw", "ingested_audio", "proxies", "stills", "reports", "davinci_project", "export_xml"})
    except Exception:
        pass

    return {
        "status": "success",
        "media_files_moved": moved_count,
        "stills_moved": stills_moved,
        "mhl_relocated": mhl_relocated,
        "orphan_stills_cleaned": orphan_stills_cleaned,
        "message": f"Successfully restored {moved_count} media file(s), consolidated {stills_moved} still(s), relocated {mhl_relocated} MHL(s), and cleaned {orphan_stills_cleaned} orphan still(s)."
    }

if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "/Volumes/krupuk/Target/BM_Betmen_Mules"
    res = repair_project_structure(target)
    print(json.dumps(res, indent=2))
