"""The agent guardrail's check, and the scripted demo agent.

An agent sends the menu it is about to offer; DealTrace dry-runs every active rule on it with the pre-sign guard
(app/presign/service.py: no finding, evaluation or deal event is written) and answers block, allow_with_warnings or
allow, with the cited text of each rule that fired. Every check is written to the hash-chained audit log as
AGENT_PRECHECK with actor type ai, so the chain shows each time an agent was stopped or let through.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agentguard.schemas import AgentCheckOut, DemoOut, DemoStep, Reason
from app.core import clock
from app.core.errors import NotFound, ValidationFailed
from app.events.catalog import Coverage
from app.events.models import Deal
from app.presign import service as presign
from app.presign.schemas import DraftMenu, MenuProduct

DEMO_AGENT = "F&I menu agent (scripted demo)"
# What the scripted agent tries to add: a maintenance plan with oil changes, which an electric vehicle cannot use.
DEMO_PLAN = MenuProduct(
    product_type="MAINTENANCE", price=Decimal("899.00"), term_months=36,
    coverage=Coverage(oil_changes=True, description="Oil changes and multi-point inspections"),
)  # fmt: skip


def find_deal(session: Session, deal_number: str) -> Deal:
    """A deal of the caller's dealer group (row-level security scopes the session)."""
    number = deal_number.strip().upper()
    deal = session.execute(select(Deal).where(Deal.deal_number == number)).scalar_one_or_none()
    if deal is None:
        raise NotFound(f"No deal {number}.")
    return deal


def check(session: Session, deal: Deal, menu: DraftMenu | None, agent: str) -> AgentCheckOut:
    """An agent offers the menu now, so the rules in force today apply (not those of the deal's first day)."""
    result = presign.run(session, deal, menu, offered_at=clock.now())
    audit_hash = presign.record_agent_check(session, deal, agent, result)
    return AgentCheckOut(
        decision=presign.decision(result),
        deal_id=deal.deal_number, status=result.status,
        reasons=[Reason(rule_key=w.rule_key, level=w.level, title=w.title, label=w.label, document=w.document,
                        section=w.section, quote=w.quote, suggested_fix=w.suggested_fix) for w in result.warnings],
        figures=result.figures, rules_checked=result.rules_checked, menu=result.menu, audit_hash=audit_hash,
        agent=agent,
    )  # fmt: skip


def _money(v: Decimal) -> str:
    return f"${v:,.2f}"


def _verdict(out: AgentCheckOut) -> str:
    if out.decision == "allow":
        return f"ALLOW: {out.rules_checked} rules checked, none fired. The agent may offer this menu."
    first = out.reasons[0]
    head = "BLOCK" if out.decision == "block" else "ALLOW WITH WARNINGS"
    return f"{head}: {first.title} ({first.document} {first.section}). Fix: {first.suggested_fix}"


def demo(session: Session, deal: Deal) -> DemoOut:
    """The pitch demo: the agent adds an oil-change plan to an electric vehicle's menu, DealTrace blocks it with the
    cited law, the agent removes the plan, DealTrace allows the menu. Both checks go to the audit chain."""
    base = presign.current_menu(presign.load_events(session, deal.id))
    others = [p for p in base.products if p.product_type != DEMO_PLAN.product_type]
    if len(others) >= 6:
        raise ValidationFailed("This deal's menu is full; pick a deal with fewer products.")
    proposed = base.model_copy(update={"products": [*others, DEMO_PLAN]})
    first = check(session, deal, proposed, DEMO_AGENT)
    steps = [
        DemoStep(
            step=1,
            actor="agent",
            text=f"Prepares the menu for {deal.deal_number} and adds a maintenance plan "
            f"with oil changes for {_money(DEMO_PLAN.price)}, then asks DealTrace before offering it.",
        ),
        DemoStep(step=2, actor="dealtrace", text=_verdict(first), check=first),
    ]
    if first.decision == "allow":
        steps.append(DemoStep(step=3, actor="agent", text="Nothing to fix, so the menu is offered as it is."))
        return DemoOut(deal_id=deal.deal_number, agent=DEMO_AGENT, steps=steps)
    fixed = base.model_copy(update={"products": others})
    second = check(session, deal, fixed, DEMO_AGENT)
    steps += [
        DemoStep(
            step=3,
            actor="agent",
            text="Applies the suggested fix: removes the maintenance plan and asks again.",
        ),
        DemoStep(step=4, actor="dealtrace", text=_verdict(second), check=second),
    ]
    return DemoOut(deal_id=deal.deal_number, agent=DEMO_AGENT, steps=steps)
