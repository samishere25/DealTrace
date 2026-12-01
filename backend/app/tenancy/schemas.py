"""Matches frontend/src/types `Dealer`."""

from __future__ import annotations

from pydantic import BaseModel


class DealerOut(BaseModel):
    id: str
    name: str
    city: str
    state: str
    group: str
