"""Resilient FeatureStore wrapper: Redis primary within timeout budget -> Postgres/degraded fallback."""

from __future__ import annotations

import asyncio
from datetime import datetime
from uuid import UUID

import structlog

from prahari.core.metrics import FEATURE_STORE_ERRORS_TOTAL
from prahari.domain.features.schema import FeatureSchemaFs1, MuleFeatureVector
from prahari.ports.feature_store import (
    FeatureReadQuery,
    FeatureReadResult,
    FeatureStore,
    PaymentAttemptEvent,
    PaymentExecutedEvent,
)

_LOG = structlog.get_logger(__name__)


class ResilientFeatureStore:
    """Timeout-bounded composite FeatureStore implementing S6 degradation policy."""

    def __init__(
        self,
        *,
        primary: FeatureStore,
        fallback: FeatureStore | None = None,
        timeout_ms: int = 25,
    ) -> None:
        self._primary = primary
        self._fallback = fallback
        self._timeout_seconds = max(timeout_ms, 1) / 1000.0

    async def read_scoring_features(self, query: FeatureReadQuery) -> FeatureReadResult:
        """Read from primary within budget; degrade cleanly if primary times out or fails."""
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
        """Prefer authoritative fallback (Postgres) for 72h FIFO dwell, else primary."""
        target = self._fallback if self._fallback is not None else self._primary
        return await target.compute_mule_features(
            tenant_id=tenant_id,
            account_id=account_id,
            now=now,
        )
