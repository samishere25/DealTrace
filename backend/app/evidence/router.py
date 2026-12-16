"""Evidence packs: POST /deals/{id}/evidence-packs (export), GET /deals/{id}/evidence-packs, GET /evidence-packs,
GET /evidence-packs/{id}, GET /evidence-packs/{id}/download and POST /evidence-packs/{id}/verify; plus the shareable
deal report PDF, GET /deals/{id}/report."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.auth.deps import CurrentUser, TenantDb, require
from app.auth.models import User
from app.auth.permissions import Action
from app.core import storage
from app.core.errors import ErrorResponse, NotFound
from app.events.models import Deal
from app.events.service import visible_deal
from app.evidence import service
from app.evidence.models import EvidencePack

router = APIRouter(tags=["evidence"])
Reader = Annotated[CurrentUser, Depends(require(Action.READ))]
RESP: dict[int | str, dict[str, Any]] = {c: {"model": ErrorResponse} for c in (401, 403, 404, 422)}


class EvidencePackOut(BaseModel):
    id: str
    deal_id: str
    created_at: datetime
    created_by: str
    zip_sha256: str
    size_bytes: int
    retain_until: datetime
    object_key: str
    object_version_id: str | None
    head_hash: str
    merkle_root: str | None
    findings: int
    events: int


class PackCheck(BaseModel):
    name: str
    ok: bool
    detail: str


class VerifyOut(BaseModel):
    pack_id: str
    deal_id: str
    status: str  # verified | mismatch
    checks: list[PackCheck]
    verified_at: datetime
    zip_sha256: str
    retain_until: datetime


async def _out(db: AsyncSession, packs: list[EvidencePack]) -> list[EvidencePackOut]:
    deal_ids = {p.deal_id for p in packs}
    numbers = (
        dict(
            (await db.execute(select(Deal.id, Deal.deal_number).where(Deal.id.in_(deal_ids)))).tuples().all()
        )
        if deal_ids
        else {}
    )
    user_ids = {p.created_by for p in packs}
    names = (
        dict(
            (await db.execute(select(User.id, User.display_name).where(User.id.in_(user_ids)))).tuples().all()
        )
        if user_ids
        else {}
    )
    return [EvidencePackOut(
        id=str(p.id), deal_id=numbers.get(p.deal_id, ""), created_at=p.created_at, created_by=names.get(p.created_by, ""),
        zip_sha256=p.zip_sha256, size_bytes=p.size_bytes, retain_until=p.retain_until, object_key=p.object_key,
        object_version_id=p.object_version_id, head_hash=p.head_hash, merkle_root=p.merkle_root,
        findings=len(p.manifest.get("findings", [])), events=int(p.manifest.get("chain", {}).get("events", 0)),
    ) for p in packs]  # fmt: skip


async def _visible_pack(db: AsyncSession, user: CurrentUser, pack_id: UUID) -> EvidencePack:
    pack = await db.get(EvidencePack, pack_id)
    deal = await db.get(Deal, pack.deal_id) if pack else None
    scope = user.dealer_scope(Action.READ)
    if pack is None or deal is None or (scope is not None and deal.dealer_id not in scope):
        raise NotFound(f"Evidence pack {pack_id} was not found.")
    return pack


@router.post(
    "/deals/{deal_id}/evidence-packs", response_model=EvidencePackOut, status_code=201, responses=RESP
)
async def export_pack(deal_id: str, user: Reader, db: TenantDb) -> EvidencePackOut:
    """Build the ZIP (evidence.pdf, manifest.json, SHA256SUMS), store it with a 2-year retention date and log
    EVIDENCE_PACK_EXPORTED in the audit chain."""
    _, deal = await visible_deal(db, user, deal_id)
    out: dict[str, EvidencePack] = {}

    def run(s: Session) -> None:
        out["pack"] = service.export(s, deal, user.id)

    await db.run_sync(run)
    return (await _out(db, [out["pack"]]))[0]


@router.get("/deals/{deal_id}/report", responses={**RESP, 200: {"content": {"application/pdf": {}}}})
async def deal_report(deal_id: str, user: Reader, db: TenantDb) -> Response:
    """The deal report PDF for sharing: summary, versions, findings, decisions and the pre-sign record. Not stored or
    retained (an evidence pack is the retained record). Logs DEAL_REPORT_EXPORTED in the audit chain."""
    _, deal = await visible_deal(db, user, deal_id)
    out: dict[str, bytes] = {}

    def run(s: Session) -> None:
        out["pdf"] = service.report(s, deal, user.id)

    await db.run_sync(run)
    name = f"deal-report-{deal.deal_number}.pdf"
    return Response(
        out["pdf"],
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.get("/deals/{deal_id}/evidence-packs", response_model=list[EvidencePackOut], responses=RESP)
async def deal_packs(deal_id: str, user: Reader, db: TenantDb) -> list[EvidencePackOut]:
    _, deal = await visible_deal(db, user, deal_id)
    rows = (await db.execute(select(EvidencePack).where(EvidencePack.deal_id == deal.id)
                             .order_by(EvidencePack.created_at.desc()))).scalars().all()  # fmt: skip
    return await _out(db, list(rows))


@router.get("/evidence-packs", response_model=list[EvidencePackOut], responses=RESP)
async def list_packs(
    user: Reader, db: TenantDb, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[EvidencePackOut]:
    """Recent packs the caller may see, newest first (the Verify pack page)."""
    q = (
        select(EvidencePack)
        .join(Deal, Deal.id == EvidencePack.deal_id)
        .order_by(EvidencePack.created_at.desc())
        .limit(limit)
    )
    scope = user.dealer_scope(Action.READ)
    if scope is not None:
        q = q.where(Deal.dealer_id.in_(scope))
    return await _out(db, list((await db.execute(q)).scalars().all()))


@router.get("/evidence-packs/{pack_id}", response_model=EvidencePackOut, responses=RESP)
async def get_pack(pack_id: UUID, user: Reader, db: TenantDb) -> EvidencePackOut:
    return (await _out(db, [await _visible_pack(db, user, pack_id)]))[0]


@router.get(
    "/evidence-packs/{pack_id}/download", responses={**RESP, 200: {"content": {"application/zip": {}}}}
)
async def download_pack(pack_id: UUID, user: Reader, db: TenantDb) -> Response:
    """The ZIP as exported (the retained version)."""
    pack = await _visible_pack(db, user, pack_id)
    deal = await db.get(Deal, pack.deal_id)
    data = storage.get_version(pack.bucket, pack.object_key, pack.object_version_id)
    name = f"evidence-pack-{deal.deal_number if deal else 'deal'}-{str(pack.id)[:8]}.zip"
    return Response(
        data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}"'}
    )


@router.post("/evidence-packs/{pack_id}/verify", response_model=VerifyOut, responses=RESP)
async def verify_pack(pack_id: UUID, user: Reader, db: TenantDb) -> VerifyOut:
    """Reads the pack back from storage and checks it: object hash, retention, files, the deal chain and the proof."""
    pack = await _visible_pack(db, user, pack_id)
    deal = await db.get(Deal, pack.deal_id)
    out: dict[str, service.Verification] = {}

    def run(s: Session) -> None:
        out["v"] = service.verify(s, pack)

    await db.run_sync(run)
    v = out["v"]
    return VerifyOut(pack_id=str(pack.id), deal_id=deal.deal_number if deal else "", status=v.status,
                     checks=[PackCheck(name=c.name, ok=c.ok, detail=c.detail) for c in v.checks], verified_at=v.verified_at,
                     zip_sha256=pack.zip_sha256, retain_until=pack.retain_until)  # fmt: skip
