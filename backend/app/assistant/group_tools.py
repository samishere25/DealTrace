"""Read-only tools for the group assistant ("Ask DealTrace", every page): the whole dealer group the user can see,
not one deal. Same contract as app/assistant/tools.py: the dealtrace_assistant role (SELECT only), the user's dealer
scope, compact JSON of at most 50 rows and 4,000 characters. The rule and law tools are shared with the deal assistant.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.assistant.tools import (
    MAX_ROWS,
    Ctx,
    Tool,
    compact,
    get_deal,
    get_finding_evidence,
    get_rule_citations,
    lookup_rule,
    plain_id,
    search_law_sections,
)
from app.auth.permissions import Action
from app.events.models import Deal
from app.review import service as review
from app.review.models import Finding
from app.tenancy.models import Dealer

STATUSES = ("Open", "In review", "Escalated", "Resolved", "Dismissed")
SEVERITIES = ("critical", "high", "medium", "low")
LIVE_STATUSES = ["Open", "In review"]  # in review includes escalated


def _row(f: Any, user_id: str) -> dict[str, Any]:
    return {"id": f.id, "deal": f.deal_id, "title": f.title, "label": f.label, "severity": f.severity,
            "status": f.status, "refund_exposure": f.refund_exposure, "rooftop": f.dealer_name,
            "customer": f.customer_display, "vehicle": f.vehicle_label,
            "assigned_to_you": f.assignee_id == user_id}  # fmt: skip


async def _findings(ctx: Ctx, *, status: list[str] | None, severity: list[str] | None, dealer_id: UUID | None,
                    assignee_id: UUID | None, q: str | None, sort: str, limit: int) -> dict[str, Any]:  # fmt: skip
    page = await review.list_findings(ctx.session, ctx.user, status=status, severity=severity, types=None,
                                      dealer_id=dealer_id, deal_id=None, assignee_id=assignee_id, min_refund=None,
                                      q=q or None, sort=sort, direction="desc", page=1,
                                      page_size=max(1, min(limit, MAX_ROWS)))  # fmt: skip
    rows = [_row(f, str(ctx.user.id)) for f in page.items]
    return {
        "total_matching": page.total,
        "shown": len(rows),
        "counts": page.counts.model_dump(),
        "findings": rows,
    }


async def _rooftop(ctx: Ctx, name: str) -> UUID | str | None:
    """The dealer id for a rooftop name (part of the name is enough), an error text, or None for every rooftop."""
    if not name.strip():
        return None
    rows = (
        (await ctx.session.execute(select(Dealer).where(Dealer.name.ilike(f"%{name.strip()}%"))))
        .scalars()
        .all()
    )
    if not rows:
        return f"no rooftop named {name}"
    if len(rows) > 1:
        return f"more than one rooftop matches {name}: " + ", ".join(d.name for d in rows)
    dealer_id: UUID = rows[0].id
    return dealer_id


async def get_overview(ctx: Ctx, range: str = "30d") -> str:
    """The dashboard numbers for the user's scope: open findings, refund exposure, the previous period, findings by
    type, exposure by rooftop and the top deals by priority."""
    d = await review.dashboard(ctx.session, ctx.user, None, "7d" if range == "7d" else "30d")
    return compact({"range": d.range, "as_of": d.as_of, "now": d.kpis.model_dump(mode="json"),
                    "previous_period": d.previous.model_dump(mode="json"),
                    "findings_by_type": d.findings_by_type[:8], "exposure_by_rooftop": d.exposure_by_dealer,
                    "top_deals": [{"deal": t.id, "customer": t.customer_display, "status": t.status,
                                   "vehicle": f"{t.vehicle.year} {t.vehicle.make} {t.vehicle.model}",
                                   "open_findings": t.open_findings, "refund_exposure_net": t.net_refund_exposure,
                                   "refund_exposure_upper_bound": t.refund_exposure,
                                   "risk_score": t.risk_score} for t in d.top_deals]})  # fmt: skip


async def search_findings(ctx: Ctx, status: str = "Open", severity: str = "", rooftop: str = "", query: str = "",
                          sort: str = "priority", limit: int = 10) -> str:  # fmt: skip
    """Findings across the group, highest priority first."""
    statuses = [s for s in STATUSES if s.lower() == status.strip().lower()] or (
        None if status.strip().lower() in ("", "all", "any") else LIVE_STATUSES
    )
    severities = [s for s in SEVERITIES if s == severity.strip().lower()] or None
    dealer = await _rooftop(ctx, rooftop)
    if isinstance(dealer, str):
        return compact({"error": dealer})
    sort_key = sort if sort in ("priority", "refund_exposure", "severity", "detected_at") else "priority"
    return compact(await _findings(ctx, status=statuses, severity=severities, dealer_id=dealer, assignee_id=None,
                                   q=query, sort=sort_key, limit=limit))  # fmt: skip


async def my_work(ctx: Ctx) -> str:
    """Findings assigned to the user that are still open or in review (escalations to them included)."""
    return compact(await _findings(ctx, status=LIVE_STATUSES, severity=None, dealer_id=None, assignee_id=ctx.user.id,
                                   q=None, sort="priority", limit=MAX_ROWS))  # fmt: skip


async def get_deal_summary(ctx: Ctx, deal_number: str) -> str:
    """One deal by its number (DT-10482): status, vehicle, exposure, latest terms."""
    return await get_deal(replace(ctx, deal_id=plain_id(deal_number)))


async def get_finding(ctx: Ctx, finding_id: str) -> str:
    """One finding by its id (F-2291), anywhere in the user's scope, with its deal, evidence and decisions."""
    q = (
        select(Deal.deal_number)
        .join(Finding, Finding.deal_id == Deal.id)
        .where(Finding.public_id == plain_id(finding_id))
    )
    scope = ctx.user.dealer_scope(Action.READ)
    if scope is not None:
        q = q.where(Deal.dealer_id.in_(scope))
    deal_number = (await ctx.session.execute(q)).scalars().first()
    if deal_number is None:
        return compact({"error": f"no finding {finding_id} that you can see"})
    return await get_finding_evidence(replace(ctx, deal_id=deal_number), finding_id)


GROUP_TOOLS: tuple[Tool, ...] = (
    Tool("get_overview", "Reading the dashboard", get_overview,
         "Group numbers now and in the previous period (range: 7d or 30d)."),
    Tool("search_findings", "Searching findings", search_findings,
         "Findings by status (Open, In review, Escalated, Resolved, Dismissed, all), severity, rooftop name, "
         "query text and sort (priority, refund_exposure, severity, detected_at)."),
    Tool("my_work", "Reading your queue", my_work, "Open findings assigned to the user."),
    Tool("get_deal_summary", "Reading deal", get_deal_summary, "One deal (deal_number, e.g. DT-10482)."),
    Tool("get_finding", "Reading finding", get_finding, "One finding with evidence and decisions (finding_id)."),
    Tool("lookup_rule", "Looking up rule", lookup_rule, "Rule version and summary (rule_key)."),
    Tool("get_rule_citations", "Reading the law", get_rule_citations,
         "Verified quotes, sections and official links (rule_key)."),
    Tool("search_law_sections", "Searching the law", search_law_sections,
         "Top 5 sections of documents in force (query)."),
)  # fmt: skip
GROUP_BY_NAME = {t.name: t for t in GROUP_TOOLS}


def group_label(name: str, args: dict[str, Any] | None = None) -> str:
    t = GROUP_BY_NAME.get(name)
    if t is None:
        return name
    a = args or {}
    if name == "lookup_rule" and a.get("rule_key"):
        return f"Looking up {a['rule_key']}"
    if name == "get_deal_summary" and a.get("deal_number"):
        return f"Reading {a['deal_number']}"
    if name == "get_finding" and a.get("finding_id"):
        return f"Reading {a['finding_id']}"
    return t.label
