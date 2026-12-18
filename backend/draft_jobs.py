from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.config import settings
from backend.database import engine
from backend.job_queue import DRAFT_TASK, celery_app
from backend.job_worker import claim_job, complete_job, fail_job
from backend.knowledge_search import search_knowledge
from backend.models import BackgroundJob, Ticket, User
from backend.reply_draft import (
    DraftProviderUnavailable,
    InvalidDraftResponse,
    draft_reply,
    generate_draft_text,
)

DRAFT_KIND = "ticket.reply_draft"


@celery_app.task(name=DRAFT_TASK, acks_late=True)
def generate_reply_draft_job(job_id: int) -> None:
    if not settings.draft_jobs_enabled:
        return

    with Session(engine) as db:
        token = claim_job(db, job_id, kind=DRAFT_KIND)
        if token is None:
            return

        with db.begin():
            context = db.execute(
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
                    BackgroundJob.lease_token == token,
                    BackgroundJob.lease_expires_at > func.now(),
                    Ticket.organisation_id == BackgroundJob.organisation_id,
                    Ticket.version == BackgroundJob.ticket_version,
                    User.organisation_id == BackgroundJob.organisation_id,
                    User.role.in_(("agent", "admin")),
                )
            ).one_or_none()

            if context is not None:
                title, description, organisation_id, payload = context
                hits = search_knowledge(
                    db,
                    organisation_id=organisation_id,
                    product_version=payload["product_version"],
                    query=payload["query"],
                    limit=min(payload["limit"], 5),
                    include_neighbours=True,
                )

        if context is None:
            fail_job(
                db,
                job_id,
                token,
                "draft_request_unavailable",
                retryable=False,
                kind=DRAFT_KIND,
            )
            return

        try:
            draft = draft_reply(
                title=title,
                description=description,
                hits=hits,
                generate=generate_draft_text,
            )
        except DraftProviderUnavailable:
            fail_job(
                db,
                job_id,
                token,
                "draft_provider_unavailable",
                retryable=True,
                kind=DRAFT_KIND,
            )
            return
        except InvalidDraftResponse:
            fail_job(
                db,
                job_id,
                token,
                "invalid_draft_response",
                retryable=False,
                kind=DRAFT_KIND,
            )
            return

        complete_job(
            db,
            job_id,
            token,
            kind=DRAFT_KIND,
            result={
                "status": draft.status,
                "text": draft.text,
                "source_ids": [hit.chunk_id for hit in draft.citations],
                "context_ids": [hit.chunk_id for hit in hits[:5]],
            },
        )
