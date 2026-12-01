"""Celery tasks. Later phases add outbox, RegWatch, validation and ML tasks here."""

from __future__ import annotations

from app.workers.celery_app import celery_app


@celery_app.task(name="workers.ping")
def ping() -> str:
    """Round-trip check for the worker and broker."""
    return "pong"
