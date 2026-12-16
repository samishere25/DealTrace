"""Phase 7 "Done when" against real Postgres: after the gold and policy cards are approved, the hero deal gets its
four policy findings and one CARS Act finding (F-2291 onwards: the menu compared a lower payment without the warning
of section 1784.41(d)),
decisions follow 8.3, and an auditor cannot decide."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable, Iterator
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session
from testcontainers.community.postgres import PostgresContainer

from app.audit.models import AuditLog
from app.auth.deps import CurrentUser
from app.core.config import get_settings
from app.core.db import new_id
from app.core.errors import Forbidden, InvalidTransition, ValidationFailed
from app.regwatch.replay import load_seed
from app.review.models import FINDING_LABEL, POLICY_FINDING_LABEL, Finding, Notification
from app.review.pipeline import evaluate_deal
from app.review.schemas import DecisionIn, LegalNoteIn
from app.rules import versioning
from app.rules.load_gold import load
from app.rules.models import RuleVersion
from tests.fixtures.hero import hero_events
from tests.integration.conftest import role_url

pytestmark = pytest.mark.integration
Engines = Callable[[str], Engine]
POLICY_HERO = {"DT.POLICY.ADDON_AFTER_TERMS_ACCEPTED", "DT.POLICY.PAYMENT_MASKING", "DT.POLICY.VSC_WARRANTY_OVERLAP",
               "DT.POLICY.RATE_CHANGE_NO_REASON"}  # fmt: skip
LAW_HERO = {"CA.CARS.LOWER_PAYMENT_WARNING"}
HERO = POLICY_HERO | LAW_HERO


def _store(key: str, data: bytes, mime: str) -> None:
    return None


@pytest.fixture(scope="module")
def world(engines: Engines, migrated: PostgresContainer) -> Iterator[dict[str, Any]]:
    ids = {
        "group": new_id(),
        "dealer": new_id(),
        "loader": new_id(),
        "officer": new_id(),
        "auditor": new_id(),
        "legal": new_id(),
    }
    with engines("owner").begin() as c:
        c.execute(
            text("INSERT INTO dealer_groups (id, name) VALUES (:g, 'Harborline Auto Group (pipeline)')"),
            {"g": ids["group"]},
        )
        c.execute(text("INSERT INTO dealers (id, dealer_group_id, name, city, state_code) "
                       "VALUES (:d, :g, 'Harborline Motors San Jose (pipeline)', 'San Jose', 'CA')"), {"d": ids["dealer"], "g": ids["group"]})  # fmt: skip
        for key, role in (
            ("loader", "compliance_officer"),
            ("officer", "compliance_officer"),
            ("auditor", "auditor"),
            ("legal", "legal_reviewer"),
        ):
            c.execute(text("INSERT INTO users (id, dealer_group_id, email, password_hash, display_name) "
                           "VALUES (:u, :g, :e, 'x', :n)"),
                      {"u": ids[key], "g": ids["group"], "e": f"{key}.pipeline@harborline.example", "n": key.title()})  # fmt: skip
            c.execute(text("INSERT INTO user_roles (id, user_id, role) VALUES (:i, :u, :r)"),
                      {"i": new_id(), "u": ids[key], "r": role})  # fmt: skip
    with Session(engines("owner")) as s, s.begin():
        load_seed(s, store=_store, embedder=None)
        load(s, loaded_by=ids["loader"], store=_store, replay_deals=True)
    # Approve with a second person (four-eyes) and activate what is in review.
    with Session(engines("owner")) as s, s.begin():
        for v in s.execute(select(RuleVersion).where(RuleVersion.status == "in_review")).scalars().all():
            versioning.transition(s, v, versioning.Request(to="approved", actor_id=ids["officer"]))
            versioning.transition(s, v, versioning.Request(to="active", today=date(2026, 12, 2)))
    os.environ["DATABASE_URL"] = role_url(migrated, "app")
    os.environ["DATABASE_URL_ASSISTANT"] = role_url(migrated, "assistant")
    get_settings.cache_clear()
    yield ids
    from app.core import db

    db._async_engines.clear()
    get_settings.cache_clear()


def _user(ids: dict[str, Any], key: str, role: str) -> CurrentUser:
    return CurrentUser(
        id=ids[key], dealer_group_id=ids["group"], email=f"{key}@x", display_name=key, grants=((role, None),)
    )


async def _ingest_hero(ids: dict[str, Any]) -> UUID:
    from app.core.db import tenant_session
    from app.events.store import NewEvent, append

    deal_id = None
    for i, (t, p, at) in enumerate(hero_events(str(ids["dealer"])), 1):
        ev = NewEvent(deal_number="DT-10482", event_type=t, payload=p, actor_type="dms", actor_id="SP-05", source="test",
                      idempotency_key=f"pipeline-hero-{i}", occurred_at=at)  # fmt: skip
        async with tenant_session(ids["group"]) as s:
            r = await append(s, ids["group"], ev)
            deal_id = r.event.deal_id
    assert deal_id is not None
    return deal_id


def _evaluate(engines: Engines, ids: dict[str, Any], deal_id: UUID) -> Any:
    with Session(engines("app")) as s, s.begin():
        s.execute(text("SELECT set_config('app.dealer_group_id', :g, true)"), {"g": str(ids["group"])})
        return evaluate_deal(s, deal_id)


def test_hero_findings_and_decisions(world: dict[str, Any], engines: Engines) -> None:
    deal_id = asyncio.run(_ingest_hero(world))
    first = _evaluate(engines, world, deal_id)
    assert len(first.opened) == len(HERO)
    again = _evaluate(engines, world, deal_id)
    assert again.opened == [] and sorted(again.refreshed) == sorted(first.opened)
    with Session(engines("owner")) as s:
        found = s.execute(select(Finding).where(Finding.deal_id == deal_id)).scalars().all()
        assert {f.rule_key for f in found} == HERO
        for f in found:
            assert (f.lane, f.label) == (
                ("policy", POLICY_FINDING_LABEL) if f.rule_key in POLICY_HERO else ("law", FINDING_LABEL)
            )
        assert all(f.public_id.startswith("F-") and int(f.public_id[2:]) >= 2291 for f in found)
        masking = next(f for f in found if f.rule_key == "DT.POLICY.PAYMENT_MASKING")
        cur = s.execute(
            text("SELECT open_findings, priority_score FROM deal_current WHERE deal_id = :d"), {"d": deal_id}
        ).one()
        assert cur.open_findings == len(HERO) and cur.priority_score is not None

    async def decide() -> None:
        from app.core.db import tenant_session
        from app.review import service

        officer, auditor = _user(world, "officer", "compliance_officer"), _user(world, "auditor", "auditor")
        async with tenant_session(world["group"]) as s:
            with pytest.raises(InvalidTransition, match="evidence"):
                await service.decide(s, officer, masking.public_id, DecisionIn(action="fix_before_funding"))
        async with tenant_session(world["group"]) as s:
            with pytest.raises(Forbidden):
                await service.decide(s, auditor, masking.public_id, DecisionIn(action="dismiss", note="x"))
        async with tenant_session(world["group"]) as s:
            detail = await service.get_finding(s, officer, masking.public_id)
            assert (
                detail.finding.lane == "policy" and detail.rule is not None and detail.rule.lane == "policy"
            )
        async with tenant_session(world["group"]) as s:
            out = await service.decide(s, officer, masking.public_id, DecisionIn(action="fix_before_funding"))
            assert (out.finding.status, out.finding.backend_status) == ("In review", "confirmed")
            assert out.audit_event.action == "Decision recorded: fix_before_funding"
        async with tenant_session(world["group"]) as s:
            out = await service.decide(
                s,
                officer,
                masking.public_id,
                DecisionIn(action="approve", note="Customer kept both products"),
            )
            assert (out.finding.status, out.finding.backend_status) == ("Resolved", "accepted")
        async with tenant_session(world["group"]) as s:
            page = await service.list_findings(s, officer, status="open", severity=None, types=None, dealer_id=None,
                                               deal_id="DT-10482", assignee_id=None, min_refund=None, q=None,
                                               sort="priority", direction="desc", page=1, page_size=25)  # fmt: skip
            assert page.counts.resolved == 1 and page.total == len(HERO) - 1

    asyncio.run(decide())


def test_escalation_goes_to_a_named_reviewer(world: dict[str, Any], engines: Engines) -> None:
    """Escalating names who it goes to: they become the assignee and get a notification; the note, sender, time and
    recipient are in the decision history and the audit row; the open finding's in_review step is not shown twice."""
    with Session(engines("owner")) as s:
        warning = s.execute(
            select(Finding).where(Finding.rule_key == "CA.CARS.LOWER_PAYMENT_WARNING")
        ).scalar_one()
    note = "Check whether the customer saw the total-cost warning before signing."
    legal = str(world["legal"])

    async def run() -> None:
        from app.core.db import tenant_session
        from app.review import service

        officer = _user(world, "officer", "compliance_officer")
        for target, action in (
            (str(world["auditor"]), "escalate"),
            (str(world["officer"]), "escalate"),
            (legal, "dismiss"),
        ):
            async with tenant_session(world["group"]) as s:
                with pytest.raises(ValidationFailed):
                    await service.decide(s, officer, warning.public_id,
                                         DecisionIn(action=action, note=note, escalate_to=target, reason_code="other"))  # type: ignore[arg-type]  # fmt: skip
        async with tenant_session(world["group"]) as s:
            out = await service.decide(
                s, officer, warning.public_id, DecisionIn(action="escalate", note=note, escalate_to=legal)
            )
            assert (out.finding.status, out.finding.backend_status, out.finding.assignee_id) == (
                "Escalated",
                "escalated",
                legal,
            )
            assert (out.decision.note, out.decision.escalated_to) == (note, legal)
        async with tenant_session(world["group"]) as s:
            detail = await service.get_finding(s, officer, warning.public_id)
            assert [(d.decision, d.note, d.escalated_to, d.actor_id) for d in detail.decisions] == [
                ("escalated", note, legal, str(world["officer"]))
            ]
            page = await service.list_findings(s, officer, status=["Escalated"], severity=None, types=None, dealer_id=None,
                                               deal_id="DT-10482", assignee_id=None, min_refund=None, q=None,
                                               sort="priority", direction="desc", page=1, page_size=25)  # fmt: skip
            assert page.counts.escalated == 1 and [f.id for f in page.items] == [warning.public_id]

    asyncio.run(run())
    with Session(engines("owner")) as s:
        sent = s.execute(select(Notification).where(Notification.user_id == world["legal"])).scalars().all()
        assert [(n.kind, n.link) for n in sent] == [("finding_escalated", f"/findings/{warning.public_id}")]
        assert note in (sent[0].body or "")
        row = s.execute(select(AuditLog).where(AuditLog.entity_id == warning.id)
                        .order_by(AuditLog.at.desc()).limit(1)).scalar_one()  # fmt: skip
        assert row.after is not None
        assert (row.after["note"], row.after["escalated_to"], row.after["escalated_to_name"]) == (
            note,
            legal,
            "Legal",
        )

    legal_note = "The warning was shown after signing; this needs the remedy under 1784.43."

    async def legal_review() -> None:
        from app.core.db import tenant_session
        from app.review import service

        officer = _user(world, "officer", "compliance_officer")
        reviewer = _user(world, "legal", "legal_reviewer")
        async with tenant_session(world["group"]) as s:
            with pytest.raises(Forbidden):
                await service.add_legal_note(s, officer, warning.public_id, LegalNoteIn(note=legal_note))
        async with tenant_session(world["group"]) as s:
            out = await service.add_legal_note(s, reviewer, warning.public_id, LegalNoteIn(note=legal_note))
            assert out.finding.backend_status == "escalated" and out.decision.action == "legal_note"
            assert out.audit_event.action == "Legal note added"
        async with tenant_session(world["group"]) as s:
            detail = await service.get_finding(s, officer, warning.public_id)
            assert [(d.decision, d.note) for d in detail.decisions][-1] == ("legal_note", legal_note)

    asyncio.run(legal_review())
    with Session(engines("owner")) as s:
        back = s.execute(select(Notification).where(Notification.user_id == world["officer"])).scalars().all()
        assert any(n.link == f"/findings/{warning.public_id}" and legal_note in (n.body or "") for n in back)


def test_every_assistant_tool_runs_on_the_read_only_role(world: dict[str, Any]) -> None:
    """Each of the nine tools, on the dealtrace_assistant role, for the hero deal: no permission error, and one
    failing tool does not stop the next (each runs in its own savepoint)."""
    import json

    from app.assistant import graph, tools
    from app.core.db import tenant_session

    async def run() -> dict[str, Any]:
        officer = _user(world, "officer", "compliance_officer")
        out: dict[str, Any] = {}
        async with tenant_session(world["group"], role="assistant") as ro:
            ctx = tools.Ctx(ro, officer, "DT-10482")
            findings = json.loads(await tools.BY_NAME["get_findings"].fn(ctx))
            fid, key = findings[0]["id"], findings[0]["rule_key"]
            args = {
                "get_diff": {"from_version": 1, "to_version": 2},
                "get_finding_evidence": {"finding_id": fid},
                "lookup_rule": {"rule_key": key},
                "get_rule_citations": {"rule_key": key},
                "search_law_sections": {"query": "add-on"},
            }
            for t in tools.TOOLS:
                async with ro.begin_nested():
                    out[t.name] = json.loads(await t.fn(ctx, **args.get(t.name, {})))
            evidence = out["get_finding_evidence"]
            assert evidence["id"] == fid and evidence["evidence"] and isinstance(evidence["decisions"], list)
            # a failing tool inside the agent's call path leaves the session usable for the next tool
            ex = graph.Exchange()
            backend_calls: list[str] = []

            class Probe:
                model = "probe"

                async def run(
                    self, system: str, question: str, call_tool: graph.CallTool, tools: Any = ()
                ) -> graph.AgentResult:
                    backend_calls.append(
                        await call_tool("get_finding_evidence", {"finding_id": "F-0", "bad": 1})
                    )
                    backend_calls.append(await call_tool("get_deal", {}))
                    return graph.AgentResult("Done.", self.model)

                async def rephrase(self, system: str, text: str) -> graph.AgentResult:
                    return graph.AgentResult(text, self.model)

            async for _ in graph.answer("Check the deal.", ctx, Probe(), mode="off", exchange=ex):
                pass
            assert (
                "error" in json.loads(backend_calls[0]) and json.loads(backend_calls[1])["id"] == "DT-10482"
            )
        return out

    out = asyncio.run(run())
    errors = {name: r for name, r in out.items() if isinstance(r, dict) and "error" in r}
    assert errors == {}, errors
    assert out["get_deal"]["id"] == "DT-10482" and out["get_timeline"]
    deal = out["get_deal"]
    net, upper = Decimal(str(deal["refund_exposure_net"])), Decimal(str(deal["refund_exposure_upper_bound"]))
    assert 0 < net <= upper and deal["exposure_pools"]


def test_net_refund_exposure_counts_each_dollar_once(world: dict[str, Any], engines: Engines) -> None:
    """The deal's net comes from the rule cards' exposure paths over its open findings: it equals the counted pools,
    is never above the plain sum (the upper bound), and the deal page and the dashboard agree with it."""
    from app.core.db import tenant_session
    from app.events import repository

    with Session(engines("owner")) as s:
        deal_id = s.execute(text("SELECT id FROM deals WHERE deal_number = 'DT-10482' AND dealer_group_id = :g"),
                            {"g": world["group"]}).scalar_one()  # fmt: skip

    async def run() -> None:
        async with tenant_session(world["group"]) as s:
            net = (await repository.net_refund_exposures(s, [deal_id]))[deal_id]
            plain = await repository.refund_exposures(s, [deal_id])
        assert net.upper_bound == plain.get(deal_id, net.upper_bound)
        assert net.net == sum((p.amount for p in net.pools if p.counted), Decimal("0"))
        assert 0 < net.net <= net.upper_bound
        assert sorted(f for p in net.pools for f in p.findings) == sorted(
            set(f for p in net.pools for f in p.findings)
        )
        pools = {p.pool: p for p in net.pools}
        if "payment_change" in pools and ("products" in pools or "finance_charge" in pools):
            side = sum((pools[k].amount for k in ("products", "finance_charge") if k in pools), Decimal("0"))
            assert net.net >= max(side, pools["payment_change"].amount)
            other = pools.get("finance_charge") or pools["products"]
            assert pools["payment_change"].counted != other.counted
        from app.review import service

        async with tenant_session(world["group"]) as s:
            board = await service.dashboard(s, _user(world, "officer", "compliance_officer"), None, "30d")
        kpis = board.kpis
        assert board.scope_dealers == []  # a compliance officer sees the whole group
        for row in board.exposure_by_dealer:
            assert 0 <= float(str(row["net_refund_exposure"])) <= float(str(row["refund_exposure"]))
        assert kpis.net_refund_exposure <= kpis.refund_exposure and (kpis.refund_exposure == 0) == (
            kpis.net_refund_exposure == 0
        )

    asyncio.run(run())


def test_every_group_assistant_tool_runs_on_the_read_only_role(world: dict[str, Any]) -> None:
    """Ask DealTrace's eight tools on the dealtrace_assistant role: no permission error, the hero deal's findings are
    found group-wide, and an F&I manager of another rooftop sees none of them."""
    import json

    from app.assistant import group_tools, tools
    from app.core.db import new_id, tenant_session

    async def run() -> dict[str, Any]:
        officer = _user(world, "officer", "compliance_officer")
        out: dict[str, Any] = {}
        async with tenant_session(world["group"], role="assistant") as ro:
            ctx = tools.Ctx(ro, officer, "")
            found = json.loads(await group_tools.search_findings(ctx, status="all"))
            fid = found["findings"][0]["id"]
            key = json.loads(await tools.get_findings(tools.Ctx(ro, officer, "DT-10482")))[0]["rule_key"]
            args = {
                "search_findings": {"status": "all", "rooftop": "San Jose (pipeline)"},
                "get_deal_summary": {"deal_number": "dt-10482"},
                "get_finding": {"finding_id": fid},
                "lookup_rule": {"rule_key": key},
                "get_rule_citations": {"rule_key": key},
                "search_law_sections": {"query": "add-on"},
            }
            for t in group_tools.GROUP_TOOLS:
                async with ro.begin_nested():
                    out[t.name] = json.loads(await t.fn(ctx, **args.get(t.name, {})))
            outsider = CurrentUser(id=new_id(), dealer_group_id=world["group"], email="fi@x", display_name="fi",
                                   grants=(("fi_manager", new_id()),))  # fmt: skip
            octx = tools.Ctx(ro, outsider, "")
            out["outsider"] = json.loads(await group_tools.search_findings(octx, status="all"))
            out["outsider_finding"] = json.loads(await group_tools.get_finding(octx, fid))
            out["no_rooftop"] = json.loads(await group_tools.search_findings(ctx, rooftop="Nowhere Motors"))
        return out

    out = asyncio.run(run())
    from app.assistant.group_tools import GROUP_TOOLS

    named = {t.name for t in GROUP_TOOLS}
    errors = {n: r for n, r in out.items() if n in named and isinstance(r, dict) and "error" in r}
    assert errors == {}, errors
    # The dashboard counts findings up to the deals' last day; here the findings are created after it, so only the shape.
    assert {"open_findings", "refund_exposure"} <= set(out["get_overview"]["now"])
    assert out["search_findings"]["total_matching"] >= 1
    assert all(f["deal"] == "DT-10482" for f in out["search_findings"]["findings"])
    assert out["get_deal_summary"]["id"] == "DT-10482" and out["get_finding"]["evidence"]
    assert out["outsider"]["total_matching"] == 0 and "error" in out["outsider_finding"]
    assert out["no_rooftop"] == {"error": "no rooftop named Nowhere Motors"}
