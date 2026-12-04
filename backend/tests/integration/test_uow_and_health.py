"""Integration tests for tenant_tx UoW and /health/ready under prahari_api."""

from __future__ import annotations

from http import HTTPStatus

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from prahari.adapters.db.engine import create_db_engine
from prahari.adapters.db.uow import tenant_tx
from prahari.main import create_app
from tests.conftest import make_test_settings
from tests.factories.db_rows import SEED_TENANT_PRBA

pytestmark = pytest.mark.integration


async def test_tenant_tx_sets_guc_and_uses_api_role() -> None:
    """tenant_tx sets app.tenant_id and executes as prahari_api."""
    settings = make_test_settings()
    engine = create_db_engine(settings)
    try:
        async with tenant_tx(engine, SEED_TENANT_PRBA) as conn:
            res = await conn.execute(
                text(
                    "select current_setting('app.tenant_id', true), "
                    "current_setting('app.scope', true), current_user"
                )
            )
            tid, scope, user = res.one()
        assert tid == str(SEED_TENANT_PRBA)
        assert scope == "tenant"
        assert user == "prahari_api"
    finally:
        await engine.dispose()


async def test_health_ready_against_local_supabase() -> None:
    """GET /health/ready returns 200 against local Supabase using role prahari_api."""
    app = create_app(make_test_settings())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/health/ready")
    assert resp.status_code == HTTPStatus.OK
    assert resp.json()["status"] == "ready"
    assert resp.json()["components"]["db"] == "ok"
