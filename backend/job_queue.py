from celery import Celery

from backend.config import settings

RESOLUTION_TASK = "supportdesk.deliver_ticket_resolved"
DRAFT_TASK = "supportdesk.generate_reply_draft"
CLASSIFIER_TASK = "supportdesk.classify_ticket"
DRAFT_QUEUE = "supportdesk.ai"
DOCUMENT_TASK = "supportdesk.ingest_knowledge_document"
DOCUMENT_QUEUE = "supportdesk.documents"

celery_app = Celery(
    "supportdesk",
    broker=settings.celery_broker_url,
    include=[
        "backend.job_tasks",
        "backend.draft_jobs",
        "backend.classifier_jobs",
        "backend.knowledge_jobs",
    ],
)

celery_app.conf.update(
    task_default_queue="supportdesk.webhooks",
    task_ignore_result=True,
)
