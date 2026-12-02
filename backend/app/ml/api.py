"""Phase 9 endpoints (spec 13.1, 13.2): GET /analytics/pricing-dispersion, GET /metrics/accuracy, GET /ml/models,
POST /ml/models/{name}/train, GET /eval/runs, POST /eval/runs/detector-benchmark, GET /threshold-suggestions and
POST /threshold-suggestions/{id}/accept and /reject. Training and benchmarks run as Celery jobs."""

from __future__ import annotations

import statistics
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.auth.deps import CurrentUser, TenantDb, require
from app.auth.permissions import Action
from app.core.errors import ErrorResponse, InvalidTransition, NotFound
from app.events.models import Deal
from app.events.schemas import FRONTEND_PRODUCT_CODE
from app.ml.models import MlModel, ProductPriceScore
from app.review import feedback
from app.rules.models import Rule, ThresholdSuggestion
from app.tenancy.models import Dealer

router = APIRouter()
Reader = Annotated[CurrentUser, Depends(require(Action.READ))]
Admin = Annotated[CurrentUser, Depends(require(Action.ADMINISTER))]
Accepter = Annotated[CurrentUser, Depends(require(Action.ACCEPT_SUGGESTIONS))]
RESP: dict[int | str, dict[str, Any]] = {c: {"model": ErrorResponse} for c in (401, 403, 404, 409, 422)}
BACKEND_TYPE = {v: k for k, v in FRONTEND_PRODUCT_CODE.items()}


class PriceStats(BaseModel):
    count: int
    min: float
    p25: float
    median: float
    p75: float
    max: float
    outliers: int


class DealerStats(PriceStats):
    dealer_id: str
    dealer_name: str


class PricingPoint(BaseModel):
    deal_id: str
    dealer_id: str
    product_code: str
    price: float
    segment: str
    is_outlier: bool
    percentile: float


class PricingDispersion(BaseModel):
    stored_deal_ids: list[str]
    product_code: str
    points: list[PricingPoint]
    overall: PriceStats
    by_dealer: list[DealerStats]
    segments: list[str]
    data_label: str | None


class DetectorMetric(BaseModel):
    detector: str
    rule_key: str | None = None
    precision: float
    recall: float
    f1: float
    support: int


class Accuracy(BaseModel):
    dataset: str
    overall: dict[str, float]
    per_detector: list[DetectorMetric]
    confusion_matrix: dict[str, int]
    evaluated_at: datetime | None


class ModelOut(BaseModel):
    id: str
    name: str
    version: int
    product_type: str | None
    data_label: str
    metrics: dict[str, Any]
    is_active: bool
    trained_at: datetime


class EvalRunOut(BaseModel):
    id: str
    kind: str
    dataset_label: str
    metrics: dict[str, Any]
    created_at: datetime


class JobOut(BaseModel):
    task: str
    status: str


class SuggestionOut(BaseModel):
    id: str
    rule_key: str
    parameter: str
    current_value: str
    suggested_value: str
    stats: dict[str, Any]
    rationale: str | None
    status: str
    resulting_rule_version_id: str | None
    created_at: datetime


class DecideIn(BaseModel):
    comment: str | None = Field(default=None, max_length=1000)


def _stats(prices: list[float], outliers: int) -> PriceStats:
    if not prices:
        return PriceStats(count=0, min=0, p25=0, median=0, p75=0, max=0, outliers=0)
    q = statistics.quantiles(prices, n=4) if len(prices) > 1 else [prices[0]] * 3
    return PriceStats(count=len(prices), min=min(prices), p25=round(q[0], 2), median=round(statistics.median(prices), 2),
                      p75=round(q[2], 2), max=max(prices), outliers=outliers)  # fmt: skip


@router.get(
    "/analytics/pricing-dispersion", response_model=PricingDispersion, tags=["analytics"], responses=RESP
)
async def pricing_dispersion(
    user: Reader, db: TenantDb, product_code: str = "VSC", dealer_id: UUID | None = None, segment: str | None = None,
) -> PricingDispersion:  # fmt: skip
    """Product prices scored by the active Isolation Forest for that product type; outliers at the 95th percentile."""
    ptype = BACKEND_TYPE.get(product_code, product_code)
    q = (select(ProductPriceScore, Deal, MlModel).join(Deal, Deal.id == ProductPriceScore.deal_id)
         .join(MlModel, MlModel.id == ProductPriceScore.model_id)
         .where(ProductPriceScore.product_type == ptype, MlModel.is_active.is_(True)))  # fmt: skip
    scope = user.dealer_scope(Action.READ)
    if scope is not None:
        q = q.where(Deal.dealer_id.in_(scope))
    if dealer_id:
        q = q.where(Deal.dealer_id == dealer_id)
    rows = (await db.execute(q)).tuples().all()
    conditions = dict(
        (await db.execute(text("SELECT deal_id, vehicle->>'condition' FROM deal_current"))).tuples().all()
    )
    dealers = {d.id: d.name for d in (await db.execute(select(Dealer))).scalars()}
    points = [PricingPoint(deal_id=d.deal_number, dealer_id=str(d.dealer_id), product_code=product_code, price=float(s.price),
                           segment=str(conditions.get(d.id) or "unknown"), is_outlier=s.is_outlier, percentile=float(s.percentile))
              for s, d, _ in rows]  # fmt: skip
    if segment:
        points = [p for p in points if p.segment == segment]
    by: dict[str, list[PricingPoint]] = {}
    for p in points:
        by.setdefault(p.dealer_id, []).append(p)
    return PricingDispersion(
        stored_deal_ids=sorted({p.deal_id for p in points}), product_code=product_code, points=points,
        overall=_stats([p.price for p in points], sum(p.is_outlier for p in points)),
        by_dealer=[DealerStats(**_stats([p.price for p in ps], sum(p.is_outlier for p in ps)).model_dump(), dealer_id=k,
                               dealer_name=dealers.get(UUID(k), "")) for k, ps in sorted(by.items())],
        segments=sorted({p.segment for p in points}), data_label=rows[0][2].data_label if rows else None,
    )  # fmt: skip


@router.get("/metrics/accuracy", response_model=Accuracy, tags=["analytics"], responses=RESP)
async def accuracy(user: Reader, db: TenantDb) -> Accuracy:
    """The latest detector benchmark, with its dataset label (e.g. synthetic_v1)."""
    row = (await db.execute(text("SELECT dataset_label, metrics, created_at FROM eval_runs WHERE kind = 'detector_benchmark' "
                                 "ORDER BY created_at DESC LIMIT 1"))).first()  # fmt: skip
    if row is None:
        raise NotFound("No detector benchmark has run yet. Run POST /api/v1/eval/runs/detector-benchmark.")
    m = row.metrics
    return Accuracy(dataset=row.dataset_label, overall=m["overall"], confusion_matrix=m["confusion_matrix"],
                    per_detector=[DetectorMetric(**{k: d[k] for k in ("detector", "rule_key", "precision", "recall", "f1", "support")})
                                  for d in m["per_detector"]], evaluated_at=row.created_at)  # fmt: skip


@router.get("/ml/models", response_model=list[ModelOut], tags=["ml"], responses=RESP)
async def list_models(user: Reader, db: TenantDb) -> list[ModelOut]:
    rows = (
        (
            await db.execute(
                select(MlModel).order_by(MlModel.name, MlModel.product_type, MlModel.version.desc())
            )
        )
        .scalars()
        .all()
    )
    return [ModelOut(id=str(m.id), name=m.name, version=m.version, product_type=m.product_type, data_label=m.data_label,
                     metrics=m.metrics, is_active=m.is_active, trained_at=m.trained_at) for m in rows]  # fmt: skip


@router.post("/ml/models/{name}/train", response_model=JobOut, status_code=202, tags=["ml"], responses=RESP)
async def train(name: Literal["pricing_outlier_iforest", "reviewer_confirm_xgb"], user: Admin) -> JobOut:
    from app.workers.tasks import ml_train

    ml_train.apply_async(args=(name,))
    return JobOut(task=f"ml.train {name}", status="queued")


@router.get("/eval/runs", response_model=list[EvalRunOut], tags=["eval"], responses=RESP)
async def eval_runs(user: Reader, db: TenantDb,
                    kind: Annotated[Literal["detector_benchmark", "rule_draft_vs_gold", "model_training"] | None, Query()] = None) -> list[EvalRunOut]:  # fmt: skip
    sql = "SELECT id, kind, dataset_label, metrics, created_at FROM eval_runs"
    params: dict[str, Any] = {}
    if kind:
        sql += " WHERE kind = :k"
        params["k"] = kind
    rows = (await db.execute(text(sql + " ORDER BY created_at DESC LIMIT 100"), params)).all()
    return [
        EvalRunOut(
            id=str(r.id),
            kind=r.kind,
            dataset_label=r.dataset_label,
            metrics=r.metrics,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.post(
    "/eval/runs/detector-benchmark", response_model=JobOut, status_code=202, tags=["eval"], responses=RESP
)
async def run_benchmark(user: Admin) -> JobOut:
    from app.workers.tasks import eval_detector_benchmark

    eval_detector_benchmark.apply_async()
    return JobOut(task="eval.detector_benchmark", status="queued")


async def _suggestion_out(db: Any, s: ThresholdSuggestion) -> SuggestionOut:
    rule = await db.get(Rule, s.rule_id)
    return SuggestionOut(id=str(s.id), rule_key=rule.rule_key if rule else "", parameter=s.parameter, current_value=s.current_value,
                         suggested_value=s.suggested_value, stats=s.stats, rationale=s.rationale, status=s.status,
                         resulting_rule_version_id=str(s.resulting_rule_version_id) if s.resulting_rule_version_id else None,
                         created_at=s.created_at)  # fmt: skip


@router.get("/threshold-suggestions", response_model=list[SuggestionOut], tags=["rules"], responses=RESP)
async def suggestions(user: Accepter, db: TenantDb) -> list[SuggestionOut]:
    rows = (
        (await db.execute(select(ThresholdSuggestion).order_by(ThresholdSuggestion.created_at.desc())))
        .scalars()
        .all()
    )
    return [await _suggestion_out(db, s) for s in rows]


async def _pending(db: Any, sid: UUID) -> ThresholdSuggestion:
    s: ThresholdSuggestion | None = await db.get(ThresholdSuggestion, sid)
    if s is None:
        raise NotFound("Suggestion not found.")
    if s.status != "pending":
        raise InvalidTransition(f"This suggestion is already {s.status}.")
    return s


@router.post(
    "/threshold-suggestions/{suggestion_id}/accept",
    response_model=SuggestionOut,
    tags=["rules"],
    responses=RESP,
)
async def accept_suggestion(
    suggestion_id: UUID, body: DecideIn, user: Accepter, db: TenantDb
) -> SuggestionOut:
    """Creates a new draft version with the suggested value; it is validated and approved like any other draft."""
    s = await _pending(db, suggestion_id)

    def run(session: Session) -> None:
        feedback.accept(session, s, user.id)

    await db.run_sync(run)
    if s.resulting_rule_version_id:
        from app.workers.tasks import regwatch_validate

        regwatch_validate.apply_async(args=(str(s.resulting_rule_version_id),))
    return await _suggestion_out(db, s)


@router.post(
    "/threshold-suggestions/{suggestion_id}/reject",
    response_model=SuggestionOut,
    tags=["rules"],
    responses=RESP,
)
async def reject_suggestion(
    suggestion_id: UUID, body: DecideIn, user: Accepter, db: TenantDb
) -> SuggestionOut:
    from app.core import clock

    s = await _pending(db, suggestion_id)
    s.status, s.decided_by, s.decided_at = "rejected", user.id, clock.now()
    return await _suggestion_out(db, s)
