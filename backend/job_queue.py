from celery import Celery

from backend.config import settings

RESOLUTION_TASK = "supportdesk.deliver_ticket_resolved"

celery_app = Celery(
    "supportdesk",
    broker=settings.celery_broker_url,
    include=["backend.job_tasks"],
)

celery_app.conf.update(
    task_default_queue="supportdesk.webhooks",
    task_ignore_result=True,
)
