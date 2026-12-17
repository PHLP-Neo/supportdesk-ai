from datetime import timedelta
from uuid import uuid4

from sqlalchemy import func, update
from sqlalchemy.orm import Session

from backend.models import BackgroundJob

JOB_LEASE = timedelta(minutes=2)


def claim_resolution_job(db: Session, job_id: int) -> str | None:
    token = str(uuid4())
    with db.begin():
        return db.scalar(
            update(BackgroundJob)
            .where(
                BackgroundJob.id == job_id,
                BackgroundJob.kind == "ticket.resolved",
                BackgroundJob.state == "queued",
            )
            .values(
                state="running",
                attempts=BackgroundJob.attempts + 1,
                lease_token=token,
                lease_expires_at=func.now() + JOB_LEASE,
            )
            .returning(BackgroundJob.lease_token)
        )
