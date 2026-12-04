"""In-memory FeatureStore adapter for deterministic unit/API tests and single-node demos."""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from prahari.core.timeutil import IST
from prahari.domain.features.schema import FeatureSchemaFs1, MuleFeatureVector
from prahari.domain.features.streaming import (
    DwellTxn,
    InflowQueue,
    VelocityAttempt,
    Welford,
    compute_velocity_window,
    hour_bucket_utc,
    update_dwell,
    weighted_median,
)
from prahari.ports.feature_store import (
    AccountRegistration,
    FeatureReadQuery,
    FeatureReadResult,
    PaymentAttemptEvent,
    PaymentExecutedEvent,
    TransactionFeatureEvent,
)


@dataclass(slots=True)
class _AccountMeta:
    opened_at: datetime
    account_type_class: str = "INDIVIDUAL"
    expected_monthly_credit_paise: int | None = None
    verified_merchant: bool = False


@dataclass(slots=True)
class _PayeeEdgeState:
    first_seen_at: datetime
    last_paid_at: datetime | None = None
    payment_count: int = 0
    total_paise: int = 0
    whitelist_effective_at: datetime | None = None


@dataclass(slots=True)
class _MobileRiskEntry:
    level: str | None = None
    expires_at: datetime | None = None
    revoked: bool = False


class InMemoryFeatureStore:
    """Async-safe single-process FeatureStore using exact domain primitives."""

    def __init__(self) -> None:
        self._attempts: dict[tuple[UUID, UUID], list[VelocityAttempt]] = defaultdict(list)
        self._new_payee_hours: dict[tuple[UUID, UUID], list[int]] = defaultdict(list)
        self._welford: dict[tuple[UUID, UUID], Welford] = {}
        self._daily_executed: dict[tuple[UUID, UUID], dict[str, int]] = defaultdict(dict)
        self._edges: dict[tuple[UUID, UUID, bytes], _PayeeEdgeState] = {}
        self._liquidity: dict[tuple[UUID, UUID], list[datetime]] = defaultdict(list)
        self._accounts: dict[tuple[UUID, UUID], _AccountMeta] = {}
        self._account_by_bidx: dict[tuple[UUID, bytes], UUID] = {}
        self._mule_scores: dict[tuple[UUID, UUID], float] = {}
        self._consortium_levels: dict[bytes, str] = {}
        self._mobile_risk: dict[bytes, _MobileRiskEntry] = {}
        self._txns: dict[tuple[UUID, UUID], list[TransactionFeatureEvent]] = defaultdict(list)

    def register_account(self, reg: AccountRegistration) -> None:
        """Register account metadata and lookup keys for beneficiary & mule evaluation."""
        self._accounts[(reg.tenant_id, reg.account_id)] = _AccountMeta(
            opened_at=reg.opened_at,
            account_type_class=reg.account_type_class,
            expected_monthly_credit_paise=reg.expected_monthly_credit_paise,
            verified_merchant=reg.verified_merchant,
        )
        self._account_by_bidx[(reg.tenant_id, reg.account_bidx)] = reg.account_id
        for vpa_bidx in reg.vpa_bidxes:
            self._account_by_bidx[(reg.tenant_id, vpa_bidx)] = reg.account_id

    def record_liquidity_event(
        self,
        *,
        tenant_id: UUID,
        customer_id: UUID,
        occurred_at: datetime,
    ) -> None:
        """Record FD/RD break or loan top-up liquidity event."""
        self._liquidity[(tenant_id, customer_id)].append(occurred_at)

    def set_whitelist(
        self,
        *,
        tenant_id: UUID,
        payer_account_id: UUID,
        payee_bidx: bytes,
        effective_at: datetime,
    ) -> None:
        """Set or update beneficiary whitelist cooling timestamp."""
        key = (tenant_id, payer_account_id, payee_bidx)
        edge = self._edges.get(key)
        if edge is None:
            self._edges[key] = _PayeeEdgeState(
                first_seen_at=effective_at,
                whitelist_effective_at=effective_at,
            )
        else:
            edge.whitelist_effective_at = effective_at

    def set_mule_score(self, *, tenant_id: UUID, account_id: UUID, score: float) -> None:
        """Cache local account mule score."""
        self._mule_scores[(tenant_id, account_id)] = float(score)

    def set_consortium_level(self, *, net_id: bytes, level: str) -> None:
        """Cache cross-bank consortium risk level for a hashed identifier."""
        self._consortium_levels[net_id] = level

    def set_mobile_risk(
        self,
        *,
        net_id: bytes,
        level: str | None = None,
        expires_at: datetime | None = None,
        revoked: bool | None = None,
    ) -> None:
        """Cache mobile risk tier and/or revocation status."""
        cur = self._mobile_risk.get(net_id, _MobileRiskEntry())
        self._mobile_risk[net_id] = _MobileRiskEntry(
            level=level if level is not None else cur.level,
            expires_at=expires_at if expires_at is not None else cur.expires_at,
            revoked=revoked if revoked is not None else cur.revoked,
        )

    def record_transaction(self, event: TransactionFeatureEvent) -> None:
        """Record a posted transaction for mule feature and FIFO dwell calculation."""
        self._txns[(event.tenant_id, event.account_id)].append(event)

    async def record_payment_attempt(self, event: PaymentAttemptEvent) -> None:
        """Append attempt to sliding window and update 7d new-payee hour buckets."""
        at_ms = int(event.at.timestamp() * 1000)
        key = (event.tenant_id, event.payer_account_id)
        self._attempts[key].append(
            VelocityAttempt(
                at_ms=at_ms,
                decision_id=str(event.decision_id),
                amount_paise=event.amount_paise,
                payee_bidx_hex=event.payee_bidx.hex(),
            )
        )
        edge_key = (event.tenant_id, event.payer_account_id, event.payee_bidx)
        if edge_key not in self._edges:
            self._edges[edge_key] = _PayeeEdgeState(first_seen_at=event.at)
        if event.is_new_payee:
            self._new_payee_hours[key].append(hour_bucket_utc(at_ms))

    async def record_payment_executed(self, event: PaymentExecutedEvent) -> None:
        """Update Welford log-amount baseline, 30d daily median, and payee_edges."""
        key = (event.tenant_id, event.payer_account_id)
        cur = self._welford.get(key, Welford())
        self._welford[key] = cur.push(math.log1p(max(event.amount_paise, 0) / 100.0))

        day_key = event.at.astimezone(IST).date().isoformat()
        daily = self._daily_executed[key]
        daily[day_key] = daily.get(day_key, 0) + event.amount_paise

        edge_key = (event.tenant_id, event.payer_account_id, event.payee_bidx)
        edge = self._edges.get(edge_key)
        if edge is None:
            edge = _PayeeEdgeState(first_seen_at=event.at)
            self._edges[edge_key] = edge
        edge.payment_count += 1
        edge.total_paise += event.amount_paise
        edge.last_paid_at = event.at

    async def read_scoring_features(self, query: FeatureReadQuery) -> FeatureReadResult:
        """Read full `FeatureSchemaFs1` snapshot from in-memory structures."""
        now = query.now
        now_ms = int(now.timestamp() * 1000)
        now_hour = hour_bucket_utc(now_ms)
        min_hour_7d = now_hour - 167
        payer_key = (query.tenant_id, query.payer_account_id)

        vel = compute_velocity_window(self._attempts.get(payer_key, ()), now_ms=now_ms)
        new_payees_7d = sum(
            1 for h in self._new_payee_hours.get(payer_key, ()) if min_hour_7d <= h <= now_hour
        )

        welford = self._welford.get(payer_key, Welford())
        cutoff_30d_day = (now - timedelta(days=30)).astimezone(IST).date().isoformat()
        today_ist = now.astimezone(IST).date().isoformat()
        recent_days = [
            amt
            for d, amt in self._daily_executed.get(payer_key, {}).items()
            if cutoff_30d_day <= d <= today_ist
        ]
        median_30d = int(statistics.median(recent_days)) if recent_days else None

        liq_cutoff = now - timedelta(hours=72)
        liq_72h = any(
            liq_cutoff <= ts <= now
            for ts in self._liquidity.get((query.tenant_id, query.payer_customer_id), ())
        )

        edge = self._edges.get((query.tenant_id, query.payer_account_id, query.payee_bidx))
        payee_count = edge.payment_count if edge is not None else 0
        payee_total = edge.total_paise if edge is not None else 0
        first_time_payee = payee_count == 0
        payee_whitelisted = bool(
            edge is not None
            and edge.whitelist_effective_at is not None
            and edge.whitelist_effective_at <= now
        )

        payee_acct_id = self._account_by_bidx.get((query.tenant_id, query.payee_bidx))
        payee_meta = self._accounts.get((query.tenant_id, payee_acct_id)) if payee_acct_id else None
        payee_mule_score = self._mule_scores.get((query.tenant_id, payee_acct_id)) if payee_acct_id else None
        payee_age_days = max((now - payee_meta.opened_at).days, 0) if payee_meta is not None else None
        payee_type_class = payee_meta.account_type_class if payee_meta is not None else "UNKNOWN"
        payee_verified_merchant = payee_meta.verified_merchant if payee_meta is not None else False

        consortium_level = self._consortium_levels.get(query.payee_net_id) if query.payee_net_id else None
        mobile_entry = self._mobile_risk.get(query.payee_net_id) if query.payee_net_id else None
        mobile_level: str | None = None
        if (
            mobile_entry is not None
            and mobile_entry.level is not None
            and (mobile_entry.expires_at is None or mobile_entry.expires_at >= now)
        ):
            mobile_level = mobile_entry.level
        revoked_mobile = bool(mobile_entry.revoked) if mobile_entry is not None else False

        snapshot = FeatureSchemaFs1(
            out_count_1h=vel.out_count_1h,
            out_sum_1h_paise=vel.out_sum_1h_paise,
            out_count_24h=vel.out_count_24h,
            out_sum_24h_paise=vel.out_sum_24h_paise,
            out_count_7d=vel.out_count_7d,
            out_sum_7d_paise=vel.out_sum_7d_paise,
            new_payees_7d=new_payees_7d,
            payer_amount_stats_n=welford.n,
            payer_amount_mean_log=welford.mean,
            payer_amount_m2_log=welford.m2,
            payer_median_daily_outflow_30d_paise=median_30d,
            liquidity_event_72h=liq_72h,
            first_time_payee=first_time_payee,
            payee_payment_count=payee_count,
            payee_total_paise=payee_total,
            payee_whitelisted_effective=payee_whitelisted,
            payee_local_mule_score=payee_mule_score,
            payee_consortium_level=consortium_level,
            payee_mobile_risk_level=mobile_level,
            payee_revoked_mobile=revoked_mobile,
            payee_account_age_days=payee_age_days,
            payee_account_type_class=payee_type_class,
            payee_verified_merchant=payee_verified_merchant,
        )
        return FeatureReadResult(features=snapshot, degraded=False, source="memory")

    async def compute_mule_features(
        self,
        *,
        tenant_id: UUID,
        account_id: UUID,
        now: datetime,
    ) -> MuleFeatureVector:
        """Compute account-level mule monitoring vector including exact FIFO dwell."""
        meta = self._accounts.get((tenant_id, account_id))
        age_days = max((now - meta.opened_at).days, 0) if meta is not None else 0
        expected_30d = meta.expected_monthly_credit_paise if meta is not None else None

        txns = sorted(
            (t for t in self._txns.get((tenant_id, account_id), ()) if t.occurred_at <= now),
            key=lambda t: t.occurred_at,
        )
        cutoff_24h = now - timedelta(hours=24)
        cutoff_72h = now - timedelta(hours=72)
        cutoff_30d = now - timedelta(days=30)
        cutoff_90d = now - timedelta(days=90)

        credits_24h = [t for t in txns if t.direction == "CREDIT" and t.occurred_at >= cutoff_24h]
        credits_24h_count = len(credits_24h)
        credits_24h_paise = sum(t.amount_paise for t in credits_24h)
        distinct_payers: set[bytes] = set()
        distinct_banks: set[str] = set()
        for t in credits_24h:
            ident = t.counterparty_net_id or t.counterparty_bidx
            if ident is not None:
                distinct_payers.add(ident)
            if t.counterparty_bank_code:
                distinct_banks.add(t.counterparty_bank_code)

        credits_30d_paise = sum(
            t.amount_paise for t in txns if t.direction == "CREDIT" and t.occurred_at >= cutoff_30d
        )
        declared_ratio: float | None = None
        if expected_30d is not None and expected_30d > 0:
            declared_ratio = credits_30d_paise / float(expected_30d)

        queue = InflowQueue()
        fast_out_24h = 0
        for t in txns:
            if t.occurred_at < cutoff_72h:
                continue
            direction: Literal["CREDIT", "DEBIT"] = "CREDIT" if t.direction == "CREDIT" else "DEBIT"
            upd = update_dwell(
                queue, DwellTxn(direction=direction, at=t.occurred_at, amount_paise=t.amount_paise)
            )
            if t.occurred_at >= cutoff_24h:
                fast_out_24h += upd.fast_out_paise

        pass_through: float | None = (
            fast_out_24h / float(credits_24h_paise) if credits_24h_paise > 0 else None
        )
        median_dwell = weighted_median(list(queue.samples))

        had_prior_activity = any(cutoff_90d <= t.occurred_at < cutoff_24h for t in txns)
        dormant_reactivated = age_days >= 90 and credits_24h_count > 0 and not had_prior_activity  # noqa: PLR2004
        new_device_burst = credits_24h_count > 0 and any(
            t.device_changed_before and t.occurred_at >= cutoff_72h for t in txns
        )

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
