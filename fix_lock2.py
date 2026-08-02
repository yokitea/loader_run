with open('api/main.py', 'r') as f:
    code = f.read()

old_func = """@app.post("/api/tag")
def update_tag(req: TagRequest):
    metadata_path = os.path.join(req.dest_dir, "metadata.json")
    if not os.path.exists(metadata_path):
        raise HTTPException(status_code=404, detail="metadata.json not found")
        
    with open(metadata_path, "r") as f:
        data = json.load(f)
        
    clips = data.get("clips", [])
    found = False
    
    for c in clips:
        # Check id match (fallback to name for old projects)
        if c.get("id") == req.clip_id or c["name"] == req.clip_id or os.path.basename(c["name"]) == req.clip_id:
            if req.card is not None: c["card"] = req.card
            if req.scene is not None: c["scene"] = req.scene
            if req.shot is not None: c["shot"] = req.shot
            if req.isolate_shot is not None: c["isolate_shot"] = req.isolate_shot
            if req.take is not None: c["take"] = req.take
            if req.rating is not None: c["rating"] = req.rating.upper()
            if req.notes is not None: c["notes"] = req.notes
            if req.is_ot is not None: c["is_ot"] = req.is_ot
            if req.shoot_date is not None: c["shoot_date"] = req.shoot_date
            found = True
            break
            
    if not found:
        raise HTTPException(status_code=404, detail="Clip not found")
        
    export_json(clips, metadata_path)
    return {"status": "success"}"""

new_func = """@app.post("/api/tag")
def update_tag(req: TagRequest):
    metadata_path = os.path.join(req.dest_dir, "metadata.json")
    if not os.path.exists(metadata_path):
        raise HTTPException(status_code=404, detail="metadata.json not found")
        
    with metadata_lock:
        with open(metadata_path, "r") as f:
            data = json.load(f)
            
        clips = data.get("clips", [])
        found = False
        
        for c in clips:
            if c.get("id") == req.clip_id or c["name"] == req.clip_id or os.path.basename(c["name"]) == req.clip_id:
                if req.card is not None: c["card"] = req.card
                if req.scene is not None: c["scene"] = req.scene
                if req.shot is not None: c["shot"] = req.shot
                if req.isolate_shot is not None: c["isolate_shot"] = req.isolate_shot
                if req.take is not None: c["take"] = req.take
                if req.rating is not None: c["rating"] = req.rating.upper()
                if req.notes is not None: c["notes"] = req.notes
                if req.is_ot is not None: c["is_ot"] = req.is_ot
                if req.shoot_date is not None: c["shoot_date"] = req.shoot_date
                found = True
                break
                
        if not found:
            raise HTTPException(status_code=404, detail="Clip not found")
            
        data["clips"] = clips
        with open(metadata_path, "w") as f:
            json.dump(data, f, indent=4)
            
    return {"status": "success"}"""

if old_func in code:
    code = code.replace(old_func, new_func)
else:
    print("WARNING: Could not find old_func in code!")

with open('api/main.py', 'w') as f:
    f.write(code)
