"""Customer QR links: a random token (30 days, revocable) that opens a public, read-only page about the deal in plain
English. The page shows only what the buyer already signs for: the vehicle, each add-on as optional, the cash price,
APR, term, monthly payment, total of payments, the 3-day cancellation notice and how to reach the dealer. It never
shows findings, the buy rate, markup, staff notes or anyone's full name. Only the token's SHA-256 is stored."""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import ValidationError
from reportlab.graphics import renderSVG
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import service as audit
from app.core import clock
from app.core.config import get_settings
from app.core.db import new_id
from app.customer.models import CustomerLink
from app.events.models import Deal, DealCurrent, DealVersion
from app.events.schemas import PRODUCT_NAMES
from app.rules import card_schema as cs
from app.rules.models import Rule, RuleVersion
from app.tenancy.models import Dealer

LINK_DAYS = 30
THREE_DAY_RULE = "CA.CARS.THREE_DAY_CANCEL_NOTICE"
OPTIONAL = "Optional – not required"  # noqa: RUF001  (en dash, as the spec writes it)
Lang = Literal["en", "es"]
# The page is offered in English and Spanish. Only the words the server writes are here; the page's own labels are in
# the frontend. The Spanish legal text is a courtesy translation and says so: the signed contract is what counts.
TEXT: dict[str, dict[str, str]] = {
    "en": {
        "optional": OPTIONAL,
        "applies": (
            "California gives you 3 days to cancel this used-vehicle purchase (Civil Code 1784.43). The dealer must "
            "give you a separate form called “3-Day Right to Cancel Used Car Purchase or Lease”. Ask for it before "
            "you sign, and keep it."
        ),
        "not_applies": (
            "California's 3-day right to cancel (Civil Code 1784.43) covers used vehicles{limit}. {why}, so it does "
            "not apply here. Read every page before you sign; you can take the documents home to read first."
        ),
        "limit": " sold for ${limit} or less",
        "new": "This vehicle is new",
        "not_covered": "This purchase is not covered",
    },
    "es": {
        "optional": "Opcional – no es obligatorio",  # noqa: RUF001
        "applies": (
            "California le da 3 días para cancelar esta compra de un vehículo usado (Código Civil 1784.43). El "
            "concesionario debe darle un formulario aparte llamado “3-Day Right to Cancel Used Car Purchase or "
            "Lease” (derecho a cancelar en 3 días). Pídalo antes de firmar y guárdelo. Traducción de cortesía: el "
            "contrato firmado es el que cuenta."
        ),
        "not_applies": (
            "El derecho de California a cancelar en 3 días (Código Civil 1784.43) cubre vehículos usados{limit}. "
            "{why}, así que no aplica aquí. Lea cada página antes de firmar; puede llevarse los documentos a casa para "
            "leerlos primero. Traducción de cortesía: el contrato firmado es el que cuenta."
        ),
        "limit": " vendidos por ${limit} o menos",
        "new": "Este vehículo es nuevo",
        "not_covered": "Esta compra no está cubierta",
    },
}
PRODUCT_NAMES_ES: dict[str, str] = {
    "GAP": "GAP (cobertura de deuda)", "VSC": "Contrato de servicio", "TIRE_WHEEL": "Protección de llantas y rines",
    "APPEARANCE": "Protección de pintura y tapicería", "MAINTENANCE": "Mantenimiento prepagado",
    "THEFT": "Disuasivo contra robo",
}  # fmt: skip


def product_name(product_type: str, lang: Lang = "en") -> str:
    names = PRODUCT_NAMES_ES if lang == "es" else PRODUCT_NAMES
    return names.get(product_type, PRODUCT_NAMES.get(product_type, product_type))


def token_sha(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def link_url(token: str, base_url: str | None = None) -> str:
    return f"{(base_url or get_settings().public_base_url).rstrip('/')}/t/{token}"


def qr_svg(text: str, size: int = 220) -> str:
    """An SVG QR code (reportlab's own QR widget, so no extra library)."""
    widget = QrCodeWidget(text, barLevel="M")
    x0, y0, x1, y1 = widget.getBounds()
    w, h = x1 - x0, y1 - y0
    drawing = Drawing(size, size, transform=[size / w, 0, 0, size / h, -x0 * size / w, -y0 * size / h])
    drawing.add(widget)
    return str(renderSVG.drawToString(drawing))


def create(session: Session, deal: Deal, user_id: UUID) -> tuple[CustomerLink, str]:
    token = secrets.token_urlsafe(24)
    now = clock.now()
    link = CustomerLink(id=new_id(), dealer_group_id=deal.dealer_group_id, deal_id=deal.id, token_sha256=token_sha(token),
                        created_by=user_id, created_at=now, expires_at=now + timedelta(days=LINK_DAYS))  # fmt: skip
    session.add(link)
    session.flush()
    audit.append_sync(session, audit.AuditEntry(
        action="CUSTOMER_LINK_CREATED", actor_type="user", actor_id=str(user_id), dealer_group_id=deal.dealer_group_id,
        entity_type="deal", entity_id=deal.id, after={"link_id": str(link.id), "expires_at": link.expires_at.isoformat()}))  # fmt: skip
    return link, token


def revoke(session: Session, link: CustomerLink, user_id: UUID) -> CustomerLink:
    if link.revoked_at is None:
        link.revoked_at, link.revoked_by = clock.now(), user_id
        session.flush()
        audit.append_sync(session, audit.AuditEntry(
            action="CUSTOMER_LINK_REVOKED", actor_type="user", actor_id=str(user_id), dealer_group_id=link.dealer_group_id,
            entity_type="deal", entity_id=link.deal_id, after={"link_id": str(link.id)}))  # fmt: skip
    return link


def _three_day(
    session: Session, condition: str | None, cash_price: Decimal | None, lang: Lang = "en"
) -> dict[str, Any]:
    """The used-car 3-day right to cancel. The price limit comes from the active rule card, not from this code."""
    limit = None
    query = (
        select(RuleVersion.definition)
        .join(Rule, Rule.id == RuleVersion.rule_id)
        .where(Rule.rule_key == THREE_DAY_RULE, RuleVersion.status == "active")
    )
    for definition in session.execute(query).scalars():
        try:
            card = cs.RuleCard.model_validate(definition)
        except ValidationError:
            continue
        if "max_price" in card.parameters:
            limit = Decimal(card.parameters["max_price"].value)
    t = TEXT[lang]
    limit_text = t["limit"].format(limit=f"{limit:,.0f}") if limit is not None else ""
    applies = condition == "used" and (limit is None or (cash_price is not None and cash_price <= limit))
    if applies:
        text = t["applies"]
    else:
        why = t["new"] if condition == "new" else t["not_covered"]
        text = t["not_applies"].format(limit=limit_text, why=why)
    return {"applies": applies, "text": text}


def summary(session: Session, link: CustomerLink, lang: Lang = "en") -> dict[str, Any]:
    """What the public page shows, in English or Spanish. The session has the link's dealer group set (RLS)."""
    deal = session.get(Deal, link.deal_id)
    current = session.get(DealCurrent, link.deal_id)
    if deal is None or current is None:
        raise LookupError("deal not found")
    dealer = session.get(Dealer, deal.dealer_id)
    last = session.execute(select(DealVersion).where(DealVersion.deal_id == deal.id).order_by(DealVersion.seq.desc())
                           .limit(1)).scalar_one()  # fmt: skip
    state, computed = last.state, last.computed
    vehicle = state.get("vehicle") or {}
    products = list((state.get("products") or {}).values())
    products_total = sum((Decimal(p["price"]) for p in products), Decimal("0"))
    total = computed.get("total_price")
    cash_price = Decimal(total) - products_total if total is not None else None
    fin = state.get("finance") or {}

    def money(v: Any) -> float | None:
        return None if v is None else float(Decimal(str(v)).quantize(Decimal("0.01")))

    return {
        "deal_reference": deal.deal_number,
        "prepared_for": ".".join(current.customer_initials or "") + "."
        if current.customer_initials
        else None,
        "vehicle": {
            "year": vehicle.get("year"),
            "make": vehicle.get("make"),
            "model": vehicle.get("model"),
            "trim": vehicle.get("trim"),
            "condition": vehicle.get("condition"),
        },
        "add_ons": [
            {
                "name": product_name(p["product_type"], lang),
                "price": money(p["price"]),
                "note": TEXT[lang]["optional"],
            }
            for p in products
        ],
        "cash_price": money(cash_price),
        "down_payment": money(fin.get("down_payment")),
        "amount_financed": money(computed.get("amount_financed")),
        "apr": float(Decimal(fin["apr"])) if fin.get("apr") is not None else None,
        "term_months": fin.get("term_months"),
        "monthly_payment": money(computed.get("monthly_payment")),
        "total_of_payments": money(computed.get("total_of_payments")),
        "three_day_notice": _three_day(session, vehicle.get("condition"), cash_price, lang),
        "dealer": {
            "name": dealer.name if dealer else "",
            "city": dealer.city if dealer else None,
            "state_code": dealer.state_code if dealer else None,
            "license_no": dealer.license_no if dealer else None,
        },
        "expires_at": link.expires_at.isoformat(),
        "as_of": last.state.get("last_event_at"),
        "lang": lang,
    }


def status_of(link: CustomerLink, now: datetime | None = None) -> str:
    return link.status(now or clock.now())
