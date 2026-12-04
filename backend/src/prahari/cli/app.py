"""PRAHARI CLI entrypoint."""

from __future__ import annotations

import asyncio
from uuid import UUID

import typer
from sqlalchemy import select

from prahari.adapters.db import tables
from prahari.adapters.db.engine import create_db_engine
from prahari.adapters.db.repositories.auth_repo import PostgresAuthRepository
from prahari.adapters.db.uow import platform_tx
from prahari.application.admin_auth import IssueApiClientInput, issue_api_client
from prahari.core.clock import SystemClock
from prahari.settings import get_settings

app = typer.Typer(name="prahari", help="PRAHARI operations and developer CLI.", no_args_is_help=True)
api_client_app = typer.Typer(name="api-client", help="Manage API machine clients.", no_args_is_help=True)
app.add_typer(api_client_app, name="api-client")


@app.callback()
def main() -> None:
    """PRAHARI CLI root command."""


async def _create_api_client_async(
    *,
    tenant_code: str,
    name: str,
    scopes: list[str],
    environment: str,
) -> tuple[str, str, UUID]:
    settings = get_settings()
    engine = create_db_engine(settings)
    try:
        async with platform_tx(engine) as conn:
            row = (
                await conn.execute(
                    select(tables.tenants.c.id).where(tables.tenants.c.code == tenant_code.upper())
                )
            ).first()
            if row is None:
                msg = f"Unknown tenant code: {tenant_code}"
                raise typer.BadParameter(msg)
            tenant_id: UUID = row.id

        repo = PostgresAuthRepository(engine)
        issued = await issue_api_client(
            repo=repo,
            settings=settings,
            clock=SystemClock(),
            params=IssueApiClientInput(
                tenant_id=tenant_id,
                name=name,
                scopes=scopes,
                allowed_ips=None,
                created_by=tenant_id,
                environment=environment,
            ),
        )
        return issued.api_key, issued.signing_secret_b64, issued.summary.id
    finally:
        await engine.dispose()


@api_client_app.command("create")
def api_client_create(
    tenant: str = typer.Option(..., "--tenant", help="Tenant code, e.g. PRBA"),
    name: str = typer.Option(..., "--name", help="Client name"),
    scopes: str = typer.Option(..., "--scopes", help="Comma-separated permission scopes"),
    environment: str = typer.Option("test", "--env", help="Key prefix env: test or live"),
) -> None:
    """Create a signed API client for a tenant and print its secrets once."""
    scope_list = [s.strip() for s in scopes.split(",") if s.strip()]
    api_key, secret_b64, client_id = asyncio.run(
        _create_api_client_async(
            tenant_code=tenant,
            name=name,
            scopes=scope_list,
            environment=environment,
        )
    )
    typer.echo(f"client_id={client_id}")
    typer.echo(f"api_key={api_key}")
    typer.echo(f"signing_secret_b64={secret_b64}")
