import asyncio
from api.main import run_ingest, job_progress

job_id = "test_job"
src_dirs = ["/Volumes/krupuk/ARRI/Sync audio/Test/cam A", "/Volumes/krupuk/ARRI/Sync audio/Test/cam B"]
dest_dirs = ["/tmp/loaderflow_staging/Target"]
card_names = ["CAM_A", "CAM_B"]
pm = {
    "project_title": "Paguyuban Avenger",
    "project_type": "series",
    "episode": "009",
    "project_code": "PGYM"
}

import traceback
try:
    run_ingest(job_id, src_dirs, dest_dirs, "camera", card_names, pm)
except Exception as e:
    traceback.print_exc()
print(job_progress[job_id])
