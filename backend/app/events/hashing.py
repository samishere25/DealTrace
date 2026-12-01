"""Event envelope hashing (spec 5.4).

envelope = { deal_id, seq, event_type, schema_version, occurred_at, recorded_at,
             actor_type, actor_id, source, payload, prev_hash }
hash     = lowercase_hex( SHA-256( rfc8785_canonicalize(envelope) ) )
seq 1    : prev_hash = "0" * 64
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from app.events.canonical import canonical_hash
from app.events.models import GENESIS_HASH


@dataclass(frozen=True)
class Envelope:
    deal_id: UUID
    seq: int
    event_type: str
    schema_version: int
    occurred_at: datetime
    recorded_at: datetime
    actor_type: str
    actor_id: str
    source: str
    payload: dict[str, Any]
    prev_hash: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "deal_id": self.deal_id,
            "seq": self.seq,
            "event_type": self.event_type,
            "schema_version": self.schema_version,
            "occurred_at": self.occurred_at,
            "recorded_at": self.recorded_at,
            "actor_type": self.actor_type,
            "actor_id": self.actor_id,
            "source": self.source,
            "payload": self.payload,
            "prev_hash": self.prev_hash,
        }

    def hash(self) -> str:
        if self.seq == 1 and self.prev_hash != GENESIS_HASH:
            raise ValueError("seq 1 must link to the genesis hash")
        return canonical_hash(self.as_dict())
