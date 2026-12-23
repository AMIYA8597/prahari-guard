"""Retention categories and a non-destructive dry run of the worker retention purge (Section 8.3)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from prahari.adapters.db import tables
from prahari.adapters.db.repositories.retention_repo import RetentionPolicy
from prahari.adapters.db.uow import platform_tx, tenant_tx
from prahari.core.timeutil import ensure_utc
from prahari.domain.enums import JobStatus
from prahari.settings import Settings


@dataclass(frozen=True, slots=True)
class RetentionCategoryPolicy:
    """Retention policy rule for one table category."""

    category: str
    table_name: str
    retain_forever: bool
    retention_days: int | None
    rationale: str


def retention_policy_from_settings(settings: Settings) -> RetentionPolicy:
    """The single place the worker purge and the CLI dry run read their retention windows from."""
    return RetentionPolicy(
        jobs_days=settings.RETENTION_JOBS_DAYS,
        outbox_days=settings.RETENTION_OUTBOX_DAYS,
        nonce_hours=settings.RETENTION_NONCE_HOURS,
        batch_size=settings.RETENTION_PURGE_BATCH,
    )


def retention_category_policies(policy: RetentionPolicy) -> tuple[RetentionCategoryPolicy, ...]:
    """Describe every row class the worker purge touches, using the purge's own windows."""
    return (
        RetentionCategoryPolicy(
            category="audit_events",
            table_name="prahari.audit_log",
            retain_forever=True,
            retention_days=None,
            rationale="Append-only financial & compliance audit chain (Rule R11); never purged.",
        ),
        RetentionCategoryPolicy(
            category="evidence_records",
            table_name="prahari.hold_events",
            retain_forever=True,
            retention_days=None,
            rationale="Immutable SOP hold event trail and RBI retention floor (5+ years after closure).",
        ),
        RetentionCategoryPolicy(
            category="idempotency_keys",
            table_name="prahari.idempotency_keys",
            retain_forever=False,
            retention_days=None,
            rationale="Request replay cache; purged once `expires_at` has passed (24 h TTL).",
        ),
        RetentionCategoryPolicy(
            category="request_nonces",
            table_name="prahari.request_nonces",
            retain_forever=False,
            retention_days=None,
            rationale=f"HMAC replay nonces older than {policy.nonce_hours} h (RETENTION_NONCE_HOURS).",
        ),
        RetentionCategoryPolicy(
            category="published_outbox",
            table_name="prahari.outbox",
            retain_forever=False,
            retention_days=policy.outbox_days,
            rationale="Outbox rows already published (`published_at IS NOT NULL`), RETENTION_OUTBOX_DAYS.",
        ),
        RetentionCategoryPolicy(
            category="finished_jobs",
            table_name="prahari.jobs",
            retain_forever=False,
            retention_days=policy.jobs_days,
            rationale="SUCCEEDED and DEAD queue items by `finished_at`, RETENTION_JOBS_DAYS.",
        ),
        RetentionCategoryPolicy(
            category="revoked_tokens",
            table_name="prahari.revoked_tokens",
            retain_forever=False,
            retention_days=None,
            rationale="Revoked-token entries whose token has expired (cannot be replayed any more).",
        ),
    )


@dataclass(frozen=True, slots=True)
class RetentionCategoryReport:
    """Computed cleanup eligibility count for one category."""

    category: str
    table_name: str
    retain_forever: bool
    retention_days: int | None
    cutoff: datetime | None
    eligible_count: int
    total_count: int
    rationale: str


@dataclass(frozen=True, slots=True)
class ArchiveDryRunReport:
    """Summary of the dry-run inspection across all configured categories."""

    as_of: datetime
    dry_run: bool
    categories: tuple[RetentionCategoryReport, ...]


async def _count(conn: Any, table: Any, *where: Any) -> int:
    stmt = select(func.count()).select_from(table)
    if where:
        stmt = stmt.where(*where)
    return int((await conn.execute(stmt)).scalar_one())


async def run_archive_dry_run(
    engine: AsyncEngine,
    *,
    now: datetime,
    policy: RetentionPolicy,
) -> ArchiveDryRunReport:
    """Count what the worker retention purge would delete now, without deleting anything.

    Uses the same windows (``policy``) and predicates as ``PostgresRetentionPurger.purge`` so the
    report never disagrees with what actually gets removed.
    """
    as_of = ensure_utc(now)
    pols = retention_category_policies(policy)
    nonce_cutoff = as_of - timedelta(hours=policy.nonce_hours)
    outbox_cutoff = as_of - timedelta(days=policy.outbox_days)
    jobs_cutoff = as_of - timedelta(days=policy.jobs_days)
    j, o, rn, rt, ik = (
        tables.jobs.c,
        tables.outbox.c,
        tables.request_nonces.c,
        tables.revoked_tokens.c,
        tables.idempotency_keys.c,
    )

    async with platform_tx(engine) as conn:
        audit_total = await _count(conn, tables.audit_log)
        hold_evt_total = await _count(conn, tables.hold_events)
        nonce = (
            await _count(conn, tables.request_nonces, rn.seen_at < nonce_cutoff),
            await _count(conn, tables.request_nonces),
        )
        outbox = (
            await _count(conn, tables.outbox, o.published_at.is_not(None), o.published_at < outbox_cutoff),
            await _count(conn, tables.outbox),
        )
        jobs = (
            await _count(
                conn,
                tables.jobs,
                j.status.in_([JobStatus.SUCCEEDED.value, JobStatus.DEAD.value]),
                j.finished_at < jobs_cutoff,
            ),
            await _count(conn, tables.jobs),
        )
        revoked = (
            await _count(conn, tables.revoked_tokens, rt.expires_at < as_of),
            await _count(conn, tables.revoked_tokens),
        )
        tenant_ids = list((await conn.execute(select(tables.tenants.c.id))).scalars())

    # idempotency_keys is tenant-RLS scoped, so (like the purge) it is counted tenant by tenant.
    idem_elig = idem_total = 0
    for tid in tenant_ids:
        async with tenant_tx(engine, tid) as conn:
            idem_elig += await _count(
                conn, tables.idempotency_keys, ik.tenant_id == tid, ik.expires_at < as_of
            )
            idem_total += await _count(conn, tables.idempotency_keys, ik.tenant_id == tid)

    reports = (
        _build_report(pols[0], cutoff=None, eligible=0, total=audit_total),
        _build_report(pols[1], cutoff=None, eligible=0, total=hold_evt_total),
        _build_report(pols[2], cutoff=as_of, eligible=idem_elig, total=idem_total),
        _build_report(pols[3], cutoff=nonce_cutoff, eligible=nonce[0], total=nonce[1]),
        _build_report(pols[4], cutoff=outbox_cutoff, eligible=outbox[0], total=outbox[1]),
        _build_report(pols[5], cutoff=jobs_cutoff, eligible=jobs[0], total=jobs[1]),
        _build_report(pols[6], cutoff=as_of, eligible=revoked[0], total=revoked[1]),
    )
    return ArchiveDryRunReport(as_of=as_of, dry_run=True, categories=reports)


def _build_report(
    policy: RetentionCategoryPolicy,
    *,
    cutoff: datetime | None,
    eligible: int,
    total: int,
) -> RetentionCategoryReport:
    return RetentionCategoryReport(
        category=policy.category,
        table_name=policy.table_name,
        retain_forever=policy.retain_forever,
        retention_days=policy.retention_days,
        cutoff=cutoff,
        eligible_count=eligible,
        total_count=total,
        rationale=policy.rationale,
    )
