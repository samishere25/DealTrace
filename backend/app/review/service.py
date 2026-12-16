"""Findings, decisions, notifications and the dashboard (spec 13.1). Reads respect the caller's dealer scope; decisions
need DECIDE_FINDING (compliance officer). Every decision writes finding_reviews and audit_log."""

from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Select, and_, case, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import service as audit
from app.auth.deps import CurrentUser
from app.auth.models import User
from app.auth.permissions import Action
from app.auth.repository import grants_for
from app.auth.schemas import initials_of, main_role
from app.core import clock
from app.core.db import new_id
from app.core.errors import Forbidden, NotFound, ValidationFailed
from app.events.models import Deal, DealCurrent, DealEvent, DealVersion
from app.events.schemas import DealOut
from app.events.service import deals_out
from app.review import findings as lifecycle
from app.review import schemas as s
from app.review import scoring
from app.review.exposure import Claim, net_exposure
from app.review.models import Finding, FindingReview, Notification
from app.review.views import (
    DECISION_TO_ACTION,
    audit_out,
    decision_out,
    finding_out,
    frontend_type,
    rule_keys_for_types,
    rule_out,
    shown_reviews,
)
from app.rules.evaluator import PT
from app.rules.models import Rule, RuleVersion
from app.tenancy.models import Dealer, DealerGroup
from app.tenancy.schemas import DealerOut

STATUS_GROUPS: dict[str, tuple[str, ...]] = {
    "Open": ("open",), "In review": ("in_review", "confirmed", "escalated"), "Escalated": ("escalated",),
    "Resolved": ("remediated", "auto_resolved", "accepted"), "Dismissed": ("dismissed",),
}  # fmt: skip
TERMINAL = ("dismissed", "remediated", "accepted", "auto_resolved")
SEVERITY_RANK = case({"critical": 4, "high": 3, "medium": 2, "low": 1}, value=Finding.severity)
SORTS = {
    "severity": SEVERITY_RANK, "detected_at": Finding.created_at, "refund_exposure": Finding.exposure_usd,
    "customer_exposure": Finding.exposure_usd, "uncertainty": Finding.priority_score, "priority": Finding.priority_score,
}  # fmt: skip
NOTIFICATION_KIND = {"finding_new": "finding", "finding_escalated": "finding", "rule_in_review": "rule", "rule_activated": "rule", "watchlist_new": "rule",
                     "job_done": "system"}  # fmt: skip


def _statuses(status: Sequence[str] | str | None) -> tuple[str, ...] | None:
    if status is None or status == []:
        return None
    if status == "open":
        return lifecycle.LIVE
    if status == "closed":
        return TERMINAL
    out: list[str] = []
    for label in status:
        out += STATUS_GROUPS.get(label, ())
    return tuple(out)


def _scoped(q: Select[Any], user: CurrentUser) -> Select[Any]:
    scope = user.dealer_scope(Action.READ)
    return q.where(Deal.dealer_id.in_(scope)) if scope is not None else q


async def _deal_map(session: AsyncSession, deal_ids: set[UUID]) -> dict[UUID, DealOut]:
    if not deal_ids:
        return {}
    pairs = (await session.execute(select(DealCurrent, Deal).join(Deal, Deal.id == DealCurrent.deal_id)
                                   .where(Deal.id.in_(deal_ids)))).tuples().all()  # fmt: skip
    outs = await deals_out(session, list(pairs))
    return {d.id: o for (_, d), o in zip(pairs, outs, strict=True)}


# --- findings ------------------------------------------------------------------------------------------


async def list_findings(
    session: AsyncSession, user: CurrentUser, *, status: Sequence[str] | str | None, severity: Sequence[str] | None,
    types: Sequence[str] | None, dealer_id: UUID | None, deal_id: str | None, assignee_id: UUID | None,
    min_refund: Decimal | None, q: str | None, sort: str, direction: str, page: int, page_size: int,
) -> s.FindingList:  # fmt: skip
    base = _scoped(select(Finding, Deal, Dealer).join(Deal, Deal.id == Finding.deal_id)
                   .join(Dealer, Dealer.id == Deal.dealer_id), user)  # fmt: skip
    conds: list[ColumnElement[bool]] = []
    if severity:
        conds.append(Finding.severity.in_(list(severity)))
    if types:
        known = (await session.execute(select(Finding.rule_key).distinct())).scalars().all()
        conds.append(Finding.rule_key.in_(rule_keys_for_types(types, known)))
    if dealer_id:
        conds.append(Deal.dealer_id == dealer_id)
    if deal_id:
        conds.append(Deal.deal_number == deal_id)
    if assignee_id:
        conds.append(Finding.assigned_to == assignee_id)
    if min_refund is not None:
        conds.append(Finding.exposure_usd >= min_refund)
    if q:
        like = f"%{q.strip()}%"
        conds.append(or_(Deal.deal_number.ilike(like), Deal.customer_initials.ilike(like), Finding.title.ilike(like),
                         Finding.public_id.ilike(like), Finding.rule_key.ilike(like)))  # fmt: skip
    filtered = base.where(and_(*conds)) if conds else base
    counted = Counter((await session.execute(filtered.with_only_columns(Finding.status))).scalars().all())
    counts = s.FindingCounts(
        all=sum(counted.values()), open=sum(counted[x] for x in STATUS_GROUPS["Open"]),
        in_review=sum(counted[x] for x in STATUS_GROUPS["In review"]), escalated=counted["escalated"],
        resolved=sum(counted[x] for x in STATUS_GROUPS["Resolved"]), dismissed=counted["dismissed"],
    )  # fmt: skip
    wanted = _statuses(status)
    if wanted is not None:
        filtered = filtered.where(Finding.status.in_(wanted))
    total = (await session.execute(select(func.count()).select_from(filtered.subquery()))).scalar_one()
    key = SORTS.get(sort, Finding.priority_score)
    order = key.asc().nulls_last() if direction == "asc" else key.desc().nulls_last()
    rows = (await session.execute(filtered.order_by(order, Finding.public_id).offset((page - 1) * page_size)
                                  .limit(page_size))).tuples().all()  # fmt: skip
    deals = await _deal_map(session, {d.id for _, d, _ in rows})
    items = []
    for f, d, dealer in rows:
        deal = deals[d.id]
        out = finding_out(f, d.deal_number, deal.customer_exposure)
        items.append(s.FindingListItem(**out.model_dump(), dealer_id=str(dealer.id), dealer_name=dealer.name,
                                       customer_display=deal.customer_display,
                                       vehicle_label=f"{deal.vehicle.year} {deal.vehicle.make} {deal.vehicle.model}",
                                       deal_status=deal.status))  # fmt: skip
    return s.FindingList(items=items, total=total, page=page, page_size=page_size, counts=counts)


async def _finding(
    session: AsyncSession, user: CurrentUser, public_id: str, *, lock: bool = False
) -> tuple[Finding, Deal]:
    q = _scoped(
        select(Finding, Deal).join(Deal, Deal.id == Finding.deal_id).where(Finding.public_id == public_id),
        user,
    )
    if lock:
        q = q.with_for_update(of=Finding)
    row = (await session.execute(q)).tuples().first()
    if row is None:
        raise NotFound(f"Finding {public_id} was not found.")
    finding, deal = row
    return finding, deal


async def _rule_for(session: AsyncSession, f: Finding, dealer_group_id: UUID) -> s.RuleOut | None:
    rule = await session.get(Rule, f.rule_id)
    v = await session.get(RuleVersion, f.rule_version_id)
    if rule is None or v is None:
        return None
    return rule_out(rule, v, await _enabled(session, dealer_group_id, rule.id))


async def _enabled(session: AsyncSession, dealer_group_id: UUID, rule_id: UUID) -> bool:
    row = (await session.execute(text("SELECT enabled FROM dealer_group_rule_settings WHERE dealer_group_id = :g AND rule_id = :r"),
                                 {"g": str(dealer_group_id), "r": str(rule_id)})).first()  # fmt: skip
    return True if row is None else bool(row[0])


async def _user_brief(session: AsyncSession, user_id: UUID | None) -> s.UserBrief | None:
    if user_id is None:
        return None
    u = await session.get(User, user_id)
    if u is None:
        return None
    roles = {role for role, _ in await grants_for(session, u.id)}
    return s.UserBrief(
        id=str(u.id),
        name=u.display_name,
        role=main_role(roles),
        email=u.email,
        initials=initials_of(u.display_name),
    )


async def get_finding(
    session: AsyncSession, user: CurrentUser, public_id: str, *, record_view: bool = True
) -> s.FindingDetail:
    """Returns the evidence, so it records that the evidence was viewed (spec 8.3: confirming needs it)."""
    f, deal = await _finding(session, user, public_id)
    if record_view and f.evidence_viewed_at is None:  # the read-only assistant never records a view
        f.evidence_viewed_at = clock.now()
    deal_out = (await _deal_map(session, {deal.id}))[deal.id]
    dealer = await session.get(Dealer, deal.dealer_id)
    group = await session.get(DealerGroup, deal.dealer_group_id)
    reviews = (await session.execute(select(FindingReview).where(FindingReview.finding_id == f.id)
                                     .order_by(FindingReview.created_at))).scalars().all()  # fmt: skip
    reviews = shown_reviews(reviews)
    assert dealer is not None
    return s.FindingDetail(
        finding=finding_out(f, deal.deal_number, deal_out.customer_exposure), deal=deal_out,
        dealer=DealerOut(id=str(dealer.id), name=dealer.name, city=dealer.city or "", state=dealer.state_code,
                         group=group.name if group else ""),
        assignee=await _user_brief(session, f.assigned_to), rule=await _rule_for(session, f, deal.dealer_group_id),
        decisions=[decision_out(r, f.public_id) for r in reviews], agent_summary=None,
    )  # fmt: skip


async def refresh_deal_score(session: AsyncSession, deal_id: UUID) -> None:
    live = (await session.execute(select(Finding.priority_score).where(
        Finding.deal_id == deal_id, Finding.status.in_(lifecycle.LIVE)))).scalars().all()  # fmt: skip
    current = await session.get(DealCurrent, deal_id)
    if current is not None:
        current.open_findings = len(live)
        current.priority_score = scoring.deal_score([x for x in live if x is not None])


ESCALATION_ROLES = frozenset({"compliance_officer", "legal_reviewer"})


async def _escalation_target(session: AsyncSession, user: CurrentUser, target_id: str) -> User:
    """The person an escalation goes to: someone else in the group who reviews findings or law."""
    try:
        target = await session.get(User, UUID(target_id))
    except ValueError:
        target = None
    if target is None or target.dealer_group_id != user.dealer_group_id:
        raise ValidationFailed("The reviewer to escalate to is not in your dealer group.")
    if target.id == user.id:
        raise ValidationFailed("Escalate to someone other than yourself.")
    if not {r for r, _ in await grants_for(session, target.id)} & ESCALATION_ROLES:
        raise ValidationFailed("Escalate to a compliance officer or a legal reviewer.")
    return target


async def decide(
    session: AsyncSession, user: CurrentUser, public_id: str, body: s.DecisionIn
) -> s.SaveDecisionResult:
    f, deal = await _finding(session, user, public_id, lock=True)
    if not user.can(Action.DECIDE_FINDING, deal.dealer_id):
        raise Forbidden("Only a compliance officer can decide on a finding.")
    decision = body.decision or (lifecycle.ACTION_TO_DECISION[body.action] if body.action else None)
    if decision is None:
        raise ValidationFailed("Send an action or a decision.")
    if body.escalate_to and decision != "escalated":
        raise ValidationFailed("Only an escalation names a reviewer to send the finding to.")
    target = await _escalation_target(session, user, body.escalate_to) if body.escalate_to else None
    reason = body.reason_code or ("other" if decision == "dismissed" and body.note.strip() else None)
    path = lifecycle.plan(
        f.status,
        decision,
        reason_code=reason,
        note=body.note,
        evidence_viewed=f.evidence_viewed_at is not None,
    )
    before, now = f.status, clock.now()
    last: FindingReview | None = None
    note = body.note.strip() or None
    for i, step in enumerate(path):
        final = (
            i == len(path) - 1
        )  # an open finding passes through in_review first; the note belongs to the decision
        last = FindingReview(id=new_id(), finding_id=f.id, dealer_group_id=f.dealer_group_id, reviewer_id=user.id,
                             decision=step, reason_code=reason if step == "dismissed" else None,
                             note=note if final else None, escalated_to=target.id if target and final else None,
                             created_at=now)  # fmt: skip
        session.add(last)
    f.status, f.updated_at = path[-1], now
    before_assignee = f.assigned_to
    f.assigned_to = target.id if target else (f.assigned_to or user.id)
    if f.status in TERMINAL:
        f.resolved_at = now
    after: dict[str, Any] = {"status": f.status, "decision": decision, "reason_code": reason, "note": note}
    if target is not None:
        after["escalated_to"] = str(target.id)
        after["escalated_to_name"] = target.display_name
    row = await audit.append(session, audit.AuditEntry(
        action=f"Decision recorded: {body.action or decision}", actor_type="user", actor_id=str(user.id),
        dealer_group_id=f.dealer_group_id, entity_type="finding", entity_id=f.id,
        before={"status": before, "assigned_to": str(before_assignee) if before_assignee else None}, after=after))  # fmt: skip
    if target is not None:
        session.add(Notification(
            id=new_id(), dealer_group_id=f.dealer_group_id, user_id=target.id, kind="finding_escalated",
            title=f"{f.public_id} escalated to you by {user.display_name}",
            body=f"{deal.deal_number} · {f.title}. Note: {note}", link=f"/findings/{f.public_id}", created_at=now))  # fmt: skip
    await session.flush()
    await refresh_deal_score(session, deal.id)
    deal_out = (await _deal_map(session, {deal.id}))[deal.id]
    assert last is not None
    return s.SaveDecisionResult(finding=finding_out(f, deal.deal_number, deal_out.customer_exposure),
                                decision=decision_out(last, f.public_id), audit_event=audit_out(row))  # fmt: skip


async def add_legal_note(
    session: AsyncSession, user: CurrentUser, public_id: str, body: s.LegalNoteIn
) -> s.SaveDecisionResult:
    """A legal reviewer's note on a finding escalated to legal. It never changes the status (only a compliance officer
    decides); it goes in the decision history and the audit chain, and the person who escalated is notified."""
    f, deal = await _finding(session, user, public_id, lock=True)
    if not user.can(Action.ADD_LEGAL_NOTE, deal.dealer_id):
        raise Forbidden("Only a legal reviewer can add a legal note.")
    if f.status != "escalated":
        raise ValidationFailed("A legal note goes on a finding that has been escalated for legal review.")
    note = body.note.strip()
    if not note:
        raise ValidationFailed("Write the legal note first.")
    now = clock.now()
    review = FindingReview(id=new_id(), finding_id=f.id, dealer_group_id=f.dealer_group_id, reviewer_id=user.id,
                           decision="legal_note", note=note, created_at=now)  # fmt: skip
    session.add(review)
    row = await audit.append(session, audit.AuditEntry(
        action="Legal note added", actor_type="user", actor_id=str(user.id), dealer_group_id=f.dealer_group_id,
        entity_type="finding", entity_id=f.id, before={"status": f.status}, after={"status": f.status, "note": note}))  # fmt: skip
    escalated_by = (await session.execute(
        select(FindingReview.reviewer_id).where(FindingReview.finding_id == f.id, FindingReview.decision == "escalated")
        .order_by(FindingReview.created_at.desc()).limit(1))).scalar_one_or_none()  # fmt: skip
    if escalated_by is not None and escalated_by != user.id:
        session.add(Notification(
            id=new_id(), dealer_group_id=f.dealer_group_id, user_id=escalated_by, kind="finding_escalated",
            title=f"{user.display_name} added a legal note on {f.public_id}",
            body=f"{deal.deal_number} · {f.title}. Note: {note}", link=f"/findings/{f.public_id}", created_at=now))  # fmt: skip
    await session.flush()
    deal_out = (await _deal_map(session, {deal.id}))[deal.id]
    return s.SaveDecisionResult(finding=finding_out(f, deal.deal_number, deal_out.customer_exposure),
                                decision=decision_out(review, f.public_id), audit_event=audit_out(row))  # fmt: skip


# --- notifications -------------------------------------------------------------------------------------


def _notification_out(n: Notification) -> s.NotificationOut:
    return s.NotificationOut(id=str(n.id), kind=NOTIFICATION_KIND.get(n.kind, "system"),
                             title=n.title, body=n.body or "", created_at=n.created_at, read=n.read_at is not None,
                             href=n.link or "/")  # fmt: skip


async def list_notifications(
    session: AsyncSession, user: CurrentUser, limit: int = 50
) -> list[s.NotificationOut]:
    rows = (await session.execute(select(Notification).where(or_(Notification.user_id.is_(None), Notification.user_id == user.id))
                                  .order_by(Notification.created_at.desc()).limit(limit))).scalars().all()  # fmt: skip
    return [_notification_out(n) for n in rows]


async def mark_notification(
    session: AsyncSession, user: CurrentUser, notification_id: UUID, read: bool
) -> s.NotificationOut:
    n = await session.get(Notification, notification_id)
    if n is None or (n.user_id is not None and n.user_id != user.id):
        raise NotFound("Notification not found.")
    n.read_at = clock.now() if read else None
    return _notification_out(n)


async def mark_all_read(session: AsyncSession, user: CurrentUser) -> int:
    rows = (await session.execute(select(Notification).where(Notification.read_at.is_(None),
                                  or_(Notification.user_id.is_(None), Notification.user_id == user.id)))).scalars().all()  # fmt: skip
    now = clock.now()
    for n in rows:
        n.read_at = now
    return len(rows)


# --- dashboard -------------------------------------------------------------------------------------------


def _day(at: datetime) -> date:
    return at.astimezone(PT).date()


def _kpis(
    findings: Sequence[Finding],
    reviews: dict[UUID, datetime],
    scanned: int,
    start: datetime,
    end: datetime,
    paths: dict[UUID, str | None] | None = None,
    seen: dict[UUID, datetime] | None = None,
) -> s.DashboardKpis:
    """Open counts as of `end`; decision times for findings decided in [start, end). A finding counts from when its
    deal change happened (`seen`), not from when a detector run stored it."""
    at = seen or {}
    live = [f for f in findings if at.get(f.id, f.created_at) < end and (f.resolved_at is None or f.resolved_at >= end)
            and f.status not in ("auto_resolved",)]  # fmt: skip
    minutes = [(reviews[f.id] - f.created_at).total_seconds() / 60 for f in findings
               if f.id in reviews and start <= reviews[f.id] < end]  # fmt: skip
    # Net: per deal, findings on the same dollars counted once (app/review/exposure.py), then summed across deals.
    per_deal: dict[UUID, list[Claim]] = defaultdict(list)
    for f in live:
        per_deal[f.deal_id].append(
            Claim(f.public_id, (paths or {}).get(f.rule_version_id), f.exposure_usd or Decimal("0"))
        )
    return s.DashboardKpis(
        open_findings=len(live), high_severity_open=sum(1 for f in live if f.severity in ("high", "critical")),
        refund_exposure=sum((f.exposure_usd or Decimal("0") for f in live), Decimal("0")),
        net_refund_exposure=sum((net_exposure(c).net for c in per_deal.values()), Decimal("0")),
        median_decision_minutes=round(statistics.median(minutes), 1) if minutes else 0.0, deals_scanned=scanned,
    )  # fmt: skip


async def dashboard(
    session: AsyncSession, user: CurrentUser, dealer_id: UUID | None, range_: str
) -> s.DashboardSummary:
    days = 7 if range_ == "7d" else 30
    deal_q = _scoped(select(Deal), user)
    if dealer_id:
        deal_q = deal_q.where(Deal.dealer_id == dealer_id)
    deals = {d.id: d for d in (await session.execute(deal_q)).scalars()}
    last_at = (
        await session.execute(
            select(func.max(DealEvent.occurred_at)).where(DealEvent.deal_id.in_(list(deals)))
        )
    ).scalar()
    as_of = _day(last_at) if last_at else _day(clock.now())
    end = datetime.combine(as_of + timedelta(days=1), datetime.min.time(), tzinfo=PT)
    start, prev_start = end - timedelta(days=days), end - timedelta(days=2 * days)
    findings = (
        (await session.execute(select(Finding).where(Finding.deal_id.in_(list(deals))))).scalars().all()
    )
    # Where each rule version's dollars come from, for the net exposure (one row per rule version).
    version_ids = list({f.rule_version_id for f in findings})
    path_rows = await session.execute(
        select(RuleVersion.id, RuleVersion.definition["exposure"]["path"].astext).where(
            RuleVersion.id.in_(version_ids)
        )
    )
    paths: dict[UUID, str | None] = {rid: path for rid, path in path_rows.tuples()}
    # When each finding's deal change happened: the first event of its version_to. A seed or a rule activation stores
    # many findings at once; counting them by that run would pile a month of deals onto one day.
    happened: dict[tuple[UUID, int], datetime] = {}
    for deal_id, version_no, first_at in (await session.execute(
            select(DealVersion.deal_id, DealVersion.version_no, func.min(DealEvent.occurred_at))
            .join(DealEvent, DealEvent.id == DealVersion.event_id)
            .where(DealVersion.deal_id.in_(list(deals))).group_by(DealVersion.deal_id, DealVersion.version_no))).tuples():  # fmt: skip
        happened[(deal_id, version_no)] = first_at
    seen = {
        f.id: min(f.created_at, happened.get((f.deal_id, f.version_to), f.created_at))
        if f.version_to is not None
        else f.created_at
        for f in findings
    }
    first_review: dict[UUID, datetime] = {}
    for fid, at in (await session.execute(select(FindingReview.finding_id, func.min(FindingReview.created_at))
                                          .group_by(FindingReview.finding_id))).tuples():  # fmt: skip
        first_review[fid] = at
    activity: dict[date, set[UUID]] = defaultdict(set)
    for deal_id, at in (await session.execute(select(DealEvent.deal_id, DealEvent.occurred_at)
                                              .where(DealEvent.deal_id.in_(list(deals)), DealEvent.occurred_at >= prev_start))).tuples():  # fmt: skip
        activity[_day(at)].add(deal_id)

    def scanned(a: datetime, b: datetime) -> int:
        return len({d for day, ids in activity.items() if _day(a) <= day < _day(b) for d in ids})

    by_day = {
        as_of - timedelta(days=i): s.DayCount(date=(as_of - timedelta(days=i)).isoformat())
        for i in range(days)
    }
    for f in findings:
        slot = by_day.get(_day(seen[f.id]))
        if slot is not None:
            setattr(slot, f.severity, getattr(slot, f.severity) + 1)
    live = [f for f in findings if f.status in lifecycle.LIVE]
    dealers = {d.id: d for d in (await session.execute(select(Dealer))).scalars()}
    by_dealer: dict[UUID, list[Finding]] = defaultdict(list)
    for f in live:
        by_dealer[deals[f.deal_id].dealer_id].append(f)
    top_q = _scoped(select(DealCurrent, Deal).join(Deal, Deal.id == DealCurrent.deal_id), user)
    if dealer_id:
        top_q = top_q.where(Deal.dealer_id == dealer_id)
    top = (
        (await session.execute(top_q.order_by(DealCurrent.priority_score.desc().nulls_last()).limit(5)))
        .tuples()
        .all()
    )
    titles = {f.rule_key: f.title for f in live}
    # Net per rooftop: each deal's open findings counted once (as in the KPI), then summed per rooftop.
    claims: dict[UUID, list[Claim]] = defaultdict(list)
    for f in live:
        claims[f.deal_id].append(
            Claim(f.public_id, paths.get(f.rule_version_id), f.exposure_usd or Decimal("0"))
        )
    net_by_dealer: dict[UUID, Decimal] = defaultdict(Decimal)
    for deal_id, c in claims.items():
        net_by_dealer[deals[deal_id].dealer_id] += net_exposure(c).net
    scope = user.dealer_scope(Action.READ)
    return s.DashboardSummary(
        range=range_,
        dealer_id=str(dealer_id) if dealer_id else "all",
        as_of=as_of.isoformat(),
        kpis=_kpis(findings, first_review, scanned(start, end), start, end, paths, seen),
        previous=_kpis(findings, first_review, scanned(prev_start, start), prev_start, start, paths, seen),
        scanned_series=[
            {"date": d.isoformat(), "scanned": len(activity.get(d, set()))} for d in sorted(by_day)
        ],
        findings_by_day=[by_day[d] for d in sorted(by_day)],
        findings_by_severity=[
            {"severity": sev, "count": sum(1 for f in live if f.severity == sev)}
            for sev in ("critical", "high", "medium", "low")
        ],
        findings_by_type=[
            {"type": frontend_type(k), "label": titles.get(k, k), "count": n}
            for k, n in Counter(f.rule_key for f in live).most_common()
        ],
        exposure_by_dealer=[
            {
                "dealer_id": str(k),
                "dealer_name": dealers[k].name if k in dealers else "",
                "refund_exposure": float(sum((f.exposure_usd or Decimal(0) for f in v), Decimal(0))),
                "net_refund_exposure": float(net_by_dealer[k]),
                "open_findings": len(v),
            }
            for k, v in by_dealer.items()
        ],
        top_deals=await deals_out(session, list(top)),
        scope_dealers=sorted(dealers[d].name for d in scope if d in dealers) if scope is not None else [],
    )


__all__ = ["DECISION_TO_ACTION", "dashboard", "decide", "get_finding", "list_findings", "list_notifications",
           "mark_all_read", "mark_notification"]  # fmt: skip
