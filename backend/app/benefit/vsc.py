"""Service contract against the remaining manufacturer warranty (spec 10.3). The warranty ends at whichever comes
first, its months or its miles at the assumed annual mileage. The contract covers months [start, start + term)
after the sale; the warranty covers months [0, warranty_left)."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

# Assumption: the 12,000 miles a year used in lease and warranty estimates (36,000 miles = 36 months, as the
# hero deal's 36-month overlap in docs/DATA.md assumes). Miles convert to whole months, rounded half up, so the
# few delivery miles on a new car do not cost it a month.
ANNUAL_MILES = 12_000


def simulate(
    *, term_months: int, term_miles: int | None, warranty_months: int | None, warranty_miles: int | None,
    starts_after_months: int = 0, annual_miles: int = ANNUAL_MILES,
) -> dict[str, Any]:  # fmt: skip
    wr_months = warranty_months or 0
    if warranty_miles is not None and warranty_miles >= 0:
        by_miles = int(
            (Decimal(warranty_miles) * 12 / Decimal(annual_miles)).to_integral_value(rounding=ROUND_HALF_UP)
        )
        wr_months = min(wr_months, by_miles) if warranty_months is not None else by_miles
    start = max(0, starts_after_months)
    overlap = max(0, min(wr_months, start + term_months) - start)
    ratio = (
        (Decimal(overlap) / Decimal(term_months)).quantize(Decimal("0.0001")) if term_months else Decimal(0)
    )
    return {
        "overlap_months": overlap,
        "overlap_ratio": ratio,
        "uncovered_months": max(0, term_months - overlap),
        "assumptions": {
            "annual_miles": annual_miles,
            "warranty_left_months": wr_months,
            "contract_starts_after_months": start,
            "contract_term_months": term_months,
            "contract_term_miles": term_miles,
        },
    }
