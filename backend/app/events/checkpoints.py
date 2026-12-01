"""sha256-merkle-v1 checkpoints (spec 5.4).

Leaves are deal head hashes sorted by deal_id; each parent is SHA-256 of the two child hex strings joined; an
odd leaf is paired with itself. Checkpoints form their own chain: root_hash = SHA-256(previous root_hash +
merkle_root), with the genesis hash before the first checkpoint. Celery Beat writes one per dealer group
every 15 minutes.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.db import new_id
from app.events.models import GENESIS_HASH, EventHashCheckpoint

ALGORITHM = "sha256-merkle-v1"


def _h(s: str) -> str:
    return hashlib.sha256(s.encode("ascii")).hexdigest()


def merkle_root(leaves: list[str]) -> str:
    if not leaves:
        return GENESIS_HASH
    level = list(leaves)
    while len(level) > 1:
        if len(level) % 2:
            level.append(level[-1])
        level = [_h(level[i] + level[i + 1]) for i in range(0, len(level), 2)]
    return level[0]


def chain_root(prev_root: str | None, merkle: str) -> str:
    return _h((prev_root or GENESIS_HASH) + merkle)


HEADS_AT_SQL = text(
    """
    SELECT DISTINCT ON (deal_id) deal_id, hash
      FROM deal_events
     WHERE dealer_group_id = :g AND global_position <= :pos
     ORDER BY deal_id, seq DESC
    """
)


def heads_at(session: Session, dealer_group_id: UUID, position: int) -> list[str]:
    """Head hash of every deal as of a global position, sorted by deal_id (DISTINCT ON keeps that order)."""
    rows = session.execute(HEADS_AT_SQL, {"g": dealer_group_id, "pos": position}).all()
    return [r.hash for r in sorted(rows, key=lambda r: str(r.deal_id))]


def write_checkpoint(session: Session, dealer_group_id: UUID) -> EventHashCheckpoint | None:
    """Session must have app.dealer_group_id set to this group. Returns None when there are no events."""
    position = session.execute(
        text("SELECT max(global_position) FROM deal_events WHERE dealer_group_id = :g"),
        {"g": dealer_group_id},
    ).scalar_one_or_none()
    if position is None:
        return None
    prev = session.execute(
        text(
            "SELECT id, root_hash, up_to_global_position FROM event_hash_checkpoints "
            "WHERE dealer_group_id = :g ORDER BY created_at DESC, id DESC LIMIT 1"
        ),
        {"g": dealer_group_id},
    ).one_or_none()
    if prev is not None and prev.up_to_global_position == position:
        return None  # nothing new since the last checkpoint
    leaves = heads_at(session, dealer_group_id, position)
    root = merkle_root(leaves)
    cp = EventHashCheckpoint(
        id=new_id(), dealer_group_id=dealer_group_id, up_to_global_position=position, deal_count=len(leaves),
        merkle_root=root, prev_checkpoint_id=prev.id if prev else None,
        root_hash=chain_root(prev.root_hash if prev else None, root), algorithm=ALGORITHM,
    )  # fmt: skip
    session.add(cp)
    session.flush()
    return cp


@dataclass(frozen=True)
class CheckpointCheck:
    valid: bool
    checkpoint_id: UUID | None
    expected_merkle_root: str | None
    stored_merkle_root: str | None
    reason: str | None = None


def verify_latest(session: Session, dealer_group_id: UUID) -> CheckpointCheck:
    row = session.execute(
        text(
            "SELECT * FROM event_hash_checkpoints WHERE dealer_group_id = :g ORDER BY created_at DESC, id DESC LIMIT 1"
        ),
        {"g": dealer_group_id},
    ).one_or_none()
    if row is None:
        return CheckpointCheck(True, None, None, None, "no checkpoint yet")
    leaves = heads_at(session, dealer_group_id, row.up_to_global_position)
    expected = merkle_root(leaves)
    prev_root = None
    if row.prev_checkpoint_id is not None:
        prev_root = session.execute(
            text("SELECT root_hash FROM event_hash_checkpoints WHERE id = :id"),
            {"id": row.prev_checkpoint_id},
        ).scalar_one()
    if expected != row.merkle_root:
        return CheckpointCheck(False, row.id, expected, row.merkle_root, "deal head hashes changed")
    if chain_root(prev_root, expected) != row.root_hash:
        return CheckpointCheck(False, row.id, expected, row.merkle_root, "checkpoint chain does not link")
    return CheckpointCheck(True, row.id, expected, row.merkle_root)
