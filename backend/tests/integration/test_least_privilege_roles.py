"""P4 item 28: the roles repositories run as cannot bypass RLS, so the tests exercise it."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


async def _role_flags(engine: AsyncEngine) -> tuple[str, bool, bool]:
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT rolname, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
            )
        ).one()
    return str(row.rolname), bool(row.rolsuper), bool(row.rolbypassrls)


@pytest.mark.integration
async def test_api_and_worker_roles_are_subject_to_rls(
    api_engine: AsyncEngine, worker_engine: AsyncEngine
) -> None:
    assert await _role_flags(api_engine) == ("prahari_api", False, False)
    assert await _role_flags(worker_engine) == ("prahari_worker", False, False)


@pytest.mark.integration
async def test_api_role_sees_no_tenant_rows_without_a_tenant_context(api_engine: AsyncEngine) -> None:
    async with api_engine.begin() as conn:
        await conn.execute(text("select set_config('app.tenant_id', '', true)"))
        count = (await conn.execute(text("SELECT count(*) FROM prahari.holds"))).scalar_one()
    assert count == 0
