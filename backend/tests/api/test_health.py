"""Health endpoint tests."""

from http import HTTPStatus

import pytest
from httpx import ASGITransport, AsyncClient

from prahari.main import create_app


@pytest.mark.api
async def test_health_live() -> None:
    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/health/live")

    assert response.status_code == HTTPStatus.OK
    assert response.json() == {"status": "ok"}
