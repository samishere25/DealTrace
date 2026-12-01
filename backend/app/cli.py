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
DEFAULT_BATCHES = {"synthetic_v1": (42, 2000, 20000, True), "synthetic_v1_holdout": (4242, 1000, 30000, False)}


@sim_app.command("export")
def sim_export(batch: Annotated[str, typer.Option(help="synthetic_v1 or synthetic_v1_holdout")] = "synthetic_v1") -> None:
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
    tables = sim_batch.build(cfg, batch, seed_value, deals, start, hero)
    out = export.write_batch(root, batch, seed_value, deals, start, tables, cfg)
    typer.echo(f"wrote {out}: {len(tables['deals'])} deals, {len(tables['events'])} events, {len(tables['labels'])} labels")
    raise typer.Exit(validate.run(root, batch, cfg))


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


@app.callback()
def main() -> None:
    """DealTrace backend commands."""


if __name__ == "__main__":
    app()
