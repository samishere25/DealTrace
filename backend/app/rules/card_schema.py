"""rulecard-v1 (spec 9): a rule card can only combine the operations of the check library. Python never contains a
legal rule; it contains these generic operations. RuleCard.model_json_schema() is saved as rulecard-v1.schema.json
and the same schema is given to the AI drafter."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

CARD_SCHEMA_VERSION = "rulecard-v1"
SCHEMA_FILE = Path(__file__).resolve().parent / "rulecard-v1.schema.json"
LAW_LABEL = "Potential violation – human review required"  # noqa: RUF001  (en dash, exactly as the spec)
POLICY_LABEL = "Policy check – review recommended"  # noqa: RUF001
Cmp = Literal["<", "<=", ">", ">=", "==", "!="]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ParamRef(_M):
    param: str


# Literal values: strings (decimals are written as strings), integers and booleans. Never floats.
Value = ParamRef | bool | int | str | None


class Selector(_M):
    """An event selector: {"type": "PRODUCT_ADDED", "where": {"product_type": "GAP"}, "nth": "first"}."""

    type: str
    where: dict[str, bool | int | str | None] = {}
    nth: Literal["first", "last"] | None = None


class Threshold(_M):
    op: Literal["threshold"]
    path: str
    cmp: Cmp
    value: Value


class CompareFields(_M):
    op: Literal["compare_fields"]
    left: str
    cmp: Cmp
    right: str
    tolerance: str | None = None


class Ratio(_M):
    op: Literal["ratio"]
    numerator: str
    denominator: str
    cmp: Cmp
    value: Value


class TemporalOrder(_M):
    op: Literal["temporal_order"]
    first: Selector
    then: Selector


class ChangedAfter(_M):
    op: Literal["changed_after"]
    path: str
    after: Selector
    change: Literal["any", "increase", "decrease"] = "any"


class EventPresent(_M):
    op: Literal["event_present"]
    event: Selector
    before: Selector | None = None


class EventAbsent(_M):
    op: Literal["event_absent"]
    event: Selector
    before: Selector | None = None


class FieldMissing(_M):
    op: Literal["field_missing"]
    event: Selector
    field: str


class ProductPresent(_M):
    op: Literal["product_present"]
    product_type: str


class DuplicateProduct(_M):
    op: Literal["duplicate_product"]
    product_type: str | None = None
    coverage_kind: str | None = None


class CoverageOverlap(_M):
    op: Literal["coverage_overlap"]
    product_type: str
    against: Literal["manufacturer_warranty"] = "manufacturer_warranty"
    min_overlap_months: int | ParamRef


class DocumentPresent(_M):
    op: Literal["document_present"]
    doc_type: str
    signed: bool | None = None
    before: Selector | None = None


class BenefitSimulation(_M):
    op: Literal["benefit_simulation"]
    product: Literal["gap", "vsc"]
    metric: str
    cmp: Cmp
    value: Value


class OutlierScore(_M):
    op: Literal["outlier_score"]
    product_type: str
    cmp: Cmp
    value: Value


class NeedsNewCheck(_M):
    """What the drafter returns when the library cannot express an obligation; the card is auto-rejected."""

    op: Literal["needs_new_check"]
    description: str


class All(_M):
    op: Literal["all"]
    of: list[Check] = Field(min_length=1)


class AnyOf(_M):
    op: Literal["any"]
    of: list[Check] = Field(min_length=1)


class Not(_M):
    op: Literal["not"]
    item: Check


Check = Annotated[
    Threshold
    | CompareFields
    | Ratio
    | TemporalOrder
    | ChangedAfter
    | EventPresent
    | EventAbsent
    | FieldMissing
    | ProductPresent
    | DuplicateProduct
    | CoverageOverlap
    | DocumentPresent
    | BenefitSimulation
    | OutlierScore
    | NeedsNewCheck
    | All
    | AnyOf
    | Not,
    Field(discriminator="op"),
]
All.model_rebuild()
AnyOf.model_rebuild()
Not.model_rebuild()
LIBRARY_OPS = (
    "threshold", "compare_fields", "ratio", "temporal_order", "changed_after", "event_present", "event_absent",
    "field_missing", "product_present", "duplicate_product", "coverage_overlap", "document_present",
    "benefit_simulation", "outlier_score",
)  # fmt: skip


class Parameter(_M):
    value: str
    type: Literal["money", "rate", "ratio", "int", "days", "bool", "pct"]
    tunable: bool = False
    min: str | None = None
    max: str | None = None


class VehicleScope(_M):
    condition: list[Literal["new", "used"]] = ["new", "used"]
    gvwr_lbs_max: int | None = None


class AppliesTo(_M):
    dealer_state: list[str]
    transaction: list[Literal["retail_installment", "lease", "cash"]]
    vehicle: VehicleScope = VehicleScope()
    date_basis: Literal["contract_signed_at", "price_accepted_at", "deal_created_at"]


class Exposure(_M):
    path: str


class FindingSpec(_M):
    label: str
    title_template: str
    explanation_template: str
    evidence: list[str] = []


class Citation(_M):
    document_external_id: str
    section_ref: str
    quote: str


class RuleCard(_M):
    rule_key: str = Field(pattern=r"^[A-Z]{2,3}\.[A-Z0-9_]+\.[A-Z0-9_]+$")
    title: str = Field(max_length=90)
    summary: str = Field(max_length=300)
    jurisdiction: Literal["US-CA", "US-FED", "POLICY"]
    category: Literal["pricing", "add_on", "financing", "disclosure", "records", "cancellation"]
    applies_to: AppliesTo
    inputs: list[str]
    check: Check
    parameters: dict[str, Parameter] = {}
    severity: Literal["low", "medium", "high", "critical"]
    exposure: Exposure
    finding: FindingSpec
    citations: list[Citation] = Field(min_length=1)
    not_checkable: list[str] = []

    @model_validator(mode="after")
    def _consistent(self) -> RuleCard:
        expected = POLICY_LABEL if self.jurisdiction == "POLICY" else LAW_LABEL
        if self.finding.label != expected:
            raise ValueError(f"finding.label must be exactly {expected!r}")
        missing = sorted(param_refs(self.check) - set(self.parameters))
        if missing:
            raise ValueError(f"check refers to undefined parameters: {', '.join(missing)}")
        return self

    @property
    def is_policy(self) -> bool:
        return self.jurisdiction == "POLICY"


def _walk(check: Any) -> list[Any]:
    out = [check]
    if isinstance(check, All | AnyOf):
        for c in check.of:
            out += _walk(c)
    elif isinstance(check, Not):
        out += _walk(check.item)
    return out


def param_refs(check: Any) -> set[str]:
    refs: set[str] = set()
    for node in _walk(check):
        for v in node.__dict__.values():
            if isinstance(v, ParamRef):
                refs.add(v.param)
    return refs


def compute_inputs(check: Any) -> list[str]:
    """Every data path the check reads (spec 9.1): the validator compares this with `inputs`."""
    paths: set[str] = set()
    for n in _walk(check):
        if isinstance(n, Threshold):
            paths.add(n.path)
        elif isinstance(n, CompareFields):
            paths |= {n.left, n.right}
        elif isinstance(n, Ratio):
            paths |= {n.numerator, n.denominator}
        elif isinstance(n, TemporalOrder):
            paths |= {f"events.{n.first.type}", f"events.{n.then.type}"}
        elif isinstance(n, ChangedAfter):
            paths |= {n.path, f"events.{n.after.type}"}
        elif isinstance(n, EventPresent | EventAbsent):
            paths.add(f"events.{n.event.type}")
            if n.before:
                paths.add(f"events.{n.before.type}")
        elif isinstance(n, FieldMissing):
            paths.add(f"events.{n.event.type}")
        elif isinstance(n, ProductPresent):
            paths.add(f"products[{n.product_type}]")
        elif isinstance(n, DuplicateProduct):
            paths.add(f"products[{n.product_type or n.coverage_kind}]")
        elif isinstance(n, CoverageOverlap):
            paths |= {f"products[{n.product_type}].term_months", "state.vehicle.manufacturer_warranty"}
        elif isinstance(n, DocumentPresent):
            paths.add("events.DOCUMENT_ATTACHED")
            if n.before:
                paths.add(f"events.{n.before.type}")
        elif isinstance(n, BenefitSimulation):
            paths.add(f"benefit.{n.product}.{n.metric}")
        elif isinstance(n, OutlierScore):
            paths.add(f"ml.price_outlier.{n.product_type}.percentile")
    return sorted(paths)


def uses_benefit(check: Any) -> bool:
    return any(isinstance(n, BenefitSimulation) for n in _walk(check))


def uses_outlier(check: Any) -> bool:
    return any(isinstance(n, OutlierScore) for n in _walk(check))


def needs_new_check(check: Any) -> list[str]:
    return [n.description for n in _walk(check) if isinstance(n, NeedsNewCheck)]


def export_schema(path: Path = SCHEMA_FILE) -> dict[str, Any]:
    schema = RuleCard.model_json_schema()
    schema["$id"] = CARD_SCHEMA_VERSION
    path.write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n")
    return schema
