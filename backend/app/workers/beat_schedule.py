"""Celery Beat schedule (spec 11.6, Pacific time; the Celery app's timezone is America/Los_Angeles)."""

from __future__ import annotations

from typing import Any

from celery.schedules import crontab

REGWATCH = {"queue": "regwatch"}

BEAT_SCHEDULE: dict[str, dict[str, Any]] = {
    "outbox.sweep": {"task": "outbox.sweep", "schedule": 10.0},
    "events.checkpoint": {"task": "events.checkpoint", "schedule": crontab(minute="*/15")},
    "regwatch.poll.federal_register": {"task": "regwatch.poll", "schedule": crontab(minute="0", hour="*/6"),
                                       "args": ("federal_register",), "options": REGWATCH},
    "regwatch.poll.open_states": {"task": "regwatch.poll", "schedule": crontab(minute="0", hour="*/6"),
                                  "args": ("open_states",), "options": REGWATCH},
    "regwatch.poll.ca_leginfo": {"task": "regwatch.poll", "schedule": crontab(minute="15", hour="2"),
                                 "args": ("ca_leginfo",), "options": REGWATCH},
    "regwatch.poll.ftc": {"task": "regwatch.poll", "schedule": crontab(minute="45", hour="2"),
                          "args": ("ftc",), "options": REGWATCH},
    "legal_status.advance_dates": {"task": "legal_status.advance_dates", "schedule": crontab(minute="5", hour="0")},
    "rules.activate_scheduled": {"task": "rules.activate_scheduled", "schedule": crontab(minute="10", hour="0")},
    "feedback.weekly": {"task": "feedback.weekly", "schedule": crontab(minute="0", hour="3", day_of_week="mon")},
}  # fmt: skip
