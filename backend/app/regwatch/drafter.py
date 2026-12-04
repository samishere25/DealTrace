"""AI rule card drafting with structured output (spec 11.3).

Retrieval: the target section plus the six most similar sections of the same document version (pgvector cosine; the
neighbouring sections when there are no embeddings yet). Prompt: prompts/rule_draft_v1.md with the JSON Schema, the
data paths, the event catalog and one example card from a different section. The answer is parsed into the rulecard-v1
model; on a validation error the model is asked again with the error, up to 2 more times. A second call
(prompts/test_gen_v1.md) writes test deals as event lists, each validated by the event catalog and saved with
origin=ai. Every call writes an ai_draft_runs row.

A draft whose check is needs_new_check is rejected with auto:needs_new_check, and one with an unverified quote with
auto:quote_mismatch; both stay visible in the Regulatory inbox. A good draft goes to the validation chain.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

import structlog
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.db import new_id
from app.core.otel import span
from app.events import catalog
from app.events.canonical import canonical_hash
from app.regwatch import llm
from app.regwatch.models import AiDraftRun, DocumentSection, DocumentVersion, LegalDocument
from app.rules import card_schema as cs
from app.rules import gold, versioning
from app.rules.load_gold import CardReport, add_citations
from app.rules.models import Rule, RuleTest, RuleVersion

log = structlog.get_logger(__name__)
DRAFT_PROMPT, TEST_PROMPT = "rule_draft_v1", "test_gen_v1"
SYSTEM = "You draft compliance rule cards as JSON. Follow the rules in the user message exactly."
MAX_RETRIES = 2
NEIGHBOURS = 6


@dataclass
class DraftOutcome:
    section_ref: str
    run_ids: list[UUID] = field(default_factory=list)
    version_id: UUID | None = None
    rule_key: str | None = None
    status: str = "failed"
    reason: str | None = None
    tests_saved: int = 0
    tests_dropped: list[str] = field(default_factory=list)


# --- prompt material ---------------------------------------------------------------------------------


def event_catalog_text() -> str:
    lines = []
    for name, model in catalog.PAYLOADS.items():
        props = model.model_json_schema().get("properties", {})
        lines.append(f"- {name}: {', '.join(props) or '(no fields)'}")
    return "\n".join(lines)


def _field_spec(schema: dict[str, Any], defs: dict[str, Any], depth: int = 0) -> str:
    """One payload field in a few words: type, allowed values, pattern, length, nested fields."""
    options = schema.get("anyOf") or schema.get("oneOf")
    if options:
        real = [o for o in options if o.get("type") != "null"]
        optional = len(real) < len(options)
        inner = " | ".join(_field_spec(o, defs, depth) for o in real) or "null"
        return f"{inner} or null" if optional else inner
    if "$ref" in schema:
        target = defs.get(schema["$ref"].rsplit("/", 1)[-1], {})
        if depth >= 1 or "properties" not in target:
            return (
                _field_spec({k: v for k, v in target.items() if k != "title"}, defs, depth + 1)
                if target
                else "object"
            )
        fields = ", ".join(f"{k}: {_field_spec(v, defs, depth + 1)}" for k, v in target["properties"].items())
        return "{" + fields + "}"
    if "enum" in schema:
        return "|".join(json.dumps(v) for v in schema["enum"])
    if "const" in schema:
        return json.dumps(schema["const"])
    kind = schema.get("type", "any")
    if kind == "array":
        return f"list of {_field_spec(schema.get('items', {}), defs, depth + 1)}"
    notes = []
    if "pattern" in schema:
        notes.append(f"pattern {schema['pattern']}")
    if "maxLength" in schema:
        notes.append(f"at most {schema['maxLength']} chars")
    if "minimum" in schema or "exclusiveMinimum" in schema:
        notes.append(f"min {schema.get('minimum', schema.get('exclusiveMinimum'))}")
    if schema.get("format"):
        notes.append(schema["format"])
    return f"{kind}" + (f" ({'; '.join(notes)})" if notes else "")


def event_catalog_detail() -> str:
    """The event catalog with every payload field's type and limits, for test deals that must pass validation."""
    lines = []
    for name, model in catalog.PAYLOADS.items():
        schema = model.model_json_schema()
        defs = schema.get("$defs", {})
        required = set(schema.get("required", []))
        fields = [
            f"{k}{'' if k in required else '?'}: {_field_spec(v, defs)}"
            for k, v in schema.get("properties", {}).items()
        ]
        lines.append(f"- {name}: " + ("; ".join(fields) or "(no fields)"))
    return "\n".join(lines)


def example_card(target_ref: str) -> str:
    for f in gold.load_dir(gold.GOLD_DIR):
        if all(c.section_ref != target_ref for c in f.card.citations) and not f.has_placeholder:
            return json.dumps(f.raw, indent=2, ensure_ascii=False)
    return "{}"


def related_sections(session: Session, target: DocumentSection) -> list[DocumentSection]:
    """The target first, then up to six similar sections of the same version (cosine), else its neighbours."""
    same = select(DocumentSection).where(DocumentSection.document_version_id == target.document_version_id,
                                         DocumentSection.id != target.id)  # fmt: skip
    if target.embedding is not None:
        order = DocumentSection.embedding.cosine_distance(target.embedding)
        rows = (
            session.execute(
                same.where(DocumentSection.embedding.is_not(None)).order_by(order).limit(NEIGHBOURS)
            )
            .scalars()
            .all()
        )
    else:
        order = func.abs(DocumentSection.char_start - target.char_start)
        rows = session.execute(same.order_by(order).limit(NEIGHBOURS)).scalars().all()
    return [target, *rows]


def _drop_titles(o: Any) -> Any:
    if isinstance(o, dict):
        return {k: _drop_titles(v) for k, v in o.items() if k != "title"}
    if isinstance(o, list):
        return [_drop_titles(x) for x in o]
    return o


CHECK_KEYS = ("discriminator", "oneOf")


def _hoist_check(schema: dict[str, Any]) -> dict[str, Any]:
    """The check union (every check op and its discriminator) is written out wherever a check may stand: the card's
    `check`, and inside all, any and not. Keep it once as $defs.Check and point at it (about a quarter of the schema)."""
    top = schema["properties"]["check"]
    union = {k: top[k] for k in CHECK_KEYS if k in top}
    if len(union) != len(CHECK_KEYS):
        return schema

    def swap(o: Any) -> Any:
        if isinstance(o, dict):
            if all(o.get(k) == union[k] for k in CHECK_KEYS):
                return {"$ref": "#/$defs/Check", **{k: v for k, v in o.items() if k not in CHECK_KEYS}}
            return {k: swap(v) for k, v in o.items()}
        if isinstance(o, list):
            return [swap(x) for x in o]
        return o

    out: dict[str, Any] = swap(schema)
    out["$defs"]["Check"] = union
    return out


def schema_text() -> str:
    """The rule card JSON Schema, compact, without the generated "title" keys (the field names say the same) and with
    the check union written once. It is the largest part of the prompt, and the chat provider's free tier caps one
    request at 8,000 tokens."""
    return json.dumps(_hoist_check(_drop_titles(cs.RuleCard.model_json_schema())), separators=(",", ":"))


def without_containers(sections: list[DocumentSection]) -> list[DocumentSection]:
    """Drop a context section whose text already holds another included section's text (a whole section listed with
    its own subdivisions): the same words would go to the model twice. The target (first) always stays."""
    if not sections:
        return sections
    target, rest = sections[0], sections[1:]
    texts = [s.text.strip() for s in sections]
    kept = [
        s for s in rest if not any(t and t != s.text.strip() and len(t) >= 40 and t in s.text for t in texts)
    ]
    return [target, *kept]


def render_draft_prompt(
    template: str, doc: LegalDocument, sections: list[DocumentSection], target_ref: str
) -> str:
    body = "\n\n".join(
        f"### {s.section_ref}{f' ({s.heading})' if s.heading else ''}\n{s.text}"
        for s in without_containers(sections)
    )
    values = {
        "event_catalog": event_catalog_text(), "json_schema": schema_text(),
        "example_card": example_card(target_ref), "document_citation": doc.citation or doc.title,
        "document_external_id": doc.external_id, "operative_on": doc.operative_on.isoformat() if doc.operative_on else "unknown",
        "sections": body, "target_ref": target_ref,
    }  # fmt: skip
    out = template
    for k, v in values.items():
        out = out.replace("{{" + k + "}}", v)
    return out


def parse_card(text: str) -> cs.RuleCard:
    data = json.loads(text)
    if isinstance(data, dict) and isinstance(data.get("card"), dict):
        data = data["card"]
    card = cs.RuleCard.model_validate(data)
    computed = cs.compute_inputs(card.check)
    if sorted(card.inputs) != computed:  # inputs are recomputed from the check (spec 9.1)
        card = cs.RuleCard.model_validate({**card.model_dump(mode="json"), "inputs": computed})
    return card


@dataclass(frozen=True)
class DraftTest:
    name: str
    expected: str
    given: str
    events: list[dict[str, Any]]


def parse_tests(text: str) -> tuple[list[DraftTest], list[str]]:
    """Tests whose every event passes the catalog; the others are dropped with the reason."""
    data = json.loads(text)
    kept: list[DraftTest] = []
    dropped: list[str] = []
    for t in data.get("tests", []) if isinstance(data, dict) else []:
        name = str(t.get("name", "unnamed"))
        expected = t.get("expected")
        if expected not in ("fire", "no_fire", "not_applicable"):
            dropped.append(f"{name}: expected must be fire, no_fire or not_applicable")
            continue
        try:
            events = []
            for e in t.get("events", []):
                # The number does not matter to the rule; models often write "001" where the catalog wants DT-nnnn.
                if (
                    e.get("event_type") == "DEAL_CREATED"
                    and isinstance(e.get("payload"), dict)
                    and not re.fullmatch(r"DT-\d{4,}", str(e["payload"].get("deal_number", "")))
                ):
                    e["payload"]["deal_number"] = f"DT-9{len(kept) + len(dropped):04d}"
                datetime.fromisoformat(str(e["occurred_at"]).replace("Z", "+00:00"))
                events.append({"event_type": e["event_type"], "occurred_at": e["occurred_at"],
                               "payload": catalog.normalise(e["event_type"], e.get("payload") or {})})  # fmt: skip
            if not events:
                raise ValueError("no events")
            kept.append(DraftTest(name, expected, str(t.get("given", "")), events))
        except (KeyError, ValueError, ValidationError, catalog.UnknownEventType) as exc:
            dropped.append(f"{name}: {type(exc).__name__}: {str(exc)[:200]}")
    return kept, dropped


# --- the calls -----------------------------------------------------------------------------------------


def _call(session: Session, chat: llm.ChatModel | None, *, purpose: str, prompt_name: str, user: str, mode: llm.CacheMode,
          model: str, version: DocumentVersion | None, section_ids: list[UUID]) -> tuple[AiDraftRun, llm.Reply]:  # fmt: skip
    _, prompt_sha = llm.prompt(prompt_name)
    run = AiDraftRun(id=new_id(), purpose=purpose, document_version_id=version.id if version else None,
                     section_ids=section_ids, model=model, prompt_version=prompt_name, prompt_sha256=prompt_sha,
                     input_sha256=llm.input_sha(model, prompt_name, SYSTEM, user))  # fmt: skip
    session.add(run)
    try:
        with span("regwatch.draft", model=model, purpose=purpose) as sp:
            reply, sha = llm.complete(
                chat, model=model, prompt_version=prompt_name, system=SYSTEM, user=user, mode=mode
            )
            sp.set_attribute("cache_hit", reply.cache_hit)
            sp.set_attribute("tokens_in", reply.input_tokens or 0)
            sp.set_attribute("tokens_out", reply.output_tokens or 0)
            sp.set_attribute("latency_ms", reply.latency_ms or 0)
    except (llm.MissingApiKey, llm.CacheMiss) as exc:
        run.error = exc.message
        session.flush()
        raise
    run.input_sha256, run.cache_hit = sha, reply.cache_hit
    run.input_tokens, run.output_tokens, run.latency_ms = (
        reply.input_tokens,
        reply.output_tokens,
        reply.latency_ms,
    )
    try:
        run.raw_output = json.loads(reply.text)
    except json.JSONDecodeError:
        run.raw_output = {"text": reply.text[:20000]}
    session.flush()
    return run, reply


def draft_section(session: Session, section_id: UUID, *, chat: llm.ChatModel | None, mode: llm.CacheMode, model: str,
                  created_by: UUID | None = None) -> DraftOutcome:  # fmt: skip
    """Draft one section into a rule version (draft, or auto-rejected). The caller commits and runs validation."""
    target = session.get(DocumentSection, section_id)
    if target is None:
        raise ValueError(f"section {section_id} not found")
    version = session.get(DocumentVersion, target.document_version_id)
    doc = session.get(LegalDocument, version.document_id) if version else None
    if version is None or doc is None:
        raise ValueError(f"section {section_id} has no document")
    out = DraftOutcome(target.section_ref)
    sections = related_sections(session, target)
    template, _ = llm.prompt(DRAFT_PROMPT)
    user = render_draft_prompt(template, doc, sections, target.section_ref)
    card: cs.RuleCard | None = None
    last_run: AiDraftRun | None = None
    for attempt in range(MAX_RETRIES + 1):
        run, reply = _call(session, chat, purpose="rule_draft", prompt_name=DRAFT_PROMPT, user=user, mode=mode, model=model,
                           version=version, section_ids=[s.id for s in sections])  # fmt: skip
        out.run_ids.append(run.id)
        last_run = run
        try:
            card = parse_card(reply.text)
            run.schema_valid = True
            break
        except (json.JSONDecodeError, ValidationError, ValueError) as exc:
            run.schema_valid, run.error = False, f"{type(exc).__name__}: {str(exc)[:1500]}"
            if (
                attempt < MAX_RETRIES
            ):  # the error is cut short: the whole request must stay within the token cap
                user = f"{user}\n\n## Your previous answer was invalid\n\n{run.error[:400]}\n\nReturn a corrected JSON object."
    if card is None:
        out.reason = "schema: no valid card after retries"
        return out
    out.rule_key = card.rule_key
    raw = card.model_dump(mode="json", exclude_none=True)
    rule = session.execute(select(Rule).where(Rule.rule_key == card.rule_key)).scalars().first()
    if rule is None:
        rule = Rule(
            id=new_id(),
            rule_key=card.rule_key,
            jurisdiction=card.jurisdiction,
            title=card.title,
            category=card.category,
        )
        session.add(rule)
        session.flush()
    same = (
        session.execute(
            select(RuleVersion)
            .where(RuleVersion.rule_id == rule.id, RuleVersion.definition_sha256 == canonical_hash(raw))
            .order_by(RuleVersion.version_no)
        )
        .scalars()
        .first()
    )
    if same is not None:
        # The model wrote a card that is already stored (a re-run of the same law text): keep the one version.
        out.version_id, out.status, out.reason = same.id, same.status, f"duplicate of v{same.version_no}"
        missing_tests = (
            same.status == "draft"
            and not session.execute(
                select(func.count()).select_from(RuleTest).where(RuleTest.rule_version_id == same.id)
            ).scalar_one()
        )
        if (
            missing_tests
        ):  # an earlier run stored the card but no tests (the answer was cut off): write them now
            out.reason = None
            _add_tests(
                session, out, same, raw, chat=chat, mode=mode, model=model, version=version, target=target
            )
        return out
    number = (
        session.execute(
            select(func.max(RuleVersion.version_no)).where(RuleVersion.rule_id == rule.id)
        ).scalar()
        or 0
    ) + 1
    v = RuleVersion(id=new_id(), rule_id=rule.id, version_no=number, status="draft", definition=raw,
                    definition_sha256=canonical_hash(raw), effective_from=doc.operative_on or clock.now().date(),
                    origin="ai_draft", draft_run_id=last_run.id if last_run else None, created_by=created_by)  # fmt: skip
    session.add(v)
    session.flush()
    out.version_id, out.status = v.id, "draft"

    blocked = cs.needs_new_check(card.check)
    report = CardReport(card.rule_key)
    quotes_ok = add_citations(session, v, card, report)
    if last_run is not None:
        last_run.quotes_verified = quotes_ok
    if blocked:
        out.reason = "auto:needs_new_check"
    elif not quotes_ok:
        out.reason = "auto:quote_mismatch"
    if out.reason:
        detail = "; ".join(blocked or report.notes)
        versioning.transition(
            session, v, versioning.Request(to="rejected", comment=f"{out.reason} ({detail})"[:900])
        )
        out.status = "rejected"
        return out

    _add_tests(session, out, v, raw, chat=chat, mode=mode, model=model, version=version, target=target)
    return out


def _add_tests(session: Session, out: DraftOutcome, v: RuleVersion, raw: dict[str, Any], *, chat: llm.ChatModel | None,
               mode: llm.CacheMode, model: str, version: DocumentVersion, target: DocumentSection) -> None:  # fmt: skip
    """Test deals for a draft card, written by the model and kept only when every event passes the catalog."""
    test_template, _ = llm.prompt(TEST_PROMPT)
    test_user = test_template.replace("{{event_catalog}}", event_catalog_detail()).replace(
        "{{card}}", json.dumps(raw, separators=(",", ":"))
    )
    try:
        run, reply = _call(session, chat, purpose="test_generation", prompt_name=TEST_PROMPT, user=test_user, mode=mode,
                           model=model, version=version, section_ids=[target.id])  # fmt: skip
    except llm.MissingApiKey:
        raise
    except llm.CacheMiss as exc:
        # Offline (read mode) with no saved answer, e.g. the provider refused this card's tests when the cache was
        # warmed: test deals are optional, so the draft stays without them and the other sections go on. Only a
        # missing draft answer stops drafting.
        out.tests_saved, out.tests_dropped = 0, [f"test generation skipped: {exc.message}"]
        return
    except (
        Exception
    ) as exc:  # the provider refused (bad JSON, limits): the draft stays, without tests, for a re-run
        out.tests_saved, out.tests_dropped = (
            0,
            [f"test generation failed: {type(exc).__name__}: {str(exc)[:200]}"],
        )
        return
    out.run_ids.append(run.id)
    try:
        tests, dropped = parse_tests(reply.text)
    except json.JSONDecodeError as exc:
        tests, dropped = [], [f"test generation: {exc}"]
    run.schema_valid = bool(tests)
    for t in tests:
        session.add(RuleTest(id=new_id(), rule_version_id=v.id, name=t.name, expected=t.expected, origin="ai",
                             deal_fixture={"given": t.given, "events": t.events}))  # fmt: skip
    out.tests_saved, out.tests_dropped = len(tests), dropped
    session.flush()
