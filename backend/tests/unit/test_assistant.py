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
    model = "stub-gemini"

    def __init__(self, texts: list[str]) -> None:
        self.texts = texts
        self.rephrased = 0

    async def run(self, system: str, question: str, call_tool: graph.CallTool) -> graph.AgentResult:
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
    assert done["source"] == "live" and done["model"] == "stub-gemini" and done["tools_used"] == ex.tools_used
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
    async def run(self, system: str, question: str, call_tool: graph.CallTool) -> graph.AgentResult:
        await call_tool("get_findings", {})
        raise graph.Unavailable("ClientError: 429 RESOURCE_EXHAUSTED")


def test_no_substitute_answer_when_the_model_cannot_answer() -> None:
    events, ex = run("Why was F-2291 flagged?", None)
    assert [e.kind for e in events] == ["error"] and "GEMINI_API_KEY" in events[0].data["message"]
    events, ex = run("Why was F-2291 flagged?", FailingBackend([]))
    assert (
        [e.kind for e in events] == ["tool", "error"]
        and "429" in events[-1].data["message"]
        and ex.text == ""
    )
    events, _ = run("A question nobody cached", StubBackend([]), mode="read")
    assert events[-1].kind == "error" and "LLM_CACHE_MODE is read" in events[-1].data["message"]


def test_cache_read_and_write(tmp_path: Any) -> None:
    _, first = run("Why was F-2291 flagged?", StubBackend(["Cached answer text."]), mode="readwrite")
    assert first.source == "live"
    events, again = run("Why was F-2291 flagged?", StubBackend([]), mode="read")
    assert (
        again.source == "cached"
        and again.text == "Cached answer text."
        and events[-1].data["source"] == "cached"
    )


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
