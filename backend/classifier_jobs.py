from sqlalchemy.orm import Session

from backend.config import settings
from backend.database import engine
from backend.job_queue import CLASSIFIER_TASK, celery_app
from backend.job_worker import claim_job, complete_job, fail_job, load_staff_ticket_job
from backend.ticket_classifier import ClassifierUnavailable, suggest_category

CLASSIFIER_KIND = "ticket.classify"


@celery_app.task(name=CLASSIFIER_TASK, acks_late=True)
def classify_ticket_job(job_id: int) -> None:
    if not settings.classifier_jobs_enabled:
        return

    with Session(engine) as db:
        token = claim_job(db, job_id, kind=CLASSIFIER_KIND)
        if token is None:
            return

        with db.begin():
            context = load_staff_ticket_job(db, job_id, token)

        if context is None:
            fail_job(
                db,
                job_id,
                token,
                "classification_request_unavailable",
                retryable=False,
                kind=CLASSIFIER_KIND,
            )
            return

        title, description, _, _ = context
        try:
            path = settings.classifier_model_path
            if path is None:
                raise ClassifierUnavailable("Classifier model is not configured")
            category, model_version = suggest_category(path, title, description)
        except ClassifierUnavailable:
            fail_job(
                db,
                job_id,
                token,
                "classifier_unavailable",
                retryable=False,
                kind=CLASSIFIER_KIND,
            )
            return

        complete_job(
            db,
            job_id,
            token,
            kind=CLASSIFIER_KIND,
            result={"category": category, "model_version": model_version},
        )
