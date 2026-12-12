"""Celery app: worker e Beat usam esta mesma imagem (spec 18). Um único scheduler por stack."""

from __future__ import annotations

from celery import Celery
from celery.schedules import crontab

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "invest_ai",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.workers.tasks"],
)
celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    result_expires=3600,
    broker_connection_retry_on_startup=True,
    beat_schedule={
        "system-heartbeat": {
            "task": "system.heartbeat",
            "schedule": 60.0,
        },
        # Fechamento regular 18:00 BRT = 21:00 UTC; 22:30 UTC dá margem ao provedor. Seg-sex.
        "brapi-eod-daily": {
            "task": "ingest.brapi_eod_daily",
            "schedule": crontab(hour=22, minute=30, day_of_week="1-5"),
        },
        # A CVM publica em lotes e pode atrasar: consulta diária, idempotente.
        "cvm-daily": {
            "task": "ingest.cvm_daily",
            "schedule": crontab(hour=9, minute=0),
        },
    },
)
