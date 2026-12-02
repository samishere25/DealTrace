"""Phase 6 "Done when" against real Postgres: `rules load-gold` stores 17 cards (10 law, 7 policy) as origin=gold
versions; cards whose quotes verify and whose tests pass reach in_review, the four <<PASTE>> cards stay in draft,
nothing is approved, the policy document is adopted, and a second load changes nothing."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from app.auth.models import User
from app.core.db import new_id
from app.eval.models import GoldRuleCard
from app.regwatch.models import LegalDocument
from app.regwatch.replay import load_seed
from app.rules.load_gold import load
from app.rules.models import Rule, RuleCitation, RuleTest, RuleVersion

pytestmark = pytest.mark.integration
Engines = Callable[[str], Engine]
PASTE = {"CA.CARS.ADDON_NOT_REQUIRED_DISCLOSURE", "CA.CARS.TOTAL_OF_PAYMENTS_DISCLOSURE",
         "CA.CARS.LOWER_PAYMENT_WARNING", "CA.CARS.THREE_DAY_CANCEL_NOTICE"}  # fmt: skip


def _store(key: str, data: bytes, mime: str) -> None:
    return None


def test_load_gold(engines: Engines) -> None:
    with Session(engines("owner")) as s, s.begin():
        if s.execute(select(LegalDocument).where(LegalDocument.external_id == "CIV-1784.42")).first() is None:
            load_seed(s, store=_store, embedder=None)
        user = User(
            id=new_id(), email="gold.loader@harborline.example", password_hash="x", display_name="Gold Loader"
        )
        s.add(user)
        s.flush()
        report = load(s, loaded_by=user.id, store=_store, replay_deals=True)
    by_key = {r.rule_key: r for r in report.cards}
    assert len(by_key) == 17
    for key, r in by_key.items():
        assert r.tests_passed == r.tests_total, (key, r.notes)
        assert r.status == ("draft" if key in PASTE else "in_review"), (key, r.notes)

    with Session(engines("owner")) as s:
        policy = s.execute(
            select(LegalDocument).where(LegalDocument.external_id == "DT-POLICY-v1")
        ).scalar_one()
        assert (policy.jurisdiction, policy.instrument_type, policy.legal_status) == (
            "POLICY",
            "internal_policy",
            "adopted",
        )
        versions = s.execute(select(RuleVersion)).scalars().all()
        assert {v.origin for v in versions} == {"gold"} and not {v.status for v in versions} & {
            "approved",
            "active",
        }
        assert (
            s.execute(
                select(func.count()).select_from(GoldRuleCard).where(GoldRuleCard.reviewed_by.is_(None))
            ).scalar()
            == 17
        )
        assert s.execute(select(func.count()).select_from(RuleTest)).scalar() == sum(
            r.tests_total for r in report.cards
        )
        mismatches = s.execute(
            select(func.count()).select_from(RuleCitation).where(RuleCitation.verification == "mismatch")
        ).scalar()
        assert mismatches == 5  # the five <<PASTE>> quotes on four cards
        assert s.execute(select(Rule).where(Rule.jurisdiction == "POLICY")).scalars().all()

    with Session(engines("owner")) as s, s.begin():
        again = load(s, loaded_by=user.id, store=_store, replay_deals=False)
    assert all("already loaded" in " ".join(r.notes) for r in again.cards)
