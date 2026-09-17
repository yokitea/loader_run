import re
with open('api/main.py', 'r') as f:
    code = f.read()

pattern = re.compile(r'def run_ingest\(.*?(?=\n@app\.post\("/api/ingest"\))', re.DOTALL)

new_run_ingest = """def run_ingest(job_id: str, src_dirs: List[str], dest_dirs: List[str], ingest_type: str = "camera", card_names: List[str] = None, project_metadata: dict = None):
    progress_dict = {}
    for d in dest_dirs:
        progress_dict[d] = {"status": "running", "progress": 0, "description": "Starting ingest..."}
    job_progress[job_id] = {"overall_status": "running", "destinations": progress_dict}

    try:
        total_srcs = len(src_dirs)
        all_clips = []
        
        for idx, src_dir in enumerate(src_dirs):
            c_name = card_names[idx] if card_names and idx < len(card_names) else None
            
            def make_progress_cb(src_index, total_srcs):
                def progress_cb(dest, filename, current, total, phase, sub_progress=0):
                    percent_per_file = 100 / (total if total > 0 else 1)
                    base_percent = (current - 1) * percent_per_file
                    
                    if phase in ["copying", "verifying", "hashing"]:
                        p = base_percent + ((sub_progress / 100.0) * 0.9 * percent_per_file)
                        if phase == "copying": desc = f"[{src_index+1}/{total_srcs}] Copying {filename} ({current}/{total})"
                        elif phase == "hashing": desc = f"[{src_index+1}/{total_srcs}] Hashing {filename} ({current}/{total})"
                        else: desc = f"[{src_index+1}/{total_srcs}] Verifying {filename} ({current}/{total})"
                    else:
                        p = base_percent + percent_per_file
                        desc = f"[{src_index+1}/{total_srcs}] Analyzing {filename} ({current}/{total})"
                    
                    overall_p = (src_index * (100/total_srcs)) + (p / total_srcs)
                    job_progress[job_id]["destinations"][dest] = {"status": "running", "progress": overall_p, "description": desc}
                return progress_cb

            stills_dir = os.path.join(dest_dirs[0], "stills")
            base_folder = "ingested_audio" if ingest_type == "sound" else "ingested_raw"
            ingested_raw_dirs = []
            prefix = project_metadata.get("project_prefix") or project_metadata.get("project_code", "") if project_metadata else ""
            
            for d in dest_dirs:
                p = os.path.join(d, base_folder)
                if c_name:
                    safe_c_name = f"{prefix}_{c_name}" if prefix and not c_name.startswith(prefix) else c_name
                    p = os.path.join(p, safe_c_name.replace(" ", "_"))
                ingested_raw_dirs.append(p)
            
            clips = scan_and_ingest(
                src_dir, 
                ingested_raw_dirs, 
                make_progress_cb(idx, total_srcs), 
                stills_dir=stills_dir, 
                ingest_type=ingest_type, 
                card_name=c_name.replace(" ", "_") if c_name else None
            )
            if clips:
                all_clips.extend(clips)
        
        if all_clips:
            metadata_name = "audio_metadata.json" if ingest_type == "sound" else "metadata.json"
            for d in dest_dirs:
                metadata_path = os.path.join(d, metadata_name)
                existing_data = {"project_metadata": project_metadata or {}, "clips": []}
                if os.path.exists(metadata_path):
                    try:
                        with metadata_lock:
                            with open(metadata_path, 'r') as mf:
                                existing_data = json.load(mf)
                    except Exception as e:
                        pass
                
                existing_clips = existing_data.get("clips", [])
                from cli.utils import setup_uuid_for_clips
                setup_uuid_for_clips(existing_clips)
                setup_uuid_for_clips(all_clips)
                
                existing_map = {c.get("id"): c for c in existing_clips if c.get("id")}
                for c in all_clips:
                    cid = c.get("id")
                    if cid and cid in existing_map:
                        existing_map[cid].update(c)
                    else:
                        existing_clips.append(c)
                        if cid: existing_map[cid] = c
                
                existing_data["clips"] = existing_clips
                if project_metadata:
                    existing_data["project_metadata"] = project_metadata
                
                try:
                    with metadata_lock:
                        with open(metadata_path, 'w') as mf:
                            json.dump(existing_data, mf, indent=4)
                except Exception as e:
                    pass

        for d in dest_dirs:
            job_progress[job_id]["destinations"][d] = {"status": "completed", "progress": 100, "description": "Ingest complete!"}
        job_progress[job_id]["overall_status"] = "completed"
    except Exception as e:
        import traceback
        traceback.print_exc()
        for d in dest_dirs:
            job_progress[job_id]["destinations"][d] = {"status": "error", "progress": 0, "description": str(e)}
        job_progress[job_id]["overall_status"] = "error"
"""

new_code = pattern.sub(new_run_ingest, code)
if new_code != code:
    with open('api/main.py', 'w') as f:
        f.write(new_code)
    print("Successfully replaced run_ingest")
else:
    print("Failed to replace run_ingest")
