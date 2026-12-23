"""Resilient FeatureStore wrapper: Redis primary within timeout budget -> Postgres/degraded fallback.

Streaming counters (velocity windows, Welford baseline) come from the fast primary store.
Reference signals (consortium, mobile risk, mule score, payee account attributes, whitelist,
liquidity, 30-day outflow median, payee edge history) are owned by the system of record and
are read through an optional `ReferenceSignalReader` concurrently with the primary read.
If the reference read fails, the snapshot is returned but flagged `degraded=True` so policy
applies its degraded-mode rules instead of trusting missing risk signals.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
from datetime import datetime
from uuid import UUID

import structlog

from prahari.core.metrics import FEATURE_STORE_ERRORS_TOTAL
from prahari.domain.features.schema import FeatureSchemaFs1, MuleFeatureVector
from prahari.ports.feature_store import (
    FeatureReadQuery,
    FeatureReadResult,
    FeatureStore,
    MuleFeatureSource,
    PaymentAttemptEvent,
    PaymentExecutedEvent,
    ReferenceSignalReader,
    ReferenceSignals,
)

_LOG = structlog.get_logger(__name__)


def merge_reference_signals(features: FeatureSchemaFs1, ref: ReferenceSignals) -> FeatureSchemaFs1:
    """Overlay authoritative reference signals onto a streaming feature snapshot.

    Payee edge aggregates take the larger of the two observations so that neither a cold
    Redis cache nor edges that predate durable `payee_edges` writes make a known payee look new.
    """
    payee_count = max(features.payee_payment_count or 0, ref.payee_payment_count)
    payee_total = max(features.payee_total_paise or 0, ref.payee_total_paise)
    return dataclasses.replace(
        features,
        liquidity_event_72h=ref.liquidity_event_72h,
        payer_median_daily_outflow_30d_paise=ref.payer_median_daily_outflow_30d_paise,
        first_time_payee=payee_count == 0,
        payee_payment_count=payee_count,
        payee_total_paise=payee_total,
        payee_whitelisted_effective=ref.payee_whitelisted_effective,
        payee_local_mule_score=ref.payee_local_mule_score,
        payee_consortium_level=ref.payee_consortium_level,
        payee_mobile_risk_level=ref.payee_mobile_risk_level,
        payee_revoked_mobile=ref.payee_revoked_mobile,
        payee_account_age_days=ref.payee_account_age_days,
        payee_account_type_class=ref.payee_account_type_class,
        payee_verified_merchant=ref.payee_verified_merchant,
    )


class ResilientFeatureStore:
    """Timeout-bounded composite FeatureStore implementing S6 degradation policy."""

    def __init__(
        self,
        *,
        primary: FeatureStore,
        fallback: FeatureStore | None = None,
        timeout_ms: int = 25,
        reference: ReferenceSignalReader | None = None,
        reference_timeout_ms: int = 100,
    ) -> None:
        self._primary = primary
        self._fallback = fallback
        self._timeout_seconds = max(timeout_ms, 1) / 1000.0
        self._reference = reference
        self._reference_timeout_seconds = max(reference_timeout_ms, 1) / 1000.0

    async def read_scoring_features(self, query: FeatureReadQuery) -> FeatureReadResult:
        """Read primary (plus reference signals) within budget; degrade cleanly on failure."""
        if self._reference is None:
            primary = await self._read_primary(query)
            return primary if primary is not None else await self._read_fallback(query)

        ref_task = asyncio.create_task(self._read_reference(query))
        primary = await self._read_primary(query)
        if primary is None:
            # The fallback store is authoritative for every field; drop the partial reference read.
            ref_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await ref_task
            return await self._read_fallback(query)

        ref = await ref_task
        if ref is None:
            return FeatureReadResult(features=primary.features, degraded=True, source=primary.source)
        return FeatureReadResult(
            features=merge_reference_signals(primary.features, ref),
            degraded=primary.degraded,
            source=primary.source,
        )

    async def _read_primary(self, query: FeatureReadQuery) -> FeatureReadResult | None:
        try:
            async with asyncio.timeout(self._timeout_seconds):
                return await self._primary.read_scoring_features(query)
        except Exception as exc:
            FEATURE_STORE_ERRORS_TOTAL.labels(impl="primary").inc()
            _LOG.warning(
                "feature_store_primary_failed",
                error=type(exc).__name__,
                timeout_ms=int(self._timeout_seconds * 1000),
            )
            return None

    async def _read_reference(self, query: FeatureReadQuery) -> ReferenceSignals | None:
        if self._reference is None:
            return None
        try:
            async with asyncio.timeout(self._reference_timeout_seconds):
                return await self._reference.read_reference_signals(query)
        except Exception as exc:
            FEATURE_STORE_ERRORS_TOTAL.labels(impl="reference").inc()
            _LOG.warning(
                "feature_store_reference_failed",
                error=type(exc).__name__,
                timeout_ms=int(self._reference_timeout_seconds * 1000),
            )
            return None

    async def _read_fallback(self, query: FeatureReadQuery) -> FeatureReadResult:
        if self._fallback is not None:
            try:
                async with asyncio.timeout(self._timeout_seconds * 2):
                    fb = await self._fallback.read_scoring_features(query)
                return FeatureReadResult(features=fb.features, degraded=True, source=fb.source)
            except Exception as exc:
                FEATURE_STORE_ERRORS_TOTAL.labels(impl="fallback").inc()
                _LOG.warning("feature_store_fallback_failed", error=type(exc).__name__)

        return FeatureReadResult(
            features=FeatureSchemaFs1(),
            degraded=True,
            source="degraded",
        )

    async def record_payment_attempt(self, event: PaymentAttemptEvent) -> None:
        """Best-effort timeout-bounded attempt propagation across primary/fallback."""
        try:
            async with asyncio.timeout(self._timeout_seconds):
                await self._primary.record_payment_attempt(event)
        except Exception as exc:
            FEATURE_STORE_ERRORS_TOTAL.labels(impl="primary_write").inc()
            _LOG.warning("feature_store_attempt_write_failed", error=type(exc).__name__)

    async def record_payment_executed(self, event: PaymentExecutedEvent) -> None:
        """Best-effort timeout-bounded executed update propagation."""
        try:
            async with asyncio.timeout(self._timeout_seconds):
                await self._primary.record_payment_executed(event)
        except Exception as exc:
            FEATURE_STORE_ERRORS_TOTAL.labels(impl="primary_write").inc()
            _LOG.warning("feature_store_executed_write_failed", error=type(exc).__name__)

    async def compute_mule_features(
        self,
        *,
        tenant_id: UUID,
        account_id: UUID,
        now: datetime,
    ) -> MuleFeatureVector:
        """Use the authoritative store (Postgres) for 72h FIFO dwell, never Redis counters alone."""
        # Mule features need the 72h ledger (dwell, pass-through, account age). Redis only holds
        # counters, so use the system of record (fallback, else the reference reader) if wired.
        target: MuleFeatureSource = self._primary
        if self._fallback is not None:
            target = self._fallback
        elif isinstance(self._reference, MuleFeatureSource):
            target = self._reference
        return await target.compute_mule_features(
            tenant_id=tenant_id,
            account_id=account_id,
            now=now,
        )
