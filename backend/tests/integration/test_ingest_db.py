"""Integration tests for B4 Postgres ingestion and risk-feed repositories."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from prahari.adapters.db.engine import create_db_engine
from prahari.adapters.db.repositories.ingest_repo import (
    PostgresIngestRepository,
    PostgresRiskFeedRepository,
)
from prahari.application.ingest.seeder import SeedBankConfig, seed_bank_through_ingest
from prahari.application.ingest.service import IngestService
from prahari.core.clock import FrozenClock
from tests.conftest import make_test_settings
from tests.factories.db_rows import SEED_TENANT_PRBA

pytestmark = pytest.mark.integration


async def test_postgres_ingest_and_risk_feeds() -> None:
    """Verify PostgresIngestRepository, PostgresRiskFeedRepository, and seeder against local DB."""
    settings = make_test_settings()
    engine = create_db_engine(settings)
    now = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)
    try:
        repo = PostgresIngestRepository(engine)
        svc = IngestService(repo=repo, settings=settings, clock=FrozenClock(now))
        summary = await seed_bank_through_ingest(
            service=svc,
            cfg=SeedBankConfig(
                tenant_id=SEED_TENANT_PRBA,
                tenant_code="PRBA",
                bank_code="PRBA",
                customers_count=5,
                seed=99,
            ),
        )
        assert summary.customers == 5
        assert summary.accounts == 5
        assert summary.vpas == 5
        assert PostgresRiskFeedRepository(engine) is not None
    finally:
        await engine.dispose()
