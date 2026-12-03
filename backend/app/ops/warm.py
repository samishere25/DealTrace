"""`dealtrace demo warm`: put the demo's assistant answers in the answer cache, or check that they are there.

The questions are in data/demo_questions.json (docs/DEMO_SCRIPT.md lists the same ones). Each is asked as the demo
user through the same path as the app (graph.answer on the read-only assistant role), so the cache key matches what
the app computes. readwrite asks Groq only on a miss and waits `gap` seconds after each live answer (Groq's limits);
read never builds a Groq client, so every answer must come from the cache: zero model calls.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from pathlib import Path

from app.assistant import graph
from app.assistant.tools import Ctx
from app.auth import repository as repo
from app.auth.deps import CurrentUser
from app.core.db import tenant_session
from app.regwatch import llm

QUESTIONS = Path(__file__).resolve().parents[2] / "data" / "demo_questions.json"
DEMO_USER = "priya.shah@harborline.example"


@dataclass(frozen=True)
class Question:
    deal: str
    question: str


@dataclass
class Outcome:
    deal: str
    question: str
    source: str  # cached, live or error
    seconds: float
    error: str | None = None


def load_questions(path: Path = QUESTIONS) -> list[Question]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return [Question(q["deal"], q["question"]) for q in raw["questions"]]


async def demo_user(email: str = DEMO_USER) -> CurrentUser:
    async with tenant_session(None) as s:
        user = await repo.user_by_email(s, email)
        if user is None or not user.is_active:
            raise LookupError(f"No active user {email}: run the seed first.")
        grants = tuple(await repo.grants_for(s, user.id))
    return CurrentUser(user.id, user.dealer_group_id, str(user.email), user.display_name, grants)


async def ask(user: CurrentUser, q: Question, backend: graph.Backend | None, mode: llm.CacheMode) -> Outcome:
    ex = graph.Exchange()
    t0 = time.monotonic()
    async with tenant_session(user.dealer_group_id, role="assistant") as ro:
        async for _ in graph.answer(q.question, Ctx(ro, user, q.deal), backend, mode=mode, exchange=ex):
            pass
    source = "error" if ex.error else ex.source
    return Outcome(q.deal, q.question, source, time.monotonic() - t0, ex.error)


async def warm(questions: list[Question], *, mode: llm.CacheMode, gap_s: float = 60.0) -> list[Outcome]:
    user = await demo_user()
    backend = None if mode == "read" else graph.backend_from_settings()
    out: list[Outcome] = []
    for i, q in enumerate(questions):
        result = await ask(user, q, backend, mode)
        out.append(result)
        if result.source == "live" and i < len(questions) - 1:
            await asyncio.sleep(gap_s)
    return out
