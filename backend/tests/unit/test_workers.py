from app.workers.celery_app import QUEUES, celery_app
from app.workers.tasks import ping


def test_queues_and_schedule() -> None:
    assert {q.name for q in celery_app.conf.task_queues} == set(QUEUES) == {"default", "regwatch", "eval"}
    assert celery_app.conf.task_default_queue == "default"
    schedule = celery_app.conf.beat_schedule
    assert schedule["outbox.sweep"]["schedule"] == 10.0
    assert schedule["events.checkpoint"]["task"] == "events.checkpoint"
    assert celery_app.conf.timezone == "America/Los_Angeles"


def test_ping_task_runs_eagerly() -> None:
    assert ping.apply().get() == "pong"
