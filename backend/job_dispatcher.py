from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.job_queue import (
    RESOLUTION_TASK,
    celery_app,
    DRAFT_QUEUE,
    DRAFT_TASK,
    CLASSIFIER_TASK,
    DOCUMENT_QUEUE,
    DOCUMENT_TASK,
)
from backend.models import BackgroundJob
from backend.database import engine
from backend.job_worker import recover_expired_leases
from backend.config import settings

DISPATCH_INTERVAL = timedelta(seconds=60)


def dispatch_one(db: Session) -> int | None:
    routes = {"ticket.resolved": (RESOLUTION_TASK, "supportdesk.webhooks")}
    if settings.draft_jobs_enabled:
        routes["ticket.reply_draft"] = (DRAFT_TASK, DRAFT_QUEUE)

    if settings.classifier_jobs_enabled:
        routes["ticket.classify"] = (CLASSIFIER_TASK, DRAFT_QUEUE)

    if settings.document_jobs_enabled:
        routes["knowledge.ingest"] = (DOCUMENT_TASK, DOCUMENT_QUEUE)

    with db.begin():
        job = db.scalar(
            select(BackgroundJob)
            .where(
                BackgroundJob.kind.in_(tuple(routes)),
                BackgroundJob.state == "queued",
                BackgroundJob.dispatch_after <= func.now(),
                BackgroundJob.available_at <= func.now(),
            )
            .order_by(BackgroundJob.dispatch_after, BackgroundJob.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if job is None:
            return None

        job_id = job.id
        task_name, queue = routes[job.kind]
        job.dispatch_after = db.scalar(select(func.now())) + DISPATCH_INTERVAL

    celery_app.send_task(
        task_name,
        args=[job_id],
        queue=queue,
        retry=False,
    )
    return job_id


def dispatch_batch(db: Session, limit: int = 100) -> tuple[int, int]:
    recovered = recover_expired_leases(db)
    published = 0
    while published < limit and dispatch_one(db) is not None:
        published += 1
    return recovered, published


if __name__ == "__main__":
    with Session(engine) as db:
        recovered, published = dispatch_batch(db)
    print(f"Expired leases recovered: {recovered}; jobs published: {published}")
