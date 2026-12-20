import hmac
import json

import httpx
from sqlalchemy.orm import Session

from backend.config import settings
from backend.database import engine
from backend.job_queue import RESOLUTION_TASK, celery_app
from backend.job_worker import (
    claim_job,
    complete_job,
    fail_job,
)
from backend.models import BackgroundJob, Organisation
from backend.integrations import RESOLUTION_DESTINATION

@celery_app.task(name=RESOLUTION_TASK, acks_late=True)
def deliver_ticket_resolved(job_id: int) -> None:
    with Session(engine) as db:
        token = claim_job(db, job_id)
        if token is None:
            return

        body = None
        with db.begin():
            job = db.get(BackgroundJob, job_id)
            if job is None or job.lease_token != token:
                return

            organisation = db.get(Organisation, job.organisation_id)
            if (
                organisation is not None
                and organisation.demo_expires_at is None
                and organisation.resolution_webhook_destination
                == RESOLUTION_DESTINATION
                and job.payload.get("destination") == RESOLUTION_DESTINATION
            ):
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

        if body is None:
            fail_job(db, job_id, token, "webhook_destination_disabled", retryable=False)
            return

        url = settings.resolution_webhook_url
        secret = settings.resolution_webhook_secret
        if url is None or secret is None or not secret.get_secret_value():
            fail_job(
                db, job_id, token, "webhook_destination_unavailable", retryable=False
            )
            return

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
            fail_job(db, job_id, token, "webhook_timeout", retryable=True)
            return
        except httpx.TransportError:
            fail_job(db, job_id, token, "webhook_transport", retryable=True)
            return
        except httpx.HTTPStatusError as error:
            status = error.response.status_code
            fail_job(
                db,
                job_id,
                token,
                f"webhook_http_{status}",
                retryable=500 <= status < 600,
            )
            return

        complete_job(db, job_id, token)
