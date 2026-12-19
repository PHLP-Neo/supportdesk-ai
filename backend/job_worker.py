from datetime import timedelta
from uuid import uuid4
from random import uniform

from sqlalchemy import func, update, case, select, null
from sqlalchemy.orm import Session

from backend.models import BackgroundJob, Ticket, User

JOB_LEASE = timedelta(minutes=2)
MAX_ATTEMPTS = 3


def claim_job(
    db: Session,
    job_id: int,
    *,
    kind: str = "ticket.resolved",
) -> str | None:
    token = str(uuid4())
    with db.begin():
        return db.scalar(
            update(BackgroundJob)
            .where(
                BackgroundJob.id == job_id,
                BackgroundJob.kind == kind,
                BackgroundJob.state == "queued",
                BackgroundJob.attempts < MAX_ATTEMPTS,
                BackgroundJob.available_at <= func.now(),
            )
            .values(
                state="running",
                attempts=BackgroundJob.attempts + 1,
                lease_token=token,
                lease_expires_at=func.now() + JOB_LEASE,
            )
            .returning(BackgroundJob.lease_token)
        )


def recover_expired_leases(db: Session, *, kind: str | None = None) -> int:
    kinds = (
        (kind,)
        if kind is not None
        else (
            "ticket.resolved",
            "ticket.reply_draft",
            "ticket.classify",
            "knowledge.ingest",
        )
    )
    with db.begin():
        result = db.execute(
            update(BackgroundJob)
            .where(
                BackgroundJob.kind.in_(kinds),
                BackgroundJob.state == "running",
                BackgroundJob.lease_expires_at <= func.now(),
            )
            .values(
                state=case(
                    (BackgroundJob.attempts >= MAX_ATTEMPTS, "failed"),
                    else_="queued",
                ),
                error_code="lease_expired",
                dispatch_after=func.now(),
                lease_token=None,
                lease_expires_at=None,
            )
        )
        return result.rowcount


def complete_job(
    db: Session,
    job_id: int,
    token: str,
    *,
    kind: str = "ticket.resolved",
    result: dict | None = None,
) -> bool:
    with db.begin():
        completed_id = db.scalar(
            update(BackgroundJob)
            .where(
                BackgroundJob.id == job_id,
                BackgroundJob.kind == kind,
                BackgroundJob.state == "running",
                BackgroundJob.lease_token == token,
                BackgroundJob.lease_expires_at > func.now(),
            )
            .values(
                state="succeeded",
                result=result if result is not None else null(),
                error_code=None,
                lease_token=None,
                lease_expires_at=None,
            )
            .returning(BackgroundJob.id)
        )
        return completed_id is not None


def fail_job(
    db: Session,
    job_id: int,
    token: str,
    error_code: str,
    *,
    retryable: bool,
    kind: str = "ticket.resolved",
) -> bool:
    with db.begin():
        job = db.scalar(
            select(BackgroundJob)
            .where(
                BackgroundJob.id == job_id,
                BackgroundJob.kind == kind,
                BackgroundJob.state == "running",
                BackgroundJob.lease_token == token,
                BackgroundJob.lease_expires_at > func.now(),
            )
            .with_for_update()
        )
        if job is None:
            return False

        job.error_code = error_code
        job.lease_token = None
        job.lease_expires_at = None

        if retryable and job.attempts < MAX_ATTEMPTS:
            delay = 10 * 2 ** (job.attempts - 1) + uniform(0, 2)
            now = db.scalar(select(func.now()))
            job.state = "queued"
            job.available_at = now + timedelta(seconds=delay)
            job.dispatch_after = job.available_at
        else:
            job.state = "failed"

        return True


def load_staff_ticket_job(db: Session, job_id: int, token: str):
    return db.execute(
        select(
            Ticket.title,
            Ticket.description,
            BackgroundJob.organisation_id,
            BackgroundJob.payload,
        )
        .select_from(BackgroundJob)
        .join(Ticket, Ticket.id == BackgroundJob.ticket_id)
        .join(User, User.id == BackgroundJob.requested_by_id)
        .where(
            BackgroundJob.id == job_id,
            BackgroundJob.state == "running",
            BackgroundJob.lease_token == token,
            BackgroundJob.lease_expires_at > func.now(),
            Ticket.organisation_id == BackgroundJob.organisation_id,
            Ticket.version == BackgroundJob.ticket_version,
            User.organisation_id == BackgroundJob.organisation_id,
            User.role.in_(("agent", "admin")),
        )
    ).one_or_none()
