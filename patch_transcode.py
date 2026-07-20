import sys

with open("api/main.py", "r") as f:
    content = f.read()

# Patch TranscodeRequest
old_tr = """class TranscodeRequest(BaseModel):
    dest_dir: str
    lut: Optional[str] = None
    lut2: Optional[str] = None
    engine: str = "ffmpeg"
    project_type: Optional[str] = "movie"
    project_title: Optional[str] = None
    director: Optional[str] = None
    dop: Optional[str] = None
    loader: Optional[str] = None
    shoot_date: Optional[str] = None
    location: Optional[str] = None
    rename_proxy: Optional[bool] = False
    quality: Optional[str] = "proxy"
    thermal_safe: Optional[bool] = True"""

new_tr = """class TranscodeRequest(BaseModel):
    dest_dir: str
    lut: Optional[str] = None
    lut2: Optional[str] = None
    engine: str = "ffmpeg"
    project_type: Optional[str] = "movie"
    project_title: Optional[str] = None
    director: Optional[str] = None
    dop: Optional[str] = None
    loader: Optional[str] = None
    shoot_date: Optional[str] = None
    location: Optional[str] = None
    rename_proxy: Optional[bool] = False
    quality: Optional[str] = "proxy"
    thermal_safe: Optional[bool] = True
    proxy_structure: Optional[str] = "flat"
    stills_structure: Optional[str] = "flat\""""

content = content.replace(old_tr, new_tr)

# Patch start_transcode signature
old_st = """def start_transcode(req: TranscodeRequest, background_tasks: BackgroundTasks):"""
new_st = """def start_transcode(req: TranscodeRequest, background_tasks: BackgroundTasks):""" # unchanged actually, but we need to update the add_task call

old_at = """background_tasks.add_task(run_transcode, job_id, req.dest_dir, req.lut, req.lut2, req.engine, req.rename_proxy, req.quality, req.thermal_safe)"""
new_at = """background_tasks.add_task(run_transcode, job_id, req.dest_dir, req.lut, req.lut2, req.engine, req.rename_proxy, req.quality, req.thermal_safe, req.proxy_structure, req.stills_structure)"""
content = content.replace(old_at, new_at)

# Patch run_transcode signature
old_rt = """def run_transcode(job_id: str, dest_dir: str, lut: str = None, lut2: str = None, engine: str = "ffmpeg", rename_proxy: bool = False, quality: str = "proxy", thermal_safe: bool = True):"""
new_rt = """def run_transcode(job_id: str, dest_dir: str, lut: str = None, lut2: str = None, engine: str = "ffmpeg", rename_proxy: bool = False, quality: str = "proxy", thermal_safe: bool = True, proxy_structure: str = "flat", stills_structure: str = "flat"):"""
content = content.replace(old_rt, new_rt)

with open("api/main.py", "w") as f:
    f.write(content)

print("Patch applied for signatures.")
