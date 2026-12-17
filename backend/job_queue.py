from celery import Celery

from backend.config import settings

celery_app = Celery("supportdesk", broker=settings.celery_broker_url)
celery_app.conf.update(
    task_default_queue="supportdesk.webhooks",
    task_ignore_result=True,
)
