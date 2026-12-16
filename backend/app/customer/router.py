"""Customer QR links: POST/GET /deals/{id}/customer-links, POST /customer-links/{id}/revoke, and the public
GET /public/customer-links/{token} (no sign-in) behind the /t/{token} page."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.deps import CurrentUser, TenantDb, require
from app.auth.models import User
from app.auth.permissions import Action
from app.core import clock
from app.core.db import tenant_session
from app.core.errors import ErrorResponse, Forbidden, NotFound
from app.customer import service
from app.customer.models import CustomerLink
from app.customer.texts import Lang
from app.events.models import Deal
from app.events.service import visible_deal

router = APIRouter(tags=["customer"])
Reader = Annotated[CurrentUser, Depends(require(Action.READ))]
RESP: dict[int | str, dict[str, Any]] = {c: {"model": ErrorResponse} for c in (401, 403, 404, 422)}
GONE = "This link has expired or was turned off. Ask the dealer for a new one."


class CustomerLinkOut(BaseModel):
    id: str
    deal_id: str
    status: str  # active | expired | revoked
    created_at: datetime
    created_by: str
    expires_at: datetime
    revoked_at: datetime | None


class NewCustomerLink(CustomerLinkOut):
    url: str
    qr_svg: str = Field(description="QR code of url (the page opens in the phone's language)")
    qr_svgs: dict[str, str] = Field(
        description="QR code per page language (en, es, zh, vi, ko, tl, hi, pa); en is the bare url"
    )


class NewCustomerLinkIn(BaseModel):
    # Where a phone reaches the web app, e.g. http://192.168.1.17:5173. The web app sends its own network address so
    # the QR code keeps working when the laptop's Wi-Fi address changes; without it, PUBLIC_BASE_URL is used.
    base_url: str | None = Field(
        default=None, max_length=200, pattern=r"^https?://[A-Za-z0-9.\-]+(:[0-9]{1,5})?/?$"
    )


class PublicAddOn(BaseModel):
    name: str
    price: float | None
    note: str


class PublicVehicle(BaseModel):
    year: int | None
    make: str | None
    model: str | None
    trim: str | None
    condition: str | None


class PublicNotice(BaseModel):
    applies: bool
    text: str


class PublicDealer(BaseModel):
    name: str
    city: str | None
    state_code: str | None
    license_no: str | None


class CustomerSummary(BaseModel):
    deal_reference: str
    prepared_for: str | None
    vehicle: PublicVehicle
    add_ons: list[PublicAddOn]
    cash_price: float | None
    down_payment: float | None
    amount_financed: float | None
    apr: float | None
    term_months: int | None
    monthly_payment: float | None
    total_of_payments: float | None
    three_day_notice: PublicNotice
    dealer: PublicDealer
    expires_at: str
    as_of: str | None
    lang: Lang = "en"


def _can_share(user: CurrentUser, deal: Deal) -> None:
    if not user.can(Action.ADD_FINDING_NOTES, deal.dealer_id):
        raise Forbidden(
            "Only a compliance officer or this rooftop's F&I manager can share a deal with the customer."
        )


async def _outs(db: Any, deal_number: str, links: list[CustomerLink]) -> list[CustomerLinkOut]:
    ids = {lk.created_by for lk in links}
    names = (
        dict((await db.execute(select(User.id, User.display_name).where(User.id.in_(ids)))).tuples().all())
        if ids
        else {}
    )
    now = clock.now()
    return [CustomerLinkOut(id=str(lk.id), deal_id=deal_number, status=lk.status(now), created_at=lk.created_at,
                            created_by=names.get(lk.created_by, ""), expires_at=lk.expires_at, revoked_at=lk.revoked_at)
            for lk in links]  # fmt: skip


@router.post(
    "/deals/{deal_id}/customer-links", response_model=NewCustomerLink, status_code=201, responses=RESP
)
async def create_link(
    deal_id: str, user: Reader, db: TenantDb, body: NewCustomerLinkIn | None = None
) -> NewCustomerLink:
    """A new random link (30 days). The token appears only in this answer, inside the URL and the QR code."""
    _, deal = await visible_deal(db, user, deal_id)
    _can_share(user, deal)
    out: dict[str, Any] = {}

    def run(s: Session) -> None:
        out["link"], out["token"] = service.create(s, deal, user.id)

    await db.run_sync(run)
    base = (await _outs(db, deal.deal_number, [out["link"]]))[0]
    url = service.link_url(out["token"], body.base_url if body else None)
    qrs = service.qr_svgs(url)
    return NewCustomerLink(**base.model_dump(), url=url, qr_svg=qrs["en"], qr_svgs=qrs)


@router.get("/deals/{deal_id}/customer-links", response_model=list[CustomerLinkOut], responses=RESP)
async def list_links(deal_id: str, user: Reader, db: TenantDb) -> list[CustomerLinkOut]:
    _, deal = await visible_deal(db, user, deal_id)
    rows = (await db.execute(select(CustomerLink).where(CustomerLink.deal_id == deal.id)
                             .order_by(CustomerLink.created_at.desc()))).scalars().all()  # fmt: skip
    return await _outs(db, deal.deal_number, list(rows))


@router.post("/customer-links/{link_id}/revoke", response_model=CustomerLinkOut, responses=RESP)
async def revoke_link(link_id: UUID, user: Reader, db: TenantDb) -> CustomerLinkOut:
    link = await db.get(CustomerLink, link_id)
    deal = await db.get(Deal, link.deal_id) if link else None
    scope = user.dealer_scope(Action.READ)
    if link is None or deal is None or (scope is not None and deal.dealer_id not in scope):
        raise NotFound(f"Customer link {link_id} was not found.")
    _can_share(user, deal)

    def run(s: Session) -> None:
        service.revoke(s, s.get(CustomerLink, link_id) or link, user.id)

    await db.run_sync(run)
    await db.refresh(link)
    return (await _outs(db, deal.deal_number, [link]))[0]


@router.get(
    "/public/customer-links/{token}",
    response_model=CustomerSummary,
    responses={404: {"model": ErrorResponse}},
)
async def public_summary(
    token: Annotated[str, Path(min_length=16, max_length=64)],
    lang: Annotated[Lang, Query(description="Page language: en, es, zh, vi, ko, tl, hi or pa")] = "en",
) -> CustomerSummary:
    """No sign-in. An unknown, expired or revoked token answers 404 with the same message, so tokens cannot be probed."""
    async with tenant_session(None, "owner") as owner:
        link = (
            await owner.execute(
                select(CustomerLink).where(CustomerLink.token_sha256 == service.token_sha(token))
            )
        ).scalar_one_or_none()
    if link is None or link.status(clock.now()) != "active":
        raise NotFound(GONE)
    out: dict[str, Any] = {}
    async with tenant_session(link.dealer_group_id) as db:

        def run(s: Session) -> None:
            out["summary"] = service.summary(s, link, lang)

        await db.run_sync(run)
    return CustomerSummary.model_validate(out["summary"])
