"""Phase 10: the assistant with a stubbed model and stubbed tools: tool sequence, SSE event format, banned-word rephrase,
an error (never a substitute answer) when the model cannot answer, and the 50-row / 4,000-character limits."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from app.assistant import graph, tools
from app.assistant.tools import Ctx, Tool

EN = chr(0x2013)

FINDINGS = [{"id": "F-2291", "rule_key": "DT.POLICY.ADDON_AFTER_TERMS_ACCEPTED", "title": "Add-on added after the terms were accepted",
             "label": "Policy check " + EN + " review recommended", "lane": "policy", "severity": "high", "status": "Open",
             "priority_score": 100.0, "refund_exposure": 3300.0, "versions": [1, 2]}]  # fmt: skip


def _stub(name: str, payload: Any) -> Tool:
    async def fn(ctx: Ctx, **kwargs: Any) -> str:
        return json.dumps(payload)

    real = tools.BY_NAME[name]
    return Tool(name, real.label, fn, real.description)


@pytest.fixture(autouse=True)
def stub_tools(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    data = {
        "get_timeline": [{"seq": 1, "type": "DEAL_CREATED"}, {"seq": 2, "type": "PRICE_ACCEPTED"}],
        "get_findings": FINDINGS,
        "get_finding_evidence": {"id": "F-2291", "evidence": [{"label": "Order of events", "value": "PRODUCT_ADDED at event 14 came after TERMS_ACCEPTED at event 12"}]},
        "get_rule_citations": [{"section": "§1", "document": "DealTrace policy v1",
                                "quote": "An add-on product must not be added to a deal after the customer has accepted the final terms."}],
    }  # fmt: skip
    for name, payload in data.items():
        monkeypatch.setitem(tools.BY_NAME, name, _stub(name, payload))
    monkeypatch.setattr(graph.llm, "CACHE_DIR", tmp_path)


class StubBackend:
    model = "stub-groq"

    def __init__(self, texts: list[str]) -> None:
        self.texts = texts
        self.rephrased = 0

    async def run(
        self, system: str, question: str, call_tool: graph.CallTool, tools: Any = ()
    ) -> graph.AgentResult:
        assert "DT-10482" in system and "Policy check" in system
        await call_tool("get_timeline", {})
        await call_tool("get_findings", {})
        await call_tool("get_finding_evidence", {"finding_id": "F-2291"})
        return graph.AgentResult(self.texts.pop(0), self.model, 120, 60)

    async def rephrase(self, system: str, text: str) -> graph.AgentResult:
        self.rephrased += 1
        return graph.AgentResult(self.texts.pop(0), self.model)


def run(question: str, backend: Any, mode: str = "off") -> tuple[list[graph.Event], graph.Exchange]:
    ex = graph.Exchange()

    async def go() -> list[graph.Event]:
        return [
            e
            async for e in graph.answer(
                question, Ctx(None, None, "DT-10482"), backend, mode=mode, exchange=ex
            )
        ]  # type: ignore[arg-type]

    return asyncio.run(go()), ex


def test_live_answer_streams_tools_then_tokens_then_done() -> None:
    events, ex = run(
        "Why was F-2291 flagged?",
        StubBackend(["[F-2291] is a policy check under rule DT.POLICY.ADDON_AFTER_TERMS_ACCEPTED."]),
    )
    kinds = [e.kind for e in events]
    assert kinds[:3] == ["tool", "tool", "tool"] and kinds[-1] == "done" and "token" in kinds
    assert [e.data["name"] for e in events if e.kind == "tool"] == [
        "get_timeline",
        "get_findings",
        "get_finding_evidence",
    ]
    assert events[1].data["label"] == "Checking findings"
    assert "".join(e.data["text"] for e in events if e.kind == "token").startswith(
        "[F-2291] is a policy check"
    )
    done = events[-1].data
    assert done["source"] == "live" and done["model"] == "stub-groq" and done["tools_used"] == ex.tools_used
    sse = events[0].sse()
    assert sse.startswith("event: tool\ndata: {") and sse.endswith("\n\n")


def test_banned_words_are_rephrased_once_then_the_turn_fails() -> None:
    once = StubBackend(["This looks like fraud.", "This needs review."])
    events, _ = run("Why was F-2291 flagged?", once)
    assert once.rephrased == 1 and events[-1].data["source"] == "live"
    assert "fraud" not in "".join(e.data["text"] for e in events if e.kind == "token")
    twice = StubBackend(["Clearly illegal.", "Still illegal."])
    events, ex = run("Why was F-2291 flagged?", twice)
    assert events[-1].kind == "error" and "banned words" in events[-1].data["message"]
    assert not any(e.kind in ("token", "done") for e in events) and ex.text == ""


class FailingBackend(StubBackend):
    async def run(
        self, system: str, question: str, call_tool: graph.CallTool, tools: Any = ()
    ) -> graph.AgentResult:
        await call_tool("get_findings", {})
        raise graph.Unavailable("ClientError: 429 RESOURCE_EXHAUSTED")


def test_no_substitute_answer_when_the_model_cannot_answer() -> None:
    events, ex = run("Why was F-2291 flagged?", None)
    assert [e.kind for e in events] == ["error"] and "GROQ_API_KEY" in events[0].data["message"]
    events, ex = run("Why was F-2291 flagged?", FailingBackend([]))
    assert (
        [e.kind for e in events] == ["tool", "error"]
        and "429" in events[-1].data["message"]
        and ex.text == ""
    )
    events, _ = run("A question nobody cached", StubBackend([]), mode="read")
    assert events[-1].kind == "error" and "LLM_CACHE_MODE is read" in events[-1].data["message"]


def test_running_out_of_steps_is_an_error_and_is_not_cached(tmp_path: Any) -> None:
    events, ex = run("Why was F-2291 flagged?", StubBackend([graph.OUT_OF_STEPS]), mode="readwrite")
    assert events[-1].kind == "error" and "steps" in events[-1].data["message"] and ex.text == ""
    assert not any(e.kind == "token" for e in events) and not list(tmp_path.glob("assistant-*.json"))


def test_cache_read_and_write(tmp_path: Any) -> None:
    _, first = run("Why was F-2291 flagged?", StubBackend(["Cached answer text."]), mode="readwrite")
    assert first.source == "live"
    events, again = run("Why was F-2291 flagged?", StubBackend([]), mode="read")
    assert (
        again.source == "cached"
        and again.text == "Cached answer text."
        and events[-1].data["source"] == "cached"
    )


class BrokenToolBackend(StubBackend):
    async def run(
        self, system: str, question: str, call_tool: graph.CallTool, tools: Any = ()
    ) -> graph.AgentResult:
        await call_tool("no_such_tool", {})
        return graph.AgentResult(self.texts.pop(0), self.model)


class NoToolBackend(StubBackend):
    async def run(
        self, system: str, question: str, call_tool: graph.CallTool, tools: Any = ()
    ) -> graph.AgentResult:
        return graph.AgentResult(self.texts.pop(0), self.model)


def test_an_answer_after_a_failed_tool_or_without_records_is_shown_but_not_cached(tmp_path: Any) -> None:
    # Once a "the timeline could not be found" answer was cached and replayed on the hero deal in every demo.
    for backend in (
        BrokenToolBackend(["The records could not be found."]),
        NoToolBackend(["A guess."]),
        StubBackend(["`get_timeline` returned nothing."]),
    ):
        events, ex = run("Write the case summary for this deal.", backend, mode="readwrite")
        assert events[-1].kind == "done" and ex.source == "live" and ex.text
        assert not list(tmp_path.glob("assistant-*.json"))
    run(
        "Write the case summary for this deal.",
        StubBackend(["A summary from the records."]),
        mode="readwrite",
    )
    assert len(list(tmp_path.glob("assistant-*.json"))) == 1


def test_ids_the_model_passes_are_made_plain() -> None:
    assert tools.plain_id(" f" + chr(0x2011) + "2292 ") == "F-2292"
    assert tools.plain_id("DT" + chr(0x2013) + "10482") == "DT-10482"


def test_tool_output_limits() -> None:
    big = tools.compact([{"i": i, "text": "x" * 100} for i in range(120)])
    assert len(big) <= tools.MAX_CHARS
    small = json.loads(tools.compact(list(range(60))))
    assert len(small) == 51 and small[-1].startswith("…cut")
    assert (
        tools.label_for("lookup_rule", {"rule_key": "CA.CARS.EV_OIL_CHANGE"})
        == "Looking up CA.CARS.EV_OIL_CHANGE"
    )
    assert len(tools.TOOLS) == 9


def test_prompt_and_routes() -> None:
    text = graph.system_prompt("DT-10482")
    assert "DT-10482" in text and 'Never say "fraud" or "illegal"' in text and "get_rule_citations" in text
    from app.main import create_app

    paths = create_app().openapi()["paths"]
    assert "post" in paths["/api/v1/deals/{deal_id}/agent-summary"]
    assert {"get", "post"} <= set(paths["/api/v1/deals/{deal_id}/assistant/messages"])
    assert "get" in paths["/api/v1/integrations/status"]


def test_tools_expose_their_parameters_to_the_model() -> None:
    backend = graph.LangGraphBackend("openai/gpt-oss-120b", ["test-key-not-real"])

    async def call_tool(name: str, args: dict[str, Any]) -> str:
        return "[]"

    by_name = {t.name: t for t in backend._tools(call_tool, tools.TOOLS)}
    assert set(by_name["get_finding_evidence"].args) == {"finding_id"}
    assert set(by_name["lookup_rule"].args) == {"rule_key"} and set(by_name["search_law_sections"].args) == {
        "query"
    }
    assert set(by_name["get_diff"].args) == {"from_version", "to_version"}
    assert by_name["get_findings"].args == {}
    schema = by_name["get_finding_evidence"].args_schema.model_json_schema()  # type: ignore[union-attr]
    assert schema["required"] == ["finding_id"] and schema["properties"]["finding_id"]["type"] == "string"


def test_tidy_restores_plain_ids_for_citations() -> None:
    nb, zw = chr(0x2011), chr(0x200B)
    raw = f"Add{nb}on added [{zw}F{nb}2292] on DT{nb}10482; see [F-2293]."
    assert graph.tidy(raw) == f"Add{nb}on added [F-2292] on DT-10482; see [F-2293]."


def test_parallel_tool_calls_run_one_at_a_time(monkeypatch: pytest.MonkeyPatch) -> None:
    running = {"now": 0, "most": 0}

    async def slow(ctx: Ctx, **kwargs: Any) -> str:
        running["now"] += 1
        running["most"] = max(running["most"], running["now"])
        await asyncio.sleep(0.01)
        running["now"] -= 1
        return "[]"

    monkeypatch.setitem(tools.BY_NAME, "get_deal", Tool("get_deal", "Reading deal", slow, ""))

    class Parallel(StubBackend):
        async def run(
            self, system: str, question: str, call_tool: graph.CallTool, tools: Any = ()
        ) -> graph.AgentResult:
            await asyncio.gather(*(call_tool("get_deal", {}) for _ in range(4)))
            return graph.AgentResult("Done.", self.model)

    events, _ = run("Summarise the deal.", Parallel([]))
    assert events[-1].kind == "done" and running["most"] == 1


def test_tidy_normalises_the_citation_forms_models_write() -> None:
    lb, rb = chr(0x3010), chr(0x3011)
    assert graph.tidy("[**F-2292**; rule DT.POLICY.ADDON_AFTER_TERMS_ACCEPTED §1].") == (
        "[F-2292] (rule DT.POLICY.ADDON_AFTER_TERMS_ACCEPTED §1)."
    )
    assert graph.tidy(f"evidence{lb}F-2293{rb}") == "evidence[F-2293]"
    assert graph.tidy("**F-2293** was flagged") == "F-2293 was flagged"
    assert graph.tidy("**Summary** of [F-2291] stays") == "**Summary** of [F-2291] stays"


def test_read_mode_needs_no_key_and_no_client(monkeypatch: pytest.MonkeyPatch) -> None:
    # The cache entry is named by the configured model, so an answer saved with a key is found again without one.
    monkeypatch.setattr(graph, "configured_model", lambda: "stub-groq")
    run("What is the refund exposure?", StubBackend(["Saved with a key."]), mode="readwrite")
    events, ex = run("What is the refund exposure?", None, mode="read")
    assert ex.source == "cached" and ex.text == "Saved with a key." and events[-1].kind == "done"


def test_demo_questions_match_the_panel() -> None:
    from pathlib import Path

    from app.ops.warm import load_questions

    questions = load_questions()
    assert questions[0].question == graph.SUMMARY_QUESTION
    assert all(q.deal.startswith("DT-") and len(q.question) >= 2 for q in questions)
    stream_ts = Path(__file__).resolve().parents[3] / "frontend" / "src" / "features" / "agent" / "stream.ts"
    if stream_ts.exists():  # the panel's suggested-question chips are demo questions too
        import re

        line = next(
            x for x in stream_ts.read_text(encoding="utf-8").splitlines() if "SUGGESTED_QUESTIONS" in x
        )
        chips = re.findall(r"'([^']+)'", line)
        assert chips and set(chips) <= {q.question for q in questions if q.deal == "DT-10482"}


def test_group_assistant_has_its_own_prompt_tools_and_cache(tmp_path: Any) -> None:
    """Ask DealTrace: the group prompt names the user and their roles, the model is offered the group tools only, a
    deal-only tool is refused, and answers are cached per user under their own prefix."""
    from dataclasses import replace
    from types import SimpleNamespace
    from uuid import uuid4

    from app.assistant import group_tools

    async def basis(ctx: Ctx) -> str:
        return "[]"

    async def overview(ctx: Ctx, **kwargs: Any) -> str:
        return json.dumps({"now": {"open_findings": 3}})

    by_name = dict(group_tools.GROUP_BY_NAME)
    by_name["get_overview"] = Tool("get_overview", "Reading the dashboard", overview, "")
    scope = replace(graph.GROUP, basis=basis, by_name=by_name)
    seen: dict[str, Any] = {}

    class Group(StubBackend):
        async def run(
            self, system: str, question: str, call_tool: graph.CallTool, tools: Any = ()
        ) -> graph.AgentResult:
            seen["system"], seen["tools"] = system, [t.name for t in tools]
            seen["overview"] = await call_tool("get_overview", {})
            # The first turn also tries a deal tool, which the group scope does not have.
            if "deal_only" not in seen:
                seen["deal_only"] = await call_tool("get_timeline", {})
            return graph.AgentResult("There are 3 open findings [F-2291] on [DT-10482].", self.model)

    def ask(user: Any) -> tuple[list[graph.Event], graph.Exchange]:
        ex = graph.Exchange()

        async def go() -> list[graph.Event]:
            ctx = Ctx(None, user, "")  # type: ignore[arg-type]
            return [e async for e in graph.answer("How many open findings?", ctx, Group([]), mode="readwrite",
                                                  exchange=ex, scope=scope)]  # fmt: skip

        return asyncio.run(go()), ex

    priya = SimpleNamespace(id=uuid4(), display_name="Priya Shah", roles={"compliance_officer"})
    events, ex = ask(priya)
    assert events[0].kind == "tool" and events[0].data["label"] == "Reading the dashboard"
    assert events[-1].kind == "done" and ex.source == "live"
    assert "Priya Shah (Compliance Officer)" in seen["system"] and "Ask DealTrace" in seen["system"]
    assert seen["tools"] == [t.name for t in group_tools.GROUP_TOOLS] and "get_timeline" not in seen["tools"]
    assert json.loads(seen["overview"])["now"]["open_findings"] == 3
    assert json.loads(seen["deal_only"]) == {"error": "no tool get_timeline"}
    assert not list(tmp_path.glob("assistant-group-*.json"))  # a turn with a failed tool is not kept
    _, live = ask(priya)
    assert live.source == "live" and len(list(tmp_path.glob("assistant-group-*.json"))) == 1
    _, again = ask(priya)
    assert again.source == "cached"
    _, other = ask(SimpleNamespace(id=uuid4(), display_name="Marcus Reed", roles={"auditor"}))
    assert other.source == "live" and len(list(tmp_path.glob("assistant-group-*.json"))) == 2


def test_group_routes_and_labels() -> None:
    from app.assistant import group_tools
    from app.main import create_app

    paths = create_app().openapi()["paths"]
    assert {"get", "post"} <= set(paths["/api/v1/assistant/messages"])
    assert group_tools.group_label("get_finding", {"finding_id": "F-2291"}) == "Reading F-2291"
    assert group_tools.group_label("get_deal_summary", {"deal_number": "DT-10482"}) == "Reading DT-10482"
    assert len(group_tools.GROUP_TOOLS) == 8
    text = graph.group_system_prompt("Dana Kim", ["legal_reviewer"])
    assert "Dana Kim (Legal Reviewer)" in text and 'Never say "fraud" or "illegal"' in text
