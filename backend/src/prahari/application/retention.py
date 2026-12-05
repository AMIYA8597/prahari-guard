"""Data retention policies and non-destructive archival dry-run inspection (Section 8.3)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from prahari.adapters.db import tables
from prahari.adapters.db.uow import platform_tx, system_tx
from prahari.core.timeutil import ensure_utc


@dataclass(frozen=True, slots=True)
class RetentionCategoryPolicy:
    """Retention policy rule for one table category."""

    category: str
    table_name: str
    retain_forever: bool
    retention_days: int | None
    rationale: str


DEFAULT_RETENTION_POLICIES: tuple[RetentionCategoryPolicy, ...] = (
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
        retention_days=7,
        rationale="Short-lived HTTP request replay deduplication cache beyond 7 days.",
    ),
    RetentionCategoryPolicy(
        category="request_nonces",
        table_name="prahari.request_nonces",
        retain_forever=False,
        retention_days=1,
        rationale="Machine HMAC timestamp-window nonces expired past replay window.",
    ),
    RetentionCategoryPolicy(
        category="published_outbox",
        table_name="prahari.outbox",
        retain_forever=False,
        retention_days=30,
        rationale="Outbox rows already published (`published_at IS NOT NULL`) past 30 days.",
    ),
    RetentionCategoryPolicy(
        category="completed_jobs",
        table_name="prahari.jobs",
        retain_forever=False,
        retention_days=30,
        rationale="Succeeded worker queue items past 30 days; DEAD jobs kept for forensics.",
    ),
)


@dataclass(frozen=True, slots=True)
class RetentionCategoryReport:
    """Computed archival/cleanup eligibility count for one category."""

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
    """Summary of dry-run archival inspection across all configured categories."""

    as_of: datetime
    dry_run: bool
    categories: tuple[RetentionCategoryReport, ...]


async def run_archive_dry_run(
    engine: AsyncEngine,
    *,
    now: datetime,
    override_days: int | None = None,
) -> ArchiveDryRunReport:
    """Inspect eligible archival rows across Postgres tables without deleting audit or evidence."""
    as_of = ensure_utc(now)
    reports: list[RetentionCategoryReport] = []

    async with platform_tx(engine) as conn:
        audit_total = int(
            (await conn.execute(select(func.count()).select_from(tables.audit_log))).scalar_one()
        )
        hold_evt_total = int(
            (await conn.execute(select(func.count()).select_from(tables.hold_events))).scalar_one()
        )
        reports.append(
            _build_report(DEFAULT_RETENTION_POLICIES[0], cutoff=None, eligible=0, total=audit_total)
        )
        reports.append(
            _build_report(DEFAULT_RETENTION_POLICIES[1], cutoff=None, eligible=0, total=hold_evt_total)
        )

    async with system_tx(engine) as conn:
        reports.append(
            await _count_expirable(
                conn,
                DEFAULT_RETENTION_POLICIES[2],
                (tables.idempotency_keys, tables.idempotency_keys.c.expires_at),
                as_of=as_of,
                override_days=override_days,
            )
        )
        reports.append(
            await _count_expirable(
                conn,
                DEFAULT_RETENTION_POLICIES[3],
                (tables.request_nonces, tables.request_nonces.c.seen_at),
                as_of=as_of,
                override_days=override_days,
            )
        )
        outbox_days = (
            override_days
            if override_days is not None
            else (DEFAULT_RETENTION_POLICIES[4].retention_days or 30)
        )
        outbox_cutoff = as_of - timedelta(days=outbox_days)
        outbox_total = int((await conn.execute(select(func.count()).select_from(tables.outbox))).scalar_one())
        outbox_elig = int(
            (
                await conn.execute(
                    select(func.count())
                    .select_from(tables.outbox)
                    .where(
                        tables.outbox.c.published_at.is_not(None),
                        tables.outbox.c.published_at < outbox_cutoff,
                    )
                )
            ).scalar_one()
        )
        reports.append(
            _build_report(
                DEFAULT_RETENTION_POLICIES[4],
                cutoff=outbox_cutoff,
                eligible=outbox_elig,
                total=outbox_total,
            )
        )

        jobs_days = (
            override_days
            if override_days is not None
            else (DEFAULT_RETENTION_POLICIES[5].retention_days or 30)
        )
        jobs_cutoff = as_of - timedelta(days=jobs_days)
        jobs_total = int((await conn.execute(select(func.count()).select_from(tables.jobs))).scalar_one())
        jobs_elig = int(
            (
                await conn.execute(
                    select(func.count())
                    .select_from(tables.jobs)
                    .where(
                        tables.jobs.c.status == "SUCCEEDED",
                        tables.jobs.c.created_at < jobs_cutoff,
                    )
                )
            ).scalar_one()
        )
        reports.append(
            _build_report(
                DEFAULT_RETENTION_POLICIES[5],
                cutoff=jobs_cutoff,
                eligible=jobs_elig,
                total=jobs_total,
            )
        )

    return ArchiveDryRunReport(as_of=as_of, dry_run=True, categories=tuple(reports))


async def _count_expirable(
    conn: Any,
    policy: RetentionCategoryPolicy,
    target: tuple[Any, Any],
    *,
    as_of: datetime,
    override_days: int | None,
) -> RetentionCategoryReport:
    table, ts_col = target
    days = override_days if override_days is not None else (policy.retention_days or 7)
    cutoff = as_of - timedelta(days=days)
    total = int((await conn.execute(select(func.count()).select_from(table))).scalar_one())
    elig = int(
        (await conn.execute(select(func.count()).select_from(table).where(ts_col < cutoff))).scalar_one()
    )
    return _build_report(policy, cutoff=cutoff, eligible=elig, total=total)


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
