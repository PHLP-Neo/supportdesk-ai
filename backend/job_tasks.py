import hmac
import json

import httpx
from sqlalchemy.orm import Session

from backend.config import settings
from backend.database import engine
from backend.job_queue import RESOLUTION_TASK, celery_app
from backend.job_worker import (
    claim_resolution_job,
    complete_resolution_job,
    fail_resolution_job,
)
from backend.models import BackgroundJob


@celery_app.task(name=RESOLUTION_TASK, acks_late=True)
def deliver_ticket_resolved(job_id: int) -> None:
    url = settings.resolution_webhook_url
    secret = settings.resolution_webhook_secret
    if url is None or secret is None or not secret.get_secret_value():
        raise RuntimeError("Resolution webhook is not configured")

    with Session(engine) as db:
        token = claim_resolution_job(db, job_id)
        if token is None:
            return

        with db.begin():
            job = db.get(BackgroundJob, job_id)
            if job is None or job.lease_token != token:
                return
            body = json.dumps(
                {
                    "event_id": job.id,
                    "type": job.kind,
                    "organisation_id": job.organisation_id,
                    "ticket_id": job.ticket_id,
                    "status": job.payload["status"],
                    "timestamp": job.created_at.isoformat(),
                },
                separators=(",", ":"),
            ).encode("utf-8")

        signature = hmac.digest(
            secret.get_secret_value().encode("utf-8"),
            body,
            "sha256",
        ).hex()
        try:
            response = httpx.post(
                str(url),
                content=body,
                headers={
                    "Content-Type": "application/json",
                    "X-SupportDesk-Signature": f"sha256={signature}",
                },
                timeout=5.0,
                follow_redirects=False,
            )
            response.raise_for_status()
        except httpx.TimeoutException:
            fail_resolution_job(db, job_id, token, "webhook_timeout", retryable=True)
            return
        except httpx.TransportError:
            fail_resolution_job(db, job_id, token, "webhook_transport", retryable=True)
            return
        except httpx.HTTPStatusError as error:
            status = error.response.status_code
            fail_resolution_job(
                db,
                job_id,
                token,
                f"webhook_http_{status}",
                retryable=500 <= status < 600,
            )
            return

        complete_resolution_job(db, job_id, token)
