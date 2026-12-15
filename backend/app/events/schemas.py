"""Ingestion and deal read shapes. Deal shapes follow frontend/src/types (Deal, DealVersion, DealEvent).

Money stays Decimal inside; the frontend types use number, so it becomes a JSON number with 2 decimals at the
edge only (spec 13). Catalog names that differ from the frontend's are mapped here and nowhere else.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, PlainSerializer

from app.events.catalog import ActorType


def _num(d: Decimal | None) -> float | None:
    return None if d is None else float(d)


MoneyNum = Annotated[Decimal, PlainSerializer(lambda d: float(d), return_type=float)]
OptMoneyNum = Annotated[Decimal | None, PlainSerializer(_num, return_type=float | None)]

# --- ingestion -------------------------------------------------------------------------------------

MAX_EVENTS_PER_CALL = 100


class IngestEvent(BaseModel):
    deal_number: str = Field(pattern=r"^DT-\d{4,}$")
    event_type: str
    payload: dict[str, Any]
    occurred_at: datetime
    actor_type: ActorType = "dms"
    actor_id: str = Field(min_length=1, max_length=64)
    idempotency_key: str = Field(min_length=1, max_length=200)
    source: str | None = Field(default=None, max_length=64, description="Defaults to the API client's name")
    schema_version: int = 1
    correlation_id: str | None = None
    causation_id: str | None = None


class IngestRequest(BaseModel):
    events: list[IngestEvent] = Field(min_length=1, max_length=MAX_EVENTS_PER_CALL)


class IngestResult(BaseModel):
    index: int
    idempotency_key: str
    status: Literal["created", "duplicate", "error"]
    deal_id: str | None = None
    event_id: str | None = None
    seq: int | None = None
    error: str | None = None


class IngestResponse(BaseModel):
    created: int
    duplicates: int
    errors: int
    results: list[IngestResult]


# --- frontend mapping ------------------------------------------------------------------------------

# spec product_type -> frontend ProductCode
FRONTEND_PRODUCT_CODE: dict[str, str] = {
    "GAP": "GAP", "VSC": "VSC", "TIRE_WHEEL": "TIRE_WHEEL", "APPEARANCE": "PAINT_FABRIC",
    "MAINTENANCE": "PREPAID_MAINT", "THEFT": "THEFT_ETCH",
}  # fmt: skip
PRODUCT_NAMES: dict[str, str] = {
    "GAP": "GAP", "VSC": "Service contract", "TIRE_WHEEL": "Tire and wheel", "APPEARANCE": "Paint and fabric",
    "MAINTENANCE": "Prepaid maintenance", "THEFT": "Theft deterrent",
}  # fmt: skip
# catalog event_type -> frontend EventType; events without a frontend equivalent keep their catalog name.
FRONTEND_EVENT_TYPE: dict[str, str] = {
    "PRICE_QUOTED": "QUOTE_CREATED", "PRICE_ACCEPTED": "PRICE_AGREED", "PRODUCT_ADDED": "PRODUCT_ADDED",
    "PRODUCT_REMOVED": "PRODUCT_REMOVED", "RATE_CHANGED": "RATE_CHANGED", "TERM_CHANGED": "TERM_CHANGED",
    "FEE_ADDED": "PRICE_CHANGED", "FEE_CHANGED": "PRICE_CHANGED", "DOWN_PAYMENT_CHANGED": "PRICE_CHANGED",
    "PRODUCT_PRICE_CHANGED": "PRICE_CHANGED", "CONTRACT_SIGNED": "CONTRACT_SIGNED",
}  # fmt: skip
VERSION_LABELS: dict[str, str] = {
    "agreement": "Price agreed", "product": "Products changed", "term": "Term changed", "rate": "Rate changed",
    "fee": "Fees changed", "down_payment": "Down payment changed",
}  # fmt: skip
DealStatusLabel = Literal["In review", "Ready to fund", "Funded", "On hold"]


def deal_status_label(status: str, open_findings: int) -> DealStatusLabel:
    if status in ("cancelled", "unwound"):
        return "On hold"
    if open_findings > 0:
        return "In review"
    if status == "contracted":
        return "Ready to fund"
    return "In review"


# --- deal read shapes ------------------------------------------------------------------------------


class VehicleOut(BaseModel):
    year: int | None
    make: str | None
    model: str | None
    trim: str | None
    vin: str | None
    condition: Literal["new", "used"] | None
    msrp: OptMoneyNum
    factory_warranty_months: int | None
    factory_warranty_miles: int | None


class ProductOut(BaseModel):
    code: str
    name: str
    provider_id: str
    price: MoneyNum
    term_months: int | None
    max_miles: int | None = None


class DealVersionOut(BaseModel):
    version: int
    created_at: datetime
    actor_id: str
    reason: str | None
    vehicle_price: OptMoneyNum
    down_payment: OptMoneyNum
    trade_in_value: OptMoneyNum
    trade_in_payoff: OptMoneyNum
    amount_financed: OptMoneyNum
    apr: float | None
    term_months: int | None
    monthly_payment: OptMoneyNum
    total_of_payments: OptMoneyNum
    products: list[ProductOut]
    label: str


class ExposurePoolOut(BaseModel):
    """One pool of the same dollars (app/review/exposure.py). counted is false when a larger overlapping pool covers it."""

    pool: str
    label: str
    amount: MoneyNum
    findings: list[str]
    counted: bool


class DealOut(BaseModel):
    id: str = Field(description="Public id: the deal number, e.g. DT-10482")
    dealer_id: str
    customer_display: str
    vehicle: VehicleOut
    lender_id: str | None
    deal_date: datetime
    status: DealStatusLabel
    fi_manager_id: str | None
    salesperson_id: str | None
    versions: list[DealVersionOut]
    current_version: int
    risk_score: float
    refund_exposure: MoneyNum = Field(description="Upper bound: the plain sum over open findings")
    net_refund_exposure: MoneyNum = Field(
        default=Decimal("0"),
        description="Each dollar counted once: findings on the same dollars share one pool",
    )
    exposure_pools: list[ExposurePoolOut] = []
    customer_exposure: MoneyNum
    open_findings: int


class DealList(BaseModel):
    items: list[DealOut]
    total: int
    page: int
    page_size: int
    total_scanned: int
    flagged_total: int


class DealEventOut(BaseModel):
    id: str
    deal_id: str
    seq: int
    type: str
    event_type: str
    field: str | None
    old_value: str | None
    new_value: str | None
    actor_id: str
    reason: str | None
    timestamp: datetime
    version_after: int
    hash: str
    prev_hash: str
    payload: dict[str, Any]


class IntegrityOut(BaseModel):
    deal_id: str
    status: Literal["verified", "broken"]
    valid: bool
    checked: int
    head_hash: str | None
    first_bad_seq: int | None
    expected_hash: str | None
    stored_hash: str | None
    reason: str | None
    verified_at: datetime
