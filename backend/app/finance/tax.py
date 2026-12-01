"""Synthetic sales-tax rates per rooftop (spec 10.1: "the dealer's synthetic rate"), from data/reference/dealers.csv
(CDTFA city rates effective 2026-10-01; see the dataset README for the caveats)."""

from __future__ import annotations

import csv
from decimal import Decimal
from functools import cache
from pathlib import Path

DEALERS_CSV = Path(__file__).resolve().parents[2] / "data" / "reference" / "dealers.csv"


@cache
def rates_by_dealer_name() -> dict[str, Decimal]:
    if not DEALERS_CSV.exists():
        return {}
    with DEALERS_CSV.open(newline="", encoding="utf-8") as f:
        return {row["name"]: Decimal(row["tax_rate"]) for row in csv.DictReader(f)}


@cache
def reference_dealers() -> list[dict[str, str]]:
    if not DEALERS_CSV.exists():
        return []
    with DEALERS_CSV.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))
