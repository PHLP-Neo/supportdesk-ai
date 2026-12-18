from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select, func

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
    manual_retries: int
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


@router.post("/{job_id}/retry", response_model=JobStatus, status_code=202)
def retry_job(job_id: int, user: CurrentUser, db: Db):
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")

    job = db.scalar(
        select(BackgroundJob)
        .where(
            BackgroundJob.id == job_id,
            BackgroundJob.organisation_id == user.organisation_id,
        )
        .with_for_update()
    )
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.state != "failed":
        raise HTTPException(status_code=409, detail="Only failed jobs can be retried")

    now = db.scalar(select(func.now()))
    job.state = "queued"
    job.attempts = 0
    job.manual_retries += 1
    job.error_code = None
    job.lease_token = None
    job.lease_expires_at = None
    job.available_at = now
    job.dispatch_after = now

    response = JobStatus.model_validate(job)
    db.commit()
    return response
