"""The review assistant (spec 12.4): a LangGraph ReAct agent (create_react_agent) with Groq (ChatGroq, temperature 0.2)
over the nine read-only tools.

Events, in the frontend's contract: `tool` {name, label} as each tool is called, `token` {text} for the answer, and
`done` {model, latency_ms, tools_used, source}. The answer is checked for banned words ("fraud", "illegal") before it is
streamed; on a hit the model is asked once to rephrase. source is live or cached (the answer cache, LLM_CACHE_MODE).
There is no substitute answer: when the model cannot answer (no key, timeout, an error from Groq, banned words after
the rephrase, a cache miss in read mode) the stream ends with `error` {message} and nothing is saved.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import inspect
import json
import re
import time
import typing
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

import structlog
from pydantic import BaseModel, create_model

from app.assistant.group_tools import GROUP_BY_NAME, GROUP_TOOLS, group_label, my_work
from app.assistant.group_tools import get_overview as group_overview
from app.assistant.tools import BY_NAME, TOOLS, Ctx, Tool, label_for
from app.core.otel import span
from app.regwatch import llm

log = structlog.get_logger(__name__)
PROMPT = "assistant_v1"
GROUP_PROMPT = "assistant_group_v1"
BANNED = re.compile(r"\b(fraud\w*|illegal\w*)\b", re.IGNORECASE)
SUMMARY_QUESTION = "Write the case summary for this deal."
RECURSION_LIMIT = 40  # model and tool steps in one turn
# What LangGraph's agent says instead of an answer when it runs out of steps: a failed turn, never an answer to save.
OUT_OF_STEPS = "Sorry, need more steps to process this request."
_FINDING = re.compile(r"\bF-\d+\b")
# Models sometimes write ids with typographic hyphens (U+2010 to U+2013) or zero-width spaces, which breaks citations.
_ZERO_WIDTH = re.compile("[" + chr(0x200B) + chr(0x200C) + chr(0x200D) + chr(0xFEFF) + "]")
_ID_DASH = re.compile(r"\b(F|DT)[" + chr(0x2010) + chr(0x2011) + chr(0x2012) + chr(0x2013) + r"](\d+)\b")
_BOLD_ID = re.compile(r"\*\*(F-\d+)\*\*")
_ID_WITH_NOTE = re.compile(r"\[(F-\d+)[;,]\s*([^\]]+)\]")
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

    async def run(
        self, system: str, question: str, call_tool: CallTool, tools: Sequence[Tool]
    ) -> AgentResult: ...

    async def rephrase(self, system: str, text: str) -> AgentResult: ...


class Unavailable(Exception):
    """The model cannot answer (missing key, timeout, an API error, banned words after the rephrase)."""


class LangGraphBackend:
    def __init__(self, model: str, api_key: str | list[str], timeout_s: int = 60) -> None:
        from langchain_groq import ChatGroq
        from pydantic import SecretStr

        keys = [api_key] if isinstance(api_key, str) else api_key
        self.model = model
        self._ring = llm.key_ring(keys)
        self._llms = [
            ChatGroq(
                model_name=model,
                api_key=SecretStr(k),
                temperature=0.2,
                timeout=timeout_s,
                max_retries=llm.CLIENT_RETRIES,  # waits out per-minute limits (see llm.CLIENT_RETRIES)
            )
            for k in keys
        ]

    def _tools(self, call_tool: CallTool, tools: Sequence[Tool]) -> list[Any]:
        from langchain_core.tools import StructuredTool

        def make(t: Any) -> Any:
            async def run(**kwargs: Any) -> str:
                return await call_tool(t.name, kwargs)

            return StructuredTool.from_function(
                coroutine=run, name=t.name, description=t.description, args_schema=args_model(t.name, t.fn)
            )

        return [make(t) for t in tools]

    async def run(
        self, system: str, question: str, call_tool: CallTool, tools: Sequence[Tool]
    ) -> AgentResult:
        from langgraph.prebuilt import create_react_agent

        async def turn(i: int) -> Any:
            agent = create_react_agent(self._llms[i], self._tools(call_tool, tools), prompt=system)
            for attempt in range(2):
                try:
                    return await agent.ainvoke(
                        {"messages": [("user", question)]}, config={"recursion_limit": RECURSION_LIMIT}
                    )
                except Exception as exc:
                    # Groq answers 400 tool_use_failed when the model writes a malformed tool call: try once more.
                    if attempt == 0 and "tool_use_failed" in str(exc):
                        log.warning("assistant_tool_call_retry", error=str(exc)[:200])
                        continue
                    raise
            raise AssertionError("unreachable")

        try:
            out = await llm.with_failover_async(
                self._ring, turn
            )  # a rate-limited key hands the turn to the next
        except Exception as exc:
            raise Unavailable(f"{type(exc).__name__}: {exc}"[:300]) from exc
        msgs = out["messages"]
        usage = [getattr(m, "usage_metadata", None) or {} for m in msgs]
        return AgentResult(_text(msgs[-1]), self.model, sum(u.get("input_tokens", 0) for u in usage),
                           sum(u.get("output_tokens", 0) for u in usage))  # fmt: skip

    async def rephrase(self, system: str, text: str) -> AgentResult:
        ask = [("system", system), ("user", "Rephrase this answer without the words fraud or illegal, keeping every fact "
                                            f"and citation:\n\n{text}")]  # fmt: skip
        try:
            msg = await llm.with_failover_async(self._ring, lambda i: self._llms[i].ainvoke(ask))
        except Exception as exc:
            raise Unavailable(str(exc)[:300]) from exc
        return AgentResult(_text(msg), self.model)


def args_model(name: str, fn: Callable[..., Any]) -> type[BaseModel]:
    """The tool's parameters (everything after ctx) as a pydantic model, so the model sees their names and types."""
    hints = typing.get_type_hints(fn)
    fields: dict[str, Any] = {}
    for p in list(inspect.signature(fn).parameters.values())[1:]:
        if p.kind in (inspect.Parameter.VAR_KEYWORD, inspect.Parameter.VAR_POSITIONAL):
            continue
        fields[p.name] = (hints.get(p.name, str), ... if p.default is inspect.Parameter.empty else p.default)
    model: type[BaseModel] = create_model(f"{name}_args", **fields)
    return model


def backend_from_settings() -> Backend | None:
    from app.core.config import get_settings

    s = get_settings()
    keys = llm.groq_keys(s)
    return LangGraphBackend(s.groq_chat_model, keys) if keys else None


def configured_model() -> str:
    from app.core.config import get_settings

    return get_settings().groq_chat_model


def _text(msg: Any) -> str:
    """The text of a model message (content may be a list of parts)."""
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


def roles_text(roles: Sequence[str]) -> str:
    from app.auth.schemas import ROLE_LABELS

    return ", ".join(ROLE_LABELS.get(r, r.replace("_", " ")) for r in sorted(roles)) or "no role"


def group_system_prompt(name: str, roles: Sequence[str]) -> str:
    text, _ = llm.prompt(GROUP_PROMPT)
    return text.replace("{{user_name}}", name).replace("{{roles}}", roles_text(roles))


@dataclass(frozen=True)
class Scope:
    """What one assistant can see: its prompt, its tools, and the facts whose change makes a cached answer stale."""

    prompt: str
    tools: Sequence[Tool]
    by_name: dict[str, Tool]
    label: Callable[[str, dict[str, Any] | None], str]
    cache_prefix: str
    system: Callable[[Ctx], str]
    scope_id: Callable[[Ctx], str]
    basis: Callable[[Ctx], Awaitable[str]]


async def _deal_basis(ctx: Ctx) -> str:
    return await BY_NAME["get_findings"].fn(ctx)


async def _group_basis(ctx: Ctx) -> str:
    return await group_overview(ctx) + await my_work(ctx)


DEAL = Scope(PROMPT, TOOLS, BY_NAME, label_for, "assistant", lambda c: system_prompt(c.deal_id), lambda c: c.deal_id,
             _deal_basis)  # fmt: skip
# One user's answers are their own: the key names the user and their roles, and the basis is what they can see.
GROUP = Scope(GROUP_PROMPT, GROUP_TOOLS, GROUP_BY_NAME, group_label, "assistant-group",
              lambda c: group_system_prompt(c.user.display_name, sorted(c.user.roles)),
              lambda c: f"group:{c.user.id}:{','.join(sorted(c.user.roles))}", _group_basis)  # fmt: skip


def tidy(text: str) -> str:
    """Citations in the form the panel links: plain hyphens in F- and DT- ids, no zero-width characters, square
    brackets instead of 【】, no bold around an id, and "[F-2292; rule X]" written as "[F-2292] (rule X)"."""
    text = _ID_DASH.sub(r"\1-\2", _ZERO_WIDTH.sub("", text))
    text = text.replace(chr(0x3010), "[").replace(chr(0x3011), "]")
    text = _BOLD_ID.sub(r"\1", text)
    return _ID_WITH_NOTE.sub(r"[\1] (\2)", text)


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
    tool_errors: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int = 0


def cache_key(model: str, deal_id: str, question: str, findings_json: str, prompt: str = PROMPT) -> str:
    _, prompt_sha = llm.prompt(prompt)
    return hashlib.sha256(
        json.dumps([model, prompt_sha, deal_id, question, findings_json]).encode()
    ).hexdigest()


async def answer(question: str, ctx: Ctx, backend: Backend | None, *, mode: llm.CacheMode,
                 exchange: Exchange | None = None, scope: Scope = DEAL) -> AsyncIterator[Event]:  # fmt: skip
    """Stream one answer. `exchange` is filled for the caller to save."""
    ex = exchange or Exchange()
    t0 = time.monotonic()
    queue: asyncio.Queue[Event] = asyncio.Queue()
    # The model may call several tools at once, but they share one database session, which runs one query at a time.
    one_at_a_time = asyncio.Lock()

    async def call_tool(name: str, args: dict[str, Any]) -> str:
        tool = scope.by_name.get(name)
        if tool is None:
            ex.tool_errors += 1
            return json.dumps({"error": f"no tool {name}"})
        await queue.put(Event("tool", {"name": name, "label": scope.label(name, args)}))
        ex.tools_used.append(name)
        try:
            async with one_at_a_time:
                if ctx.session is None:
                    result = await tool.fn(ctx, **args)
                else:  # a savepoint, so one failing tool cannot abort the turn's transaction for the tools after it
                    async with ctx.session.begin_nested():
                        result = await tool.fn(ctx, **args)
        except Exception as exc:  # a tool error is data for the model, never a crash
            ex.tool_errors += 1
            result = json.dumps({"error": f"{type(exc).__name__}: {str(exc)[:200]}"})
        ex.tool_calls.append({"name": name, "args": args, "chars": len(result)})
        return result

    async def produce() -> None:
        system = scope.system(ctx)
        basis = await scope.basis(ctx)
        # The configured model names the cache entry even without a key, so read mode needs no key and no client.
        key = cache_key(backend.model if backend else configured_model(), scope.scope_id(ctx), question, basis,
                        scope.prompt)  # fmt: skip
        path = llm.CACHE_DIR / f"{scope.cache_prefix}-{key}.json"
        if mode in ("read", "readwrite") and path.exists():
            cached = json.loads(path.read_text(encoding="utf-8"))
            ex.text, ex.source, ex.model = cached["text"], "cached", cached.get("model", "cached")
            return
        if mode == "read":
            ex.error = "No cached answer for this question, and LLM_CACHE_MODE is read (no model calls)."
            return
        if backend is None:
            ex.error = "The review assistant needs GROQ_API_KEY in backend/.env."
            return
        try:
            res = await backend.run(system, question, call_tool, scope.tools)
            if res.text.strip() == OUT_OF_STEPS:
                raise Unavailable(f"the model used all {RECURSION_LIMIT} steps without an answer")
            if has_banned(res.text):
                res = await backend.rephrase(system, res.text)
            if has_banned(res.text):
                raise Unavailable("banned words after one rephrase")
            ex.text, ex.source, ex.model = tidy(res.text), "live", res.model
            ex.input_tokens, ex.output_tokens = res.input_tokens, res.output_tokens
            # An answer written after a failed tool, or without reading any record, may say the records are missing;
            # one that names a tool talks about the plumbing. It is still shown, but it is not kept: the next ask
            # tries again instead of repeating it in every demo.
            names_a_tool = any(t.name in res.text for t in scope.tools)
            if mode == "readwrite" and ex.tool_errors == 0 and ex.tools_used and not names_a_tool:
                llm.CACHE_DIR.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"text": res.text, "model": res.model}) + "\n", encoding="utf-8")
        except Unavailable as exc:
            log.warning("assistant_unavailable", reason=str(exc))
            ex.error = f"Groq could not answer: {exc}"[:300]

    task = asyncio.create_task(produce())
    try:
        while not task.done() or not queue.empty():
            try:
                yield await asyncio.wait_for(queue.get(), timeout=0.05)
            except TimeoutError:
                continue
    finally:
        # The reader left (closed the panel or the page): stop the turn instead of letting it run on a closed session.
        if not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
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
