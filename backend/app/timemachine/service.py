"""Replay stored deals against the rulebook of any date.

In production every deal is judged by the rule versions in force on its own date_basis date, so a rule that takes
effect tomorrow says nothing about a deal closed last year. The time machine pins the rulebook to one chosen date
instead and replays the same stored deals against it. That answers the question a dealer group actually has before
a new law lands: "if this were in force, how many of our closed deals would fail, and what is the exposure?"

Two rulebooks are evaluated in the same pass:

  baseline  each deal judged by the version in force on its own date (what the findings pipeline does)
  as_of     every deal judged by the version in force on the chosen date

The difference between them is the answer. A deal that fires under as_of but not under baseline is newly failing.

Nothing is written. No findings, no deal events, no audit entries, no impact rows: the replay reads the stored
events and evaluates in memory, so moving the slider cannot touch the record.
"""

from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import CurrentUser
from app.auth.permissions import Action
from app.core.otel import span
from app.events.models import Deal, DealCurrent, DealEvent
from app.events.projector import ProjectorEvent
from app.finance.tax import rates_by_dealer_name
from app.rules import card_schema as cs
from app.rules import deal_context
from app.rules.api import _settings
from app.rules.check_library.context import DealContext
from app.rules.evaluator import PT, DealFacts, RuleResult, evaluate_card, params_of, select_version
from app.rules.models import Rule, RuleVersion
from app.tenancy.models import Dealer
from app.timemachine.schemas import (
    DealImpact,
    Movement,
    ReplayIn,
    ReplayOut,
    RulebookStop,
    RuleDelta,
    RuleInForce,
    TimelineOut,
)

# A superseded version still judges the deals of its day, so it belongs to the rulebook of a past date.
LIVE = ("active", "superseded")
# Dated but not yet in force. These are what "if this took effect tomorrow" is about.
PENDING = ("approved", "scheduled")
# How many deals are listed back; the counts above them cover the whole scanned sample.
MAX_LISTED = 100
ZERO = Decimal("0")
StopKind = Literal["in_force", "retired", "scheduled"]


@dataclass(frozen=True)
class DealRow:
    """One stored deal with everything the evaluator needs, read once."""

    deal_id: UUID
    deal_number: str
    dealer_id: UUID
    dealer_name: str
    dealer_state: str
    tax_rate: Decimal
    customer_display: str | None
    contracted_on: date | None
    events: list[ProjectorEvent]


async def _rules_and_versions(
    session: AsyncSession, include_pending: bool
) -> tuple[dict[UUID, Rule], dict[UUID, list[RuleVersion]]]:
    """Every rule with the versions that can take part, in effective-date order."""
    statuses = (*LIVE, *PENDING) if include_pending else LIVE
    rules = {r.id: r for r in (await session.execute(select(Rule))).scalars()}
    by_rule: dict[UUID, list[RuleVersion]] = defaultdict(list)
    for v in (await session.execute(select(RuleVersion).where(RuleVersion.status.in_(statuses)))).scalars():
        if v.rule_id in rules:
            by_rule[v.rule_id].append(v)
    for versions in by_rule.values():
        versions.sort(key=lambda v: (v.effective_from, v.version_no))
    return rules, dict(by_rule)


def _stop_label(kind: StopKind, keys: list[str]) -> str:
    what = keys[0] if len(keys) == 1 else f"{len(keys)} rules"
    words = {"in_force": "in force", "scheduled": "scheduled", "retired": "retired"}
    return f"{what} {words[kind]}"


async def timeline(session: AsyncSession, user: CurrentUser) -> TimelineOut:
    """The dates where the rulebook changes, so the slider has meaningful stops rather than a blank range."""
    today = date.today()
    rules, by_rule = await _rules_and_versions(session, include_pending=True)
    at: dict[tuple[date, StopKind], list[str]] = defaultdict(list)
    for rule_id, versions in by_rule.items():
        key = rules[rule_id].rule_key
        for v in versions:
            at[(v.effective_from, "scheduled" if v.status in PENDING else "in_force")].append(key)
            if v.effective_to is not None:
                at[(v.effective_to, "retired")].append(key)

    scope = user.dealer_scope(Action.READ)
    q = select(func.min(DealCurrent.contracted_at), func.max(DealCurrent.contracted_at))
    if scope is not None:
        q = q.where(DealCurrent.dealer_id.in_(scope))
    lo, hi = (await session.execute(q)).one()
    earliest = lo.astimezone(PT).date() if lo else None
    latest = hi.astimezone(PT).date() if hi else None

    stops = [
        RulebookStop(on=on, kind=kind, rule_keys=sorted(keys), label=_stop_label(kind, sorted(keys)))
        for (on, kind), keys in sorted(at.items())
    ]
    dates = [s.on for s in stops] + [d for d in (earliest, latest, today) if d is not None]
    return TimelineOut(
        earliest_deal=earliest,
        latest_deal=latest,
        today=today,
        stops=stops,
        min_date=min(dates) if dates else today,
        max_date=max(dates) if dates else today,
    )


def _filters(body: ReplayIn, scope: frozenset[UUID] | None) -> list[ColumnElement[bool]]:
    where: list[ColumnElement[bool]] = []
    if scope is not None:
        where.append(DealCurrent.dealer_id.in_(scope))
    if body.scope.dealer_id:
        where.append(DealCurrent.dealer_id == UUID(body.scope.dealer_id))
    if body.scope.contracted_from:
        where.append(DealCurrent.contracted_at >= body.scope.contracted_from)
    if body.scope.contracted_to:
        where.append(DealCurrent.contracted_at <= body.scope.contracted_to)
    return where


async def _load_deals(session: AsyncSession, user: CurrentUser, body: ReplayIn) -> tuple[list[DealRow], int]:
    """The scope's deals, deal_number order so the same sample is scanned on every date, and how many matched."""
    q = select(DealCurrent).order_by(DealCurrent.deal_number)
    count = select(func.count()).select_from(DealCurrent)
    for where in _filters(body, user.dealer_scope(Action.READ)):
        q, count = q.where(where), count.where(where)
    total = int((await session.execute(count)).scalar_one())
    currents = list((await session.execute(q.limit(body.scope.limit))).scalars())
    if not currents:
        return [], total

    ids = [c.deal_id for c in currents]
    deals = {d.id for d in (await session.execute(select(Deal).where(Deal.id.in_(ids)))).scalars()}
    dealers = {d.id: d for d in (await session.execute(select(Dealer))).scalars()}
    rates = rates_by_dealer_name()
    events: dict[UUID, list[ProjectorEvent]] = defaultdict(list)
    rows = await session.execute(
        select(DealEvent).where(DealEvent.deal_id.in_(ids)).order_by(DealEvent.deal_id, DealEvent.seq)
    )
    for e in rows.scalars():
        events[e.deal_id].append(ProjectorEvent(e.seq, e.event_type, e.payload, e.occurred_at, str(e.id)))

    out: list[DealRow] = []
    for c in currents:
        dealer = dealers.get(c.dealer_id)
        if dealer is None or c.deal_id not in deals or not events.get(c.deal_id):
            continue
        out.append(
            DealRow(
                deal_id=c.deal_id,
                deal_number=c.deal_number,
                dealer_id=c.dealer_id,
                dealer_name=dealer.name,
                dealer_state=dealer.state_code,
                tax_rate=rates.get(dealer.name, ZERO),
                customer_display=c.customer_initials,
                contracted_on=c.contracted_at.astimezone(PT).date() if c.contracted_at else None,
                events=events[c.deal_id],
            )
        )
    return out, total


@dataclass
class _Tally:
    as_of_fires: int = 0
    baseline_fires: int = 0
    as_of_exposure: Decimal = ZERO
    version_no: int = 0
    in_force: bool = False


@dataclass
class _Pass:
    """One deal's evaluated rule versions, so a version shared by both rulebooks is evaluated once."""

    ctx: DealContext
    facts: DealFacts
    cards: dict[UUID, cs.RuleCard]
    memo: dict[UUID, RuleResult] = field(default_factory=dict)

    def result(self, v: RuleVersion) -> RuleResult:
        if v.id not in self.memo:
            card = self.cards[v.id]
            self.ctx.params = params_of(card)
            self.memo[v.id] = evaluate_card(card, self.ctx, self.facts)
        return self.memo[v.id]


def _movement(as_of: bool, baseline: bool) -> Movement:
    if as_of and not baseline:
        return "newly_failing"
    if baseline and not as_of:
        return "no_longer_failing"
    return "unchanged_failing" if as_of else "unchanged_clear"


async def replay(session: AsyncSession, user: CurrentUser, body: ReplayIn) -> ReplayOut:
    """Evaluate the scope's deals under the chosen date's rulebook and under their own, and report the difference."""
    started = time.monotonic()
    rules, by_rule = await _rules_and_versions(session, body.include_pending)
    enabled = await _settings(session, user.dealer_group_id)
    deals, total = await _load_deals(session, user, body)

    live: dict[UUID, list[RuleVersion]] = {r: v for r, v in by_rule.items() if enabled.get(r, True)}
    cards: dict[UUID, cs.RuleCard] = {
        v.id: cs.RuleCard.model_validate(v.definition) for versions in live.values() for v in versions
    }
    # The rulebook of the chosen date.
    chosen: dict[UUID, RuleVersion] = {}
    for rule_id, versions in live.items():
        v = select_version(versions, body.as_of)
        if v is not None:
            chosen[rule_id] = v

    tally = {rid: _Tally() for rid in live}
    for rule_id, v in chosen.items():
        tally[rule_id].version_no, tally[rule_id].in_force = v.version_no, True

    impacts: list[DealImpact] = []
    as_of_failing = baseline_failing = 0
    as_of_exposure = baseline_exposure = ZERO

    with span("timemachine.replay", as_of=body.as_of.isoformat(), deals=len(deals)):
        for deal in deals:
            ctx, facts = deal_context.build(
                deal.events, dealer_state=deal.dealer_state, tax_rate=deal.tax_rate
            )
            run = _Pass(ctx, facts, cards)
            fallback = deal.events[-1].occurred_at.astimezone(PT).date()
            fired_as_of: list[str] = []
            fired_baseline: list[str] = []
            deal_exposure = ZERO

            for rule_id, versions in live.items():
                key = rules[rule_id].rule_key
                basis = facts.basis_date(cards[versions[-1].id].applies_to.date_basis) or fallback
                base_v = select_version(versions, basis)
                if base_v is not None:
                    base_r = run.result(base_v)
                    if base_r.result == "fire":
                        fired_baseline.append(key)
                        tally[rule_id].baseline_fires += 1
                        baseline_exposure += base_r.exposure_usd or ZERO
                as_of_v = chosen.get(rule_id)
                if as_of_v is not None:
                    r = run.result(as_of_v)
                    if r.result == "fire":
                        fired_as_of.append(key)
                        tally[rule_id].as_of_fires += 1
                        tally[rule_id].as_of_exposure += r.exposure_usd or ZERO
                        deal_exposure += r.exposure_usd or ZERO

            as_of_exposure += deal_exposure
            as_of_failing += 1 if fired_as_of else 0
            baseline_failing += 1 if fired_baseline else 0
            move = _movement(bool(fired_as_of), bool(fired_baseline))
            if move != "unchanged_clear":
                impacts.append(
                    DealImpact(
                        deal_id=str(deal.deal_id),
                        deal_number=deal.deal_number,
                        dealer_name=deal.dealer_name,
                        customer_display=deal.customer_display,
                        contracted_on=deal.contracted_on,
                        movement=move,
                        rule_keys=sorted(set(fired_as_of or fired_baseline)),
                        exposure=deal_exposure,
                    )
                )

    order = {"newly_failing": 0, "unchanged_failing": 1, "no_longer_failing": 2, "unchanged_clear": 3}
    impacts.sort(key=lambda d: (order[d.movement], -d.exposure))
    by_rule_out = [
        RuleDelta(
            rule_key=rules[rid].rule_key,
            title=rules[rid].title,
            lane="policy" if cards[live[rid][-1].id].is_policy else "law",
            severity=cards[live[rid][-1].id].severity,
            as_of_fires=t.as_of_fires,
            baseline_fires=t.baseline_fires,
            delta=t.as_of_fires - t.baseline_fires,
            as_of_exposure=t.as_of_exposure,
            version_no=t.version_no,
            in_force=t.in_force,
        )
        for rid, t in tally.items()
    ]
    by_rule_out.sort(key=lambda r: (-abs(r.delta), -r.as_of_fires, r.rule_key))

    return ReplayOut(
        as_of=body.as_of,
        rulebook=[
            RuleInForce(
                rule_key=rules[rid].rule_key,
                title=rules[rid].title,
                lane="policy" if cards[v.id].is_policy else "law",
                version_no=v.version_no,
                status=v.status,
                effective_from=v.effective_from,
                effective_to=v.effective_to,
                enabled=enabled.get(rid, True),
            )
            for rid, v in sorted(chosen.items(), key=lambda kv: rules[kv[0]].rule_key)
        ],
        scanned_deals=len(deals),
        total_deals=total,
        as_of_failing_deals=as_of_failing,
        baseline_failing_deals=baseline_failing,
        newly_failing_deals=sum(1 for d in impacts if d.movement == "newly_failing"),
        no_longer_failing_deals=sum(1 for d in impacts if d.movement == "no_longer_failing"),
        as_of_exposure=as_of_exposure,
        baseline_exposure=baseline_exposure,
        exposure_delta=as_of_exposure - baseline_exposure,
        by_rule=by_rule_out,
        deals=impacts[:MAX_LISTED],
        truncated=total > len(deals),
        elapsed_ms=int((time.monotonic() - started) * 1000),
    )
