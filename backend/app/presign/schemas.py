"""Shapes for POST /deals/{id}/precheck and /precheck/accept. Money goes in as strings and comes out as JSON numbers
with 2 decimals (the frontend's convention, app/events/schemas.py)."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.events.catalog import Coverage, ProductType
from app.events.schemas import MoneyNum, OptMoneyNum

DisclosureType = Literal["total_price", "addon_not_required", "total_of_payments", "lower_payment_warning"]
Level = Literal["red", "amber", "green"]


class MenuProduct(BaseModel):
    product_type: ProductType
    price: Decimal = Field(ge=0, le=100000, decimal_places=2)
    term_months: int | None = Field(default=None, gt=0, le=120)
    coverage: Coverage | None = Field(
        default=None,
        description="What a new product covers (for example oil_changes); omit to use the deal's own",
    )


class DraftMenu(BaseModel):
    """What the F&I manager is about to present for acceptance."""

    apr: Decimal = Field(ge=0, le=36, decimal_places=3)
    term_months: int = Field(gt=0, le=120)
    down_payment: Decimal = Field(ge=0, le=1000000, decimal_places=2)
    products: list[MenuProduct] = Field(default=[], max_length=6)
    compares_lower_payment: bool = Field(
        default=False, description="The menu compares a lower monthly payment (for example a longer term)"
    )
    disclosures: list[DisclosureType] = Field(
        default=[], description="Written disclosures given with the menu"
    )
    reason_code: str | None = Field(
        default=None, max_length=40, description="Reason recorded on APR or term changes"
    )


class PrecheckIn(BaseModel):
    menu: DraftMenu | None = Field(default=None, description="Omit to check the deal's current menu")


class AcceptIn(BaseModel):
    menu: DraftMenu
    override_reason: str | None = Field(default=None, max_length=500)


class Warning(BaseModel):
    rule_key: str
    rule_version: int
    level: Literal["red", "amber"]
    lane: Literal["law", "policy"]
    severity: str
    title: str
    label: str
    document: str
    section: str
    quote: str
    reason: str
    suggested_fix: str


class Figures(BaseModel):
    amount_financed: OptMoneyNum
    monthly_payment: OptMoneyNum
    total_of_payments: OptMoneyNum
    products_total: MoneyNum


class PrecheckOut(BaseModel):
    deal_id: str
    status: Level
    terms_accepted_at: str | None = Field(
        description="When the deal's real terms were accepted, if they were"
    )
    menu: DraftMenu
    recorded_disclosures: list[str] = Field(
        description="Disclosures already recorded before acceptance (fixed)"
    )
    figures: Figures
    warnings: list[Warning]
    rules_checked: int
    logged: list[str] = Field(description="Audit actions this check wrote (PRECHECK_RUN, PRECHECK_RESOLVED)")


class AcceptOut(BaseModel):
    deal_id: str
    accepted: bool
    overridden: bool
    status: Level
    red_rule_keys: list[str]
    audit_hash: str | None
