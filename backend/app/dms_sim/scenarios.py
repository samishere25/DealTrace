"""Scripted deal scenarios such as the hero deal DT-10482 (spec 14.3), stored as YAML in data/scenarios/."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import yaml

from app.events.catalog import normalise

SCENARIOS = Path(__file__).resolve().parents[2] / "data" / "scenarios"


@dataclass(frozen=True)
class ScenarioEvent:
    seq: int
    event_type: str
    payload: dict[str, Any]
    occurred_at: datetime
    actor_id: str
    idempotency_key: str


@dataclass(frozen=True)
class Scenario:
    deal_number: str
    dealer_code: str
    source: str
    events: list[ScenarioEvent]


def _jsonable(value: Any) -> Any:
    """YAML reads dates natively; the catalog wants ISO strings."""
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    return value


def load(name: str = "dt_10482", dealer_id: str | None = None) -> Scenario:
    data = yaml.safe_load((SCENARIOS / f"{name}.yaml").read_text())
    events: list[ScenarioEvent] = []
    for i, raw in enumerate(data["events"], start=1):
        payload = _jsonable(dict(raw["payload"]))
        if raw["type"] == "DEAL_CREATED" and dealer_id is not None:
            payload["dealer_id"] = dealer_id
        at = datetime.fromisoformat(str(raw["at"]).replace("Z", "+00:00"))
        events.append(
            ScenarioEvent(
                seq=i,
                event_type=raw["type"],
                payload=normalise(raw["type"], payload),
                occurred_at=at,
                actor_id=str(raw["actor"]),
                idempotency_key=f"{data['deal_number']}-{i:03d}",
            )
        )
    return Scenario(data["deal_number"], data["dealer_code"], data.get("source", "dms_simulator"), events)
