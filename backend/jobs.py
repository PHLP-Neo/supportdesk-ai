from datetime import datetime

from fastapi import APIRouter, HTTPException, Query
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select, func
from dataclasses import replace
from typing import Literal

from backend.config import settings
from backend.knowledge_search import published_chunks
from backend.reply_draft import ReplyDraft
from backend.auth import CurrentUser, Db
from backend.models import BackgroundJob, Ticket

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])


class JobStatus(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ticket_id: int | None
    kind: str
    state: str
    attempts: int
    manual_retries: int
    error_code: str | None
    created_at: datetime


class CategorySuggestionResponse(BaseModel):
    category: Literal["bug", "documentation", "feature", "question"]
    model_version: str


class QueuedCategorySuggestionResponse(CategorySuggestionResponse):
    job_id: int


@router.get("", response_model=list[JobStatus])
def list_jobs(
    user: CurrentUser,
    db: Db,
    state: Literal["queued", "running", "succeeded", "failed"] | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")

    statement = select(BackgroundJob).where(
        BackgroundJob.organisation_id == user.organisation_id
    )
    if state is not None:
        statement = statement.where(BackgroundJob.state == state)

    statement = (
        statement.order_by(BackgroundJob.created_at.desc(), BackgroundJob.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return db.scalars(statement).all()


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


@router.get("/{job_id}/reply-draft", response_model=ReplyDraft)
def get_reply_draft_result(job_id: int, user: CurrentUser, db: Db):
    if not settings.draft_jobs_enabled:
        raise HTTPException(status_code=404, detail="Draft jobs unavailable")
    if user.role not in {"agent", "admin"}:
        raise HTTPException(status_code=403, detail="Staff access required")

    job = db.scalar(
        select(BackgroundJob).where(
            BackgroundJob.id == job_id,
            BackgroundJob.organisation_id == user.organisation_id,
            BackgroundJob.kind == "ticket.reply_draft",
        )
    )
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.state != "succeeded" or job.result is None:
        raise HTTPException(status_code=409, detail="Draft is not ready")

    result = job.result
    if result["status"] == "insufficient_evidence":
        return ReplyDraft("insufficient_evidence", None, ())

    sources = {
        hit.chunk_id: hit
        for hit in published_chunks(
            db,
            job.organisation_id,
            job.payload["product_version"],
        )
    }
    context_ids = result.get("context_ids", [])
    source_ids = result["source_ids"]
    if not context_ids or not set(context_ids + source_ids).issubset(sources):
        raise HTTPException(
            status_code=409,
            detail="Draft evidence changed. Generate a new draft.",
        )

    citations = tuple(
        replace(sources[chunk_id], passage=sources[chunk_id].passage[:1600])
        for chunk_id in source_ids
    )
    return ReplyDraft("draft", result["text"], citations)


@router.get("/drafts/status")
def draft_jobs_status(user: CurrentUser) -> dict[str, bool]:
    if user.role not in {"agent", "admin"}:
        raise HTTPException(status_code=403, detail="Staff access required")
    return {"enabled": settings.draft_jobs_enabled}


@router.get("/classifier/status")
def classifier_jobs_status(user: CurrentUser) -> dict[str, bool]:
    if user.role not in {"agent", "admin"}:
        raise HTTPException(status_code=403, detail="Staff access required")
    return {"enabled": settings.classifier_jobs_enabled}


@router.get(
    "/{job_id}/category-suggestion",
    response_model=QueuedCategorySuggestionResponse,
)
def get_category_suggestion_result(job_id: int, user: CurrentUser, db: Db):
    if not settings.classifier_jobs_enabled:
        raise HTTPException(status_code=404, detail="Classifier jobs unavailable")
    if user.role not in {"agent", "admin"}:
        raise HTTPException(status_code=403, detail="Staff access required")

    row = db.execute(
        select(BackgroundJob, Ticket.version)
        .join(Ticket, Ticket.id == BackgroundJob.ticket_id)
        .where(
            BackgroundJob.id == job_id,
            BackgroundJob.organisation_id == user.organisation_id,
            BackgroundJob.kind == "ticket.classify",
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Job not found")

    job, current_version = row
    if job.state != "succeeded" or job.result is None:
        raise HTTPException(status_code=409, detail="Category suggestion is not ready")
    if job.ticket_version != current_version:
        raise HTTPException(
            status_code=409,
            detail="Ticket changed. Request a new category suggestion.",
        )
    return QueuedCategorySuggestionResponse(job_id=job.id, **job.result)
