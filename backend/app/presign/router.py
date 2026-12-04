"""POST /deals/{id}/precheck (the pre-signing guard) and POST /deals/{id}/precheck/accept."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth.deps import CurrentUser, TenantDb, require
from app.auth.permissions import Action
from app.core.errors import ErrorResponse, Forbidden
from app.events.service import visible_deal
from app.presign import service
from app.presign.schemas import AcceptIn, AcceptOut, PrecheckIn, PrecheckOut

router = APIRouter(tags=["presign"])
Reader = Annotated[CurrentUser, Depends(require(Action.READ))]
RESP: dict[int | str, dict[str, Any]] = {c: {"model": ErrorResponse} for c in (401, 403, 404, 422)}


@router.post("/deals/{deal_id}/precheck", response_model=PrecheckOut, responses=RESP)
async def precheck(deal_id: str, body: PrecheckIn, user: Reader, db: TenantDb) -> PrecheckOut:
    """Dry run of the active rules on the draft menu, before TERMS_ACCEPTED. Creates no findings and no deal events;
    a new result is logged as PRECHECK_RUN (and PRECHECK_RESOLVED for cleared warnings) in the audit chain."""
    _, deal = await visible_deal(db, user, deal_id)
    out: dict[str, Any] = {}

    def run(s: Session) -> None:
        result = service.run(s, deal, body.menu)
        out["result"], out["logged"] = result, service.record_run(s, deal, user.id, result)

    await db.run_sync(run)
    r: service.Result = out["result"]
    return PrecheckOut(
        deal_id=deal.deal_number, status=r.status, menu=r.menu, recorded_disclosures=r.recorded_disclosures,
        terms_accepted_at=r.terms_accepted_at.isoformat() if r.terms_accepted_at else None, figures=r.figures,
        warnings=r.warnings, rules_checked=r.rules_checked, logged=out["logged"],
    )  # fmt: skip


@router.post("/deals/{deal_id}/precheck/accept", response_model=AcceptOut, responses=RESP)
async def accept_terms(deal_id: str, body: AcceptIn, user: Reader, db: TenantDb) -> AcceptOut:
    """Accept the terms on this menu. With red (CARS Act) warnings open, an override reason is required and the
    override is logged as PRECHECK_OVERRIDDEN. The DMS records TERMS_ACCEPTED itself; DealTrace records the decision."""
    _, deal = await visible_deal(db, user, deal_id)
    if not user.can(Action.ADD_FINDING_NOTES, deal.dealer_id):
        raise Forbidden("Only a compliance officer or this rooftop's F&I manager can accept terms.")
    out: dict[str, Any] = {}

    def run(s: Session) -> None:
        result = service.run(s, deal, body.menu)
        out["result"], out["hash"] = result, service.accept(s, deal, user.id, result, body.override_reason)

    await db.run_sync(run)
    r: service.Result = out["result"]
    return AcceptOut(deal_id=deal.deal_number, accepted=True, overridden=out["hash"] is not None, status=r.status,
                     red_rule_keys=r.red_keys, audit_hash=out["hash"])  # fmt: skip
