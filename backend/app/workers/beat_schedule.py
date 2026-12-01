"""Celery Beat schedule (spec 11.6). Empty in phase 0; later phases add their jobs here."""

from __future__ import annotations

from typing import Any

BEAT_SCHEDULE: dict[str, dict[str, Any]] = {}
