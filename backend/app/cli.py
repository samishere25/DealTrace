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


@app.callback()
def main() -> None:
    """DealTrace backend commands."""


if __name__ == "__main__":
    app()
