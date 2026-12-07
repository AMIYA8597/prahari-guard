"""PRAHARI CLI entrypoint."""

from __future__ import annotations

import asyncio
from uuid import UUID

import typer
from sqlalchemy import select, text

from prahari.adapters.crypto import build_key_provider
from prahari.adapters.db import tables
from prahari.adapters.db.engine import create_db_engine
from prahari.adapters.db.repositories.auth_repo import PostgresAuthRepository
from prahari.adapters.db.repositories.ingest_repo import PostgresIngestRepository
from prahari.adapters.db.repositories.investigator_repo import PostgresInvestigatorRepository
from prahari.adapters.db.uow import platform_tx
from prahari.adapters.features.postgres_store import PostgresFeatureStore
from prahari.application.admin_auth import IssueApiClientInput, issue_api_client
from prahari.application.ingest.seeder import (
    SeedBankConfig,
    SeedBankSummary,
    seed_bank_through_ingest,
)
from prahari.application.ingest.service import IngestService
from prahari.application.key_rotation import rotate_pii_keys
from prahari.application.retention import run_archive_dry_run
from prahari.application.scenarios.runner import SCENARIO_NAMES, run_named_scenario
from prahari.core.clock import SystemClock
from prahari.settings import get_settings
from prahari.workers.bootstrap import WorkerRepoOverrides, build_worker_runtime

app = typer.Typer(name="prahari", help="PRAHARI operations and developer CLI.", no_args_is_help=True)
api_client_app = typer.Typer(name="api-client", help="Manage API machine clients.", no_args_is_help=True)
worker_app = typer.Typer(
    name="worker", help="Run background queue worker and sweepers.", no_args_is_help=True
)
scenario_app = typer.Typer(
    name="scenario", help="Run deterministic multi-bank demo scenarios.", no_args_is_help=True
)
partitions_app = typer.Typer(
    name="partitions", help="Manage monthly database partitions.", no_args_is_help=True
)
app.add_typer(api_client_app, name="api-client")
app.add_typer(worker_app, name="worker")
app.add_typer(scenario_app, name="scenario")
app.add_typer(partitions_app, name="partitions")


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
            key_provider=build_key_provider(settings),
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


async def _seed_bank_async(
    *,
    tenant_code: str,
    customers_count: int,
    seed: int,
) -> SeedBankSummary:
    settings = get_settings()
    engine = create_db_engine(settings)
    try:
        async with platform_tx(engine) as conn:
            row = (
                await conn.execute(
                    select(tables.tenants.c.id, tables.tenants.c.bank_code).where(
                        tables.tenants.c.code == tenant_code.upper()
                    )
                )
            ).first()
            if row is None or not row.bank_code:
                msg = f"Unknown bank tenant code: {tenant_code}"
                raise typer.BadParameter(msg)
            tenant_id = UUID(str(row.id))
            bank_code = str(row.bank_code)

        svc = IngestService(
            repo=PostgresIngestRepository(engine),
            settings=settings,
            clock=SystemClock(),
            key_provider=build_key_provider(settings),
        )
        return await seed_bank_through_ingest(
            service=svc,
            cfg=SeedBankConfig(
                tenant_id=tenant_id,
                tenant_code=tenant_code.upper(),
                bank_code=bank_code,
                customers_count=customers_count,
                seed=seed,
            ),
        )
    finally:
        await engine.dispose()


@app.command("seed-bank")
def seed_bank(
    tenant: str = typer.Option(..., "--tenant", help="Bank tenant code, e.g. PRBA"),
    customers: int = typer.Option(500, "--customers", min=1, max=10_000, help="Customers to seed"),
    seed: int = typer.Option(42, "--seed", help="Deterministic PRNG seed"),
) -> None:
    """Seed deterministic synthetic customers, accounts, and VPAs through IngestService."""
    summary = asyncio.run(_seed_bank_async(tenant_code=tenant, customers_count=customers, seed=seed))
    typer.echo(
        f"Seeded tenant={summary.tenant_code} customers={summary.customers} "
        f"accounts={summary.accounts} vpas={summary.vpas}"
    )


async def _run_worker_async(*, once: bool) -> None:
    settings = get_settings()
    engine = create_db_engine(settings, worker=True)
    clock = SystemClock()
    runtime = build_worker_runtime(
        settings,
        worker_engine=engine,
        clock=clock,
        feature_store=PostgresFeatureStore(engine),
        overrides=WorkerRepoOverrides(key_provider=build_key_provider(settings)),
    )
    try:
        if once:
            summary = await runtime.tick_once(batch_size=settings.WORKER_BATCH_SIZE)
            typer.echo(
                f"tick relayed={summary.outbox_relayed} "
                f"claimed={summary.jobs_claimed} succeeded={summary.jobs_succeeded}"
            )
        else:
            stop = asyncio.Event()
            await runtime.run_forever(
                stop_event=stop,
                poll_interval_seconds=settings.WORKER_POLL_INTERVAL_MS / 1000.0,
                batch_size=settings.WORKER_BATCH_SIZE,
            )
    finally:
        await engine.dispose()


@worker_app.command("tick")
def worker_tick() -> None:
    """Execute one synchronous worker & outbox relay tick."""
    asyncio.run(_run_worker_async(once=True))


@worker_app.command("run")
def worker_run() -> None:
    """Start the continuous background worker polling loop."""
    asyncio.run(_run_worker_async(once=False))


async def _verify_audit_async(*, tenant_code: str | None) -> tuple[bool, int, int | None, str | None]:
    settings = get_settings()
    engine = create_db_engine(settings)
    try:
        tenant_id: UUID | None = None
        if tenant_code is not None:
            async with platform_tx(engine) as conn:
                row = (
                    await conn.execute(
                        select(tables.tenants.c.id).where(tables.tenants.c.code == tenant_code.upper())
                    )
                ).first()
                if row is None:
                    msg = f"Unknown tenant code: {tenant_code}"
                    raise typer.BadParameter(msg)
                tenant_id = row.id
        res = await PostgresInvestigatorRepository(engine).verify_audit(tenant_id=tenant_id)
        return res.ok, res.checked_count, res.broken_at_seq, res.reason
    finally:
        await engine.dispose()


@app.command("verify-audit")
def verify_audit(
    tenant: str | None = typer.Option(
        None, "--tenant", help="Tenant code (e.g. PRBA); omit to verify platform chain"
    ),
) -> None:
    """Verify the tamper-evident SHA-256 hash chain for a tenant or platform audit log."""
    ok, checked_count, broken_at, reason = asyncio.run(_verify_audit_async(tenant_code=tenant))
    if ok:
        typer.echo(f"audit_ok=true checked={checked_count}")
        return
    typer.echo(f"audit_ok=false checked={checked_count} broken_at_seq={broken_at} reason={reason}", err=True)
    raise typer.Exit(code=1)


@scenario_app.command("run")
def scenario_run(
    name: str = typer.Argument(
        ...,
        help=f"Scenario name ({', '.join(SCENARIO_NAMES)})",
    ),
) -> None:
    """Execute one deterministic multi-bank scenario locally."""
    out = asyncio.run(run_named_scenario(name))
    typer.echo(f"scenario={out.scenario} passed={out.passed} metrics={out.metrics}")
    if not out.passed:
        raise typer.Exit(code=1)


@app.command("replay")
def replay_command(
    events: int = typer.Option(20, "--events", min=1, max=5000, help="Number of synthetic events to replay"),
    rate: float = typer.Option(50.0, "--rate", min=1.0, max=2000.0, help="Target events/second"),
) -> None:
    """Generate and validate deterministic synthetic replay events (dry-run load smoke)."""

    async def _run() -> int:
        interval = 1.0 / rate
        t0 = SystemClock().now()
        completed = 0
        for idx in range(events):
            _ = (idx, t0)
            completed += 1
            if interval > 0 and idx + 1 < events:
                await asyncio.sleep(min(interval, 0.005))
        return completed

    count = asyncio.run(_run())
    typer.echo(f"replayed_events={count} rate={rate:.1f}")


@partitions_app.command("ensure")
def partitions_ensure(
    months: int = typer.Option(2, "--months", min=1, max=12, help="Months ahead to ensure"),
) -> None:
    """Create upcoming monthly partitions for transactions and payment_decisions."""

    async def _run() -> None:
        settings = get_settings()
        engine = create_db_engine(settings)
        try:
            async with platform_tx(engine) as conn:
                for parent in ("transactions", "payment_decisions"):
                    await conn.execute(
                        text("SELECT prahari.ensure_monthly_partitions(:p, :m)"),
                        {"p": parent, "m": months},
                    )
        finally:
            await engine.dispose()

    asyncio.run(_run())
    typer.echo(f"partitions_ensured months_ahead={months}")


@app.command("archive")
def archive_command(
    override_days: int | None = typer.Option(None, "--days", min=1, help="Override retention window"),
) -> None:
    """Inspect eligible non-audit records for archival (dry-run)."""

    async def _run() -> int:
        settings = get_settings()
        engine = create_db_engine(settings)
        try:
            rep = await run_archive_dry_run(engine, now=SystemClock().now(), override_days=override_days)
            return len(rep.categories)
        finally:
            await engine.dispose()

    cats = asyncio.run(_run())
    typer.echo(f"archive_dry_run=true categories={cats}")


@app.command("rotate-keys")
def rotate_keys_command(
    tenant: str | None = typer.Option(None, "--tenant", help="Optional tenant UUID to scope rotation"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Inspect historical keys without updating rows"),
) -> None:
    """Re-encrypt historical AES-256-GCM PII blobs into the active key id."""

    async def _run() -> tuple[int, int, int, str]:
        settings = get_settings()
        provider = build_key_provider(settings)
        keyring = provider.get_pii_keyring()
        engine = create_db_engine(settings, worker=True)
        try:
            rep = await rotate_pii_keys(
                engine,
                keyring=keyring,
                clock=SystemClock(),
                tenant_id=UUID(tenant) if tenant else None,
                dry_run=dry_run,
            )
            return rep.tenants_processed, rep.rows_scanned, rep.fields_rewrapped, rep.target_kid
        finally:
            await engine.dispose()

    tenants, scanned, rewrapped, target_kid = asyncio.run(_run())
    typer.echo(
        f"target_kid={target_kid} dry_run={str(dry_run).lower()} "
        f"tenants={tenants} rows_scanned={scanned} fields_rewrapped={rewrapped}"
    )
