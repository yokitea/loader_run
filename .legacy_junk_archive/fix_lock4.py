import re
with open('api/main.py', 'r') as f:
    code = f.read()

old_code = """        metadata_path = os.path.join(req.dest_dir, "metadata.json")
        if not os.path.exists(metadata_path):
            raise Exception("metadata.json not found")
            
        with open(metadata_path, "r") as f:
            data = json.load(f)
        
        # Update project metadata with current UI values
        pm = data.get("project_metadata", {})
        pm["project_title"] = req.project_title or pm.get("project_title", "")
        pm["director"] = req.director or pm.get("director", "")
        pm["dop"] = req.dop or pm.get("dop", "")
        pm["loader"] = req.loader or pm.get("loader", "")
        pm["shoot_date"] = req.shoot_date or pm.get("shoot_date", "")
        pm["location"] = req.location or pm.get("location", "")
        data["project_metadata"] = pm
        
        if req.clips is not None:
            # Smart Merge: Only update fields that the user can edit in the UI.
            # This protects backend paths (like still_paths) from being overwritten by stale UI state.
            # Map by ID first, fallback to name
            ui_clips_map = {c.get("id") or c["name"]: c for c in req.clips}
            for c in data["clips"]:
                key = c.get("id") or c["name"]
                if key in ui_clips_map:
                    ui_clip = ui_clips_map[key]
                    c["card"] = ui_clip.get("card", c.get("card", ""))
                    c["scene"] = ui_clip.get("scene", c.get("scene", ""))
                    c["shot"] = ui_clip.get("shot", c.get("shot", ""))
                    c["isolate_shot"] = ui_clip.get("isolate_shot", c.get("isolate_shot", False))
                    c["take"] = ui_clip.get("take", c.get("take", ""))
                    c["rating"] = ui_clip.get("rating", c.get("rating", ""))
                    c["notes"] = ui_clip.get("notes", c.get("notes", ""))
                    c["is_ot"] = ui_clip.get("is_ot", c.get("is_ot", False))
        # Save back to file
        try:
            with open(metadata_path, "w") as f:
                json.dump(data, f, indent=4)
        except Exception as e:
            print(f"Warning: Could not save updated metadata during export: {e}")"""

new_code = """        metadata_path = os.path.join(req.dest_dir, "metadata.json")
        if not os.path.exists(metadata_path):
            raise Exception("metadata.json not found")
            
        with metadata_lock:
            with open(metadata_path, "r") as f:
                data = json.load(f)
            
            # Update project metadata with current UI values
            pm = data.get("project_metadata", {})
            pm["project_title"] = req.project_title or pm.get("project_title", "")
            pm["director"] = req.director or pm.get("director", "")
            pm["dop"] = req.dop or pm.get("dop", "")
            pm["loader"] = req.loader or pm.get("loader", "")
            pm["shoot_date"] = req.shoot_date or pm.get("shoot_date", "")
            pm["location"] = req.location or pm.get("location", "")
            data["project_metadata"] = pm
            
            if req.clips is not None:
                # Smart Merge: Only update fields that the user can edit in the UI.
                # This protects backend paths (like still_paths) from being overwritten by stale UI state.
                # Map by ID first, fallback to name
                ui_clips_map = {c.get("id") or c["name"]: c for c in req.clips}
                for c in data["clips"]:
                    key = c.get("id") or c["name"]
                    if key in ui_clips_map:
                        ui_clip = ui_clips_map[key]
                        c["card"] = ui_clip.get("card", c.get("card", ""))
                        c["scene"] = ui_clip.get("scene", c.get("scene", ""))
                        c["shot"] = ui_clip.get("shot", c.get("shot", ""))
                        c["isolate_shot"] = ui_clip.get("isolate_shot", c.get("isolate_shot", False))
                        c["take"] = ui_clip.get("take", c.get("take", ""))
                        c["rating"] = ui_clip.get("rating", c.get("rating", ""))
                        c["notes"] = ui_clip.get("notes", c.get("notes", ""))
                        c["is_ot"] = ui_clip.get("is_ot", c.get("is_ot", False))
            # Save back to file
            try:
                with open(metadata_path, "w") as f:
                    json.dump(data, f, indent=4)
            except Exception as e:
                print(f"Warning: Could not save updated metadata during export: {e}")"""

if old_code in code:
    code = code.replace(old_code, new_code)
else:
    print("Could not find old_code!")

with open('api/main.py', 'w') as f:
    f.write(code)
