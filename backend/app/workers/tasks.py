"""Celery tasks. Later phases add RegWatch, validation and ML tasks here."""

from __future__ import annotations

import structlog
from sqlalchemy import select

import app.regwatch.handlers
import app.review.handlers
import app.review.stream  # noqa: F401  (finding.opened -> the queue stream)
from app.core.db import sync_tenant_session
from app.workers.celery_app import celery_app
from app.workers.outbox import due_ids, process_one

log = structlog.get_logger(__name__)


@celery_app.task(name="workers.ping")
def ping() -> str:
    """Round-trip check for the worker and broker."""
    return "pong"


@celery_app.task(name="outbox.process", ignore_result=True)
def outbox_process(outbox_id: int) -> bool:
    with sync_tenant_session(None) as session:
        return process_one(session, outbox_id)


@celery_app.task(name="outbox.sweep")
def outbox_sweep() -> int:
    """Every 10 seconds: anything the post-commit enqueue missed."""
    handled = 0
    with sync_tenant_session(None) as session:
        ids = due_ids(session)
    for oid in ids:
        with sync_tenant_session(None) as session:
            handled += int(process_one(session, oid))
    return handled


@celery_app.task(name="events.checkpoint")
def events_checkpoint() -> int:
    """Every 15 minutes: one Merkle checkpoint per dealer group with new events."""
    from app.events.checkpoints import write_checkpoint
    from app.tenancy.models import DealerGroup

    with sync_tenant_session(None) as session:
        groups = list(session.execute(select(DealerGroup.id)).scalars())
    written = 0
    for gid in groups:
        with sync_tenant_session(gid) as session:
            written += int(write_checkpoint(session, gid) is not None)
    return written


@celery_app.task(name="synthetic.generate")
def synthetic_generate(job_id: str) -> dict[str, object]:
    """Generate a synthetic batch and post it through ingestion; progress lives in job_runs.stats."""
    from uuid import UUID

    from app.audit.models import JobRun
    from app.core import clock
    from app.core.config import get_settings
    from app.dms_sim.seed import generate_and_post, tenant_for_group

    def update(**changes: object) -> None:
        with sync_tenant_session(None) as s:
            job = s.get(JobRun, UUID(job_id))
            if job is not None:
                job.stats = {**(job.stats or {}), **changes}
                if "status" in changes:
                    job.status = str(changes["status"])
                    job.finished_at = clock.now()

    with sync_tenant_session(None) as s:
        job = s.get(JobRun, UUID(job_id))
        if job is None:
            return {"error": "job not found"}
        stats = dict(job.stats or {})
    params = stats.get("params", {})
    last = {"pct": -1}

    def progress(stage: str, fraction: float) -> None:
        pct = int(fraction * 100)
        if pct != last["pct"]:
            last["pct"] = pct
            update(stage=stage, progress=pct)

    try:
        from app.eval import detector_benchmark
        from app.regwatch.handlers import eval_session

        tenant = tenant_for_group(UUID(stats["dealer_group_id"]))
        mix = {
            k: float(params[k])
            for k in ("products_per_deal", "vsc_rate", "gap_rate", "issue_rate")
            if params.get(k) is not None
        }
        result = generate_and_post(
            get_settings(), tenant, batch_label=f"job-{job_id[:8]}", seed=int(params["seed"]),
            deals=int(params["deal_count"]), with_hero=False, progress=progress, mix=mix or None,
        )  # fmt: skip
        deal_ids = {UUID(str(x)) for x in result.pop("deal_ids", [])}
        update(stage="scoring the detectors", progress=99)
        with sync_tenant_session(None, role="owner") as session:
            metrics = detector_benchmark.run(session, eval_session, deal_ids=deal_ids, store=False)
        result.update(detector_benchmark.job_result(metrics, params.get("detectors")))
        update(stage="done", progress=100, result=result, status="succeeded")
        return result
    except Exception as exc:
        update(stage="failed", error=f"{type(exc).__name__}: {exc}"[:500], status="failed")
        raise


@celery_app.task(name="regwatch.poll")
def regwatch_poll(system: str) -> dict[str, object]:
    """One source poll (spec 11.6); replay mode reads data/regwatch_seed/."""
    from app.core.config import get_settings
    from app.regwatch.pollers import poll

    with sync_tenant_session(None) as session:
        r = poll(session, system, get_settings())
    log.info(
        "regwatch_polled", source=system, mode=r.mode, documents=r.documents, new_versions=r.new_versions
    )
    return {
        "source": r.source,
        "mode": r.mode,
        "documents": r.documents,
        "new_versions": r.new_versions,
        "skipped": r.skipped,
    }


@celery_app.task(name="legal_status.advance_dates")
def legal_status_advance_dates() -> int:
    """Daily 00:05 PT: enacted -> operative and published -> effective when their date arrives."""
    from app.regwatch.legal_status import advance_dates

    with sync_tenant_session(None) as session:
        return len(advance_dates(session))


def enqueue_outbox(outbox_id: int | None) -> None:
    """Called after the append transaction commits. A broker outage is not an error: the sweeper retries."""
    if outbox_id is None:
        return
    try:
        outbox_process.apply_async(args=(outbox_id,))
    except Exception as exc:
        log.warning("outbox_enqueue_failed", outbox_id=outbox_id, error=type(exc).__name__)


def enqueue_outbox_many(outbox_ids: list[int | None]) -> None:
    """A whole ingest batch at once. Blocking (the broker client is synchronous): async callers run it in a thread."""
    for outbox_id in outbox_ids:
        enqueue_outbox(outbox_id)


@celery_app.task(name="rules.activate_scheduled")
def rules_activate_scheduled() -> int:
    """Daily 00:10 PT: scheduled rule versions whose effective date has come (spec 8.2)."""
    from app.review.handlers import activate_scheduled

    with sync_tenant_session(None, role="owner") as session:
        return activate_scheduled(session)


@celery_app.task(name="admin.reset")
def admin_reset(job_id: str, actor_id: str) -> dict[str, object]:
    """Demo reset: wipe deals as the owner role, then reseed batch synthetic_v1 with the hero deal."""
    from uuid import UUID

    from app.audit.models import JobRun
    from app.core import clock
    from app.core.config import get_settings
    from app.dms_sim.seed import ensure_tenant, generate_and_post
    from app.ops.reset import wipe_deals

    def update(**changes: object) -> None:
        with sync_tenant_session(None) as s:
            job = s.get(JobRun, UUID(job_id))
            if job is not None:
                for k, v in changes.items():
                    setattr(job, k, v)

    try:
        with sync_tenant_session(None, role="owner") as session:
            removed = wipe_deals(session, UUID(actor_id))
        update(stats={"stage": "reseeding", "removed": removed})
        settings = get_settings()
        result = generate_and_post(settings, ensure_tenant(settings), batch_label="synthetic_v1", seed=42, deals=2000,
                                   with_hero=True)  # fmt: skip
        update(
            status="succeeded",
            finished_at=clock.now(),
            stats={"stage": "done", "removed": removed, "result": result},
        )
        return {"removed": removed}
    except Exception as exc:
        update(status="failed", finished_at=clock.now(), error=f"{type(exc).__name__}: {exc}"[:2000])
        raise


@celery_app.task(name="regwatch.validate")
def regwatch_validate(version_id: str) -> dict[str, object]:
    """The validation chain (spec 11.5) for one rule version."""
    from uuid import UUID

    from app.regwatch.handlers import eval_session
    from app.regwatch.validation import run_chain

    with sync_tenant_session(None, role="owner") as session:
        report = run_chain(session, UUID(version_id), eval_session=eval_session)
    return {"status": report.status, "steps": report.steps}


@celery_app.task(name="regwatch.replay")
def regwatch_replay(job_id: str, scenario: str) -> dict[str, object]:
    """Demo replay scenario (spec 14.4)."""
    from uuid import UUID

    from app.audit.models import JobRun
    from app.core import clock
    from app.regwatch import scenarios
    from app.regwatch.handlers import eval_session

    status, error = "succeeded", None
    result: dict[str, object] = {}
    try:
        with sync_tenant_session(None, role="owner") as session:
            rep = scenarios.run(session, scenario, eval_session=eval_session)  # type: ignore[arg-type]
            result = {"queued_sections": rep.queued_sections, "version_id": str(rep.version_id) if rep.version_id else None,
                      "status": rep.status, "notes": rep.notes}  # fmt: skip
    except Exception as exc:
        status, error = "failed", f"{type(exc).__name__}: {exc}"[:2000]
    with sync_tenant_session(None) as s:
        job = s.get(JobRun, UUID(job_id))
        if job is not None:
            job.status, job.error, job.finished_at = status, error, clock.now()
            job.stats = {**(job.stats or {}), "result": result}
    return result


def _model_store() -> object:
    from app.core.storage import docs_bucket, put_bytes

    bucket = docs_bucket()
    return lambda key, data, mime: put_bytes(bucket, key, data, mime)


@celery_app.task(name="ml.train")
def ml_train(name: str) -> dict[str, object]:
    """Train the named model on every stored deal (spec 12.3)."""
    from app.ml import training
    from app.regwatch.handlers import eval_session

    put = _model_store()
    with sync_tenant_session(None, role="owner") as session:
        if name == "pricing_outlier_iforest":
            return training.train_iforest(session, put)  # type: ignore[arg-type]
        return training.train_xgb(session, put, eval_session)  # type: ignore[arg-type]


@celery_app.task(name="eval.detector_benchmark")
def eval_detector_benchmark() -> dict[str, object]:
    """Every active rule on every stored deal against the synthetic answer key (spec 7.4)."""
    from app.eval import detector_benchmark
    from app.regwatch.handlers import eval_session

    with sync_tenant_session(None, role="owner") as session:
        return detector_benchmark.run(session, eval_session)


@celery_app.task(name="feedback.weekly")
def feedback_weekly() -> int:
    """Weekly threshold suggestions (spec 12.2): arithmetic chooses the value, Mistral writes the rationale."""
    from app.core.config import get_settings
    from app.regwatch import llm
    from app.review import feedback

    settings = get_settings()
    with sync_tenant_session(None, role="owner") as session:
        made = feedback.suggest(session, chat=llm.chat_from_settings(), mode=settings.llm_cache_mode,
                                model=settings.mistral_chat_model)  # fmt: skip
    return len(made)
