with open('api/main.py', 'r') as f:
    code = f.read()

old_func_meta = """@app.post("/api/project/update_metadata")
def update_project_metadata(req: UpdateMetadataRequest):
    # This is called to save project level metadata
    # The actual saving logic depends on how metadata is stored for the project.
    # Assuming metadata.json in target directory:
    
    # Series project type uses per-card embedded LUTs now, so global LUT is not strictly required.

    # Save project metadata to metadata.json
    metadata_path = os.path.join(req.dest_dir, "metadata.json")
    if os.path.exists(metadata_path):
        try:
            with open(metadata_path, "r") as f:
                data = json.load(f)
            pm = data.get("project_metadata", {})
            pm["project_title"] = req.project_title or pm.get("project_title", "")
            pm["director"] = req.director or pm.get("director", "")
            pm["dop"] = req.dop or pm.get("dop", "")
            pm["loader"] = req.loader or pm.get("loader", "")
            pm["shoot_date"] = req.shoot_date or pm.get("shoot_date", "")
            pm["location"] = req.location or pm.get("location", "")
            data["project_metadata"] = pm
            with open(metadata_path, "w") as f:
                json.dump(data, f, indent=4)
        except Exception as e:
            print(f"Warning: Could not update project metadata: {e}")"""

new_func_meta = """@app.post("/api/project/update_metadata")
def update_project_metadata(req: UpdateMetadataRequest):
    # Save project metadata to metadata.json
    metadata_path = os.path.join(req.dest_dir, "metadata.json")
    if os.path.exists(metadata_path):
        try:
            with metadata_lock:
                with open(metadata_path, "r") as f:
                    data = json.load(f)
                pm = data.get("project_metadata", {})
                pm["project_title"] = req.project_title or pm.get("project_title", "")
                pm["director"] = req.director or pm.get("director", "")
                pm["dop"] = req.dop or pm.get("dop", "")
                pm["loader"] = req.loader or pm.get("loader", "")
                pm["shoot_date"] = req.shoot_date or pm.get("shoot_date", "")
                pm["location"] = req.location or pm.get("location", "")
                data["project_metadata"] = pm
                with open(metadata_path, "w") as f:
                    json.dump(data, f, indent=4)
        except Exception as e:
            print(f"Warning: Could not update project metadata: {e}")"""

if old_func_meta in code:
    code = code.replace(old_func_meta, new_func_meta)
else:
    print("WARNING: Could not find old_func_meta in code!")

with open('api/main.py', 'w') as f:
    f.write(code)
