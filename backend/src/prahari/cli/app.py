"""PRAHARI CLI entrypoint."""

from __future__ import annotations

import asyncio
from uuid import UUID

import typer
from sqlalchemy import select, text

from prahari.adapters.crypto import build_key_provider
from prahari.adapters.db import tables
from prahari.adapters.db.engine import create_db_engine
from prahari.adapters.db.key_rotation import encrypt_legacy_case_notes, rotate_pii_keys
from prahari.adapters.db.repositories.auth_repo import PostgresAuthRepository
from prahari.adapters.db.repositories.ingest_repo import PostgresIngestRepository
from prahari.adapters.db.repositories.investigator_repo import PostgresInvestigatorRepository
from prahari.adapters.db.retention import (
    ArchiveDryRunReport,
    retention_policy_from_settings,
    run_archive_dry_run,
)
from prahari.adapters.db.uow import platform_tx
from prahari.adapters.features.postgres_store import PostgresFeatureStore
from prahari.adapters.models.yaml_loader import load_scenario_resources
from prahari.application.admin_auth import IssueApiClientInput, issue_api_client
from prahari.application.ingest.seeder import (
    SeedBankConfig,
    SeedBankSummary,
    seed_bank_through_ingest,
)
from prahari.application.ingest.service import IngestService
from prahari.application.scenarios.runner import SCENARIO_NAMES, replay_scenarios, run_named_scenario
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
        # Verify the whole chain in bounded windows, each anchored on the previous entry.
        inv_repo = PostgresInvestigatorRepository(
            engine, keyring=build_key_provider(settings).get_pii_keyring()
        )
        checked = 0
        from_seq = 1
        while True:
            res = await inv_repo.verify_audit(tenant_id=tenant_id, from_seq=from_seq, limit=5000)
            checked += res.checked_count
            if not res.ok or res.next_from_seq is None:
                return res.ok, checked, res.broken_at_seq, res.reason
            from_seq = res.next_from_seq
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
    out = asyncio.run(run_named_scenario(name, load_scenario_resources()))
    typer.echo(f"scenario={out.scenario} passed={out.passed} metrics={out.metrics}")
    if not out.passed:
        raise typer.Exit(code=1)


@app.command("replay")
def replay_command(
    events: int = typer.Option(20, "--events", min=1, max=5000, help="Number of scenario runs to replay"),
    rate: float = typer.Option(50.0, "--rate", min=1.0, max=2000.0, help="Maximum runs/second"),
) -> None:
    """Replay the deterministic scenarios round-robin and print measured results."""
    out = asyncio.run(
        replay_scenarios(events=events, rate=rate, clock=SystemClock(), resources=load_scenario_resources())
    )
    typer.echo(
        f"replayed_events={out.events} passed={out.passed} failed={out.failed} "
        f"per_scenario={out.per_scenario} elapsed_s={out.elapsed_seconds} "
        f"achieved_rate={out.achieved_rate}"
    )
    if out.failed:
        raise typer.Exit(code=1)


@partitions_app.command("ensure")
def partitions_ensure(
    months: int = typer.Option(2, "--months", min=1, max=12, help="Months ahead to ensure"),
) -> None:
    """Create upcoming monthly partitions for transactions and payment_decisions."""

    async def _run() -> None:
        settings = get_settings()
        engine = create_db_engine(settings, worker=True)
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
def archive_command() -> None:
    """Dry run of the worker retention purge: count what would be deleted now (deletes nothing)."""

    async def _run() -> ArchiveDryRunReport:
        settings = get_settings()
        engine = create_db_engine(settings)
        try:
            return await run_archive_dry_run(
                engine, now=SystemClock().now(), policy=retention_policy_from_settings(settings)
            )
        finally:
            await engine.dispose()

    rep = asyncio.run(_run())
    for cat in rep.categories:
        typer.echo(
            f"{cat.category} table={cat.table_name} eligible={cat.eligible_count} total={cat.total_count}"
        )
    typer.echo(f"archive_dry_run=true categories={len(rep.categories)}")


@app.command("encrypt-case-notes")
def encrypt_case_notes_command(
    tenant: str | None = typer.Option(None, "--tenant", help="Optional tenant UUID to scope the backfill"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Count plaintext notes without changing rows"),
) -> None:
    """Encrypt legacy plaintext case-note bodies into body_enc (idempotent, audited; R13)."""

    async def _run() -> tuple[int, int]:
        settings = get_settings()
        keyring = build_key_provider(settings).get_pii_keyring()
        engine = create_db_engine(settings, worker=True)
        try:
            rep = await encrypt_legacy_case_notes(
                engine,
                keyring=keyring,
                clock=SystemClock(),
                tenant_id=UUID(tenant) if tenant else None,
                dry_run=dry_run,
            )
            return rep.tenants_processed, rep.notes_encrypted
        finally:
            await engine.dispose()

    tenants, count = asyncio.run(_run())
    label = "plaintext_notes" if dry_run else "notes_encrypted"
    typer.echo(f"dry_run={str(dry_run).lower()} tenants={tenants} {label}={count}")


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
