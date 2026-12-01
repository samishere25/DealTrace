"""Hero deal DT-10482 for tests, read from the one source of truth: data/scenarios/dt_10482.yaml.

v1 price agreed: $28,000.00 over 60 months -> $566.40, total $33,984.00
v2 + GAP $900.00 + service contract $2,400.00 -> $31,300.00, 60 months -> $633.15, total $37,989.25
v3 term 60 -> 72 months -> $547.26, total $39,402.96
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.dms_sim import scenarios

HERO_DEALER_ID = "0193a000-0000-7000-8000-0000000000d1"
HERO_EVENT_COUNT = 25


def hero_events(dealer_id: str = HERO_DEALER_ID) -> list[tuple[str, dict[str, Any], datetime]]:
    sc = scenarios.load("dt_10482", dealer_id=dealer_id)
    return [(e.event_type, e.payload, e.occurred_at) for e in sc.events]
