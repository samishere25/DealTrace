"""The pre-signing guard (a dry run, nothing about the deal is stored).

The deal's own events up to its first TERMS_ACCEPTED (or CONTRACT_SIGNED) are the starting point. The draft menu is
applied on top as catalog events (menu presented, disclosures, products, APR, term and down payment changes), then a
hypothetical TERMS_ACCEPTED. Every active rule runs on that in memory, exactly as the findings pipeline would, but no
finding, evaluation or deal event is written. The router records the check in the hash-chained audit log
(PRECHECK_RUN, PRECHECK_RESOLVED, PRECHECK_OVERRIDDEN); a deal's event chain is never touched.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import service as audit
from app.audit.models import AuditLog
from app.core.errors import ValidationFailed
from app.events import catalog
from app.events.models import Deal, DealEvent
from app.events.projector import ProjectorEvent, replay
from app.finance.tax import rates_by_dealer_name
from app.presign.fixes import suggested_fix
from app.presign.schemas import DraftMenu, Figures, MenuProduct, Warning
from app.review.pipeline import live_rules
from app.rules import deal_context
from app.rules.evaluator import evaluate_card, params_of, select_version
from app.tenancy.models import Dealer

CUT_AT = ("TERMS_ACCEPTED", "CONTRACT_SIGNED")
DISCLOSURES = ("total_price", "addon_not_required", "total_of_payments", "lower_payment_warning")
PROVIDER = {"GAP": "ShieldPoint", "VSC": "DriveCare", "TIRE_WHEEL": "TreadSafe"}
CENT, MILLI = Decimal("0.01"), Decimal("0.001")
STEP = timedelta(seconds=30)


@dataclass
class Result:
    menu: DraftMenu
    recorded_disclosures: list[str]
    figures: Figures
    warnings: list[Warning]
    rules_checked: int
    terms_accepted_at: datetime | None
    red_keys: list[str] = field(default_factory=list)

    @property
    def status(self) -> str:
        if any(w.level == "red" for w in self.warnings):
            return "red"
        return "amber" if self.warnings else "green"


def load_events(session: Session, deal_id: UUID) -> list[ProjectorEvent]:
    rows = session.execute(
        select(DealEvent).where(DealEvent.deal_id == deal_id).order_by(DealEvent.seq)
    ).scalars()
    return [ProjectorEvent(e.seq, e.event_type, e.payload, e.occurred_at, str(e.id)) for e in rows]


def pre_sign(events: list[ProjectorEvent]) -> list[ProjectorEvent]:
    """The events before the terms were first accepted (all of them when they never were)."""
    cut = next((e.seq for e in events if e.event_type in CUT_AT), None)
    return [e for e in events if cut is None or e.seq < cut]


def _disclosures(events: list[ProjectorEvent]) -> list[str]:
    seen = {str(e.payload.get("disclosure_type")) for e in events if e.event_type == "DISCLOSURE_PRESENTED"}
    return [d for d in DISCLOSURES if d in seen]


def current_menu(events: list[ProjectorEvent]) -> DraftMenu:
    """The deal's menu as it stands now: its products, APR, term and down payment, and what was disclosed."""
    state = replay(events)[-1].state
    fin = state["finance"]
    if fin["apr"] is None or fin["term_months"] is None:
        raise ValidationFailed("This deal has no finance terms yet, so there is no menu to check.")
    products = [
        MenuProduct(
            product_type=p["product_type"], price=Decimal(p["price"]), term_months=p.get("term_months")
        )
        for p in state["products"].values()
    ]
    return DraftMenu(
        apr=Decimal(fin["apr"]), term_months=int(fin["term_months"]), down_payment=Decimal(fin["down_payment"]),
        products=products, disclosures=_disclosures(events),
        compares_lower_payment=any(e.event_type == "PRODUCT_MENU_PRESENTED" and e.payload.get("compares_lower_payment")
                                   for e in events),
    )  # fmt: skip


def simulate(
    events: list[ProjectorEvent], menu: DraftMenu, offered_at: datetime | None = None
) -> list[ProjectorEvent]:
    """Pre-sign events, then the draft menu as catalog events, then a hypothetical TERMS_ACCEPTED. With offered_at
    (an agent's check: the menu is offered now) the draft events start then, so the rules in force then apply."""
    pre = pre_sign(events)
    if not pre:
        raise ValidationFailed("The deal has no events before its terms were accepted.")
    state = replay(pre)[-1].state
    if state["vehicle_price"] is None:
        raise ValidationFailed("The deal has no vehicle price yet, so the menu cannot be checked.")
    templates = {e.payload["product_type"]: e.payload for e in events if e.event_type == "PRODUCT_ADDED"}
    out = list(pre)
    seq, at = pre[-1].seq, pre[-1].occurred_at
    if offered_at is not None and offered_at > at:
        at = offered_at

    def add(event_type: str, payload: dict[str, Any]) -> None:
        nonlocal seq, at
        seq, at = seq + 1, at + STEP
        out.append(
            ProjectorEvent(seq, event_type, catalog.normalise(event_type, payload), at, f"precheck-{seq}")
        )

    reason = menu.reason_code or None
    if menu.products or menu.compares_lower_payment:
        add("PRODUCT_MENU_PRESENTED", {
            "options": [{"product_type": p.product_type, "price": str(p.price.quantize(CENT)), "term_months": p.term_months}
                        for p in menu.products],
            "compares_lower_payment": menu.compares_lower_payment,
        })  # fmt: skip
    for d in menu.disclosures:
        if d not in _disclosures(pre):
            add("DISCLOSURE_PRESENTED", {"disclosure_type": d, "version": "v1", "acknowledged": True})
    have = {p["product_type"]: (pid, p) for pid, p in state["products"].items()}
    wanted = {p.product_type: p for p in menu.products}
    for ptype, (pid, _) in have.items():
        if ptype not in wanted:
            add("PRODUCT_REMOVED", {"product_id": pid, "reason_code": reason})
    for ptype, mp in wanted.items():
        price = str(mp.price.quantize(CENT))
        if ptype in have:
            pid, p = have[ptype]
            if Decimal(p["price"]) != mp.price:
                add(
                    "PRODUCT_PRICE_CHANGED",
                    {"product_id": pid, "from": p["price"], "to": price, "reason_code": reason},
                )
            continue
        tpl = templates.get(ptype, {})
        add("PRODUCT_ADDED", {
            "product_id": tpl.get("product_id") or f"P-PRE-{ptype}", "product_type": ptype,
            "provider": tpl.get("provider") or PROVIDER.get(ptype, "DriveCare"), "price": price,
            "dealer_cost": tpl.get("dealer_cost"), "term_months": mp.term_months or tpl.get("term_months"),
            "term_miles": tpl.get("term_miles"),
            "coverage": mp.coverage.model_dump(mode="json", exclude_none=True) if mp.coverage else tpl.get("coverage"),
            "consent": {"method": "e_signature", "captured_at": at.isoformat()},
        })  # fmt: skip
    fin = state["finance"]
    apr, down = str(menu.apr.quantize(MILLI)), str(menu.down_payment.quantize(CENT))
    if fin["apr"] is None or fin["term_months"] is None:
        add("FINANCE_TERMS_PROPOSED", {"apr": apr, "term_months": menu.term_months, "down_payment": down,
                                       "lender_ref": fin.get("lender_ref") or "PENDING"})  # fmt: skip
    else:
        if Decimal(fin["apr"]) != menu.apr:
            add("RATE_CHANGED", {"from": fin["apr"], "to": apr, "reason_code": reason})
        if int(fin["term_months"]) != menu.term_months:
            add(
                "TERM_CHANGED",
                {"from": int(fin["term_months"]), "to": menu.term_months, "reason_code": reason},
            )
        if Decimal(fin["down_payment"]) != menu.down_payment:
            add("DOWN_PAYMENT_CHANGED", {"from": fin["down_payment"], "to": down, "reason_code": reason})
    accepted = state["price_accepted"] or {}
    product_ids = [
        have[t][0] if t in have else (templates.get(t, {}).get("product_id") or f"P-PRE-{t}") for t in wanted
    ]
    add("TERMS_ACCEPTED", {
        "total_price": accepted.get("total_price") or state["vehicle_price"], "product_ids": product_ids,
        "apr": apr, "term_months": menu.term_months, "acceptance_method": "e_signature",
    })  # fmt: skip
    return out


def _num(v: str | None) -> Decimal | None:
    return Decimal(v) if v is not None else None


def run(session: Session, deal: Deal, menu: DraftMenu | None, offered_at: datetime | None = None) -> Result:
    """Dry-run every active rule on the draft menu. Reads only. offered_at: see simulate."""
    events = load_events(session, deal.id)
    if not events:
        raise ValidationFailed("This deal has no events yet.")
    menu = menu or current_menu(events)
    simulated = simulate(events, menu, offered_at)
    dealer = session.get(Dealer, deal.dealer_id)
    tax = rates_by_dealer_name().get(dealer.name if dealer else "", Decimal("0"))
    ctx, facts = deal_context.build(
        simulated, dealer_state=dealer.state_code if dealer else "CA", tax_rate=tax
    )
    provisional = simulated[-1].occurred_at.date()
    warnings: list[Warning] = []
    checked = 0
    for lr in live_rules(session, deal.dealer_group_id):
        try:
            probe = lr.card(lr.versions[-1])
            v = select_version(lr.versions, facts.basis_date(probe.applies_to.date_basis) or provisional)
            if v is None:
                continue
            card = lr.card(v)
        except ValidationError:  # a version whose definition is not a rule card cannot be dry-run
            continue
        ctx.params = params_of(card)
        r = evaluate_card(card, ctx, facts)
        checked += 1
        if r.result != "fire":
            continue
        cite = card.citations[0]
        warnings.append(Warning(
            rule_key=card.rule_key, rule_version=v.version_no, level="amber" if card.is_policy else "red",
            lane="policy" if card.is_policy else "law", severity=card.severity, title=r.title or card.title,
            label=card.finding.label, document=cite.document_external_id, section=cite.section_ref, quote=cite.quote,
            reason=r.explanation or card.summary, suggested_fix=suggested_fix(card.rule_key, card.category),
        ))  # fmt: skip
    order = {"red": 0, "amber": 1}
    sev = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    warnings.sort(key=lambda w: (order[w.level], sev.get(w.severity, 9), w.rule_key))
    c = ctx.computed
    figures = Figures(amount_financed=_num(c.get("amount_financed")), monthly_payment=_num(c.get("monthly_payment")),
                      total_of_payments=_num(c.get("total_of_payments")),
                      products_total=Decimal(c.get("products_total") or "0"))  # fmt: skip
    accepted = next((e.occurred_at for e in events if e.event_type in CUT_AT), None)
    return Result(menu, _disclosures(pre_sign(events)), figures, warnings, checked, accepted,
                  [w.rule_key for w in warnings if w.level == "red"])  # fmt: skip


# --- the audit trail --------------------------------------------------------------------------------------------------


def menu_sha(menu: DraftMenu) -> str:
    return hashlib.sha256(json.dumps(menu.model_dump(mode="json"), sort_keys=True).encode()).hexdigest()


def _last_run(session: Session, deal_id: UUID) -> AuditLog | None:
    return session.execute(
        select(AuditLog).where(AuditLog.entity_type == "deal", AuditLog.entity_id == deal_id,
                               AuditLog.action == "PRECHECK_RUN").order_by(AuditLog.at.desc(), AuditLog.id.desc()).limit(1)
    ).scalar_one_or_none()  # fmt: skip


def _entry(
    action: str, deal: Deal, actor_id: UUID | str, before: dict[str, Any] | None, after: dict[str, Any],
    actor_type: audit.ActorType = "user",
) -> audit.AuditEntry:  # fmt: skip
    return audit.AuditEntry(action=action, actor_type=actor_type, actor_id=str(actor_id), dealer_group_id=deal.dealer_group_id,
                            entity_type="deal", entity_id=deal.id, before=before, after=after)  # fmt: skip


def record_agent_check(session: Session, deal: Deal, agent: str, result: Result) -> str:
    """AGENT_PRECHECK for every check an AI agent asks for (actor type ai), repeated checks included: the chain shows
    each time an agent was stopped or let through. Returns the row's hash."""
    after = {"decision": decision(result), "status": result.status, "menu_sha256": menu_sha(result.menu),
             "rule_keys": [w.rule_key for w in result.warnings], "red": result.red_keys,
             "menu": result.menu.model_dump(mode="json")}  # fmt: skip
    row = audit.append_sync(session, _entry("AGENT_PRECHECK", deal, agent, None, after, actor_type="ai"))
    return row.hash


def decision(result: Result) -> str:
    """What an agent should do: block on a red (CARS Act) warning, allow with warnings on amber (policy), else allow."""
    return {"red": "block", "amber": "allow_with_warnings"}.get(result.status, "allow")


def record_run(session: Session, deal: Deal, actor_id: UUID, result: Result) -> list[str]:
    """PRECHECK_RUN when the menu or its warnings differ from the last logged run (the panel re-checks on every edit,
    so identical re-checks are not logged twice), and PRECHECK_RESOLVED for warnings that the change cleared."""
    keys = [w.rule_key for w in result.warnings]
    sha = menu_sha(result.menu)
    last = _last_run(session, deal.id)
    prev = (last.after or {}) if last else {}
    if last is not None and prev.get("menu_sha256") == sha and prev.get("rule_keys") == keys:
        return []
    logged = []
    after = {"status": result.status, "menu_sha256": sha, "rule_keys": keys, "red": result.red_keys,
             "menu": result.menu.model_dump(mode="json")}  # fmt: skip
    audit.append_sync(session, _entry("PRECHECK_RUN", deal, actor_id, None, after))
    logged.append("PRECHECK_RUN")
    cleared = [k for k in prev.get("rule_keys", []) if k not in keys]
    if cleared:
        audit.append_sync(session, _entry("PRECHECK_RESOLVED", deal, actor_id, {"rule_keys": prev.get("rule_keys", [])},
                                          {"resolved": cleared, "status": result.status, "menu_sha256": sha}))  # fmt: skip
        logged.append("PRECHECK_RESOLVED")
    return logged


MIN_REASON = 10


def accept(session: Session, deal: Deal, actor_id: UUID, result: Result, reason: str | None) -> str | None:
    """Accepting terms with red (CARS Act) warnings needs an override reason, logged as PRECHECK_OVERRIDDEN. Returns the
    override row's hash, or None when there was nothing to override."""
    record_run(session, deal, actor_id, result)
    if not result.red_keys:
        return None
    text = (reason or "").strip()
    if len(text) < MIN_REASON:
        raise ValidationFailed(
            f"{len(result.red_keys)} red (CARS Act) warning(s) are open. Give an override reason of at least "
            f"{MIN_REASON} characters to accept the terms anyway."
        )
    row = audit.append_sync(session, _entry("PRECHECK_OVERRIDDEN", deal, actor_id, {"red": result.red_keys}, {
        "reason": text, "red": result.red_keys, "status": result.status, "menu_sha256": menu_sha(result.menu)}))  # fmt: skip
    return row.hash
