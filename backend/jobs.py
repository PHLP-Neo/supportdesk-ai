from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from backend.auth import CurrentUser, Db
from backend.models import BackgroundJob


router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])


class JobStatus(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ticket_id: int
    kind: str
    state: str
    attempts: int
    error_code: str | None
    created_at: datetime


@router.get("/{job_id}", response_model=JobStatus)
def get_job_status(job_id: int, user: CurrentUser, db: Db):
    if user.role not in {"agent", "admin"}:
        raise HTTPException(status_code=403, detail="Staff access required")

    job = db.scalar(
        select(BackgroundJob).where(
            BackgroundJob.id == job_id,
            BackgroundJob.organisation_id == user.organisation_id,
        )
    )
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")

    return job