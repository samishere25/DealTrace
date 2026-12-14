"""The `dealtrace` command line. Later phases add seed, verify, rules, legal and ml commands."""

from __future__ import annotations

from typing import Annotated

import typer

from app.core.config import APP_VERSION

app = typer.Typer(name="dealtrace", help="DealTrace backend commands.", no_args_is_help=True)
users_app = typer.Typer(help="Manage users and roles.", no_args_is_help=True)
app.add_typer(users_app, name="users")


@app.command()
def version() -> None:
    """Print the backend version."""
    typer.echo(APP_VERSION)


@users_app.command("create")
def users_create(
    email: Annotated[str, typer.Option(help="Sign-in email")],
    role: Annotated[
        str, typer.Option(help="admin, compliance_officer, legal_reviewer, auditor or fi_manager")
    ],
    dealer: Annotated[str | None, typer.Option(help="Dealer name; required for fi_manager")] = None,
    group: Annotated[str | None, typer.Option(help="Dealer group name for group-wide roles")] = None,
    name: Annotated[str | None, typer.Option(help="Display name (new users only)")] = None,
) -> None:
    """Create a user, or grant another role to an existing one. The password is read from a hidden prompt."""
    from app.auth.admin import UserAdminError, create_or_grant
    from app.core.db import sync_tenant_session

    password: str | None = None
    with sync_tenant_session(None, role="owner") as session:
        from sqlalchemy import select

        from app.auth.models import User

        is_new = session.execute(select(User.id).where(User.email == email)).first() is None
    if is_new:
        if not name:
            name = typer.prompt("Display name")
        password = typer.prompt("Password", hide_input=True, confirmation_prompt=True)
        if len(password) < 12:
            typer.echo("Use at least 12 characters.", err=True)
            raise typer.Exit(1)
    try:
        with sync_tenant_session(None, role="owner") as session:
            result = create_or_grant(
                session, email=email, display_name=name, password=password, role=role,
                dealer_name=dealer, group_name=group,
            )  # fmt: skip
    except UserAdminError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    what = "Created" if result.created else "Updated"
    typer.echo(f"{what} {email}: role {result.role}" + (f" at dealer {dealer}" if dealer else ""))


@app.command()
def seed(
    deals: Annotated[int, typer.Option(help="Deals in batch synthetic_v1, including the hero deal")] = 2000,
    holdout: Annotated[
        bool, typer.Option(help="Also load synthetic_v1_holdout (1,000 deals, seed 4242)")
    ] = False,
) -> None:
    """Demo data (spec 14.3): Harborline Auto Group, five rooftops, demo users, the simulator API client,
    batch synthetic_v1 (seed 42) with hero deal DT-10482. Events go through POST /api/v1/ingest/events."""
    import time

    from app.core.config import get_settings
    from app.dms_sim.seed import ensure_tenant, generate_and_post

    settings = get_settings()
    t0 = time.monotonic()
    tenant = ensure_tenant(settings)
    typer.echo(f"tenant ready: {len(tenant.dealer_ids)} rooftops, demo users and the simulator client")

    def progress(stage: str, fraction: float) -> None:
        if int(fraction * 100) % 10 == 0:
            typer.echo(f"  {stage}: {fraction:.0%}")

    batches = [("synthetic_v1", 42, deals, True)] + (
        [("synthetic_v1_holdout", 4242, 1000, False)] if holdout else []
    )
    for label, seed_value, n, hero in batches:
        r = generate_and_post(
            settings, tenant, batch_label=label, seed=seed_value, deals=n, with_hero=hero, progress=progress
        )
        typer.echo(
            f"{label}: {r['deals_generated']} deals, {r['events']} events "
            f"({r['created']} created, {r['duplicates']} already there, {r['errors']} errors), "
            f"{r['issues_injected']} answer-key rows"
        )
        for line in r["first_errors"]:
            typer.echo(f"  error: {line}", err=True)
    typer.echo(f"seed finished in {time.monotonic() - t0:.0f}s")


sim_app = typer.Typer(help="Synthetic data exports (SYNTHETIC_DATA_SPEC).", no_args_is_help=True)
app.add_typer(sim_app, name="sim")
DEFAULT_BATCHES = {
    "synthetic_v1": (42, 2000, 20000, True),
    "synthetic_v1_holdout": (4242, 1000, 30000, False),
}


@sim_app.command("export")
def sim_export(
    batch: Annotated[str, typer.Option(help="synthetic_v1 or synthetic_v1_holdout")] = "synthetic_v1",
) -> None:
    """Write data/exports/<batch>/ (CSV + Parquet, manifest with SHA-256) in the spec catalog format, then validate."""
    from pathlib import Path

    from app.dms_sim import batch as sim_batch
    from app.dms_sim import export, reference, validate

    if batch not in DEFAULT_BATCHES:
        typer.echo(f"Unknown batch {batch!r}; use one of {', '.join(DEFAULT_BATCHES)}.", err=True)
        raise typer.Exit(1)
    seed_value, deals, start, hero = DEFAULT_BATCHES[batch]
    root = Path(__file__).resolve().parents[1]
    cfg = reference.load_cfg(root)
    tables = sim_batch.build(cfg, batch, seed_value, deals, start, hero)  # type: ignore[no-untyped-call]
    out = export.write_batch(root, batch, seed_value, deals, start, tables, cfg)
    typer.echo(
        f"wrote {out}: {len(tables['deals'])} deals, {len(tables['events'])} events, {len(tables['labels'])} labels"
    )
    raise typer.Exit(validate.run(root, batch, cfg))  # type: ignore[no-untyped-call]


legal_app = typer.Typer(help="Official legal documents (spec 11, 14.4).", no_args_is_help=True)
app.add_typer(legal_app, name="legal")
regwatch_app = typer.Typer(help="RegWatch maintenance.", no_args_is_help=True)
app.add_typer(regwatch_app, name="regwatch")


@legal_app.command("fetch-seed")
def legal_fetch_seed() -> None:
    """Fetch the tracked official documents once into data/regwatch_seed/ (network; about one request a second)."""
    from app.regwatch.replay import SEED, fetch_seed

    docs = fetch_seed()
    typer.echo(f"saved {len(docs)} documents and {SEED / 'manifest.yaml'}")
    for d in docs:
        typer.echo(f"  {d['external_id']:<24} {d['instrument_type']:<16} {d['status']}")


@legal_app.command("load-seed")
def legal_load_seed() -> None:
    """Load data/regwatch_seed/ into the database without the network (replay mode)."""
    from app.core.config import get_settings
    from app.core.db import sync_tenant_session
    from app.core.storage import docs_bucket, put_bytes
    from app.regwatch.embed import embedder_from
    from app.regwatch.replay import load_seed

    bucket = docs_bucket()
    with sync_tenant_session(None) as session:
        report = load_seed(
            session, store=lambda k, b, m: put_bytes(bucket, k, b, m), embedder=embedder_from(get_settings())
        )
    typer.echo(
        f"{report.documents} documents, {report.new_versions} new versions, {report.sections} sections, "
        f"{report.embedded} embedded, {report.status_changes} status changes"
    )


@regwatch_app.command("embed")
def regwatch_embed() -> None:
    """Embed every stored section that has no embedding yet (needs an embedding provider; Groq has none)."""
    from app.core.config import get_settings
    from app.core.db import sync_tenant_session
    from app.regwatch.embed import embed_missing, embedder_from

    embedder = embedder_from(get_settings())
    if embedder is None:
        typer.echo(
            "No embedding provider is configured (Groq has no embeddings API); law search uses keyword matching.",
            err=True,
        )
        raise typer.Exit(1)
    with sync_tenant_session(None) as session:
        n = embed_missing(session, embedder)
    typer.echo(f"embedded {n} sections")


rules_app = typer.Typer(help="Rule versions (spec 8.2, 9).", no_args_is_help=True)
app.add_typer(rules_app, name="rules")


@rules_app.command("load-gold")
def rules_load_gold(
    by: Annotated[
        str, typer.Option("--by", help="Email of the person loading the cards (recorded as created_by)")
    ],
    skip_replay: Annotated[
        bool, typer.Option("--skip-replay", help="Skip the impact replay (versions stay in draft)")
    ] = False,
) -> None:
    """Load data/gold and data/policy_cards as rule versions (origin gold) and move them to in_review when every
    check passes. Cards with a <<PASTE>> quote stay in draft. Nothing is approved here."""
    from sqlalchemy import select

    from app.auth.models import User
    from app.core.db import sync_tenant_session
    from app.core.storage import docs_bucket, put_bytes
    from app.rules.load_gold import load

    bucket = docs_bucket()
    with sync_tenant_session(None, role="owner") as session:
        user = session.execute(select(User).where(User.email == by.lower())).scalars().first()
        if user is None:
            typer.echo(f"No user {by}; create one with `dealtrace users create` first.", err=True)
            raise typer.Exit(1)
        report = load(session, loaded_by=user.id, store=lambda k, b, m: put_bytes(bucket, k, b, m),
                      replay_deals=not skip_replay)  # fmt: skip
    typer.echo(report.policy_document)
    for r in report.cards:
        typer.echo(f"  {r.rule_key:<42} v{r.version_no or '-'} {r.status:<10} quotes {r.quotes_verified}/{r.quotes_total} "
                   f"tests {r.tests_passed}/{r.tests_total} would fire {r.would_fire} conflicts {r.conflicts}")  # fmt: skip
        for note in r.notes:
            typer.echo(f"      {note}")


@rules_app.command("close-stale-drafts")
def rules_close_stale_drafts() -> None:
    """Close drafts older than the active version of their rule (rejected by the system with auto:superseded).
    Activation does this itself; this cleans up drafts left from before. Safe to run again."""
    from app.core.db import sync_tenant_session
    from app.rules.models import Rule
    from app.rules.versioning import close_stale_drafts

    with sync_tenant_session(None, role="owner") as session:
        closed = close_stale_drafts(session)
        for v in closed:
            rule = session.get(Rule, v.rule_id)
            typer.echo(f"  {rule.rule_key if rule else v.rule_id} v{v.version_no}: {v.rejected_reason}")
    typer.echo(f"closed {len(closed)} stale draft(s)")


ml_app = typer.Typer(help="Models and benchmarks (spec 12.3, 7.4).", no_args_is_help=True)
app.add_typer(ml_app, name="ml")


@ml_app.command("train-iforest")
def ml_train_iforest() -> None:
    """Isolation Forest per product type on every stored deal; scores every product into product_price_scores."""
    from app.workers.tasks import ml_train

    for ptype, report in ml_train("pricing_outlier_iforest").items():
        typer.echo(f"  {ptype:<12} {report}")


@ml_app.command("train-xgb")
def ml_train_xgb() -> None:
    """Reviewer-confirmation XGBoost on synthetic labels (planted = confirmed), split by deal."""
    from app.workers.tasks import ml_train

    typer.echo(str(ml_train("reviewer_confirm_xgb")))


@ml_app.command("benchmark")
def ml_benchmark() -> None:
    """Detector benchmark: every active rule on every stored deal against the answer key (eval_runs)."""
    from app.workers.tasks import eval_detector_benchmark

    m = eval_detector_benchmark()
    typer.echo(f"{m['dataset']}: overall {m['overall']}, confusion {m['confusion_matrix']}")


demo_app = typer.Typer(help="Offline demo (spec 14.4).", no_args_is_help=True)
app.add_typer(demo_app, name="demo")


@demo_app.command("replay")
def demo_replay() -> None:
    """Scenarios ca_cars_act and ftc_cars_withdrawal (use REGWATCH_MODE=replay and LLM_CACHE_MODE=read)."""
    from app.core.db import sync_tenant_session
    from app.ops.demo import replay

    with sync_tenant_session(None, role="owner") as session:
        report = replay(session)
    for line in report.lines:
        typer.echo(line)


@demo_app.command("tamper")
def demo_tamper(seq: Annotated[int, typer.Option(help="Event to change on the hero deal")] = 5) -> None:
    """Change one hero-deal event as a superuser would, show the broken seq, then restore it."""
    from app.core.db import sync_tenant_session
    from app.ops.demo import tamper

    with sync_tenant_session(None, role="owner") as session:
        for line in tamper(session, seq):
            typer.echo(line)


@demo_app.command("tamper-pack")
def demo_tamper_pack(
    deal: Annotated[str, typer.Option(help="Deal whose latest evidence pack is changed")] = "DT-10482",
    undo: Annotated[bool, typer.Option("--restore", help="Remove the changed copy again")] = False,
) -> None:
    """Put a changed copy of the deal's latest evidence pack on top of the locked original, so Verify pack shows
    Mismatch; --restore removes it (the locked original was never touched)."""
    from sqlalchemy import select

    from app.core.db import sync_tenant_session
    from app.events.models import Deal
    from app.evidence import service as evidence
    from app.evidence.models import EvidencePack

    with sync_tenant_session(None, role="owner") as session:
        d = session.execute(select(Deal).where(Deal.deal_number == deal)).scalar_one_or_none()
        pack = session.execute(select(EvidencePack).where(EvidencePack.deal_id == d.id).order_by(EvidencePack.created_at.desc())
                               .limit(1)).scalar_one_or_none() if d else None  # fmt: skip
        if pack is None:
            typer.echo(f"{deal} has no evidence pack yet. Export one from the deal page first.", err=True)
            raise typer.Exit(1)
        if undo:
            typer.echo(f"Removed {evidence.restore(pack)} changed version(s) of pack {pack.id}.")
        else:
            version = evidence.tamper(pack)
            typer.echo(f"Put a changed copy of pack {pack.id} on top (version {version}); the exported version "
                       f"{pack.object_version_id} is locked until {pack.retain_until.date().isoformat()} and stays.")  # fmt: skip
        result = evidence.verify(session, pack)
        typer.echo(f"Verify: {result.status}")
        for c in result.checks:
            typer.echo(f"  {'ok ' if c.ok else 'BAD'} {c.name}: {c.detail}")


@demo_app.command("warm")
def demo_warm(
    mode: Annotated[
        str, typer.Option(help="readwrite: ask Groq on a cache miss and save; read: cache only")
    ] = "read",
    gap: Annotated[float, typer.Option(help="Seconds to wait after each live answer (Groq limits)")] = 60.0,
    first: Annotated[int, typer.Option(help="Only the first N questions (0: all)")] = 0,
) -> None:
    """Ask every demo question (data/demo_questions.json) once; with --mode read, prove zero model calls."""
    import asyncio

    from app.ops.warm import load_questions, warm

    if mode not in ("read", "readwrite"):
        typer.echo("--mode is read or readwrite.", err=True)
        raise typer.Exit(2)
    questions = load_questions()
    questions = questions[:first] if first > 0 else questions
    outcomes = asyncio.run(warm(questions, mode="read" if mode == "read" else "readwrite", gap_s=gap))
    for o in outcomes:
        typer.echo(
            f"{o.deal}  {o.source:<6}  {o.seconds:6.1f}s  {o.question}"
            + (f"  ({o.error})" if o.error else "")
        )
    live = sum(o.source == "live" for o in outcomes)
    failed = sum(o.source == "error" for o in outcomes)
    typer.echo(f"{len(outcomes)} questions: {len(outcomes) - live - failed} from the cache, {live} from Groq, "
               f"{failed} failed (mode {mode})")  # fmt: skip
    if failed:
        raise typer.Exit(1)


llm_app = typer.Typer(help="The language model (Groq).", no_args_is_help=True)
app.add_typer(llm_app, name="llm")


@llm_app.command("check")
def llm_check(
    chat: Annotated[bool, typer.Option(help="Also send one tiny request (about a hundred tokens)")] = False,
) -> None:
    """Keys, model and cache, without printing a key."""
    from app.core.config import get_settings
    from app.ops.llm_check import check

    report = check(get_settings(), chat=chat)
    for line in report.lines:
        typer.echo(line)
    if not report.ok:
        raise typer.Exit(1)


@app.command("openapi-ts")
def openapi_ts(
    out: Annotated[str, typer.Option(help="Output file")] = "../frontend/src/types/api.gen.ts",
) -> None:
    """Write TypeScript types for every schema in the OpenAPI document (make types)."""
    from pathlib import Path

    from app.main import create_app
    from app.ops.openapi_ts import render

    text = render(create_app().openapi())
    Path(out).write_text(text, encoding="utf-8")
    typer.echo(f"wrote {out} ({text.count('export type')} types)")


@app.command("rebuild-projections")
def rebuild_projections(
    check: Annotated[bool, typer.Option("--check", help="Compare only; write nothing")] = False,
) -> None:
    """Rebuild deal_versions and deal_current from deal_events (runs as dealtrace_owner)."""
    from app.core.db import sync_tenant_session
    from app.events.rebuild import rebuild

    with sync_tenant_session(None, role="owner") as session:
        report = rebuild(session, check_only=check)
    typer.echo(f"{report.deals} deals, {report.versions} versions; {len(report.mismatches)} differences")
    for line in report.mismatches[:50]:
        typer.echo(f"  {line}")
    if check and report.mismatches:
        raise typer.Exit(1)


@app.command()
def verify(deal: Annotated[str, typer.Option("--deal", help="Deal number, e.g. DT-10482")]) -> None:
    """Recompute a deal's hash chain from seq 1 and report verified or the first broken seq."""
    from sqlalchemy import select

    from app.core.db import sync_tenant_session
    from app.events.integrity import verify_deal_sync
    from app.events.models import Deal

    with sync_tenant_session(None, role="owner") as session:
        deals = list(session.execute(select(Deal).where(Deal.deal_number == deal)).scalars())
        if not deals:
            typer.echo(f"No deal {deal}.", err=True)
            raise typer.Exit(1)
        broken = False
        for d in deals:
            r = verify_deal_sync(session, d.id)
            if r.status == "verified":
                typer.echo(f"{deal}: verified ({r.checked} events, head {r.head_hash[:12]})")
            else:
                broken = True
                typer.echo(
                    f"{deal}: BROKEN at seq {r.first_bad_seq} ({r.reason}); "
                    f"expected {r.expected_hash}, stored {r.stored_hash}"
                )
    if broken:
        raise typer.Exit(2)


agent_app = typer.Typer(
    help="The agent guardrail: keys for AI agents and the MCP server.", no_args_is_help=True
)
app.add_typer(agent_app, name="agent")


@agent_app.command("key")
def agent_key(
    name: Annotated[
        str, typer.Option(help="Which agent the key is for, shown in the audit log")
    ] = "F&I menu agent",
) -> None:
    """Create an API key with the precheck:run scope (POST /api/v1/agent/precheck). Shown once; only its hash is kept."""
    import secrets

    from sqlalchemy import select

    from app.auth.models import ApiClient
    from app.core.db import new_id, sync_tenant_session
    from app.core.security import sha256_token
    from app.dms_sim.seed import GROUP_NAME
    from app.tenancy.models import DealerGroup

    raw = "dt_agent_" + secrets.token_urlsafe(32)
    with sync_tenant_session(None, role="owner") as s:
        group = s.execute(select(DealerGroup).where(DealerGroup.name == GROUP_NAME)).scalar_one_or_none()
        if group is None:
            typer.echo(f"No dealer group {GROUP_NAME}; run the seed first.", err=True)
            raise typer.Exit(1)
        s.add(ApiClient(id=new_id(), dealer_group_id=group.id, name=name, key_hash=sha256_token(raw),
                        scopes=["precheck:run"]))  # fmt: skip
    typer.echo(f"API key for {name} (scope precheck:run). It is shown once; keep it out of chat and git:")
    typer.echo(raw)


@agent_app.command("mcp")
def agent_mcp() -> None:
    """Run the MCP server on stdin/stdout (tool dealtrace_precheck). Reads DEALTRACE_API_URL and DEALTRACE_API_KEY."""
    from app.agentguard.mcp_server import main as serve

    serve()


@app.callback()
def main() -> None:
    """DealTrace backend commands."""
    # Register every mapped table, so a command touching one model can resolve its foreign keys to the others
    # (legal_status_history.recorded_by -> users, for example).
    import importlib

    importlib.import_module("app.models")


if __name__ == "__main__":
    app()
