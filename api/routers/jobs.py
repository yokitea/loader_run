"""Background job status."""

from fastapi import APIRouter
from fastapi import HTTPException
from api.runtime_state import job_progress
import logging

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/api/status/{job_id}")
def get_job_status(job_id: str):
    state = job_progress.get(job_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return state
