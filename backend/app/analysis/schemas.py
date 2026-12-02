"""Response shapes for the deal analysis endpoints, matching frontend/src/types (money as JSON numbers)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field, PlainSerializer

from app.events.schemas import MoneyNum

Num = Annotated[Decimal, PlainSerializer(lambda d: float(d), return_type=float)]
NodeId = Literal[
    "vehicle_price", "down_payment", "products", "amount_financed", "apr", "term_months", "monthly_payment",
    "total_of_payments",
]  # fmt: skip


class FieldChange(BaseModel):
    field: str
    label: str
    kind: Literal["money", "percent", "months"]
    before: Num
    after: Num
    delta: Num


class ProductTerms(BaseModel):
    price: MoneyNum
    term_months: int
    max_miles: int | None = None


class ProductSummary(ProductTerms):
    code: str
    name: str


class ProductChange(BaseModel):
    code: str
    name: str
    before: ProductTerms
    after: ProductTerms
    price_delta: MoneyNum


class SemanticChange(BaseModel):
    """Spec 10.2 change with its event and effect (the extra detail the reviewer sees)."""

    kind: str
    path: str
    from_: str | int | None = Field(serialization_alias="from", validation_alias="from")
    to: str | int | None
    seq: int | None
    event_id: str | None
    after_price_accepted: bool
    monthly_effect: Num | None
    total_effect: Num | None


class VersionDiffOut(BaseModel):
    deal_id: str | None = None
    from_version: int
    to_version: int
    from_created_at: datetime
    to_created_at: datetime
    changes: list[FieldChange]
    products_added: list[ProductSummary]
    products_removed: list[ProductSummary]
    products_changed: list[ProductChange]
    has_changes: bool
    semantic_changes: list[SemanticChange] = []


class BenefitInputs(BaseModel):
    ltv: float
    negative_equity: MoneyNum
    warranty_overlap_months: int
    existing_coverage: str


class BenefitCheckOut(BaseModel):
    deal_id: str
    product_code: str
    verdict: Literal["Likely benefit", "Partial benefit", "Little or no benefit"]
    score: int
    reasons: list[str]
    inputs: BenefitInputs


class WhatIfRequest(BaseModel):
    remove_products: list[str] = Field(default=[], max_length=10, description="Frontend product codes")
    term_months: int | None = Field(default=None, gt=0, le=120)
    apr: Decimal | None = Field(default=None, ge=0, le=36)
    version: int | None = Field(default=None, ge=1, description="Defaults to the latest version")


class LoanFigures(BaseModel):
    amount_financed: MoneyNum
    apr: float
    term_months: int
    monthly_payment: MoneyNum
    total_of_payments: MoneyNum
    total_interest: MoneyNum


class RemovedProduct(BaseModel):
    code: str
    name: str
    price: MoneyNum


class WhatIfDifference(BaseModel):
    amount_financed: MoneyNum
    monthly_payment: MoneyNum
    total_of_payments: MoneyNum
    total_interest: MoneyNum


class WhatIfOut(BaseModel):
    base: LoanFigures
    scenario: LoanFigures
    removed_products: list[RemovedProduct]
    difference: WhatIfDifference


class GraphNode(BaseModel):
    id: NodeId
    label: str
    kind: Literal["input", "derived"]
    unit: Literal["money", "percent", "months"]


class GraphEdge(BaseModel):
    from_: NodeId = Field(serialization_alias="from", validation_alias="from")
    to: NodeId


class GraphExplanation(BaseModel):
    changed_inputs: list[NodeId]
    affected: list[NodeId]
    before: dict[NodeId, Num]
    after: dict[NodeId, Num]
    sentences: list[str]
    summary: str
    headline: str


class DependencyGraphOut(BaseModel):
    deal_id: str
    from_version: int
    to_version: int
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    order: list[NodeId]
    explanation: GraphExplanation
