"""Celery application with queues default, regwatch and eval (spec sections 4 and 11.6)."""

from __future__ import annotations

from typing import Any

from celery import Celery
from celery.signals import worker_process_init
from kombu import Queue

from app.core.config import get_settings
from app.core.otel import configure_logging, configure_tracing
from app.workers.beat_schedule import BEAT_SCHEDULE

QUEUES = ("default", "regwatch", "eval")

_settings = get_settings()

celery_app = Celery(
    "dealtrace", broker=_settings.redis_url, backend=_settings.redis_url, include=["app.workers.tasks"]
)
celery_app.conf.update(
    task_queues=[Queue(name) for name in QUEUES],
    task_default_queue="default",
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="America/Los_Angeles",
    enable_utc=True,
    beat_schedule=BEAT_SCHEDULE,
    broker_connection_retry_on_startup=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
)


@worker_process_init.connect
def _init_worker_telemetry(**_: Any) -> None:
    configure_logging()
    if configure_tracing("dealtrace-worker", _settings.otel_exporter_otlp_endpoint):
        from opentelemetry.instrumentation.celery import CeleryInstrumentor

        CeleryInstrumentor().instrument()  # type: ignore[no-untyped-call]


app = celery_app
