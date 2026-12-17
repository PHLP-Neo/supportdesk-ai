from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.job_queue import celery_app
from backend.models import BackgroundJob

DISPATCH_INTERVAL = timedelta(seconds=60)
RESOLUTION_TASK = "supportdesk.deliver_ticket_resolved"


def dispatch_one(db: Session) -> int | None:
    with db.begin():
        job = db.scalar(
            select(BackgroundJob)
            .where(
                BackgroundJob.kind == "ticket.resolved",
                BackgroundJob.state == "queued",
                BackgroundJob.dispatch_after <= func.now(),
            )
            .order_by(BackgroundJob.dispatch_after, BackgroundJob.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if job is None:
            return None

        job_id = job.id
        job.dispatch_after = db.scalar(select(func.now())) + DISPATCH_INTERVAL

    celery_app.send_task(
        RESOLUTION_TASK,
        args=[job_id],
        queue="supportdesk.webhooks",
        retry=False,
    )
    return job_id
