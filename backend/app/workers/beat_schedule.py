"""Celery Beat schedule (spec 11.6, Pacific time). Later phases add their jobs here."""

from __future__ import annotations

from typing import Any

from celery.schedules import crontab

BEAT_SCHEDULE: dict[str, dict[str, Any]] = {
    "outbox.sweep": {"task": "outbox.sweep", "schedule": 10.0},
    "events.checkpoint": {"task": "events.checkpoint", "schedule": crontab(minute="*/15")},
}
