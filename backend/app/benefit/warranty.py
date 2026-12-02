"""Remaining manufacturer warranty on a date (used by the projector and the VSC simulator)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any


@dataclass(frozen=True)
class WarrantyLeft:
    months: int | None
    miles: int | None


def months_between(start: date, end: date) -> int:
    return max(0, (end.year - start.year) * 12 + end.month - start.month - (1 if end.day < start.day else 0))


def warranty_left(vehicle: dict[str, Any], on: date) -> WarrantyLeft:
    """Remaining manufacturer warranty on the deal date.

    With an in_service_date, months and miles are the warranty's full terms: a new vehicle has all of them (the
    warranty starts at delivery), a used one loses the months since in-service and the miles on the odometer.
    Without one, the DMS recorded what is left (the synthetic generator does this), and the values are used as given.
    """
    w = vehicle.get("manufacturer_warranty") or {}
    if not w:
        return WarrantyLeft(None, None)
    months, miles = int(w["months"]), int(w["miles"])
    start = w.get("in_service_date")
    if start is None or vehicle.get("condition") == "new":
        return WarrantyLeft(months, miles)
    elapsed = months_between(date.fromisoformat(str(start)), on)
    return WarrantyLeft(max(0, months - elapsed), max(0, miles - int(vehicle.get("odometer") or 0)))
