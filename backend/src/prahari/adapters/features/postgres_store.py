"""Postgres FeatureStore adapter reading inside tenant_tx with partition pruning."""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from prahari.adapters.db.tables import (
    account_vpas,
    accounts,
    liquidity_events,
    mobile_risk,
    mule_scores,
    payee_edges,
    payment_decisions,
    revoked_mobiles,
    transactions,
)
from prahari.adapters.db.uow import tenant_tx
from prahari.core.timeutil import IST
from prahari.domain.features.schema import FeatureSchemaFs1, MuleFeatureVector
from prahari.domain.features.streaming import (
    DwellTxn,
    InflowQueue,
    Welford,
    hour_bucket_utc,
    update_dwell,
    weighted_median,
)
from prahari.ports.feature_store import (
    FeatureReadQuery,
    FeatureReadResult,
    PaymentAttemptEvent,
    PaymentExecutedEvent,
    ReferenceSignals,
)


async def _fetch_velocity(
    conn: AsyncConnection,
    query: FeatureReadQuery,
    min_7d_dt: datetime,
) -> tuple[int, int, int, int, int, int, int]:
    now = query.now
    cutoff_1h = now - timedelta(hours=1)
    cutoff_24h = now - timedelta(hours=24)

    pd_rows = (
        await conn.execute(
            select(payment_decisions.c.amount_paise, payment_decisions.c.created_at).where(
                payment_decisions.c.tenant_id == query.tenant_id,
                payment_decisions.c.payer_account_id == query.payer_account_id,
                payment_decisions.c.created_at >= min_7d_dt,
                payment_decisions.c.created_at <= now,
            )
        )
    ).all()

    c1 = s1 = c24 = s24 = c7 = s7 = 0
    for amt, created_at in pd_rows:
        amt_int = int(amt)
        c7 += 1
        s7 += amt_int
        if created_at >= cutoff_24h:
            c24 += 1
            s24 += amt_int
        if created_at >= cutoff_1h:
            c1 += 1
            s1 += amt_int

    new_payees_7d = int(
        (
            await conn.execute(
                select(func.count())
                .select_from(payee_edges)
                .where(
                    payee_edges.c.tenant_id == query.tenant_id,
                    payee_edges.c.payer_account_id == query.payer_account_id,
                    payee_edges.c.first_seen_at >= min_7d_dt,
                    payee_edges.c.first_seen_at <= now,
                )
            )
        ).scalar_one()
    )
    return c1, s1, c24, s24, c7, s7, new_payees_7d


async def _fetch_payer_history(
    conn: AsyncConnection,
    query: FeatureReadQuery,
) -> tuple[Welford, int | None, bool]:
    now = query.now
    cutoff_30d = now - timedelta(days=30)

    settled_debits = (
        await conn.execute(
            select(transactions.c.amount_paise, transactions.c.occurred_at)
            .where(
                transactions.c.tenant_id == query.tenant_id,
                transactions.c.account_id == query.payer_account_id,
                transactions.c.direction == "DEBIT",
                transactions.c.status == "COMPLETED",
                transactions.c.occurred_at >= cutoff_30d - timedelta(days=60),
                transactions.c.occurred_at <= now,
            )
            .order_by(transactions.c.occurred_at.asc(), transactions.c.id.asc())
        )
    ).all()

    welford = Welford()
    for amt, _occ in settled_debits:
        welford = welford.push(math.log1p(max(int(amt), 0) / 100.0))
    median_30d = _median_daily_outflow_30d(settled_debits, now=now)
    return welford, median_30d, await _fetch_liquidity_72h(conn, query)


def _median_daily_outflow_30d(settled_debits: Sequence[Any], *, now: datetime) -> int | None:
    """Median of per-IST-day settled debit totals over the trailing 30 days (inclusive of today)."""
    cutoff_30d_day = (now - timedelta(days=30)).astimezone(IST).date().isoformat()
    today_ist = now.astimezone(IST).date().isoformat()
    daily_30d: dict[str, int] = {}
    for amt, occ in settled_debits:
        day_iso = occ.astimezone(IST).date().isoformat()
        if cutoff_30d_day <= day_iso <= today_ist:
            daily_30d[day_iso] = daily_30d.get(day_iso, 0) + int(amt)
    return int(statistics.median(daily_30d.values())) if daily_30d else None


async def _fetch_liquidity_72h(conn: AsyncConnection, query: FeatureReadQuery) -> bool:
    now = query.now
    liq_row = (
        await conn.execute(
            select(liquidity_events.c.id)
            .where(
                liquidity_events.c.tenant_id == query.tenant_id,
                liquidity_events.c.customer_id == query.payer_customer_id,
                liquidity_events.c.occurred_at >= now - timedelta(hours=72),
                liquidity_events.c.occurred_at <= now,
            )
            .limit(1)
        )
    ).first()
    return liq_row is not None


async def _fetch_median_daily_outflow_30d(conn: AsyncConnection, query: FeatureReadQuery) -> int | None:
    """Fetch only the 30-day settled-debit window needed for the daily-outflow median."""
    now = query.now
    rows = (
        await conn.execute(
            select(transactions.c.amount_paise, transactions.c.occurred_at).where(
                transactions.c.tenant_id == query.tenant_id,
                transactions.c.account_id == query.payer_account_id,
                transactions.c.direction == "DEBIT",
                transactions.c.status == "COMPLETED",
                # One extra day covers the IST start-of-day boundary of the 30-day window.
                transactions.c.occurred_at >= now - timedelta(days=31),
                transactions.c.occurred_at <= now,
            )
        )
    ).all()
    return _median_daily_outflow_30d(rows, now=now)


async def _fetch_payee_signals(
    conn: AsyncConnection,
    query: FeatureReadQuery,
) -> dict[str, Any]:
    now = query.now
    edge_row = (
        await conn.execute(
            select(
                payee_edges.c.payment_count,
                payee_edges.c.total_paise,
                payee_edges.c.whitelist_effective_at,
            ).where(
                payee_edges.c.tenant_id == query.tenant_id,
                payee_edges.c.payer_account_id == query.payer_account_id,
                payee_edges.c.payee_bidx == query.payee_bidx,
            )
        )
    ).first()
    payee_count = int(edge_row.payment_count) if edge_row is not None else 0
    payee_total = int(edge_row.total_paise) if edge_row is not None else 0
    payee_whitelisted = bool(
        edge_row is not None
        and edge_row.whitelist_effective_at is not None
        and edge_row.whitelist_effective_at <= now
    )

    payee_acct = (
        await conn.execute(
            select(accounts.c.id, accounts.c.opened_at, accounts.c.account_type)
            .outerjoin(
                account_vpas,
                (account_vpas.c.tenant_id == accounts.c.tenant_id)
                & (account_vpas.c.account_id == accounts.c.id),
            )
            .where(
                accounts.c.tenant_id == query.tenant_id,
                or_(
                    accounts.c.account_bidx == query.payee_bidx,
                    account_vpas.c.vpa_bidx == query.payee_bidx,
                ),
            )
            .limit(1)
        )
    ).first()

    payee_mule_score: float | None = None
    payee_age_days: int | None = None
    payee_type_class = "UNKNOWN"
    payee_verified_merchant = False
    if payee_acct is not None:
        payee_age_days = max((now - payee_acct.opened_at).days, 0)
        payee_type_class = str(payee_acct.account_type)
        payee_verified_merchant = payee_type_class == "CORPORATE"
        ms_row = (
            await conn.execute(
                select(mule_scores.c.score).where(
                    mule_scores.c.tenant_id == query.tenant_id,
                    mule_scores.c.account_id == payee_acct.id,
                )
            )
        ).first()
        if ms_row is not None:
            payee_mule_score = float(ms_row.score)

    consortium_level: str | None = None
    mobile_level: str | None = None
    revoked_mobile = False
    if query.payee_net_id is not None:
        c_row = (
            await conn.execute(
                text(
                    "SELECT risk_level FROM prahari.consortium_lookup(:net_ids) WHERE net_id = :target_net_id"
                ),
                {"net_ids": [query.payee_net_id], "target_net_id": query.payee_net_id},
            )
        ).first()
        if c_row is not None:
            consortium_level = str(c_row.risk_level)

        mr_row = (
            await conn.execute(
                select(mobile_risk.c.level, mobile_risk.c.expires_at).where(
                    mobile_risk.c.net_id == query.payee_net_id
                )
            )
        ).first()
        if mr_row is not None and (mr_row.expires_at is None or mr_row.expires_at >= now):
            mobile_level = str(mr_row.level)

        rm_row = (
            await conn.execute(
                select(revoked_mobiles.c.net_id).where(revoked_mobiles.c.net_id == query.payee_net_id)
            )
        ).first()
        revoked_mobile = rm_row is not None

    return {
        "first_time_payee": payee_count == 0,
        "payee_payment_count": payee_count,
        "payee_total_paise": payee_total,
        "payee_whitelisted_effective": payee_whitelisted,
        "payee_local_mule_score": payee_mule_score,
        "payee_consortium_level": consortium_level,
        "payee_mobile_risk_level": mobile_level,
        "payee_revoked_mobile": revoked_mobile,
        "payee_account_age_days": payee_age_days,
        "payee_account_type_class": payee_type_class,
        "payee_verified_merchant": payee_verified_merchant,
    }


def _aggregate_mule_rows(
    rows: list[Any],
    *,
    age_days: int,
    expected_30d: int | None,
    now: datetime,
) -> MuleFeatureVector:
    cutoff_24h = now - timedelta(hours=24)
    cutoff_72h = now - timedelta(hours=72)
    cutoff_30d = now - timedelta(days=30)
    cutoff_90d = now - timedelta(days=90)

    credits_24h_count = 0
    credits_24h_paise = 0
    distinct_payers: set[bytes] = set()
    distinct_banks: set[str] = set()
    credits_30d_paise = 0
    had_prior_activity = False
    prior_devices: set[bytes] = set()
    recent_devices: set[bytes] = set()

    queue = InflowQueue()
    fast_out_24h = 0

    for row in rows:
        occ = row.occurred_at
        amt = int(row.amount_paise)
        is_credit = row.direction == "CREDIT"

        if cutoff_90d <= occ < cutoff_24h:
            had_prior_activity = True
        if row.device_bidx is not None:
            if occ < cutoff_72h:
                prior_devices.add(bytes(row.device_bidx))
            else:
                recent_devices.add(bytes(row.device_bidx))

        if is_credit and occ >= cutoff_30d:
            credits_30d_paise += amt
        if is_credit and occ >= cutoff_24h:
            credits_24h_count += 1
            credits_24h_paise += amt
            ident = row.counterparty_net_id or row.counterparty_bidx
            if ident is not None:
                distinct_payers.add(bytes(ident))
            if row.counterparty_bank_code:
                distinct_banks.add(str(row.counterparty_bank_code))

        if occ >= cutoff_72h:
            upd = update_dwell(
                queue,
                DwellTxn(
                    direction="CREDIT" if is_credit else "DEBIT",
                    at=occ,
                    amount_paise=amt,
                ),
            )
            if occ >= cutoff_24h:
                fast_out_24h += upd.fast_out_paise

    declared_ratio: float | None = (
        credits_30d_paise / float(expected_30d) if expected_30d is not None else None
    )
    pass_through: float | None = fast_out_24h / float(credits_24h_paise) if credits_24h_paise > 0 else None
    median_dwell = weighted_median(list(queue.samples))
    dormant_reactivated = age_days >= 90 and credits_24h_count > 0 and not had_prior_activity  # noqa: PLR2004
    new_device_burst = credits_24h_count > 0 and any(d not in prior_devices for d in recent_devices)

    return MuleFeatureVector(
        account_age_days=age_days,
        credits_24h_count=credits_24h_count,
        credits_24h_paise=credits_24h_paise,
        distinct_payers_24h=len(distinct_payers),
        distinct_payer_banks_24h=len(distinct_banks),
        pass_through_ratio_1h=pass_through,
        median_dwell_minutes=median_dwell,
        credits_30d_paise=credits_30d_paise,
        declared_ratio_30d=declared_ratio,
        dormant_reactivated=dormant_reactivated,
        new_device_before_burst=new_device_burst,
    )


class PostgresFeatureStore:
    """Authoritative SQL-backed FeatureStore executing under tenant RLS."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def read_scoring_features(self, query: FeatureReadQuery) -> FeatureReadResult:
        """Compute exact `FeatureSchemaFs1` snapshot inside `tenant_tx`."""
        now_ms = int(query.now.timestamp() * 1000)
        min_hour_7d = hour_bucket_utc(now_ms) - 167
        min_7d_dt = datetime.fromtimestamp(min_hour_7d * 3600, tz=UTC)

        async with tenant_tx(self._engine, query.tenant_id) as conn:
            c1, s1, c24, s24, c7, s7, new_payees_7d = await _fetch_velocity(conn, query, min_7d_dt)
            welford, median_30d, liq_72h = await _fetch_payer_history(conn, query)
            payee = await _fetch_payee_signals(conn, query)

        snapshot = FeatureSchemaFs1(
            out_count_1h=c1,
            out_sum_1h_paise=s1,
            out_count_24h=c24,
            out_sum_24h_paise=s24,
            out_count_7d=c7,
            out_sum_7d_paise=s7,
            new_payees_7d=new_payees_7d,
            payer_amount_stats_n=welford.n,
            payer_amount_mean_log=welford.mean,
            payer_amount_m2_log=welford.m2,
            payer_median_daily_outflow_30d_paise=median_30d,
            liquidity_event_72h=liq_72h,
            first_time_payee=payee["first_time_payee"],
            payee_payment_count=payee["payee_payment_count"],
            payee_total_paise=payee["payee_total_paise"],
            payee_whitelisted_effective=payee["payee_whitelisted_effective"],
            payee_local_mule_score=payee["payee_local_mule_score"],
            payee_consortium_level=payee["payee_consortium_level"],
            payee_mobile_risk_level=payee["payee_mobile_risk_level"],
            payee_revoked_mobile=payee["payee_revoked_mobile"],
            payee_account_age_days=payee["payee_account_age_days"],
            payee_account_type_class=payee["payee_account_type_class"],
            payee_verified_merchant=payee["payee_verified_merchant"],
        )
        return FeatureReadResult(features=snapshot, degraded=False, source="postgres")

    async def record_payment_attempt(self, event: PaymentAttemptEvent) -> None:
        """No-op for Postgres store: velocity is read from the persisted `payment_decisions` rows."""
        _ = event

    async def record_payment_executed(self, event: PaymentExecutedEvent) -> None:
        """No-op for Postgres store: `payee_edges` is upserted by the payments repository in the
        EXECUTED transition transaction, and settled debits arrive through transaction ingest."""
        _ = event

    async def read_reference_signals(self, query: FeatureReadQuery) -> ReferenceSignals:
        """Read only the authoritative reference signals (no velocity or Welford scans)."""
        async with tenant_tx(self._engine, query.tenant_id) as conn:
            liquidity = await _fetch_liquidity_72h(conn, query)
            median_30d = await _fetch_median_daily_outflow_30d(conn, query)
            payee = await _fetch_payee_signals(conn, query)
        return ReferenceSignals(
            liquidity_event_72h=liquidity,
            payer_median_daily_outflow_30d_paise=median_30d,
            payee_payment_count=payee["payee_payment_count"],
            payee_total_paise=payee["payee_total_paise"],
            payee_whitelisted_effective=payee["payee_whitelisted_effective"],
            payee_local_mule_score=payee["payee_local_mule_score"],
            payee_consortium_level=payee["payee_consortium_level"],
            payee_mobile_risk_level=payee["payee_mobile_risk_level"],
            payee_revoked_mobile=payee["payee_revoked_mobile"],
            payee_account_age_days=payee["payee_account_age_days"],
            payee_account_type_class=payee["payee_account_type_class"],
            payee_verified_merchant=payee["payee_verified_merchant"],
        )

    async def compute_mule_features(
        self,
        *,
        tenant_id: UUID,
        account_id: UUID,
        now: datetime,
    ) -> MuleFeatureVector:
        """Compute account-level mule monitoring vector from Postgres inside `tenant_tx`."""
        cutoff_90d = now - timedelta(days=90)

        async with tenant_tx(self._engine, tenant_id) as conn:
            acct_row = (
                await conn.execute(
                    select(accounts.c.opened_at, accounts.c.declared_profile).where(
                        accounts.c.tenant_id == tenant_id,
                        accounts.c.id == account_id,
                    )
                )
            ).first()
            age_days = max((now - acct_row.opened_at).days, 0) if acct_row is not None else 0
            expected_30d: int | None = None
            if acct_row is not None and isinstance(acct_row.declared_profile, dict):
                raw_exp = acct_row.declared_profile.get("expected_monthly_credit_paise")
                if isinstance(raw_exp, int) and raw_exp > 0:
                    expected_30d = raw_exp

            rows = list(
                (
                    await conn.execute(
                        select(
                            transactions.c.direction,
                            transactions.c.amount_paise,
                            transactions.c.occurred_at,
                            transactions.c.counterparty_net_id,
                            transactions.c.counterparty_bidx,
                            transactions.c.counterparty_bank_code,
                            transactions.c.device_bidx,
                        )
                        .where(
                            transactions.c.tenant_id == tenant_id,
                            transactions.c.account_id == account_id,
                            transactions.c.occurred_at >= cutoff_90d,
                            transactions.c.occurred_at <= now,
                        )
                        .order_by(transactions.c.occurred_at.asc(), transactions.c.id.asc())
                    )
                ).all()
            )

        return _aggregate_mule_rows(rows, age_days=age_days, expected_30d=expected_30d, now=now)
