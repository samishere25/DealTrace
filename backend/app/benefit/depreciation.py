"""Monthly vehicle value (spec 10.3): book value depreciated at a first-year rate for months 1-12 and a later rate
after that. Rates come from data/reference/vehicle_catalog.csv by make, model and trim, the same rates the
synthetic generator uses; vehicles not in the catalog use the compact-SUV default the hero deal uses."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import Any

from app.core.money import money_context

CATALOG = Path(__file__).resolve().parents[2] / "data" / "reference" / "vehicle_catalog.csv"
DEFAULT = (Decimal("0.23"), Decimal("0.125"))
TWELVE = Decimal(12)


@dataclass(frozen=True)
class Rates:
    first_year: Decimal
    later: Decimal
    source: str


@cache
def _catalog() -> dict[tuple[str, str, str], tuple[Decimal, Decimal]]:
    if not CATALOG.exists():
        return {}
    with CATALOG.open(newline="", encoding="utf-8") as f:
        return {
            (r["make"], r["model"], r["trim"]): (
                Decimal(r["depreciation_y1"]),
                Decimal(r["depreciation_later"]),
            )
            for r in csv.DictReader(f)
        }


def rates_for(vehicle: dict[str, Any]) -> Rates:
    key = (str(vehicle.get("make")), str(vehicle.get("model")), str(vehicle.get("trim")))
    found = _catalog().get(key)
    if found:
        return Rates(found[0], found[1], "vehicle_catalog.csv")
    return Rates(DEFAULT[0], DEFAULT[1], "default compact-SUV rates (vehicle not in the catalog)")


def value_at(book_value: Decimal, rates: Rates, month: int) -> Decimal:
    with money_context():
        first = Decimal(min(month, 12)) / TWELVE
        later = Decimal(max(month - 12, 0)) / TWELVE
        return book_value * (1 - rates.first_year) ** first * (1 - rates.later) ** later
