from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.config import settings
from backend.database import engine
from backend.job_queue import DOCUMENT_TASK, celery_app
from backend.job_worker import claim_job, fail_job
from backend.knowledge_ingest import store_document
from backend.models import BackgroundJob, Organisation, User

DOCUMENT_KIND = "knowledge.ingest"


class ImportRejected(ValueError):
    pass


@celery_app.task(name=DOCUMENT_TASK, acks_late=True)
def ingest_knowledge_document_job(job_id: int) -> None:
    if not settings.document_jobs_enabled:
        return

    with Session(engine) as db:
        token = claim_job(db, job_id, kind=DOCUMENT_KIND)
        if token is None:
            return

        try:
            with db.begin():
                job = db.scalar(
                    select(BackgroundJob)
                    .where(
                        BackgroundJob.id == job_id,
                        BackgroundJob.state == "running",
                        BackgroundJob.lease_token == token,
                        BackgroundJob.lease_expires_at > func.now(),
                    )
                    .with_for_update()
                )
                if job is None:
                    return

                requester = db.get(User, job.requested_by_id)
                organisation = db.get(
                    Organisation, job.organisation_id, with_for_update=True
                )
                if (
                    requester is None
                    or requester.role != "admin"
                    or requester.organisation_id != job.organisation_id
                    or organisation is None
                    or organisation.demo_expires_at is not None
                ):
                    raise ImportRejected("document_request_unavailable")

                payload = dict(job.payload)
                content = payload.pop("content")
                try:
                    created = store_document(
                        db,
                        organisation_id=job.organisation_id,
                        content=content.encode("utf-8"),
                        **payload,
                    )
                except ValueError as error:
                    raise ImportRejected("invalid_document") from error

                job.state = "succeeded"
                job.error_code = None
                job.lease_token = None
                job.lease_expires_at = None
                job.payload = payload
                job.result = {"new_revision": created}
        except ImportRejected as error:
            fail_job(db, job_id, token, str(error), retryable=False, kind=DOCUMENT_KIND)
