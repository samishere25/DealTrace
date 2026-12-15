"""Approved read-only assistant tools (spec 12.4). Every tool runs on a session of the dealtrace_assistant role (SELECT
only) with the caller's dealer group, and returns compact JSON of at most 50 rows and 4,000 characters."""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.analysis import service as analysis
from app.auth.deps import CurrentUser
from app.events import service as events_service
from app.regwatch.models import DocumentSection, DocumentVersion, LegalDocument
from app.review import service as review
from app.review.models import Finding, FindingReview
from app.review.views import decision_out, finding_out
from app.rules.models import Rule, RuleCitation, RuleVersion

MAX_ROWS, MAX_CHARS = 50, 4000
IN_FORCE = ("operative", "effective", "adopted")


def compact(data: Any) -> str:
    """JSON with no spaces, lists cut to 50 rows, the whole cut to 4,000 characters (and marked when cut)."""

    def trim(v: Any) -> Any:
        if isinstance(v, list):
            return [trim(x) for x in v[:MAX_ROWS]] + (["…cut at 50 rows"] if len(v) > MAX_ROWS else [])
        if isinstance(v, dict):
            return {k: trim(x) for k, x in v.items()}
        return v

    text = json.dumps(trim(data), separators=(",", ":"), default=str, ensure_ascii=False)
    return text if len(text) <= MAX_CHARS else text[: MAX_CHARS - 20] + '…","cut":true}'


@dataclass(frozen=True)
class Ctx:
    session: AsyncSession
    user: CurrentUser
    deal_id: str


ToolFn = Callable[..., Awaitable[str]]

# The model sometimes writes F\u20112292 or DT\u201110482 with a Unicode hyphen; the ids in the database use "-".
_HYPHENS = re.compile("[\u2010-\u2015\u2212]")


def plain_id(raw: str) -> str:
    """An id the model passed (F-2292, DT-10482), with stray spaces and Unicode hyphens made plain."""
    return _HYPHENS.sub("-", raw).strip().upper()


async def get_deal(ctx: Ctx) -> str:
    d = await events_service.get_deal(ctx.session, ctx.user, ctx.deal_id)
    v = d.versions[-1] if d.versions else None
    return compact({"id": d.id, "status": d.status, "customer": d.customer_display, "vehicle": d.vehicle.model_dump(mode="json"),
                    "current_version": d.current_version, "open_findings": d.open_findings,
                    "refund_exposure_upper_bound": d.refund_exposure, "refund_exposure_net": d.net_refund_exposure,
                    "exposure_pools": [p.model_dump(mode="json") for p in d.exposure_pools],
                    "exposure_note": "Net counts each dollar once: findings that claim the same money share one pool. "
                                     "The upper bound adds every open finding's refund.",
                    "customer_exposure": d.customer_exposure,
                    "latest": v.model_dump(mode="json") if v else None})  # fmt: skip


async def get_timeline(ctx: Ctx) -> str:
    events = await events_service.deal_events(ctx.session, ctx.user, ctx.deal_id)
    return compact([{"seq": e.seq, "type": e.event_type, "at": e.timestamp, "actor": e.actor_id, "reason": e.reason,
                     "version": e.version_after, "field": e.field, "old": e.old_value, "new": e.new_value} for e in events])  # fmt: skip


async def get_diff(ctx: Ctx, from_version: int = 1, to_version: int | None = None) -> str:
    d = await analysis.diff(ctx.session, ctx.user, ctx.deal_id, from_version, to_version)
    return compact(d.model_dump(mode="json", by_alias=True))


async def get_findings(ctx: Ctx) -> str:
    page = await review.list_findings(ctx.session, ctx.user, status=None, severity=None, types=None, dealer_id=None,
                                      deal_id=ctx.deal_id, assignee_id=None, min_refund=None, q=None, sort="priority",
                                      direction="desc", page=1, page_size=MAX_ROWS)  # fmt: skip
    return compact([{"id": f.id, "rule_key": f.rule_key, "title": f.title, "label": f.label, "lane": f.lane,
                     "severity": f.severity, "status": f.status, "priority_score": f.priority_score,
                     "refund_exposure": f.refund_exposure, "versions": [f.version_from, f.version_to]} for f in page.items])  # fmt: skip


async def get_finding_evidence(ctx: Ctx, finding_id: str) -> str:
    """One finding of this deal with its evidence and recorded decisions. Reads only the finding and its reviews (no
    people records), and never records that evidence was viewed: only the reviewer's own view counts (spec 8.3)."""
    _, deal = await events_service.visible_deal(ctx.session, ctx.user, ctx.deal_id)
    f = (await ctx.session.execute(select(Finding).where(Finding.deal_id == deal.id, Finding.public_id == plain_id(finding_id))
                                   )).scalars().first()  # fmt: skip
    if f is None:
        return compact({"error": f"no finding {finding_id} on {ctx.deal_id}"})
    out = finding_out(f, deal.deal_number, f.exposure_usd or Decimal("0"))
    reviews = (await ctx.session.execute(select(FindingReview).where(FindingReview.finding_id == f.id)
                                         .order_by(FindingReview.created_at))).scalars().all()  # fmt: skip
    return compact({"id": out.id, "rule_key": out.rule_key, "label": out.label, "title": out.title,
                    "explanation": out.explanation, "status": out.status, "severity": out.severity,
                    "evidence": [e.model_dump() for e in out.evidence], "score_breakdown": out.score_breakdown,
                    "decisions": [decision_out(r, f.public_id).model_dump(mode="json") for r in reviews]})  # fmt: skip


async def get_benefit_checks(ctx: Ctx) -> str:
    checks = await analysis.benefit(ctx.session, ctx.user, ctx.deal_id)
    return compact([c.model_dump(mode="json") for c in checks])


async def _version(session: AsyncSession, rule_key: str) -> tuple[Rule, RuleVersion] | None:
    rule = (await session.execute(select(Rule).where(Rule.rule_key == rule_key))).scalars().first()
    if rule is None:
        return None
    v = (await session.execute(select(RuleVersion).where(RuleVersion.rule_id == rule.id)
                               .order_by((RuleVersion.status == "active").desc(), RuleVersion.version_no.desc()))).scalars().first()  # fmt: skip
    return (rule, v) if v else None


async def lookup_rule(ctx: Ctx, rule_key: str) -> str:
    found = await _version(ctx.session, rule_key)
    if found is None:
        return compact({"error": f"no rule {rule_key}"})
    rule, v = found
    d = v.definition
    return compact({"rule_key": rule.rule_key, "title": rule.title, "version": v.version_no, "status": v.status,
                    "effective_from": v.effective_from, "effective_to": v.effective_to, "summary": d.get("summary"),
                    "lane": "policy" if rule.jurisdiction == "POLICY" else "law", "label": d.get("finding", {}).get("label"),
                    "not_checkable": d.get("not_checkable", [])})  # fmt: skip


async def get_rule_citations(ctx: Ctx, rule_key: str) -> str:
    found = await _version(ctx.session, rule_key)
    if found is None:
        return compact({"error": f"no rule {rule_key}"})
    _, v = found
    rows = (await ctx.session.execute(
        select(RuleCitation, DocumentSection, LegalDocument).join(DocumentSection, DocumentSection.id == RuleCitation.section_id)
        .join(DocumentVersion, DocumentVersion.id == RuleCitation.document_version_id)
        .join(LegalDocument, LegalDocument.id == DocumentVersion.document_id).where(RuleCitation.rule_version_id == v.id))).tuples().all()  # fmt: skip
    return compact([{"section": s.section_ref, "document": d.citation or d.external_id, "status": d.legal_status,
                     "official_url": d.official_url, "verification": c.verification,
                     "quote": c.quoted_text if c.verification == "verified" else None} for c, s, d in rows])  # fmt: skip


async def search_law_sections(ctx: Ctx, query: str) -> str:
    """Top 5 sections of documents in force whose text contains the query words (pgvector when embeddings and a key
    exist is a later improvement; keyword match keeps the tool offline)."""
    words = [w for w in query.lower().split() if len(w) > 3][:6]
    if not words:
        return compact([])
    cond = or_(*[DocumentSection.text.ilike(f"%{w}%") for w in words])
    rows = (await ctx.session.execute(
        select(DocumentSection, LegalDocument).join(DocumentVersion, DocumentVersion.id == DocumentSection.document_version_id)
        .join(LegalDocument, LegalDocument.id == DocumentVersion.document_id)
        .where(cond, LegalDocument.legal_status.in_(IN_FORCE)).limit(200))).tuples().all()  # fmt: skip
    ranked = sorted(rows, key=lambda r: (-sum(w in r[0].text.lower() for w in words), len(r[0].text)))[:5]
    return compact([{"section": s.section_ref, "document": d.citation or d.external_id, "text": s.text[:600],
                     "official_url": d.official_url} for s, d in ranked])  # fmt: skip


@dataclass(frozen=True)
class Tool:
    name: str
    label: str
    fn: ToolFn
    description: str


TOOLS: tuple[Tool, ...] = (
    Tool("get_deal", "Reading deal", get_deal, "Current deal summary."),
    Tool("get_timeline", "Reading timeline", get_timeline, "Events with time, actor and reason."),
    Tool(
        "get_diff",
        "Comparing versions",
        get_diff,
        "Semantic diff between two versions (from_version, to_version).",
    ),
    Tool("get_findings", "Checking findings", get_findings, "Findings with status, label and score."),
    Tool(
        "get_finding_evidence",
        "Reading evidence",
        get_finding_evidence,
        "Evidence for one finding (finding_id).",
    ),
    Tool(
        "get_benefit_checks",
        "Checking add-on benefit",
        get_benefit_checks,
        "GAP and VSC simulation results with assumptions.",
    ),
    Tool("lookup_rule", "Looking up rule", lookup_rule, "Rule version and summary (rule_key)."),
    Tool(
        "get_rule_citations",
        "Reading the law",
        get_rule_citations,
        "Verified quotes, sections and official links (rule_key).",
    ),
    Tool(
        "search_law_sections",
        "Searching the law",
        search_law_sections,
        "Top 5 sections of documents in force (query).",
    ),
)
BY_NAME = {t.name: t for t in TOOLS}


def label_for(name: str, args: dict[str, Any] | None = None) -> str:
    t = BY_NAME.get(name)
    if t is None:
        return name
    if name == "lookup_rule" and args and args.get("rule_key"):
        return f"Looking up {args['rule_key']}"
    return t.label
