import re

with open('api/main.py', 'r') as f:
    code = f.read()

# Update IngestRequest
old_req = """class IngestRequest(BaseModel):
    src_dir: str
    dest_dirs: List[str]
    project_title: Optional[str] = None
    project_type: Optional[str] = "movie"
    episode: Optional[str] = None
    project_code: Optional[str] = None
    director: Optional[str] = None
    dop: Optional[str] = None
    loader: Optional[str] = None
    shoot_date: Optional[str] = None
    location: Optional[str] = None
    ingest_type: Optional[str] = "camera"
    card_name: Optional[str] = None"""

new_req = """class IngestRequest(BaseModel):
    src_dirs: Optional[List[str]] = None
    src_dir: Optional[str] = None
    dest_dirs: List[str]
    project_title: Optional[str] = None
    project_type: Optional[str] = "movie"
    episode: Optional[str] = None
    project_code: Optional[str] = None
    director: Optional[str] = None
    dop: Optional[str] = None
    loader: Optional[str] = None
    shoot_date: Optional[str] = None
    location: Optional[str] = None
    ingest_type: Optional[str] = "camera"
    card_names: Optional[List[str]] = None
    card_name: Optional[str] = None"""

code = code.replace(old_req, new_req)

old_start_ingest = """@app.post("/api/ingest")
async def start_ingest(req: IngestRequest, background_tasks: BackgroundTasks):
    import uuid
    if not req.project_title:
        raise HTTPException(status_code=400, detail="Project Title is required")
        
    safe_project_title = req.project_title.replace(" ", "_")
    if not req.dest_dirs or len(req.dest_dirs) == 0:
        raise HTTPException(status_code=400, detail="At least one Destination Directory is required")

    project_dirs = []
    
    for dest_dir in req.dest_dirs:
        project_dir = dest_dir
        
        if req.project_type == "series" and req.episode:
            ep_code = req.project_code or "PROJ"
            episode_folder_name = f"{ep_code}_Eps{req.episode.replace(' ', '_')}"
            
            if os.path.basename(dest_dir) == episode_folder_name and os.path.basename(os.path.dirname(dest_dir)) == safe_project_title:
                pass
            else:
                project_dir = os.path.join(dest_dir, safe_project_title, episode_folder_name)
        else:
            if os.path.basename(dest_dir) == safe_project_title:
                pass
            else:
                project_dir = os.path.join(dest_dir, safe_project_title)
                
        os.makedirs(os.path.join(project_dir, "ingested_raw"), exist_ok=True)
        os.makedirs(os.path.join(project_dir, "ingested_audio"), exist_ok=True)
        os.makedirs(os.path.join(project_dir, "proxies"), exist_ok=True)
        os.makedirs(os.path.join(project_dir, "stills"), exist_ok=True)
        os.makedirs(os.path.join(project_dir, "export_xml"), exist_ok=True)
        os.makedirs(os.path.join(project_dir, "reports"), exist_ok=True)
        os.makedirs(os.path.join(project_dir, "davinci_project"), exist_ok=True)
        
        project_dirs.append(project_dir)
    
    job_id = str(uuid.uuid4())
    
    # Check for DIT Vault vaccine status
    vaccine_status = "Unsecured"
    for d in project_dirs:
        curr = d
        while curr and curr != '/':
            # Also check for .vaccine as DIT Vault sometimes uses .vaccine parity files, but primarily .ditvault_metadata
            if os.path.exists(os.path.join(curr, '.ditvault_metadata')) or os.path.exists(os.path.join(curr, '.vaccine')):
                vaccine_status = "Secured"
                break
            curr = os.path.dirname(curr)
        if vaccine_status == "Secured":
            break

    pm = {
        "project_title": req.project_title or "",
        "project_type": req.project_type or "movie",
        "episode": req.episode or "",
        "project_code": req.project_code or "",
        "director": req.director or "",
        "dop": req.dop or "",
        "loader": req.loader or "",
        "shoot_date": req.shoot_date or "",
        "location": req.location or "",
        "project_dirs": project_dirs,
        "card_name": req.card_name,
        "vaccine_status": vaccine_status
    }
    background_tasks.add_task(run_ingest, job_id, req.src_dir, project_dirs, req.ingest_type, req.card_name, pm)
    # Return the first project_dir as the main reference for the UI
    return {"job_id": job_id, "project_dir": project_dirs[0], "project_dirs": project_dirs}"""

new_start_ingest = """@app.post("/api/ingest")
async def start_ingest(req: IngestRequest, background_tasks: BackgroundTasks):
    import uuid
    if not req.project_title:
        raise HTTPException(status_code=400, detail="Project Title is required")
        
    safe_project_title = req.project_title.replace(" ", "_")
    if not req.dest_dirs or len(req.dest_dirs) == 0:
        raise HTTPException(status_code=400, detail="At least one Destination Directory is required")

    srcs = req.src_dirs if req.src_dirs else ([req.src_dir] if req.src_dir else [])
    cards = req.card_names if req.card_names else ([req.card_name] if req.card_name else [])
    if not srcs:
        raise HTTPException(status_code=400, detail="At least one Source Directory is required")

    project_dirs = []
    for dest_dir in req.dest_dirs:
        project_dir = dest_dir
        if req.project_type == "series" and req.episode:
            ep_code = req.project_code or "PROJ"
            episode_folder_name = f"{ep_code}_Eps{req.episode.replace(' ', '_')}"
            if os.path.basename(dest_dir) == episode_folder_name and os.path.basename(os.path.dirname(dest_dir)) == safe_project_title:
                pass
            else:
                project_dir = os.path.join(dest_dir, safe_project_title, episode_folder_name)
        else:
            if os.path.basename(dest_dir) == safe_project_title:
                pass
            else:
                project_dir = os.path.join(dest_dir, safe_project_title)
                
        for folder in ["ingested_raw", "ingested_audio", "proxies", "stills", "export_xml", "reports", "davinci_project"]:
            os.makedirs(os.path.join(project_dir, folder), exist_ok=True)
        project_dirs.append(project_dir)
    
    job_id = str(uuid.uuid4())
    vaccine_status = "Unsecured"
    for d in project_dirs:
        curr = d
        while curr and curr != '/':
            if os.path.exists(os.path.join(curr, '.ditvault_metadata')) or os.path.exists(os.path.join(curr, '.vaccine')):
                vaccine_status = "Secured"
                break
            curr = os.path.dirname(curr)
        if vaccine_status == "Secured":
            break

    pm = {
        "project_title": req.project_title or "",
        "project_type": req.project_type or "movie",
        "episode": req.episode or "",
        "project_code": req.project_code or "",
        "director": req.director or "",
        "dop": req.dop or "",
        "loader": req.loader or "",
        "shoot_date": req.shoot_date or "",
        "location": req.location or "",
        "project_dirs": project_dirs,
        "vaccine_status": vaccine_status
    }
    background_tasks.add_task(run_ingest, job_id, srcs, project_dirs, req.ingest_type, cards, pm)
    return {"job_id": job_id, "project_dir": project_dirs[0], "project_dirs": project_dirs}"""

code = code.replace(old_start_ingest, new_start_ingest)

with open('api/main.py', 'w') as f:
    f.write(code)
