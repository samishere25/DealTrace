"""RFC 8785 canonical JSON and SHA-256 helpers (spec 5.4). Shared by the event chain and the audit chain."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import rfc8785

from app.core.clock import isoformat_z


def to_canonical_value(value: Any) -> Any:
    """Convert to JSON-safe values: UUIDs lowercase, datetimes ISO-8601 UTC with microseconds and Z,
    Decimals as plain strings. Floats are refused so binary rounding never reaches a hash."""
    if isinstance(value, bool) or value is None or isinstance(value, str | int):
        return value
    if isinstance(value, float):
        raise TypeError("floats are not allowed in hashed data; use Decimal or str")
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, UUID):
        return str(value).lower()
    if isinstance(value, datetime):
        return isoformat_z(value)
    if isinstance(value, Mapping):
        return {str(k): to_canonical_value(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [to_canonical_value(v) for v in value]
    raise TypeError(f"cannot canonicalise {type(value).__name__}")


def canonicalize(value: Any) -> bytes:
    return bytes(rfc8785.dumps(to_canonical_value(value)))


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_hash(value: Any) -> str:
    """lowercase_hex(SHA-256(rfc8785_canonicalize(value)))."""
    return sha256_hex(canonicalize(value))
