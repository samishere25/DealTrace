"""Event catalog (spec 5.3): one Pydantic payload model per event type, schema_version 1.

Money is Decimal, serialised as a string with 2 decimals; rates are Decimal percent with 3 decimals. JSON
numbers with a fraction are refused for money and rates, so no float ever reaches a hash. Change events carry
`from`, `to` and an optional `reason_code`.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, PlainSerializer, ValidationError

from app.core.money import money_str, quantize_money, rate_str, to_decimal

SCHEMA_VERSION = 1


def _parse_decimal(value: Any, places: int, what: str) -> Decimal:
    if isinstance(value, float):
        raise ValueError(f"{what} must be a string such as '1234.50', not a JSON number with a fraction")
    try:
        d = to_decimal(value)
    except TypeError as exc:
        raise ValueError(str(exc)) from exc
    exponent = d.as_tuple().exponent
    if isinstance(exponent, int) and -exponent > places:
        raise ValueError(f"{what} has more than {places} decimal places")
    return d


def _money(value: Any) -> Decimal:
    return quantize_money(_parse_decimal(value, 2, "money"))


def _rate(value: Any) -> Decimal:
    return _parse_decimal(value, 3, "rate")


Money = Annotated[Decimal, BeforeValidator(_money), PlainSerializer(money_str, return_type=str)]
Rate = Annotated[Decimal, BeforeValidator(_rate), PlainSerializer(rate_str, return_type=str)]
Hex64 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
ProductType = Literal["GAP", "VSC", "MAINTENANCE", "TIRE_WHEEL", "THEFT", "APPEARANCE"]
PRODUCT_TYPES: tuple[str, ...] = ("GAP", "VSC", "MAINTENANCE", "TIRE_WHEEL", "THEFT", "APPEARANCE")


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True, frozen=True)


# --- deal and vehicle ------------------------------------------------------------------------------


class DealCreated(Payload):
    dealer_id: str
    deal_number: str = Field(pattern=r"^DT-\d{4,}$")
    channel: Literal["showroom", "online"]
    salesperson_ref: str


class CustomerAttached(Payload):
    customer_initials: str = Field(min_length=1, max_length=3)
    state_code: str = Field(pattern=r"^[A-Z]{2}$")


class ManufacturerWarranty(Payload):
    months: int = Field(ge=0)
    miles: int = Field(ge=0)
    in_service_date: date | None = None


class VehicleHistory(Payload):
    """Recorded condition history of a used vehicle (gold card CA.CARS.VSC_VOID_PREEXISTING)."""

    prior_crash: bool = False
    prior_flood: bool = False
    prior_mechanical_issue: bool = False


class VehicleSelected(Payload):
    vin: str = Field(min_length=17, max_length=17)
    year: int = Field(ge=1980, le=2100)
    make: str
    model: str
    trim: str | None = None
    condition: Literal["new", "used"]
    odometer: int = Field(ge=0)
    gvwr_lbs: int = Field(gt=0)
    msrp: Money
    book_value: Money | None = None  # missing book value is a planted data-quality case (insufficient_data)
    manufacturer_warranty: ManufacturerWarranty
    fuel_type: Literal["gas", "hybrid", "ev", "diesel"] | None = None
    has_catalytic_converter: bool | None = None  # false only for EVs
    history: VehicleHistory | None = None  # used vehicles only


class TradeInAdded(Payload):
    acv: Money
    payoff: Money


# --- price -----------------------------------------------------------------------------------------


class Fee(Payload):
    code: str
    amount: Money


class PriceQuoted(Payload):
    vehicle_price: Money
    fees: list[Fee] = []
    total_price: Money
    # The sales tax rate the dealer applies (percent), carried by the deal itself so a projection never depends on a
    # lookup made at ingestion. Optional: older events fall back to the dealer's rate (phase 11 Docker pass).
    sales_tax_rate: Rate | None = None


class PriceAccepted(Payload):
    vehicle_price: Money
    fees: list[Fee] = []
    total_price: Money
    acceptance_method: str
    sales_tax_rate: Rate | None = None


class TermsAccepted(Payload):
    total_price: Money
    product_ids: list[str] = []
    apr: Rate | None = None  # None on cash deals
    term_months: int | None = Field(default=None, gt=0, le=120)
    monthly_payment: Money | None = None
    acceptance_method: str


# --- financing -------------------------------------------------------------------------------------


class FinanceTermsProposed(Payload):
    apr: Rate
    term_months: int = Field(gt=0, le=120)
    down_payment: Money
    lender_ref: str | None = None


class CreditAppSubmitted(Payload):
    lender_refs: list[str] = Field(min_length=1)


class LenderDecision(Payload):
    lender_ref: str
    decision: Literal["approved", "conditional", "declined"]
    buy_rate: Rate | None = None
    max_amount: Money | None = None
    max_term: int | None = Field(default=None, gt=0, le=120)
    conditions: list[str] = []


class RateChanged(Payload):
    from_: Rate = Field(alias="from")
    to: Rate
    reason_code: str | None = None


class TermChanged(Payload):
    from_: int = Field(alias="from", gt=0, le=120)
    to: int = Field(gt=0, le=120)
    reason_code: str | None = None


class DownPaymentChanged(Payload):
    from_: Money = Field(alias="from")
    to: Money
    reason_code: str | None = None


class FeeAdded(Payload):
    fee_code: str
    amount: Money
    reason_code: str | None = None


class FeeChanged(Payload):
    fee_code: str
    from_: Money = Field(alias="from")
    to: Money
    reason_code: str | None = None


# --- products --------------------------------------------------------------------------------------


class MenuOption(Payload):
    product_type: ProductType
    price: Money
    term_months: int | None = Field(default=None, gt=0)


class PaymentOption(Payload):
    term_months: int = Field(gt=0, le=120)
    monthly_payment: Money
    apr: Rate | None = None


class ProductMenuPresented(Payload):
    options: list[MenuOption]
    payment_options: list[PaymentOption] = []
    # True when the menu compares a lower monthly payment (for example a longer term) with the current one.
    compares_lower_payment: bool = False


Pct = Annotated[
    Decimal,
    BeforeValidator(lambda v: _parse_decimal(v, 2, "percentage")),
    PlainSerializer(lambda d: format(d, "f"), return_type=str),
]


class Coverage(Payload):
    """What a product covers. Flags by product type (gold cards): MAINTENANCE oil_changes; THEFT vin_etching,
    catalytic_converter_marking; TIRE_WHEEL nitrogen_fill, nitrogen_purity_pct; APPEARANCE voids_paint_warranty;
    VSC excludes_preexisting and starts_after_months (months after the sale when the contract's coverage begins;
    absent or 0 means it starts at the sale and runs alongside any remaining manufacturer warranty)."""

    max_benefit: Money | None = None
    deductible: Money | None = None
    description: str | None = None
    oil_changes: bool | None = None
    vin_etching: bool | None = None
    catalytic_converter_marking: bool | None = None
    nitrogen_fill: bool | None = None
    nitrogen_purity_pct: Pct | None = None
    voids_paint_warranty: bool | None = None
    excludes_preexisting: bool | None = None
    starts_after_months: int | None = Field(default=None, ge=0, le=120)


class Consent(Payload):
    method: Literal["e_signature", "wet_signature", "verbal_only"]
    captured_at: datetime


class ProductAdded(Payload):
    product_id: str
    product_type: ProductType
    provider: str
    price: Money
    dealer_cost: Money | None = None
    term_months: int | None = Field(default=None, gt=0)
    term_miles: int | None = Field(default=None, gt=0)
    coverage: Coverage | None = None
    consent: Consent | None = None


class ProductPriceChanged(Payload):
    product_id: str
    from_: Money = Field(alias="from")
    to: Money
    reason_code: str | None = None


class ProductRemoved(Payload):
    product_id: str
    reason_code: str | None = None


class ProductDeclined(Payload):
    product_type: ProductType


# --- disclosure, documents, contract ---------------------------------------------------------------


DISCLOSURE_TYPES = ("total_price", "addon_not_required", "total_of_payments", "lower_payment_warning")
DOC_TYPES = ("buyers_order", "retail_installment_contract", "cash_bill_of_sale", "three_day_cancel_notice")


class DisclosurePresented(Payload):
    disclosure_type: str  # DISCLOSURE_TYPES; other values are kept as given
    version: str
    acknowledged: bool


class DocumentAttached(Payload):
    doc_type: str
    doc_sha256: Hex64
    signed: bool


class NoteAdded(Payload):
    reason_code: str
    text: str = Field(max_length=500)


class FinalTerms(Payload):
    apr: Rate
    term_months: int = Field(gt=0, le=120)
    amount_financed: Money
    monthly_payment: Money
    products: list[str] = []


class ContractSigned(Payload):
    contract_date: date
    final_terms: FinalTerms | None = None  # None for cash deals


class CancellationRequested(Payload):
    channel: str
    within_window: bool


class DealUnwound(Payload):
    reason_code: str


PAYLOADS: dict[str, type[Payload]] = {
    "DEAL_CREATED": DealCreated,
    "CUSTOMER_ATTACHED": CustomerAttached,
    "VEHICLE_SELECTED": VehicleSelected,
    "TRADE_IN_ADDED": TradeInAdded,
    "PRICE_QUOTED": PriceQuoted,
    "PRICE_ACCEPTED": PriceAccepted,
    "TERMS_ACCEPTED": TermsAccepted,
    "FINANCE_TERMS_PROPOSED": FinanceTermsProposed,
    "CREDIT_APP_SUBMITTED": CreditAppSubmitted,
    "LENDER_DECISION": LenderDecision,
    "RATE_CHANGED": RateChanged,
    "TERM_CHANGED": TermChanged,
    "DOWN_PAYMENT_CHANGED": DownPaymentChanged,
    "FEE_ADDED": FeeAdded,
    "FEE_CHANGED": FeeChanged,
    "PRODUCT_MENU_PRESENTED": ProductMenuPresented,
    "PRODUCT_ADDED": ProductAdded,
    "PRODUCT_PRICE_CHANGED": ProductPriceChanged,
    "PRODUCT_REMOVED": ProductRemoved,
    "PRODUCT_DECLINED": ProductDeclined,
    "DISCLOSURE_PRESENTED": DisclosurePresented,
    "DOCUMENT_ATTACHED": DocumentAttached,
    "NOTE_ADDED": NoteAdded,
    "CONTRACT_SIGNED": ContractSigned,
    "CANCELLATION_REQUESTED": CancellationRequested,
    "DEAL_UNWOUND": DealUnwound,
}
EVENT_TYPES: tuple[str, ...] = tuple(PAYLOADS)
ActorType = Literal["user", "system", "dms", "ai"]


class UnknownEventType(ValueError):
    pass


def parse_payload(event_type: str, payload: dict[str, Any]) -> Payload:
    """Validate a payload against its event model; raises UnknownEventType or pydantic.ValidationError."""
    model = PAYLOADS.get(event_type)
    if model is None:
        raise UnknownEventType(f"unknown event type {event_type!r}")
    return model.model_validate(payload)


def payload_json(model: Payload) -> dict[str, Any]:
    """The stored and hashed form: mode='json' with the catalog's field names (`from`, not `from_`)."""
    return model.model_dump(mode="json", by_alias=True, exclude_none=False)


def normalise(event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    return payload_json(parse_payload(event_type, payload))


__all__ = [
    "EVENT_TYPES", "PAYLOADS", "PRODUCT_TYPES", "SCHEMA_VERSION", "ActorType", "Payload", "UnknownEventType",
    "ValidationError", "normalise", "parse_payload", "payload_json",
]  # fmt: skip
