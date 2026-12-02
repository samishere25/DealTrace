"""The review assistant (spec 12.4): a LangGraph ReAct agent (create_react_agent) with Google Gemini
(ChatGoogleGenerativeAI, temperature 0.2) over the nine read-only tools.

Events, in the frontend's contract: `tool` {name, label} as each tool is called, `token` {text} for the answer, and
`done` {model, latency_ms, tools_used, source}. The answer is checked for banned words ("fraud", "illegal") before it is
streamed; on a hit the model is asked once to rephrase. source is live or cached (the answer cache, LLM_CACHE_MODE).
There is no substitute answer: when the model cannot answer (no key, timeout, an error from Gemini, banned words after
the rephrase, a cache miss in read mode) the stream ends with `error` {message} and nothing is saved.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

import structlog

from app.assistant.tools import BY_NAME, TOOLS, Ctx, label_for
from app.core.otel import span
from app.regwatch import llm

log = structlog.get_logger(__name__)
PROMPT = "assistant_v1"
BANNED = re.compile(r"\b(fraud\w*|illegal\w*)\b", re.IGNORECASE)
SUMMARY_QUESTION = "Write the case summary for this deal."
_FINDING = re.compile(r"\bF-\d+\b")
Source = Literal["live", "cached"]
CallTool = Callable[[str, dict[str, Any]], Awaitable[str]]


@dataclass(frozen=True)
class Event:
    kind: Literal["tool", "token", "done", "error"]
    data: dict[str, Any]

    def sse(self) -> str:
        return f"event: {self.kind}\ndata: {json.dumps(self.data, separators=(',', ':'), default=str)}\n\n"


@dataclass
class AgentResult:
    text: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None


class Backend(Protocol):
    model: str

    async def run(self, system: str, question: str, call_tool: CallTool) -> AgentResult: ...

    async def rephrase(self, system: str, text: str) -> AgentResult: ...


class Unavailable(Exception):
    """The model cannot answer (missing key, timeout, an API error, banned words after the rephrase)."""


class LangGraphBackend:
    def __init__(self, model: str, api_key: str, timeout_s: int = 60) -> None:
        from langchain_google_genai import ChatGoogleGenerativeAI

        self.model = model
        self._llm = ChatGoogleGenerativeAI(
            model=model, api_key=api_key, temperature=0.2, request_timeout=timeout_s, max_retries=2
        )

    def _tools(self, call_tool: CallTool) -> list[Any]:
        from langchain_core.tools import StructuredTool

        def make(name: str, description: str) -> Any:
            async def run(**kwargs: Any) -> str:
                return await call_tool(name, kwargs)

            return StructuredTool.from_function(coroutine=run, name=name, description=description)

        return [make(t.name, t.description) for t in TOOLS]

    async def run(self, system: str, question: str, call_tool: CallTool) -> AgentResult:
        from langgraph.prebuilt import create_react_agent

        agent = create_react_agent(self._llm, self._tools(call_tool), prompt=system)
        try:
            out = await agent.ainvoke({"messages": [("user", question)]})
        except Exception as exc:
            raise Unavailable(f"{type(exc).__name__}: {exc}"[:300]) from exc
        msgs = out["messages"]
        usage = [getattr(m, "usage_metadata", None) or {} for m in msgs]
        return AgentResult(_text(msgs[-1]), self.model, sum(u.get("input_tokens", 0) for u in usage),
                           sum(u.get("output_tokens", 0) for u in usage))  # fmt: skip

    async def rephrase(self, system: str, text: str) -> AgentResult:
        try:
            msg = await self._llm.ainvoke([("system", system), ("user", "Rephrase this answer without the words fraud or "
                                                                      f"illegal, keeping every fact and citation:\n\n{text}")])  # fmt: skip
        except Exception as exc:
            raise Unavailable(str(exc)[:300]) from exc
        return AgentResult(_text(msg), self.model)


def backend_from_settings() -> Backend | None:
    from app.core.config import get_settings

    s = get_settings()
    key = s.gemini_api_key.get_secret_value() if s.gemini_api_key else ""
    return LangGraphBackend(s.gemini_chat_model, key) if key else None


def _text(msg: Any) -> str:
    """The text of a model message (Gemini may return content as a list of parts)."""
    text = getattr(msg, "text", None)
    if isinstance(text, str):
        return text
    content = getattr(msg, "content", "")
    if isinstance(content, list):
        return "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content)
    return str(content)


def system_prompt(deal_id: str) -> str:
    text, _ = llm.prompt(PROMPT)
    return text.replace("{{deal_id}}", deal_id)


def has_banned(text: str) -> bool:
    return bool(BANNED.search(text))


def chunks(text: str, size: int = 4) -> list[str]:
    words = re.split(r"(\s+)", text)
    out, buf = [], ""
    for i, w in enumerate(words):
        buf += w
        if (i + 1) % (size * 2) == 0:
            out.append(buf)
            buf = ""
    return out + ([buf] if buf else [])


# --- the run ------------------------------------------------------------------------------------------------


@dataclass
class Exchange:
    text: str = ""
    source: Source = "live"
    model: str = ""
    error: str | None = None
    tools_used: list[str] = field(default_factory=list)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int = 0


def cache_key(model: str, deal_id: str, question: str, findings_json: str) -> str:
    _, prompt_sha = llm.prompt(PROMPT)
    return hashlib.sha256(
        json.dumps([model, prompt_sha, deal_id, question, findings_json]).encode()
    ).hexdigest()


async def answer(question: str, ctx: Ctx, backend: Backend | None, *, mode: llm.CacheMode,
                 exchange: Exchange | None = None) -> AsyncIterator[Event]:  # fmt: skip
    """Stream one answer. `exchange` is filled for the caller to save."""
    ex = exchange or Exchange()
    t0 = time.monotonic()
    queue: asyncio.Queue[Event] = asyncio.Queue()

    async def call_tool(name: str, args: dict[str, Any]) -> str:
        tool = BY_NAME.get(name)
        if tool is None:
            return json.dumps({"error": f"no tool {name}"})
        await queue.put(Event("tool", {"name": name, "label": label_for(name, args)}))
        ex.tools_used.append(name)
        try:
            result = await tool.fn(ctx, **args)
        except Exception as exc:  # a tool error is data for the model, never a crash
            result = json.dumps({"error": f"{type(exc).__name__}: {str(exc)[:200]}"})
        ex.tool_calls.append({"name": name, "args": args, "chars": len(result)})
        return result

    async def produce() -> None:
        system = system_prompt(ctx.deal_id)
        findings_json = await BY_NAME["get_findings"].fn(ctx)
        key = cache_key(backend.model if backend else "none", ctx.deal_id, question, findings_json)
        path = llm.CACHE_DIR / f"assistant-{key}.json"
        if mode in ("read", "readwrite") and path.exists():
            cached = json.loads(path.read_text(encoding="utf-8"))
            ex.text, ex.source, ex.model = cached["text"], "cached", cached.get("model", "cached")
            return
        if mode == "read":
            ex.error = "No cached answer for this question, and LLM_CACHE_MODE is read (no model calls)."
            return
        if backend is None:
            ex.error = "The review assistant needs GEMINI_API_KEY in backend/.env."
            return
        try:
            res = await backend.run(system, question, call_tool)
            if has_banned(res.text):
                res = await backend.rephrase(system, res.text)
            if has_banned(res.text):
                raise Unavailable("banned words after one rephrase")
            ex.text, ex.source, ex.model = res.text, "live", res.model
            ex.input_tokens, ex.output_tokens = res.input_tokens, res.output_tokens
            if mode == "readwrite":
                llm.CACHE_DIR.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"text": res.text, "model": res.model}) + "\n", encoding="utf-8")
        except Unavailable as exc:
            log.warning("assistant_unavailable", reason=str(exc))
            ex.error = f"Gemini could not answer: {exc}"[:300]

    task = asyncio.create_task(produce())
    while not task.done() or not queue.empty():
        try:
            yield await asyncio.wait_for(queue.get(), timeout=0.05)
        except TimeoutError:
            continue
    await task
    ex.latency_ms = int((time.monotonic() - t0) * 1000)
    if ex.error:
        with span("assistant.turn", model=ex.model or "none", tools_used=",".join(ex.tools_used), source="error",
                  latency_ms=ex.latency_ms):  # fmt: skip
            pass
        yield Event("error", {"message": ex.error})
        return
    for piece in chunks(ex.text):
        yield Event("token", {"text": piece})
    ex.latency_ms = int((time.monotonic() - t0) * 1000)
    with span(
        "assistant.turn",
        model=ex.model,
        tools_used=",".join(ex.tools_used),
        source=ex.source,
        latency_ms=ex.latency_ms,
    ):
        pass  # one span per turn with its outcome (the tools have their own database spans)
    yield Event(
        "done",
        {"model": ex.model, "latency_ms": ex.latency_ms, "tools_used": ex.tools_used, "source": ex.source},
    )
